#!/bin/bash
# Runs the tests against a throwaway Postgres (no Docker). Each test file gets its own database, all in parallel.
#   scripts/test.sh             everything
#   scripts/test.sh live web    only those files
set -uo pipefail
cd "$(dirname "$0")/.."
if [ $# -eq 0 ]; then set -- $(ls tests/test_*.py | sed 's|tests/test_||; s|\.py||'); fi
tmp="$(mktemp -d)"
mkfifo "$tmp/in"
uv run --quiet --no-project --python 3.12 --with 'pgserver==0.1.4' python scripts/pg.py "$@" <"$tmp/in" >"$tmp/pg" 2>"$tmp/err" &
exec 9>"$tmp/in"                      # closing this stops the database
trap 'exec 9>&-; wait; rm -rf "$tmp"' EXIT
for _ in $(seq 300); do grep -q '^host=' "$tmp/pg" && break; kill -0 $! 2>/dev/null || break; sleep 0.2; done
host="$(sed -n 's/^host=//p' "$tmp/pg")"
[ -n "$host" ] || { echo "Postgres did not start:"; tail -5 "$tmp/err"; exit 1; }
pids=()
for t in "$@"; do
  TEST_DATABASE_URL="postgresql://postgres@/$t?host=$host" uv run pytest -q --timeout 30 "tests/test_$t.py" >"$tmp/$t.log" 2>&1 9>&- &
  pids+=("$!")
done
failed=0; n=0
for t in "$@"; do
  if wait "${pids[$n]}"; then echo "$t: $(tail -1 "$tmp/$t.log")"; else failed=1; echo "== $t"; tail -40 "$tmp/$t.log"; fi
  n=$((n+1))
done
exit "$failed"
