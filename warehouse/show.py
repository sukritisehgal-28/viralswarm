"""Prints the main tables in full. dbt can show a table too, but it cuts off wide ones."""

import os

from google.cloud import bigquery
from google.oauth2.credentials import Credentials

token = os.environ.get("BQ_TOKEN")
client = bigquery.Client(project=os.environ["GCP_PROJECT"], location=os.environ["BQ_LOCATION"],
                         credentials=Credentials(token) if token else None)
for table in ("funnel", "brands", "outbound", "costs", "days"):
    rows = client.query(f"SELECT * FROM swarm.{table} ORDER BY 1, 2 LIMIT 40").result()
    names = [f.name for f in rows.schema]
    cells = [["" if v is None else f"{v:g}" if isinstance(v, float) else str(v) for v in r.values()] for r in rows]
    lines = [names, *cells] if cells else []
    width = [max(len(x) for x in col) for col in zip(names, *cells, strict=True)]
    if sum(width) + 2 * len(width) > 116:                         # too wide for a terminal: one column for each row instead
        lines = [list(x) for x in zip(*lines, strict=True)]
        width = [max(len(x) for x in col) for col in zip(*lines, strict=True)] if lines else []
    print(f"\n{table}" + ("" if cells else ": nothing yet"))
    for line in lines:
        print("  " + "  ".join(x.ljust(w) for x, w in zip(line, width, strict=True)).rstrip())
