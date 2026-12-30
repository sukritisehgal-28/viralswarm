#!/bin/sh
# Runs one swarm command as a short-lived container on GCP and prints what it said.
#   scripts/cloud.sh run demure
#   scripts/cloud.sh approve 1 --by Sam
#   scripts/cloud.sh status
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
args="swarm"
for a in "$@"; do args="$args|$a"; done
# Start it, then wait. The name is needed even when the command fails, because its output says why.
exe="$(gc run jobs execute swarm --region "$REGION" --args "^|^$args" --async --format 'value(metadata.name)' 2>/dev/null)" || true
[ -n "${exe:-}" ] || { echo "The command could not be started. See the Cloud Run job 'swarm' in the console."; exit 1; }
echo "Running in container $exe ..." >&2
while :; do
  state="$(gc run jobs executions describe "$exe" --region "$REGION" --format 'value(status.completionTime,status.failedCount)')"
  [ -z "$(echo "$state" | cut -f1)" ] && [ -z "$(echo "$state" | cut -f2)" ] || break
  sleep 3
done
[ -z "$(echo "$state" | cut -f2)" ] || failed=1
sleep 5     # logs arrive a moment after the container ends
gc logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=$exe AND logName:run.googleapis.com" \
  --order asc --limit 500 --freshness 1h --format 'value(textPayload)'
exit "${failed:-0}"
