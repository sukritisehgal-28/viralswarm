#!/bin/sh
# Creates everything on GCP, or updates it. Terraform shows each plan and waits for "yes".
# Set YES=1 to skip the questions once you have seen the plan.
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
echo "Project: $PROJECT   Region: $REGION   Account: $ACCOUNT"
terraform -chdir=infra init -input=false >/dev/null
ok="${YES:+-auto-approve}"
# Until the listener exists: database, secrets and registry (about 10 minutes). Safe to repeat after a failure.
terraform -chdir=infra state list 2>/dev/null | grep -q '^google_cloud_run_v2_worker_pool.listener' || tf apply $ok
image="$(terraform -chdir=infra output -raw image_base):$(date +%Y%m%d-%H%M%S)"
old="$(terraform -chdir=infra output -raw image 2>/dev/null || true)"
gc builds submit . --config infra/cloudbuild.yaml \
  --substitutions "_IMAGE=$image,_WAREHOUSE=$(echo "$image" | sed 's|/swarm:|/warehouse:|')" \
  --service-account "$(terraform -chdir=infra output -raw builder)" --region "$REGION"
if [ -n "$old" ] && [ "$(has_key anthropic)" = true ]; then scripts/quality.sh "$image" "$old"; fi
# Live leads switch on by themselves once both model keys are stored (scripts/key.sh).
tf apply $ok -var "image=$image" $(keys)
echo "Listener is running. Try: PROJECT=$PROJECT scripts/cloud.sh status"
