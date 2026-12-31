import contextlib
import json
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from starlette.websockets import WebSocketDisconnect
from test_live import NOW, normal_week, pesto

from viralswarm.db import grant_logins
from viralswarm.live import score_once


@pytest.fixture
def client(cfg, monkeypatch):
    """Signs in the way the real dashboard does: as a login that is only in the read-only group."""
    with contextlib.suppress(psycopg.errors.DuplicateObject), psycopg.connect(cfg.database_url) as c:
        c.execute("CREATE ROLE dash_test LOGIN PASSWORD 'test'")
    grant_logins(cfg.database_url, "dash_test", "")
    monkeypatch.setenv("DATABASE_URL", make_conninfo(cfg.database_url, user="dash_test", password="test"))
    monkeypatch.setenv("WEB_DIR", "/nonexistent")
    monkeypatch.setenv("CHECK_EVERY_S", "0.5")
    from viralswarm.web import app
    with TestClient(app) as c:
        yield c


def test_empty_database_still_answers(client):
    d = client.get("/api/live").json()
    assert d["stories"] == [] and d["run"] is None


def test_leads_show_where_they_stand_but_no_name_address_or_message(client, pool):
    with pool.connection() as c:
        for outcome, waiting in ((None, "outreach"), ("held at identify: only one outlet names Dolores Pruitt", None),
                                 ("declined at outreach by Sam", None)):
            lead = c.execute("INSERT INTO leads (case_id, stage, outcome, waiting_for, subject) VALUES "
                             "('story-1', 'draft', %s, %s, '{\"name\": \"Dolores Pruitt\"}') RETURNING id",
                             (outcome, waiting)).fetchone()["id"]
            c.execute("INSERT INTO messages (lead_id, kind, recipient, subject, body, content_hash) "
                      "VALUES (%s, 'outreach', 'dolores@pruitt.example', 's', 'Hi Dolores', 'x')", (lead,))
            c.execute("INSERT INTO llm_calls (lead_id, stage, model, cost_usd) VALUES (%s, 'write', 'gemini-4-carbon', 0.1)", (lead,))
    text = client.get("/api/live").text
    got = json.loads(text)["leads"]
    assert got[0]["waiting_for"] == "outreach" and got[0]["cost_usd"] == 0.1
    assert {x["outcome"] for x in got} == {None, "held at identify", "declined at outreach"}
    for private in ("Dolores", "pruitt", "Sam", "Hi "):
        assert private not in text


def test_deadlines_and_a_stop_are_shown(client, pool):
    with pool.connection() as c:
        lead = c.execute("INSERT INTO leads (case_id, stage, waiting_for, due_at, late_at) VALUES "
                         "('story-1', 'draft', 'outreach', now() + interval '2 hours', now()) RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO deals (lead_id, min_price_cents) VALUES (%s, 123456)", (lead,))
        c.execute("INSERT INTO deal_moves (lead_id, party, kind, data, needs_person) VALUES (%s, 'person', 'message', "
                  "'{\"text\": \"a private question\"}', true)", (lead,))
        c.execute("INSERT INTO stopped (by_whom) VALUES ('Sam')")
        c.execute("INSERT INTO alerts (key, kind, detail, closed_at) VALUES ('a', 'late', 'Lead 1 is late.', NULL), ('b', 'late', 'solved', now())")
    d = client.get("/api/live")
    got = d.json()["leads"][0]
    assert [a["detail"] for a in d.json()["alerts"]] == ["Lead 1 is late."]
    assert got["due_at"] and got["late"] is True and got["questions"] == 1 and d.json()["stopped"]["at"]
    assert not any(x in d.text for x in ("123456", "private question", "Sam"))


def test_new_scores_are_pushed_to_an_open_page(client, cfg, pool):
    with client.websocket_connect("/ws", headers={"origin": "http://testserver", "host": "testserver"}) as ws:
        assert json.loads(ws.receive_text())["stories"] == []
        from datetime import UTC, datetime
        shift = datetime.now(UTC) - NOW
        normal_week(pool)
        pesto(pool)
        with pool.connection() as c:
            c.execute("UPDATE signals SET observed_at = observed_at + %s", (shift - timedelta(minutes=1),))
        score_once(pool, cfg)
        pushed = json.loads(ws.receive_text())
    assert "penguin" in pushed["stories"][0]["title"].lower()
    assert pushed["stories"][0]["points"]


def test_new_scores_arrive_even_if_the_signal_is_lost(client, pool):
    run = "INSERT INTO score_runs VALUES (now() + %s * interval '1 second', %s, 0, 0, 0, 0, 7, 1)"
    with client.websocket_connect("/ws", headers={"origin": "http://testserver", "host": "testserver"}) as ws:
        ws.receive_text()
        with pool.connection() as c:
            c.execute(run, (1, 41))               # saved, but no NOTIFY
        while json.loads(ws.receive_text())["run"]["articles"] != 41:
            pass
        with pool.connection() as c:
            c.execute(run, (2, 42))
        while json.loads(ws.receive_text())["run"]["articles"] != 42:
            pass


def test_other_websites_cannot_open_the_stream(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
        ws.receive_text()


def test_dashboard_never_receives_account_ids_or_post_text(client, pool):
    with pool.connection() as c:
        for n in range(6):
            c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, platform, video_key, observed_at) "
                      "VALUES ('bluesky', %s, 'video_share', %s, 'private words', 'https://www.tiktok.com/v', 'tiktok', '7', now())",
                      (f"e{n}", f"secrethash{n}"))
    text = client.get("/api/live").text
    assert json.loads(text)["videos"][0]["people"] == 6
    assert "secrethash" not in text and "private words" not in text


def test_the_api_cannot_write(client):
    async def write():
        async with client.app.state.hub.pool.connection() as c:
            await c.execute("DELETE FROM stories")
    with pytest.raises(Exception, match="read-only"):
        client.portal.call(write)


def test_replays_are_served_and_other_files_are_not(client):
    idx = client.get("/api/replays").json()
    assert len(idx["cases"]) == 6 and idx["total"]["unjudged"] == 0
    assert client.get("/api/replays/moodeng").json()["frames"]
    for bad in ("index", "../alarm_labels", "%2e%2e%2falarm_labels", "nope"):
        assert client.get(f"/api/replays/{bad}").status_code == 404
