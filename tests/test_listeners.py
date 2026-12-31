import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from conftest import one
from psycopg_pool import AsyncConnectionPool

from viralswarm.listeners import BlueskyRecorder, clean, parse_gkg, parse_video

T0 = datetime(2026, 12, 30, 3, 10, tzinfo=UTC)
VIDEO = "https://www.tiktok.com/@someone/video/7399999999999999999?is_from=webapp"


@pytest.mark.parametrize(("link", "want"), [
    (VIDEO, ("tiktok", "7399999999999999999")),
    ("https://vm.tiktok.com/ZMabc123/", ("tiktok", "short:ZMabc123")),
    ("https://www.tiktok.com/t/ZTabc123/", ("tiktok", "short:ZTabc123")),
    ("https://www.instagram.com/reel/Cabc_12-x/?igsh=1", ("instagram", "Cabc_12-x")),
    ("https://www.instagram.com/someone/reel/Cabc_12-x/", ("instagram", "Cabc_12-x")),
    ("https://youtu.be/dQw4w9WgXcQ?si=1", ("youtube", "dQw4w9WgXcQ")),
    ("https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=3", ("youtube", "dQw4w9WgXcQ")),
    ("https://youtube.com/shorts/dQw4w9WgXcQ", ("youtube", "dQw4w9WgXcQ")),
    ("https://www.tiktok.com/@someone", None),
    ("https://www.instagram.com/someone/", None),
    ("https://nottiktok.com/@a/video/7399999999999999999", None),
    ("https://tiktok.com.evil.example/@a/video/7399999999999999999", None),
    ("http://[bad", None),
])
def test_parse_video(link, want):
    v = parse_video(link)
    assert (v and (v.platform, v.key)) == want


def test_tiktok_id_gives_its_creation_time():
    assert parse_video(VIDEO).created_at.date().isoformat() == "2024-08-06"


def ev(seq, did, minute=0, op="create", rkey=None, link=None, tag=None, text="hi", written=None):
    e = {"$type": "x#commit", "seq": seq, "did": did, "time": (T0 + timedelta(minutes=minute)).isoformat(),
         "operation": op, "collection": "app.bsky.feed.post", "rkey": rkey or f"r{seq}"}
    if op != "delete":
        feats = ([{"uri": link}] if link else []) + ([{"tag": tag}] if tag else [])
        e["record"] = {"text": text, "facets": [{"features": feats}]} | ({"createdAt": written} if written else {})
    return e


def record(cfg, events, resumed=False):
    async def go():
        async with AsyncConnectionPool(cfg.database_url, min_size=1, max_size=2, open=False) as p:
            rec = BlueskyRecorder(p, cfg.author_salt, resumed=resumed)
            for e in events:
                await rec.handle(e)
            await rec.flush()
    asyncio.run(go())


def test_saves_shares_without_raw_account_ids(cfg, pool):
    record(cfg, [ev(1, "did:plc:alice", link=VIDEO, text="look\x00")])
    row = one(pool, "SELECT * FROM signals")
    assert (row["platform"], row["body"]) == ("tiktok", "look")
    assert "alice" not in str(row)


def test_duplicates_edits_and_deletes(cfg, pool):
    record(cfg, [ev(1, "a", link=VIDEO, rkey="k"), ev(1, "a", link=VIDEO, rkey="k"),
                 ev(2, "a", op="update", rkey="k", link=VIDEO, text="edited")])
    assert one(pool, "SELECT count(*) n, max(body) b FROM signals") == {"n": 1, "b": "edited"}
    record(cfg, [ev(3, "a", op="delete", rkey="k")])
    assert one(pool, "SELECT count(*) n FROM signals")["n"] == 0
    record(cfg, [ev(4, "b", link=VIDEO, rkey="z"), ev(5, "b", op="delete", rkey="z")])   # same batch
    assert one(pool, "SELECT count(*) n FROM signals")["n"] == 0


def test_deleted_account_is_erased(cfg, pool):
    gone = {"$type": "x#account", "seq": 9, "did": "a", "time": T0.isoformat(),
            "account": {"did": "a", "active": False, "status": "deleted"}}
    record(cfg, [ev(1, "a", link=VIDEO), ev(2, "b", link=VIDEO), gone])
    assert one(pool, "SELECT count(*) n FROM signals")["n"] == 1


@pytest.mark.proves("Doesn't miss posts")
def test_restart_recounts_the_open_bucket_exactly(cfg, pool):
    events = [ev(1, "z")]                                                        # partial first bucket: ignored
    events += [ev(10 + i, f"u{i}", minute=10 + i, tag="Demure") for i in range(4)]
    events += [ev(20 + i, f"v{i}", minute=20 + i, tag="demure") for i in range(5)]
    events += [ev(30, "w", minute=30)]
    record(cfg, events[:7])                                                      # stops inside the 20-minute bucket
    cursor = int(one(pool, "SELECT cursor FROM listener_state")["cursor"])
    assert cursor == 20
    record(cfg, [e for e in events if e["seq"] >= cursor], resumed=True)
    with pool.connection() as c:
        got = c.execute("SELECT authors, posts FROM term_counts WHERE term = 'demure' ORDER BY bucket").fetchall()
    assert got == [{"authors": 4, "posts": 4}, {"authors": 5, "posts": 5}]
    assert one(pool, "SELECT count(*) n FROM term_counts WHERE term = '*'")["n"] == 2


def test_parse_gkg_keeps_titles_and_skips_bad_rows():
    c = [""] * 27
    c[1], c[3], c[4], c[11] = "20261230031500", "Example.com", "https://example.com/a", "jane doe;john roe"
    c[26] = "<PAGE_TITLE>Cat&#39;s big day</PAGE_TITLE>"
    bad = [*c[:4], "javascript:alert(1)", *c[5:]]
    rows = parse_gkg("\n".join("\t".join(x) for x in (c, bad, ["short"])).encode())
    assert len(rows) == 1
    assert (rows[0][3], rows[0][4]) == ("example.com", "Cat's big day")


def test_clean_limits_length():
    assert clean("a\x00bcd", 3) == "abc"


def test_repeated_events_are_counted_once(cfg, pool):
    first, again = ev(11, "a", minute=10, tag="x"), ev(11, "a", minute=10, tag="x")
    record(cfg, [ev(1, "z"), first, again, ev(12, "b", minute=11), ev(20, "c", minute=20)])
    got = one(pool, "SELECT authors, posts FROM term_counts WHERE term = '*'")
    assert got == {"authors": 2, "posts": 2}


def test_old_posts_that_are_uploaded_again_are_not_news(cfg, pool):
    old, fresh = "2024-03-01T10:00:00.000Z", (T0 - timedelta(hours=3)).isoformat()
    moved = [ev(12 + i, "mover", minute=10, tag="demure", link=VIDEO, written=old) for i in range(50)]
    odd = [ev(70 + i, f"odd{i}", minute=11, written=w) for i, w in enumerate(("soon", "2024-03-01T10:00:00", 7))]
    record(cfg, [ev(1, "z"), ev(11, "a", minute=10, written=fresh), *moved, *odd, ev(90, "c", minute=20)])
    assert one(pool, "SELECT authors, posts FROM term_counts WHERE term = '*'") == {"authors": 4, "posts": 4}
    assert one(pool, "SELECT count(*) n FROM signals")["n"] == 0
    record(cfg, [ev(91, "mover", op="update", rkey="r12", link=VIDEO, written=old)])           # an edit is still an edit
    assert one(pool, "SELECT count(*) n FROM signals")["n"] == 1
