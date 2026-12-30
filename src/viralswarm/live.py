"""Scores what the recorders have saved. Same detector as the replay, plus Bluesky as a second source."""

import hashlib
import html
import logging
import time
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .config import Settings
from .stages import gate
from .stories import (
    BASELINE_DAYS,
    HINT,
    WINDOW,
    Item,
    Story,
    Tracked,
    Tracker,
    baseline,
    candidates,
    find_stories,
    make_item,
    words,
)

log = logging.getLogger("live")
NEWS = "SELECT observed_at, author_hash, body, url FROM signals WHERE hint AND observed_at > %s AND observed_at <= %s"


def read_news(conn, start: datetime, end: datetime) -> Iterator[Item]:
    for r in conn.execute(NEWS, (start, end)):
        if HINT.search(r["body"].lower()):
            yield make_item(r["observed_at"], "news", r["author_hash"], r["body"], r["url"])


def bluesky_support(conn, stories: list[Story], now: datetime) -> list[tuple[int, bool]]:
    """For each story: how many separate people mention it, and whether it is a Bluesky trending topic.

    People are counted from posts that link a video, or from the busiest ten minutes of a matching hashtag.
    The two can overlap, so the larger one is used. The true number is at least this.
    """
    wanted = [[p for p in s.pairs if p[0] != "▶"] for s in stories]
    by_word: dict[str, list[tuple[int, tuple[str, str]]]] = defaultdict(list)
    for n, pairs in enumerate(wanted):
        for p in pairs:
            by_word[p[0]].append((n, p))
    people: list[set] = [set() for _ in stories]
    since = now - WINDOW
    with conn.cursor(name="shares") as cur:            # streamed, so memory stays small
        cur.execute("SELECT author_hash, body, payload->'tags' AS tags FROM signals "
                    "WHERE kind = 'video_share' AND observed_at > %s", (since,))
        for r in cur:
            said = set(words(r["body"]))
            for w in said & by_word.keys():
                for n, p in by_word[w]:
                    if p[1] in said:
                        people[n].add(r["author_hash"])
    tags = conn.execute("SELECT term, max(authors) AS n FROM term_counts WHERE source = 'bluesky' "
                        "AND term <> '*' AND bucket > %s GROUP BY term", (since,)).fetchall()
    trends = [set(words(r["name"])) for r in conn.execute(
        "SELECT DISTINCT name FROM trend_snapshots WHERE observed_at > %s", (since,))]
    out = []
    for n, pairs in enumerate(wanted):
        busiest = max((t["n"] for t in tags if any(a in t["term"] and b in t["term"] for a, b in pairs)), default=0)
        trending = any({a, b} <= t for a, b in pairs for t in trends)
        out.append((max(len(people[n]), busiest), trending))
    return out


def score_once(pool: ConnectionPool, cfg: Settings, now: datetime | None = None) -> dict:
    t0 = time.monotonic()
    with pool.connection() as conn:
        if not conn.execute("SELECT pg_try_advisory_xact_lock(727002) AS ok").fetchone()["ok"]:
            return {"skipped": "another scorer is running"}
        newest = conn.execute("SELECT max(observed_at) AS at FROM signals WHERE hint").fetchone()["at"]
        clock = now or datetime.now(UTC)
        now = now or max(clock, newest or clock)     # GDELT stamps files a few minutes ahead of the real time
        now = now.replace(microsecond=0)
        midnight = now.replace(hour=0, minute=0, second=0)
        window = list(read_news(conn, now - WINDOW, now))
        start = midnight - WINDOW - timedelta(days=BASELINE_DAYS)
        usual = baseline(read_news(conn, start, midnight - WINDOW), midnight, only=candidates(window))
        days = conn.execute("SELECT count(DISTINCT (observed_at AT TIME ZONE 'UTC')::date) AS n FROM signals "
                            "WHERE hint AND observed_at >= %s AND observed_at < %s", (start, midnight - WINDOW)).fetchone()["n"]
        stories = find_stories(window, usual, now)

        known = [Tracked(r["id"], {tuple(p) for p in r["pairs"]}, set(r["names"]), set(r["keys"]),
                         r["first_seen"], r["last_seen"], r["alarm_at"])
                 for r in conn.execute("SELECT * FROM stories WHERE last_seen > %s", (now - timedelta(days=BASELINE_DAYS),))]
        next_id = conn.execute("SELECT coalesce(max(id), 0) + 1 AS n FROM stories").fetchone()["n"]
        ready = days >= BASELINE_DAYS       # without a normal week to compare with, everything looks unusual
        seen = Tracker(known, next_id).update(stories, now, may_alarm=ready)
        support = bluesky_support(conn, [s for _, s, _ in seen], now)
        alarms = passed = 0
        for (t, s, alarm), (people, trending) in zip(seen, support, strict=True):
            sources = int(s.rising) + int(trending or people >= cfg.min_people)
            ok = ready and s.rising and gate(sources, s.voices + people, cfg.gate_min_sources, cfg.gate_min_authors).ok
            save(conn, t, s, people, now if ok else None, now)
            alarms, passed = alarms + alarm, passed + ok
        posts = conn.execute("SELECT count(*) AS n FROM signals WHERE kind = 'video_share' AND observed_at > %s",
                             (now - WINDOW,)).fetchone()["n"]
        ms = round((time.monotonic() - t0) * 1000)
        conn.execute("INSERT INTO score_runs VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                     (clock, len(window), posts, len(seen), alarms, passed, days, ms))
        conn.execute("NOTIFY scored")
    return {"articles": len(window), "posts": posts, "stories": len(seen), "alarms": alarms, "passed": passed,
            "baseline_days": days, "ms": ms}


def save(conn, t: Tracked, s: Story, people: int, passed_at: datetime | None, now: datetime) -> None:
    links, outlets = [], set()
    for i in sorted(s.items, key=lambda i: i.at, reverse=True):
        if i.who not in outlets and i.url.startswith(("https://", "http://")) and len(links) < 5:
            outlets.add(i.who)
            links.append({"outlet": i.who, "title": i.text[:200], "url": i.url})
    conn.execute(
        """INSERT INTO stories (id, title, pairs, names, keys, first_seen, last_seen, alarm_at, passed_at, voices,
                                people, recent, usual, score, spreading, links)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (id) DO UPDATE SET title = excluded.title, pairs = excluded.pairs, keys = excluded.keys,
             last_seen = excluded.last_seen, alarm_at = excluded.alarm_at,
             passed_at = coalesce(stories.passed_at, excluded.passed_at), voices = excluded.voices,
             people = excluded.people, recent = excluded.recent, usual = excluded.usual, score = excluded.score,
             spreading = excluded.spreading, links = excluded.links""",
        (t.id, s.title, Jsonb(sorted(t.pairs)), sorted(t.names), sorted(t.keys), t.first_seen, now, t.alarm_at, passed_at,
         s.voices, people, s.recent, s.usual, s.score, s.spreading, Jsonb(links)))
    conn.execute("INSERT INTO story_points VALUES (%s,%s,%s,%s,%s) ON CONFLICT (story_id, at) DO UPDATE SET "
                 "voices = excluded.voices, people = excluded.people, score = excluded.score",
                 (t.id, now, s.voices, people, s.score))


# ---------- One-off: fill in the last days, so there is a normal week to compare with ----------

HISTORY = r"""
SELECT FORMAT('%d', DATE) AS seen_at, LOWER(SourceCommonName) AS outlet, DocumentIdentifier AS url,
       REGEXP_EXTRACT(Extras, r'<PAGE_TITLE>(.*?)</PAGE_TITLE>') AS title
FROM `gdelt-bq.gdeltv2.gkg_partitioned`
WHERE DATE(_PARTITIONTIME) >= DATE_SUB(CURRENT_DATE(), INTERVAL @days DAY) AND GKGRECORDID NOT LIKE '%-T%'
  AND REGEXP_CONTAINS(LOWER(REGEXP_EXTRACT(Extras, r'<PAGE_TITLE>(.*?)</PAGE_TITLE>')), r'""" + HINT.pattern + "')"


def backfill(pool: ConnectionPool, days: int) -> int:
    """Reads recent article titles from the public GDELT dataset in BigQuery. Runs on GCP, as its own identity."""
    meta = "http://metadata.google.internal/computeMetadata/v1/"
    with httpx.Client(timeout=90) as http:
        flavor = {"Metadata-Flavor": "Google"}
        project = http.get(meta + "project/project-id", headers=flavor).raise_for_status().text
        token = http.get(meta + "instance/service-accounts/default/token", headers=flavor).raise_for_status().json()
        auth = {"Authorization": f"Bearer {token['access_token']}"}
        base = f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries"
        reply = http.post(base, headers=auth, json={
            "query": HISTORY, "useLegacySql": False, "maximumBytesBilled": "20000000000", "timeoutMs": 80000,
            "parameterMode": "NAMED", "queryParameters": [{"name": "days", "parameterType": {"type": "INT64"},
                                                           "parameterValue": {"value": str(days)}}]})
        if reply.is_error:
            raise RuntimeError(f"BigQuery refused the query: {reply.text[:500]}")
        page = reply.json()
        if not page.get("jobComplete"):
            raise RuntimeError("BigQuery took longer than 80 seconds")
        job, saved = page["jobReference"], 0
        while True:
            rows = [[c["v"] for c in r["f"]] for r in page.get("rows", [])]
            with pool.connection() as conn, conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO signals (source, external_id, kind, author_hash, body, url, observed_at, payload) "
                    "VALUES ('gdelt', %s, 'article', %s, %s, %s, %s, '{\"backfill\": true}') ON CONFLICT DO NOTHING",
                    [(hashlib.sha256(u.encode()).hexdigest()[:32], o or "", html.unescape(t).replace("\x00", "").strip()[:500],
                      u[:2000], datetime.strptime(a, "%Y%m%d%H%M%S").replace(tzinfo=UTC)) for a, o, u, t in rows])
                saved += max(cur.rowcount, 0)
            if not page.get("pageToken"):
                return saved
            page = http.get(f"{base}/{job['jobId']}", headers=auth, params={
                "pageToken": page["pageToken"], "location": job.get("location", "US")}).raise_for_status().json()
