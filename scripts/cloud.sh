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
run_job swarm --args "^|^$args"
