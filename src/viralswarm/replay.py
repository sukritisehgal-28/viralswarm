"""Replays past viral cases hour by hour. The detector sees only what had been published by that hour."""

import csv
import html
import json
import re
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, date, datetime, timedelta
from importlib import resources
from pathlib import Path

import yaml

from .stories import BASELINE_DAYS, HINT, WINDOW, Item, Story, Tracker, baseline, find_stories, make_item

STEP = timedelta(hours=1)


def cases() -> dict[str, dict]:
    return yaml.safe_load(resources.files("viralswarm.data").joinpath("cases.yaml").read_text())


def load(path: Path) -> list[Item]:
    """Only articles that pass the same word filter as live ones. Extra rows about the case are dropped."""
    csv.field_size_limit(10**9)
    items = []
    with path.open() as f:
        for r in csv.DictReader(f):
            title = html.unescape(r["title"])
            if HINT.search(title.lower()):
                at = datetime.strptime(r["seen_at"], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
                items.append(make_item(at, "news", r["outlet"], title, r["url"]))
    return sorted(items, key=lambda i: i.at)


def about(story: Story, pattern: re.Pattern) -> bool:
    return 2 * sum(bool(pattern.search(i.text.lower())) for i in story.items) >= len(story.items)


def play(items: list[Item], pattern: re.Pattern) -> dict:
    """Run the detector over one window. The first week only fills the baseline and raises no alarms."""
    ats = [i.at for i in items]
    start = items[0].at.replace(hour=0, minute=0, second=0) + timedelta(days=BASELINE_DAYS + 1)
    now, usual, day, tracker = start, {}, None, Tracker()
    alarms, frames, titles, case_ids = [], [], {}, set()
    while now <= items[-1].at + STEP:
        if day != now.date():
            day = now.date()
            past = items[bisect_right(ats, now - timedelta(days=BASELINE_DAYS + 1)):bisect_right(ats, now - WINDOW)]
            usual = baseline(past, now)
        window = items[bisect_right(ats, now - WINDOW):bisect_right(ats, now)]
        seen = tracker.update(find_stories(window, usual, now), now)
        for t, s, alarm in seen:
            if alarm:
                alarms.append({"at": now.isoformat(), "story": t.id, "title": s.title, "voices": s.voices,
                               "score": s.score, "pair": list(s.pair), "is_case": about(s, pattern),
                               "urls": [i.url for i in s.items][:3]})
        # What the dashboard shows: the ten strongest stories, plus the case itself however weak it is.
        keep = [(t, s) for n, (t, s, _) in enumerate(seen) if n < 10 or about(s, pattern)]
        for t, s in keep:
            titles[t.id] = s.title
            if about(s, pattern):
                case_ids.add(t.id)
        frames.append([[t.id, s.score, s.voices, int(t.alarm_at is not None)] for t, s in keep])
        now += STEP
    return {"start": start.isoformat(), "end": (now - STEP).isoformat(), "articles": len(items),
            "days": round((now - start) / timedelta(days=1), 1), "alarms": alarms, "frames": frames,
            "titles": titles, "case_ids": sorted(case_ids)}


def play_case(name: str, folder: str) -> dict:
    case = cases()[name]
    pattern = re.compile(case["about"])
    items = load(Path(folder) / f"{name}.csv")
    out = play(items, pattern)
    first = next((i for i in items if pattern.search(i.text.lower())), None)
    alarm = next((a for a in out["alarms"] if a["is_case"]), None)
    deal = datetime.combine(case["deal"], datetime.min.time(), UTC) if isinstance(case["deal"], date) else None
    out |= {"name": name, "title": case["title"], "use": case["use"], "deal": case["deal"].isoformat(),
            "deal_note": case["deal_note"], "first_article": first and first.at.isoformat(), "first_alarm": alarm,
            "days_before_deal": alarm and round((deal - datetime.fromisoformat(alarm["at"])) / timedelta(days=1), 1)}
    return out


def grade(results: list[dict]) -> dict:
    """Adds the human-style judgement of each alarm. An alarm nobody has judged is counted as such, not guessed."""
    saved = json.loads(resources.files("viralswarm.data").joinpath("alarm_labels.json").read_text())
    labels = {(x["case"], x["at"], x["title"]): x["useful"] for x in saved["alarms"]}
    total = {"alarms": 0, "useful": 0, "not_useful": 0, "unjudged": 0, "days": 0.0}
    for r in results:
        for a in r["alarms"]:
            a["useful"] = labels.get((r["name"], a["at"], a["title"]))
            total["alarms"] += 1
            total[{True: "useful", False: "not_useful", None: "unjudged"}[a["useful"]]] += 1
        total["days"] = round(total["days"] + r["days"], 1)
    return total | {"false_per_day": round(total["not_useful"] / total["days"], 2), "labelled_by": saved["labelled_by"]}


SUMMARY = ("name", "title", "use", "start", "end", "days", "articles", "deal", "deal_note", "first_article",
           "first_alarm", "days_before_deal")


def play_all(names: list[str], folder: str, save_to: Path | None = None) -> tuple[list[dict], dict]:
    with ProcessPoolExecutor(min(6, len(names))) as ex:
        results = list(ex.map(play_case, names, [folder] * len(names)))
    total = grade(results)
    if save_to:
        save_to.mkdir(parents=True, exist_ok=True)
        for r in results:
            (save_to / f"{r['name']}.json").write_text(json.dumps(r, separators=(",", ":")))
        index = {"total": total, "cases": [{k: r[k] for k in SUMMARY} | {"alarms": len(r["alarms"])} for r in results]}
        (save_to / "index.json").write_text(json.dumps(index, indent=1))
    return results, total
