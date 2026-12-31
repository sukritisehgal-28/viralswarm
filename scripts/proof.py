"""Prints the production table from BUILD_PLAN.md, with what the tests just proved. Fails if any row has no proof."""

import os
import sys
from collections import defaultdict

ROWS = ["Never sends twice", "Survives crashes", "Doesn't miss posts", "Brands can't see each other",
        "A bad web page can't do damage", "Every decision is explainable", "A hostile headline or post changes nothing",
        "Costs stay capped", "Quality doesn't slip", "People can leave"]

got = defaultdict(list)
for line in sys.stdin:
    row, outcome = line.rstrip("\n").split("\t")
    got[row].append(outcome == "passed")
if unknown := set(got) - set(ROWS):
    sys.exit(f"These rows are not in the table: {', '.join(sorted(unknown))}")

table = [(row, sum(got[row]), len(got[row])) for row in ROWS]
proved = [n > 0 and ok == n for _, ok, n in table]
print("\nWhat production means here")
for (row, ok, n), good in zip(table, proved, strict=True):
    print(f"  {'yes' if good else 'NO '}  {row:<44} {ok} of {n} tests")
print(f"{sum(proved)} of {len(ROWS)} rows proved")
if page := os.environ.get("GITHUB_STEP_SUMMARY"):                 # shown on the run's page on GitHub
    with open(page, "a") as f:
        f.write("| Production needs | Proved | Tests |\n|---|---|---|\n")
        f.writelines(f"| {row} | {'Yes' if good else '**No**'} | {ok} of {n} |\n" for (row, ok, n), good in zip(table, proved, strict=True))
sys.exit(not all(proved))
