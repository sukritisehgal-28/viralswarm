#!/bin/sh
# Checks that fresh events are arriving, builds and tests every table, then prints the main ones.
set -eu
cd "$(dirname "$0")"
dbt source freshness --quiet || { echo "No fresh events: see the subscription swarm-events-to-bigquery."; exit 1; }
dbt build
python show.py
