#!/bin/bash
# Runs the tests against a throwaway Postgres (no Docker). Each test file gets its own database, all in parallel.
#   scripts/test.sh             everything
#   scripts/test.sh live web    only those files
# In the cloud, TEST_SERVER names a Postgres that is already running, and that one is used instead.
set -uo pipefail
cd "$(dirname "$0")/.."
all=0
if [ $# -eq 0 ]; then all=1; set -- $(ls tests/test_*.py | sed 's|tests/test_||; s|\.py||'); fi
tmp="$(mktemp -d)"
if [ -n "${TEST_SERVER:-}" ]; then
  uv run python -c 'import sys, psycopg
with psycopg.connect(sys.argv[1] + "/postgres", autocommit=True) as c:
    for name in sys.argv[2:]:
        c.execute(f"CREATE DATABASE {name}")' "$TEST_SERVER" "$@" || exit 1
  url="$TEST_SERVER/%s"
  trap 'rm -rf "$tmp"' EXIT
else
  mkfifo "$tmp/in"
  uv run --quiet --no-project --python 3.12 --with 'pgserver==0.1.4' python scripts/pg.py "$@" <"$tmp/in" >"$tmp/pg" 2>"$tmp/err" &
  exec 9>"$tmp/in"                      # closing this stops the database
  trap 'exec 9>&-; wait; rm -rf "$tmp"' EXIT
  for _ in $(seq 300); do grep -q '^host=' "$tmp/pg" && break; kill -0 $! 2>/dev/null || break; sleep 0.2; done
  host="$(sed -n 's/^host=//p' "$tmp/pg")"
  [ -n "$host" ] || { echo "Postgres did not start:"; tail -5 "$tmp/err"; exit 1; }
  url="postgresql://postgres@/%s?host=$host"
fi
pids=()
for t in "$@"; do
  PROOF="$tmp/$t.proof" TEST_DATABASE_URL="${url/\%s/$t}" uv run pytest -q --timeout 60 "tests/test_$t.py" >"$tmp/$t.log" 2>&1 9>&- &
  pids+=("$!")
done
failed=0; n=0
for t in "$@"; do
  if wait "${pids[$n]}"; then echo "$t: $(tail -1 "$tmp/$t.log")"; else failed=1; echo "== $t"; tail -40 "$tmp/$t.log"; fi
  n=$((n+1))
done
if [ $all = 1 ]; then cat "$tmp"/*.proof 2>/dev/null | uv run python scripts/proof.py || failed=1; fi
exit "$failed"
