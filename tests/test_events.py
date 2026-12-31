"""What the database tells the warehouse, and the alerts that ask for a person."""

import base64
import json

import httpx
import psycopg
import pytest
from conftest import one
from test_pipeline import YES, start, to_contract

from viralswarm import alerts, deals, events, leads
from viralswarm.cli import out, show_lead

# Everything an event may contain. A new field has to be added here on purpose, after asking whether it is private.
ALLOWED = {"live", "story_id", "stage", "waiting_for", "late", "outcome", "speed", "brand_id", "fits", "fit", "about", "yes",
           "amount_cents", "status", "call_id", "model", "prompt", "tokens_in", "tokens_out", "cost_usd", "outlets", "people",
           "score", "company_id", "articles", "shares", "stories", "took_ms", "source", "seconds", "alert_id", "open"}


def rows(pool, sql="SELECT * FROM events ORDER BY id", *args):
    with pool.connection() as c:
        return c.execute(sql, args).fetchall()


def signed_deal(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    to_contract(pool, cfg, graph, lead, t)
    graph.invoke(YES, t)
    return lead


def test_a_whole_deal_leaves_a_trail(pool, cfg, saver):
    lead = signed_deal(pool, cfg, saver)
    got = [r for r in rows(pool) if r["lead_id"] == lead]
    kinds = [r["kind"] for r in got]
    assert kinds[0] == "lead opened" and kinds.count("lead opened") == 1
    assert [k for k in kinds if k in ("decision", "message sent", "contract signed")] == [
        "decision", "message sent", "decision", "contract signed"]
    assert kinds.count("brand checked") == 3
    offers = {r["data"]["brand_id"]: r["data"]["status"] for r in got if r["kind"] == "offer"}       # the last word on each
    assert offers == {"company-a": "not_chosen", "company-b": "chosen"}
    moves = [r["data"] for r in got if r["kind"] == "lead moved"]
    assert moves[-1]["outcome"] == "signed"
    assert {"reply", "offers", "choice", "signature", "contract"} <= {m["waiting_for"] for m in moves}


def test_events_hold_no_name_address_message_or_private_minimum(pool, cfg, saver):
    lead = signed_deal(pool, cfg, saver)
    with pool.connection() as c:
        c.execute("UPDATE deals SET min_price_cents = 251300 WHERE lead_id = %s", (lead,))
        c.execute("UPDATE leads SET outcome = 'held at identify: only one outlet names Dolores Pruitt' WHERE id = %s", (lead,))
        c.execute("UPDATE leads SET outcome = 'declined at outreach by Sam' WHERE id = %s", (lead,))
        c.execute("INSERT INTO deal_moves (lead_id, party, kind, data, needs_person) VALUES (%s,'person','message','{\"text\": \"call me\"}',true)", (lead,))
    alerts.look(pool, cfg)
    got = rows(pool)
    assert {k for r in got for k in r["data"]} <= ALLOWED
    text = json.dumps([r["data"] for r in got])
    m = one(pool, "SELECT m.recipient, m.subject, l.subject->>'name' AS name FROM messages m JOIN leads l ON l.id = m.lead_id")
    for private in (m["recipient"], m["subject"], m["name"], "Dolores", "Sam", "tester", "251300", "250000", "call me", "mindful"):
        assert private not in text, private
    assert "held at identify" in text and "declined at outreach" in text


def test_the_demo_clock_travels_with_each_step(pool, cfg, saver):
    _, lead, _ = start(pool, cfg, saver)
    with pool.connection() as c:
        c.execute("UPDATE leads SET speed = 240 WHERE id = %s", (lead,))      # the time until now ran at the old speed
        c.execute("UPDATE leads SET waiting_for = NULL WHERE id = %s", (lead,))
    assert [r["data"]["speed"] for r in rows(pool, "SELECT data FROM events WHERE kind = 'lead moved' ORDER BY id")][-2:] == [1, 240]


def test_a_change_that_is_undone_leaves_no_event(pool):
    with pytest.raises(ZeroDivisionError), pool.connection() as c:
        c.execute("INSERT INTO leads (case_id) VALUES ('demure')")
        raise ZeroDivisionError
    assert rows(pool) == []


def test_timing_containers_is_not_a_lead(pool):
    with pool.connection() as c:
        c.execute("INSERT INTO leads (case_id) VALUES ('container test')")
        c.execute("UPDATE leads SET outcome = 'container test'")
    assert rows(pool) == []


def test_a_model_call_ends_with_its_real_cost(pool):
    with pool.connection() as c:
        c.execute("INSERT INTO llm_calls (stage, model, cost_usd) VALUES ('screen', 'claude-haiku-5-5', 0.02)")
        c.execute("UPDATE llm_calls SET cost_usd = 0.001, input_tokens = 900")
        c.execute("INSERT INTO llm_calls (stage, model) VALUES ('screen', 'stub')")
    got = [r["data"] for r in rows(pool)]
    assert [(d["cost_usd"], d["call_id"]) for d in got] == [(0.02, 1), (0.001, 1)]


# ---------- On the way to Pub/Sub ----------

def three_events(pool):
    with pool.connection() as c:
        for i in range(3):
            c.execute("INSERT INTO leads (case_id) VALUES (%s)", (f"story-{i}",))


def test_events_are_sent_once_and_in_order(pool, monkeypatch):
    monkeypatch.setattr(events, "BATCH", 2)
    three_events(pool)
    seen = []
    assert events.send(pool, seen.extend) == 3
    assert events.send(pool, seen.extend) == 0
    assert [e["id"] for e in seen] == [1, 2, 3] and seen[0]["at"].count("T") == 1


def test_an_event_waits_until_google_confirms_it(pool):
    three_events(pool)
    for reply in (httpx.Response(503, text="busy"), httpx.Response(200, json={"messageIds": ["only one"]})):
        http = httpx.Client(transport=httpx.MockTransport(lambda _, reply=reply: reply))
        with pytest.raises(RuntimeError):
            events.send(pool, events.to_pubsub("projects/p/topics/t", http, lambda: "pass"))
    assert one(pool, "SELECT count(*) n FROM events WHERE sent_at IS NULL")["n"] == 3
    asked = []

    def google(req):
        asked.append(req)
        return httpx.Response(200, json={"messageIds": ["a", "b", "c"]})
    events.send(pool, events.to_pubsub("projects/p/topics/t", httpx.Client(transport=httpx.MockTransport(google)), lambda: "pass"))
    assert asked[0].headers["authorization"] == "Bearer pass" and asked[0].url.path == "/v1/projects/p/topics/t:publish"
    first = json.loads(base64.b64decode(json.loads(asked[0].content)["messages"][0]["data"]))
    assert (first["id"], first["kind"], first["lead_id"]) == (1, "lead opened", 1)
    assert one(pool, "SELECT count(*) n FROM events WHERE sent_at IS NULL")["n"] == 0


def test_two_senders_at_once_do_not_send_the_same_events(pool):
    three_events(pool)
    inner = []

    def publish(_):
        inner.append(events.send(pool, lambda e: inner.append(e)))        # a second sender, while the first is still busy
    assert events.send(pool, publish) == 3
    assert inner == [0]


def test_events_can_be_sent_again(pool):
    three_events(pool)
    events.send(pool, lambda e: None)
    assert events.send_again(pool, 1) == 3
    assert events.send(pool, lambda e: None) == 3


# ---------- Alerts ----------

def test_an_alert_opens_once_and_closes_itself(pool, cfg, saver, capsys):
    _, lead, _ = start(pool, cfg, saver)                                    # waits for a yes to the message
    assert alerts.look(pool, cfg) == [f"Lead {lead} needs your yes or no to a message."]
    line = json.loads(capsys.readouterr().out)
    assert (line["severity"], line["alert"]) == ("WARNING", 1)
    assert alerts.look(pool, cfg) == [] and capsys.readouterr().out == ""
    with pool.connection() as c:
        c.execute("UPDATE leads SET late_at = now(), due_at = '2027-01-02 09:30+00'")
    assert alerts.look(pool, cfg) == [f"Lead {lead} has waited too long for you. It closes itself at 02 Jan 09:30 UTC."]
    with pool.connection() as c:
        c.execute("UPDATE leads SET outcome = 'signed', waiting_for = NULL")
    assert alerts.look(pool, cfg) == []
    assert one(pool, "SELECT count(*) n, count(closed_at) closed FROM alerts") == {"n": 2, "closed": 2}
    assert [r["data"]["open"] for r in rows(pool, "SELECT data FROM events WHERE kind = 'alert' ORDER BY id")] == [True, True, False, False]


@pytest.mark.parametrize("sql, says", [
    ("INSERT INTO listener_state VALUES ('gdelt', 'x', now(), now() - interval '61 minutes')", "No new data from gdelt"),
    ("INSERT INTO listener_state VALUES ('bluesky', 'x', now(), now() - interval '26 minutes')", "No new data from bluesky"),
    ("INSERT INTO listener_gaps (source, gap_from, gap_to, reason) VALUES ('bluesky', now() - interval '9 minutes', now(), 'x')",
     "bluesky could not be recorded for 9 minutes."),
    ("INSERT INTO llm_calls (stage, model, cost_usd) VALUES ('write', 'gemini-4-carbon', 0.85)", "is $0.85 of $1.00."),
    ("INSERT INTO leads (case_id, outcome, attempts) VALUES ('story-1', 'held for a person: failed 3 times, last with X', 3)", "retry 1"),
])
def test_each_problem_is_noticed(pool, cfg, sql, says):
    with pool.connection() as c:
        c.execute(sql)
    new = alerts.look(pool, cfg)
    assert len(new) == 1 and says in new[0]


@pytest.mark.parametrize("sql", [
    "INSERT INTO listener_state VALUES ('gdelt', 'x', now(), now() - interval '40 minutes')",
    "INSERT INTO llm_calls (stage, model, cost_usd) VALUES ('write', 'gemini-4-carbon', 0.5)",
    "INSERT INTO leads (case_id, waiting_for) VALUES ('story-1', 'reply')",
    "SELECT 1"])
def test_normal_life_is_quiet(pool, cfg, sql):
    with pool.connection() as c:
        c.execute(sql)
    assert alerts.look(pool, cfg) == []


def test_events_that_cannot_be_sent_raise_an_alert(pool, cfg):
    three_events(pool)
    cloud = cfg.model_copy(update={"events_topic": "projects/p/topics/t"})
    assert alerts.look(pool, cloud) == []                                  # new ones get their fifteen minutes
    with pool.connection() as c:
        c.execute("UPDATE events SET saved_at = now() - interval '16 minutes'")
    assert alerts.look(pool, cfg) == []                                    # nothing to send to, so nothing is stuck
    assert "have not reached the warehouse" in alerts.look(pool, cloud)[0]


def test_a_message_for_a_person_raises_an_alert_without_its_text(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    graph.invoke(YES, t)
    with pool.connection() as c:
        c.execute("INSERT INTO deal_moves (lead_id, party, kind, data, needs_person) "
                  "VALUES (%s,'person','message','{\"text\": \"my number is 555-0101\"}',true)", (lead,))
    assert alerts.look(pool, cfg) == [f"Lead {lead}: someone wrote a message that needs a person."]


# ---------- Explaining a decision, and trying again ----------

@pytest.mark.proves("Every decision is explainable")
def test_an_offer_can_be_followed_back_to_its_signal(pool, cfg, saver):
    lead = signed_deal(pool, cfg, saver)
    with pool.connection() as c:
        c.execute("INSERT INTO llm_calls (lead_id, stage, model, prompt, result) VALUES (%s,'screen','claude-haiku-5-5','ab12cd34','end_turn')", (lead,))
    with out.capture() as said:
        show_lead(pool, lead)
    text = " ".join(said.get().split())
    for part in ("separate voices from 2 source(s)", "2 sources,", "no exclusion applies", "company-b: sealed offer received",     # signal, rules
                 "claude-haiku-5-5", "ab12cd34", "by tester", "signed by both sides"):                       # model, prompt, approver
        assert part in text, part


@pytest.mark.proves("Survives crashes")
def test_a_lead_that_failed_three_times_can_be_tried_again(pool):
    with pool.connection() as c:
        c.execute("INSERT INTO leads (case_id, outcome, attempts) VALUES ('story-1', 'held for a person: failed 3 times, last with X', 3)")
        c.execute("INSERT INTO leads (case_id, outcome) VALUES ('story-2', 'signed')")
        assert leads.retry(c, 1, "tester") and not leads.retry(c, 2, "tester")
    assert one(pool, "SELECT outcome, attempts FROM leads WHERE id = 1") == {"outcome": None, "attempts": 0}
    assert one(pool, "SELECT detail FROM audit_log")["detail"] == "by tester"


def test_older_records_become_events_too(cfg):
    """The upgrade also tells the warehouse what was recorded before there were events."""
    from importlib import resources
    files = sorted(f.name for f in resources.files("viralswarm.migrations").iterdir() if f.name.endswith(".sql"))
    with psycopg.connect(cfg.database_url, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
        for f in files[:5]:
            c.execute(resources.files("viralswarm.migrations").joinpath(f).read_text())
        c.execute("INSERT INTO leads (case_id, stage, outcome) VALUES ('demure', 'sign', 'signed'), ('container test', 'x', 'container test')")
        c.execute("INSERT INTO audit_log (lead_id, stage, decision, detail) VALUES (1, 'identify', 'found', 'Dolores Pruitt'), (2, 'x', 'y', 'z')")
        c.execute("INSERT INTO score_runs VALUES (now(), 1, 2, 3, 0, 0, 7, 10)")
        c.execute(resources.files("viralswarm.migrations").joinpath("006_events.sql").read_text())
        got = c.execute("SELECT kind, lead_id, data::text FROM events").fetchall()
    assert sorted(k for k, _, _ in got) == ["lead moved", "lead moved", "lead opened", "scored"]
    assert {lead for _, lead, _ in got} == {1, None} and "Dolores" not in str(got)


def test_a_deadline_that_passes_is_told(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    graph.invoke(YES, t)
    with pool.connection() as c:
        c.execute("UPDATE leads SET due_at = now() - interval '1 minute'")
    deals.step(pool, graph, cfg, lead)
    assert rows(pool)[-1]["data"]["outcome"] == "closed: no answer in time"
