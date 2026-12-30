#!/bin/sh
# Stores your Claude API key in Google Secret Manager, then switches live leads on.
# The key is typed here, hidden. It is not shown, not written to a file and not passed as an argument.
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
image="$(terraform -chdir=infra output -raw image)"
[ -n "$image" ] || { echo "Deploy first: PROJECT=$PROJECT scripts/deploy.sh"; exit 1; }
printf 'Paste your Claude API key (it stays hidden), then press Enter: '
trap 'stty echo 2>/dev/null || true' EXIT INT TERM
stty -echo; read -r key; stty echo; echo
case "$key" in sk-ant-*) ;; *) echo "That doesn't look like a Claude API key. Nothing was stored."; exit 1 ;; esac
printf '%s' "$key" | gc secrets versions add swarm-anthropic-key --data-file=-
unset key
tf apply -auto-approve -var "image=$image" -var claude_ready=true
echo "Done. Next: PROJECT=$PROJECT scripts/cloud.sh eval all"
