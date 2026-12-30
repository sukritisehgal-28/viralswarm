#!/bin/sh
# Deletes everything Terraform made, including the database and all recorded signals.
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
echo "This deletes the listener, the database and every recorded signal in $PROJECT. It cannot be undone."
tf destroy   # Terraform lists what goes and waits for "yes"
# Only the alert made for this project, matched by its exact name.
acct="$(gc billing projects describe "$PROJECT" --format 'value(billingAccountName)')"
for b in $(gc billing budgets list --billing-account "${acct#billingAccounts/}" --billing-project "$PROJECT" \
    --filter "displayName='$PROJECT alerts'" --format 'value(name)'); do
  gc billing budgets delete "$b" --billing-project "$PROJECT"
done
echo "Left behind: build source files in gs://${PROJECT}_cloudbuild. Deleting the whole project removes those too."
