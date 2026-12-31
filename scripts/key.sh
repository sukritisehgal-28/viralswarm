#!/bin/sh
# Stores a key in Google Secret Manager. Live leads switch on once both model keys are there.
#   scripts/key.sh claude     the checks (Haiku)
#   scripts/key.sh gemini     the writer (Gemini 4 Carbon)
#   scripts/key.sh hubspot    the CRM. In HubSpot: Development, Keys, Service keys. The README lists what it must be allowed to do
# The key is typed here, hidden. It is not shown, not written to a file and not passed as an argument.
set -eu
cd "$(dirname "$0")/.."
case "${1:-}" in
  claude) name="Claude"; secret=swarm-anthropic-key; next="eval all" ;;
  gemini) name="Gemini"; secret=swarm-gemini-key; next="eval writer" ;;
  hubspot) name="HubSpot"; secret=swarm-hubspot-key; next="" ;;
  *) echo "Say which one: scripts/key.sh claude, gemini or hubspot"; exit 1 ;;
esac
. scripts/env.sh
[ -t 0 ] || { echo "Run this in a terminal, so the key can be typed hidden."; exit 1; }
image="$(terraform -chdir=infra output -raw image)"
[ -n "$image" ] || { echo "Deploy first: PROJECT=$PROJECT scripts/deploy.sh"; exit 1; }
printf 'Paste your %s API key (it stays hidden), then press Enter: ' "$name"
trap 'stty echo 2>/dev/null || true' EXIT INT TERM
stty -echo; read -r key; stty echo; echo
ok=yes
case "$key" in *[!A-Za-z0-9._-]*) ok=no ;; esac
[ "${#key}" -ge 30 ] || ok=no
[ "$1" != claude ] || case "$key" in sk-ant-*) ;; *) ok=no ;; esac
[ "$1" != gemini ] || case "$key" in sk-*) ok=no ;; esac
[ "$1" != hubspot ] || case "$key" in pat-*) ;; *) ok=no ;; esac
[ "$ok" = yes ] || { unset key; echo "That doesn't look like a $name API key. Nothing was stored."; exit 1; }
printf '%s' "$key" | gc secrets versions add "$secret" --data-file=-
unset key
tf apply -auto-approve -var "image=$image" $(keys)
[ -n "$next" ] || { echo "Done. Companies and deals reach HubSpot within a few minutes."; exit 0; }
echo "Done. Next: PROJECT=$PROJECT scripts/cloud.sh $next"
