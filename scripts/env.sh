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
# Tells Terraform which keys are stored. All settings go in every apply, or one would switch the others off.
has_key() { [ -n "$(gc secrets versions list "swarm-$1-key" --filter state=ENABLED --limit 1 --format 'value(name)' 2>/dev/null)" ] && echo true || echo false; }
keys() { echo "-var claude_ready=$(has_key anthropic) -var gemini_ready=$(has_key gemini) -var hubspot_ready=$(has_key hubspot)"; }
# Starts a Cloud Run job, waits for it and prints what it said:  run_job NAME [settings for this run]
run_job() {
  job="$1"; shift
  # The run's name is needed even when it fails, because its output says why.
  exe="$(gc run jobs execute "$job" --region "$REGION" "$@" --async --format 'value(metadata.name)' 2>/dev/null)" || true
  [ -n "${exe:-}" ] || { echo "It could not be started. See the Cloud Run job '$job' in the console."; return 1; }
  echo "Running in container $exe ..." >&2
  while :; do
    state="$(gc run jobs executions describe "$exe" --region "$REGION" --format 'value(status.completionTime,status.failedCount)')"
    [ -z "$(echo "$state" | cut -f1)" ] && [ -z "$(echo "$state" | cut -f2)" ] || break
    sleep 3
  done
  sleep 5     # logs arrive a moment after the container ends
  gc logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=$exe AND logName:run.googleapis.com AND NOT textPayload:\"Container called exit\"" \
    --order asc --limit 500 --freshness 1h --format 'value(textPayload)'
  [ -z "$(echo "$state" | cut -f2)" ]
}
