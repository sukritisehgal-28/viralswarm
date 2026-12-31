#!/bin/sh
# Opens a private tunnel to the deal page, signed in as you. Then open a link from: scripts/cloud.sh links LEAD
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
gcloud --project "$PROJECT" --account "$ACCOUNT" run services proxy swarm-deal --region "$REGION" --port "${PORT:-8081}"
