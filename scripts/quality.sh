#!/bin/sh
# Lets a new version through only if the model checks still pass on the labelled cases (a few cents).
#   scripts/quality.sh NEW_IMAGE OLD_IMAGE
# The Claude key never leaves the pipeline job, so the job gets the new version first, and the old one back if it fails.
set -eu
cd "$(dirname "$0")/.."
. scripts/env.sh
use() { gc run jobs update swarm --region "$REGION" --image "$1" >/dev/null 2>&1; }
use "$1"
if scripts/cloud.sh eval all; then exit 0; fi
use "$2"
echo "The new version does worse on the labelled cases, so nothing was changed. The old version is still running."
exit 1
