"""Always-on recorders for Bluesky and GDELT. No model is used here.

Position is saved so a restart picks up where it stopped:
- Bluesky: hashtag counts are kept per 10-minute bucket. The saved cursor is the first event of the
  bucket still being filled, so a restart recounts that bucket from scratch and gets the same numbers.
- GDELT: files are named by timestamp, so the last one read is the cursor.
"""

import asyncio
import hashlib
import hmac
import html
import io
import json
import logging
import re
import zipfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import websockets
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from . import leads
from .config import Settings
from .db import make_pool
from .live import score_once

log = logging.getLogger("listener")
BUCKET = timedelta(minutes=10)
MIN_TAG_AUTHORS = 3
UA = {"User-Agent": "viralswarm/0.1"}


def hash_id(salt: str, value: str) -> str:
    return hmac.new(salt.encode(), value.encode(), hashlib.sha256).hexdigest()[:32]


def clean(text: str, limit: int) -> str:
    """Postgres text cannot hold NUL bytes."""
    return text.replace("\x00", "")[:limit]


def bucket_of(t: datetime) -> datetime:
    return t.replace(minute=t.minute - t.minute % 10, second=0, microsecond=0)


# ---------- Bluesky parsing ----------

@dataclass
class Video:
    platform: str
    key: str
    url: str
    created_at: datetime | None = None


def parse_video(link: str) -> Video | None:
    """Recognise a TikTok, Instagram or YouTube video link. Profile and home pages are ignored."""
    try:
        u = urlparse(link)
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    parts = [p for p in u.path.split("/") if p]

    def on(domain: str) -> bool:
        return host == domain or host.endswith("." + domain)

    if on("tiktok.com"):
        if len(parts) >= 3 and parts[1] == "video" and parts[2].isdigit():
            made = datetime.fromtimestamp(int(parts[2]) >> 32, UTC) if len(parts[2]) >= 18 else None
            return Video("tiktok", parts[2], f"https://www.tiktok.com/{parts[0]}/video/{parts[2]}", made)
        short = parts[0] if host in ("vm.tiktok.com", "vt.tiktok.com") and parts else None
        short = short or (parts[1] if len(parts) >= 2 and parts[0] == "t" else None)
        return Video("tiktok", f"short:{short}", f"https://www.tiktok.com/t/{short}/") if short else None
    if on("instagram.com"):
        for i, p in enumerate(parts[:-1]):
            if p in ("reel", "reels", "p", "tv"):
                return Video("instagram", parts[i + 1], f"https://www.instagram.com/p/{parts[i + 1]}/")
        return None
    key = None
    if on("youtu.be") and parts:
        key = parts[0]
    elif on("youtube.com"):
        if parts[:1] == ["watch"]:
            key = parse_qs(u.query).get("v", [None])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed"):
            key = parts[1]
    if key and re.fullmatch(r"[\w-]{6,20}", key):
        return Video("youtube", key, f"https://www.youtube.com/watch?v={key}")
    return None


def links_and_tags(record: dict) -> tuple[list[str], set[str]]:
    links, tags = [], set()
    for facet in record.get("facets") or []:
        for feat in facet.get("features") or []:
            if feat.get("uri"):
                links.append(feat["uri"])
            if feat.get("tag"):
                tags.add(clean(feat["tag"].lower(), 80))
    embed = record.get("embed") or {}
    for e in (embed, embed.get("media") or {}):
        uri = (e.get("external") or {}).get("uri")
        if uri:
            links.append(uri)
    return links, set(sorted(tags)[:10])


def is_import(record: dict, at: datetime) -> bool:
    """A post written over a day before it arrived. Somebody is moving an old account, which can be 30 times all the real posts."""
    try:
        return at - datetime.fromisoformat(record["createdAt"]) > timedelta(days=1)
    except (KeyError, TypeError, ValueError):        # the date comes from the sender, so it can be missing or nonsense
        return False


@dataclass
class Bucket:
    start: datetime
    first_seq: int
    whole: bool                       # False when we joined part-way through
    authors: dict = field(default_factory=lambda: defaultdict(set))
    posts: dict = field(default_factory=lambda: defaultdict(int))
    imported: int = 0

    def add(self, author: str, tags: set[str]) -> None:
        for term in ("*", *tags):
            self.authors[term].add(author)
            self.posts[term] += 1

    def rows(self) -> list[tuple]:
        if not self.whole:
            return []
        return [
            ("bluesky", t, self.start, len(a), self.posts[t])
            for t, a in self.authors.items() if t == "*" or len(a) >= MIN_TAG_AUTHORS
        ]


UPSERT_SIGNAL = """
INSERT INTO signals (source, external_id, kind, author_hash, body, url, platform, video_key,
                     video_created_at, observed_at, payload)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (source, external_id) DO UPDATE SET body = excluded.body, url = excluded.url,
  platform = excluded.platform, video_key = excluded.video_key, video_created_at = excluded.video_created_at
"""
UPSERT_COUNT = """
INSERT INTO term_counts VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (source, term, bucket) DO UPDATE SET authors = excluded.authors, posts = excluded.posts
"""
SAVE_CURSOR = """
INSERT INTO listener_state (source, cursor, cursor_time) VALUES (%s, %s, %s)
ON CONFLICT (source) DO UPDATE SET cursor = excluded.cursor, cursor_time = excluded.cursor_time, updated_at = now()
"""


class BlueskyRecorder:
    """Turns stream events into rows. Holds no network code, so it can be tested directly."""

    def __init__(self, pool: AsyncConnectionPool, salt: str, resumed: bool = False):
        self.pool, self.salt = pool, salt
        self.whole_next = resumed      # resuming always starts at the first event of a bucket
        self.bucket: Bucket | None = None
        self.pending: list[tuple[str, tuple]] = []
        self.last_seq = 0
        self.last_time: datetime | None = None

    async def handle(self, ev: dict) -> None:
        seq, at = int(ev["seq"]), datetime.fromisoformat(ev["time"])
        if seq <= self.last_seq:
            return                     # delivery is at-least-once
        start = bucket_of(at)
        if self.bucket is None:
            self.bucket = Bucket(start, seq, whole=self.whole_next)
        elif start > self.bucket.start:
            await self.close_bucket(Bucket(start, seq, whole=True), at)
        self.last_seq, self.last_time = seq, at

        did = ev["did"]
        author = hash_id(self.salt, did)
        if ev["$type"].endswith("#account"):
            acct = ev.get("account") or ev
            if acct.get("active") is False and acct.get("status") in ("deleted", "takendown"):
                self.pending.append(("DELETE FROM signals WHERE source = 'bluesky' AND author_hash = %s", (author,)))
            return
        if ev.get("collection") != "app.bsky.feed.post":
            return
        ext = hash_id(self.salt, f"{did}/{ev['rkey']}")
        if ev["operation"] == "delete":
            self.pending.append(("DELETE FROM signals WHERE source = 'bluesky' AND external_id = %s", (ext,)))
            return
        record = ev.get("record") or {}
        if ev["operation"] == "create" and is_import(record, at):
            self.bucket.imported += 1
            return
        links, tags = links_and_tags(record)
        if ev["operation"] == "create":
            self.bucket.add(author, tags)
        video = next((v for v in map(parse_video, links) if v), None)
        if video:
            self.pending.append((UPSERT_SIGNAL, (
                "bluesky", ext, "video_share", author, clean(record.get("text") or "", 1000), video.url,
                video.platform, video.key, video.created_at, at,
                Jsonb({"langs": record.get("langs") or [], "tags": sorted(tags)}),
            )))
        elif ev["operation"] == "update":     # an edit removed the link
            self.pending.append(("DELETE FROM signals WHERE source = 'bluesky' AND external_id = %s", (ext,)))

    async def flush(self) -> None:
        """Write rows in stream order, so a delete never lands before its own post."""
        batch, self.pending = self.pending, []
        if not batch:
            return
        try:
            async with self.pool.connection() as conn:
                for sql, args in batch:
                    await conn.execute(sql, args)
        except Exception:
            self.pending = batch + self.pending
            raise

    async def close_bucket(self, nxt: Bucket, at: datetime) -> None:
        await self.flush()
        async with self.pool.connection() as conn, conn.cursor() as cur:
            if rows := self.bucket.rows():
                await cur.executemany(UPSERT_COUNT, rows)
            await cur.execute(SAVE_CURSOR, ("bluesky", str(nxt.first_seq), at))
        log.info("bluesky bucket %s: %d authors, %d posts, %d old ones skipped", self.bucket.start,
                 len(self.bucket.authors["*"]), self.bucket.posts["*"], self.bucket.imported)
        self.bucket = nxt


async def add_gap(pool, source: str, start: datetime, end: datetime, reason: str) -> None:
    log.warning("%s gap %s to %s: %s", source, start, end, reason)
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO listener_gaps (source, gap_from, gap_to, reason) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (source, start, end, reason))


async def run_bluesky(cfg: Settings, pool: AsyncConnectionPool) -> None:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT cursor, cursor_time FROM listener_state WHERE source = 'bluesky'")).fetchone()
    resume_seq, resume_time = (int(row[0]), row[1]) if row else (None, None)
    rec = BlueskyRecorder(pool, cfg.author_salt, resumed=row is not None)
    wait, cursor_ok = 1, True
    while True:
        query = [("collections", "app.bsky.feed.post"), ("kinds", "commit"), ("kinds", "account")]
        if resume_seq:
            query.append(("cursor", str(resume_seq)))
        try:
            async with websockets.connect(f"{cfg.jetstream_url}?{urlencode(query)}", max_size=2**22,
                                          subprotocols=["xrpc.v1.json"]) as ws:
                log.info("bluesky connected, cursor=%s", resume_seq)
                checked = resume_time is None
                next_flush = asyncio.get_running_loop().time() + 5
                async for frame in ws:
                    msg = json.loads(frame)
                    ev = msg.get("payload") or {}
                    if msg.get("$type") != "message" or "seq" not in ev:
                        log.warning("bluesky notice: %s", frame[:300])
                        if "cursor" in str(frame).lower():
                            cursor_ok = False        # rejected: rejoin live, and the gap is recorded below
                            break
                        continue
                    if not checked:
                        first = datetime.fromisoformat(ev["time"])
                        if first - resume_time > timedelta(seconds=60):
                            await add_gap(pool, "bluesky", resume_time, first, "stream could not replay this far back")
                            rec.bucket, rec.whole_next = None, False
                        checked = True
                    await rec.handle(ev)
                    wait, cursor_ok = 1, True
                    if asyncio.get_running_loop().time() > next_flush:
                        await rec.flush()
                        next_flush = asyncio.get_running_loop().time() + 5
        except (OSError, websockets.WebSocketException, json.JSONDecodeError) as e:
            log.warning("bluesky dropped (%s), retrying in %ss", type(e).__name__, wait)
        if rec.last_seq:
            resume_seq, resume_time = rec.last_seq, rec.last_time
        if not cursor_ok:
            resume_seq = None
        await asyncio.sleep(wait)
        wait = min(wait * 2, 60)


# ---------- Bluesky trends ----------

async def run_trends(cfg: Settings, pool: AsyncConnectionPool, http: httpx.AsyncClient) -> None:
    while True:
        try:
            r = await http.get(cfg.trends_url, params={"limit": 25})
            r.raise_for_status()
            now = datetime.now(UTC).replace(microsecond=0)
            rows = [("bluesky", t["topic"], now, clean(t.get("displayName") or t["topic"], 300), t.get("postCount"),
                     t.get("startedAt"), t.get("category"), t.get("status")) for t in r.json().get("trends", [])]
            async with pool.connection() as conn, conn.cursor() as cur:   # topic names only, no accounts
                await cur.executemany(
                    "INSERT INTO trend_snapshots VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", rows)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log.warning("trends skipped: %s", type(e).__name__)
        await asyncio.sleep(600)


# ---------- GDELT ----------

TITLE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.DOTALL)
STAMP = "%Y%m%d%H%M%S"
QUARTER = timedelta(minutes=15)


def parse_gkg(raw: bytes) -> list[tuple]:
    """Read one GDELT knowledge-graph file into signal rows. Column numbers follow the GKG 2.1 layout."""
    rows = []
    for line in raw.decode("utf-8", "replace").split("\n"):
        c = line.split("\t")
        if len(c) < 27 or not c[4].startswith(("http://", "https://")):
            continue
        m = TITLE.search(c[26])
        if not m:
            continue
        at = datetime.strptime(c[1], STAMP).replace(tzinfo=UTC)
        people = [p for p in c[11].split(";") if p][:10]
        rows.append(("gdelt", hashlib.sha256(c[4].encode()).hexdigest()[:32], "article", c[3].lower(),
                     clean(html.unescape(m.group(1)).strip(), 500), clean(c[4], 2000), None, None, None, at,
                     Jsonb({"people": [clean(p, 100) for p in people]})))
    return rows


def unzip_one(blob: bytes, limit: int = 300_000_000) -> bytes:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        info = z.infolist()[0]
        if info.file_size > limit:
            raise ValueError("GDELT file is unexpectedly large")
        return z.read(info)


async def run_gdelt(cfg: Settings, pool: AsyncConnectionPool, http: httpx.AsyncClient) -> None:
    async with pool.connection() as conn:
        row = await (await conn.execute("SELECT cursor FROM listener_state WHERE source = 'gdelt'")).fetchone()
    last = datetime.strptime(row[0], STAMP).replace(tzinfo=UTC) if row else None
    while True:
        try:
            r = await http.get(cfg.gdelt_base + "lastupdate.txt")
            r.raise_for_status()
            latest = datetime.strptime(re.search(r"/(\d{14})\.gkg\.csv\.zip", r.text).group(1), STAMP).replace(tzinfo=UTC)
            nxt = last + QUARTER if last else latest
            while nxt <= latest:
                f = await http.get(f"{cfg.gdelt_base}{nxt.strftime(STAMP)}.gkg.csv.zip")
                if f.status_code == 404:
                    if nxt == latest:
                        break          # not published yet
                    await add_gap(pool, "gdelt", nxt, nxt + QUARTER, "file missing at source")
                    rows = []
                else:
                    f.raise_for_status()
                    rows = parse_gkg(await asyncio.to_thread(unzip_one, f.content))
                async with pool.connection() as conn, conn.cursor() as cur:
                    if rows:
                        await cur.executemany(UPSERT_SIGNAL, rows)
                        await cur.execute(UPSERT_COUNT, ("gdelt", "*", nxt, len({x[3] for x in rows}), len(rows)))
                    await cur.execute(SAVE_CURSOR, ("gdelt", nxt.strftime(STAMP), nxt))
                log.info("gdelt %s: %d articles", nxt, len(rows))
                last, nxt = nxt, nxt + QUARTER
        except (httpx.HTTPError, AttributeError, ValueError, zipfile.BadZipFile) as e:
            log.warning("gdelt will retry: %s", type(e).__name__)
        await asyncio.sleep(60)


async def run_scorer(cfg: Settings) -> None:
    """Groups and scores what was recorded. A failure here is logged and must never stop the recording."""
    with make_pool(cfg.database_url, size=1) as pool:
        while True:
            try:
                r = await asyncio.to_thread(score_once, pool, cfg)
                log.info("scored %s", r)
                if await asyncio.to_thread(leads.wake, pool, cfg):
                    log.info("started a run for new leads")
            except Exception:
                log.exception("scoring failed, will retry")
            await asyncio.sleep(cfg.score_every_s)


@dataclass
class Chore:
    """Something the always-on process also does. A failure is logged and must never stop the recording."""
    name: str
    every_s: float
    work: Callable[[], object]

    async def run(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.work)
            except Exception:
                log.exception("%s failed, will retry", self.name)
                await asyncio.sleep(30)
            await asyncio.sleep(self.every_s)


async def listen(cfg: Settings, chores: list[Chore]) -> None:
    async with (
        AsyncConnectionPool(cfg.database_url, min_size=1, max_size=4, open=False) as pool,
        httpx.AsyncClient(timeout=60, headers=UA, follow_redirects=True) as http,
        asyncio.TaskGroup() as tg,       # if one recorder dies, all stop and the platform restarts them
    ):
        tg.create_task(run_bluesky(cfg, pool))
        tg.create_task(run_trends(cfg, pool, http))
        tg.create_task(run_gdelt(cfg, pool, http))
        tg.create_task(run_scorer(cfg))
        for c in chores:
            tg.create_task(c.run())
