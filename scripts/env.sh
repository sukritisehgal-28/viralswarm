# Shared by the cloud scripts. PROJECT is always required: your gcloud default is never used.
: "${PROJECT:?Set PROJECT to your GCP project ID, for example: PROJECT=my-swarm-123 make deploy}"
REGION="${REGION:-us-central1}"
ACCOUNT="${ACCOUNT:-$(gcloud config get account 2>/dev/null)}"
PATH="$PWD/.tools:$PATH"   # a project-local Terraform, if there is one
gc() { gcloud --project "$PROJECT" --account "$ACCOUNT" --quiet "$@"; }
tf() {
  GOOGLE_OAUTH_ACCESS_TOKEN="$(gcloud auth print-access-token --account "$ACCOUNT")" \
    terraform -chdir=infra "$@" -var "project_id=$PROJECT" -var "region=$REGION"
}
# Tells Terraform which model keys are stored. Both settings go in every apply, or one would switch the other off.
has_key() { [ -n "$(gc secrets versions list "swarm-$1-key" --filter state=ENABLED --limit 1 --format 'value(name)' 2>/dev/null)" ] && echo true || echo false; }
keys() { echo "-var claude_ready=$(has_key anthropic) -var gemini_ready=$(has_key gemini)"; }
