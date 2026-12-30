#!/bin/bash
# Downloads news history for six past viral cases from the public GDELT dataset in BigQuery.
# Reads about 5 GB per case; BigQuery's free allowance is 1 TB a month. Each query is capped.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${PROJECT:?Set PROJECT to your GCP project ID}"
export CLOUDSDK_CORE_PROJECT="$PROJECT" CLOUDSDK_CORE_ACCOUNT="${ACCOUNT:-$(gcloud config get account 2>/dev/null)}"
mkdir -p replay
HINT='\b(viral|tik ?tok(er)?|memes?|instagram|influencers?|youtubers?|netizens?|internet|social media)\b'

get() { # name, first day, last day, pattern for the case itself
  local out="replay/$1.csv"
  bq query --project_id="$PROJECT" --use_legacy_sql=false --maximum_bytes_billed=20000000000 \
    --format=csv --max_rows=400000 --quiet "
WITH a AS (
  SELECT DATE AS seen_at, LOWER(SourceCommonName) AS outlet, DocumentIdentifier AS url,
         REGEXP_EXTRACT(Extras, r'<PAGE_TITLE>(.*?)</PAGE_TITLE>') AS title, GKGRECORDID AS id
  FROM \`gdelt-bq.gdeltv2.gkg_partitioned\`
  WHERE DATE(_PARTITIONTIME) BETWEEN '$2' AND '$3'
), b AS (
  SELECT *, LOWER(CONCAT(title, ' ', REGEXP_REPLACE(url, r'[-_/]', ' '))) AS words
  FROM a WHERE title IS NOT NULL AND id NOT LIKE '%-T%'
)
SELECT seen_at, outlet, url, title,
       REGEXP_CONTAINS(words, r'$4') AS is_case, REGEXP_CONTAINS(words, r'$HINT') AS hint
FROM b WHERE REGEXP_CONTAINS(words, r'$HINT') OR REGEXP_CONTAINS(words, r'$4')
ORDER BY seen_at" > "$out.part" || { echo "$1 failed: $(head -c 400 "$out.part")" >&2; return 1; }
  mv "$out.part" "$out"
}

pids=()
get demure   2024-07-25 2024-08-31 'demure|jools lebron' & pids+=($!)
get hawktuah 2024-06-01 2024-07-10 'hawk tua|hail?e?y welch' & pids+=($!)
get moodeng  2024-08-25 2024-10-05 'moo deng' & pids+=($!)
get ibiza    2025-07-25 2025-08-31 'ibiza final boss|jack kay' & pids+=($!)
get punch    2026-01-28 2026-03-05 'punch.{0,40}(monkey|macaque)|(monkey|macaque).{0,40}punch|punch kun' & pids+=($!)
get finance  2024-04-22 2024-05-31 'man in finance|megan boni|girl on couch' & pids+=($!)
failed=0
for p in "${pids[@]}"; do wait "$p" || failed=1; done
exit "$failed"
