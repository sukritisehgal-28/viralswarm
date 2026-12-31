#!/bin/sh
# Rebuilds and tests the warehouse tables now, instead of waiting for the daily run, and prints the main ones.
#   scripts/warehouse.sh          in the cloud
#   scripts/warehouse.sh here     on this computer, signed in as you
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
if [ "${1:-}" = here ]; then
  cd warehouse
  export BQ_TOKEN GCP_PROJECT="$PROJECT" BQ_LOCATION="$REGION" DBT_PROFILES_DIR=. DO_NOT_TRACK=1
  BQ_TOKEN="$(gcloud auth print-access-token --account "$ACCOUNT")"
  exec uv run --frozen sh run.sh
fi
run_job swarm-warehouse
