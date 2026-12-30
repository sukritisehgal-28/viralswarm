#!/bin/sh
# Opens a private tunnel to the dashboard, signed in as you. Then visit http://localhost:8080
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
gcloud --project "$PROJECT" --account "$ACCOUNT" run services proxy swarm-web --region "$REGION" --port "${PORT:-8080}"
