import hashlib
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import one
from test_stories import LINES

from viralswarm import live
from viralswarm.live import score_once
from viralswarm.stories import HINT

NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)


def article(pool, n, title, at, outlet=None):
    with pool.connection() as c:
        c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, observed_at) "
                  "VALUES ('gdelt', %s, 'article', %s, %s, %s, %s)", (f"{n}-{at}", outlet or f"site{n}.com", title, f"https://s{n}.com/a", at))


def share(pool, who, text, at=NOW - timedelta(hours=1)):
    with pool.connection() as c:
        c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, platform, video_key, observed_at, payload) "
                  "VALUES ('bluesky', %s, 'video_share', %s, %s, 'https://www.tiktok.com/v', 'tiktok', '1', %s, '{\"tags\": []}')",
                  (f"p{who}", f"hash{who}", text, at))


def normal_week(pool):
    for d in range(1, 10):
        article(pool, d, f"Social media bill number{d} debated", NOW - timedelta(days=d, hours=2))


def pesto(pool):
    for n, t in enumerate(LINES):
        article(pool, 100 + n, t, NOW - timedelta(hours=1))


def test_news_alone_raises_an_alarm_but_does_not_pass_the_gate(cfg, pool):
    normal_week(pool)
    pesto(pool)
    r = score_once(pool, cfg, NOW)
    assert (r["alarms"], r["passed"], r["baseline_days"]) == (1, 0, 7)
    s = one(pool, "SELECT * FROM stories WHERE alarm_at IS NOT NULL")
    assert s["voices"] == 6 and s["people"] == 0 and s["passed_at"] is None


def test_second_source_and_enough_people_pass_the_gate(cfg, pool):
    normal_week(pool)
    pesto(pool)
    for n in range(18):
        share(pool, n, f"look at pesto the penguin {n}")
    assert score_once(pool, cfg, NOW)["passed"] == 0, "6 outlets + 18 people is 24, one short"
    share(pool, 99, "PESTO! best penguin")
    assert score_once(pool, cfg, NOW + timedelta(minutes=5))["passed"] == 1
    assert one(pool, "SELECT people FROM stories WHERE passed_at IS NOT NULL")["people"] == 19


def test_one_loud_account_is_one_person(cfg, pool):
    normal_week(pool)
    pesto(pool)
    with pool.connection() as c:
        for n in range(40):
            c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, observed_at) VALUES "
                      "('bluesky', %s, 'video_share', 'same', 'penguin pesto', 'https://t', %s)", (f"x{n}", NOW))
    assert score_once(pool, cfg, NOW)["passed"] == 0


def test_hashtag_counts_as_people(cfg, pool):
    normal_week(pool)
    pesto(pool)
    with pool.connection() as c:
        c.execute("INSERT INTO term_counts VALUES ('bluesky', 'pestothepenguin', %s, 30, 31)", (NOW - timedelta(hours=1),))
    assert score_once(pool, cfg, NOW)["passed"] == 1


def test_no_alarm_without_a_normal_week(cfg, pool):
    pesto(pool)
    r = score_once(pool, cfg, NOW)
    assert (r["stories"], r["alarms"], r["passed"]) == (1, 0, 0)


def test_scoring_twice_keeps_one_story_and_one_alarm(cfg, pool):
    normal_week(pool)
    pesto(pool)
    a, b = score_once(pool, cfg, NOW), score_once(pool, cfg, NOW + timedelta(minutes=5))
    assert (a["alarms"], b["alarms"]) == (1, 0)
    assert one(pool, "SELECT count(*) n FROM stories")["n"] == 1
    assert one(pool, "SELECT count(*) n FROM story_points")["n"] == 2


def test_two_scorers_never_run_together(cfg, pool):
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(727002)")
        assert "skipped" in score_once(pool, cfg, NOW)


def test_database_filter_agrees_with_the_code(pool):
    titles = ["Viral dog", "TIKTOK ban", "Tik Tok star", "tiktoker sings", "A meme", "memes!", "Netizens react", "on Instagram",
              "Social Media law", "the internet's favourite", "antiviral drug", "memento", "socialmedia", "Influencer's fall",
              "YouTubers unite", "Plain news", "intranet", "vira\u0142 thing"]
    for n, t in enumerate(titles):
        article(pool, n, t, NOW)
    with pool.connection() as c:
        got = {r["body"]: r["hint"] for r in c.execute("SELECT body, hint FROM signals")}
    assert got == {t: bool(HINT.search(t.lower())) for t in titles}
    assert re.compile(HINT.pattern)


def fake_google(monkeypatch, reply):
    real = httpx.Client

    def answer(req):
        if req.url.host == "metadata.google.internal":
            return httpx.Response(200, json={"access_token": "t"}) if "token" in req.url.path else httpx.Response(200, text="p")
        return reply(req)
    monkeypatch.setattr(live.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))


def row(url, title):
    return {"f": [{"v": "20260109120000"}, {"v": "site.com"}, {"v": url}, {"v": title}]}


def test_backfill_reads_every_page_and_skips_what_is_already_saved(pool, monkeypatch):
    seen = "https://a/1"
    with pool.connection() as c:
        c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, observed_at) VALUES "
                  "('gdelt', %s, 'article', 'site.com', 'Viral one', %s, now())", (hashlib.sha256(seen.encode()).hexdigest()[:32], seen))

    def reply(req):
        if req.method == "POST":
            return httpx.Response(200, json={"jobComplete": True, "jobReference": {"jobId": "j", "location": "US"},
                                             "rows": [row(seen, "Viral one"), row("https://a/2", "Viral &amp; two")], "pageToken": "next"})
        assert req.url.params["pageToken"] == "next"
        return httpx.Response(200, json={"rows": [row("https://a/3", "Viral three")]})
    fake_google(monkeypatch, reply)
    assert live.backfill(pool, 9) == 2
    assert one(pool, "SELECT count(*) n FROM signals WHERE hint")["n"] == 3
    assert one(pool, "SELECT body FROM signals WHERE url = 'https://a/2'")["body"] == "Viral & two"


def test_backfill_shows_googles_reason_when_refused(pool, monkeypatch):
    fake_google(monkeypatch, lambda req: httpx.Response(400, json={"error": {"message": "Syntax error: got keyword AT"}}))
    with pytest.raises(RuntimeError, match="got keyword AT"):
        live.backfill(pool, 9)


def test_every_run_is_kept_although_gdelt_stamps_articles_ahead(cfg, pool):
    ahead = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=9)
    for n, x in enumerate(LINES):
        article(pool, n, x, ahead)
    score_once(pool, cfg)
    article(pool, 50, "Penguin Pesto has viral twin", ahead)
    score_once(pool, cfg)
    runs = one(pool, "SELECT count(*) n, max(articles) a, max(at) < now() + interval '1 minute' AS real_time FROM score_runs")
    assert (runs["n"], runs["a"], runs["real_time"]) == (2, 7, True)
    assert one(pool, "SELECT max(voices) v FROM story_points")["v"] == 7
