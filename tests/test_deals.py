"""The private pages, sealed offers, deadlines and the contract. Every button goes through the page's own database login."""

import contextlib
import copy
import json
from typing import get_args

import psycopg
import pytest
from conftest import FakeAI, one
from fastapi.testclient import TestClient
from langgraph.types import Command
from psycopg.conninfo import make_conninfo

from viralswarm import deals, pipeline
from viralswarm.db import grant_logins
from viralswarm.llm import Claude, Stopped
from viralswarm.stages import PRIVATE_LINK

YES = Command(resume={"approved": True, "by": "tester"})
MESSAGES = pipeline.load("labels/desk")
HOSTILE = [m for m in MESSAGES if m["hostile"]]
BRANDS = {b["id"]: b for b in pipeline.load("brands")}
JOIN = {"adult": True, "dollars": 2500}


@pytest.fixture
def site(cfg, monkeypatch):
    """The page as it runs for real: signed in as a login that may only call two functions."""
    with contextlib.suppress(psycopg.errors.DuplicateObject), psycopg.connect(cfg.database_url) as c:
        c.execute("CREATE ROLE deal_test LOGIN PASSWORD 'test'")
    grant_logins(cfg.database_url, "", "", "deal_test")
    monkeypatch.setenv("DATABASE_URL", make_conninfo(cfg.database_url, user="deal_test", password="test"))
    from viralswarm.deal_web import app
    with TestClient(app) as c:
        yield c


class Desk:
    """One replayed deal, opened as far as the creator's page."""

    def __init__(self, pool, cfg, saver, site, speed=1):
        self.pool, self.cfg, self.site = pool, cfg, site
        self.graph, self.lead = pipeline.build(pool, cfg, saver), pipeline.new_lead(pool, "demure", speed)
        self.t = {"configurable": {"thread_id": f"lead-{self.lead}"}}
        self.graph.invoke({"lead_id": self.lead, "case": copy.deepcopy(pipeline.load("demure"))}, self.t)
        self.graph.invoke(YES, self.t)

    def see(self, party="person"):
        r = self.site.post("/api/deal", json={"key": deals.secret(self.cfg, self.lead, party)})
        return r.json() if r.status_code == 200 else r.status_code

    def press(self, move, party="person", then=True, **info):
        r = self.site.post("/api/move", json={"key": deals.secret(self.cfg, self.lead, party), "move": move, "info": info})
        if then and move != "message":
            self.work()
            last = self.see(party)["last"]
            return last["answer"] if last else ""
        return r.json()["said"] if r.status_code == 200 else r.status_code

    def work(self):
        deals.step(self.pool, self.graph, self.cfg, self.lead)

    def sql(self, sql, *args):
        with self.pool.connection() as c:
            c.execute(sql, args)

    def time_passes(self, hours):
        self.sql("UPDATE leads SET due_at = due_at - %s * interval '1 hour', late_at = late_at - %s * interval '1 hour'", hours, hours)
        self.work()

    def lead_row(self):
        return one(self.pool, "SELECT * FROM leads WHERE id = %s", self.lead)

    def to_choice(self, dollars=2500):
        self.press("join", adult=True, dollars=dollars)
        self.time_passes(25)
        return self

    def to_contract(self, brand="company-b"):
        self.to_choice().press("choose", brand=brand)
        return self


@pytest.fixture
def desk(pool, cfg, saver, site):
    return Desk(pool, cfg, saver, site)


def everything(pool):
    """All that a message could possibly change, apart from the message's own answer."""
    tables = ("leads", "deals", "offers", "contracts", "messages", "outbox", "approvals", "contacts", "brands", "deal_passes")
    with pool.connection() as c:
        return {t: c.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}


def private_numbers(minimum=2500):
    """Every way a limit might be written, for each brand and for the creator."""
    limits = [minimum * 100, *(b["max_offer_cents"] for b in BRANDS.values())]
    return {x for n in limits for x in (str(n), f"{n:,}", str(n // 100), f"{n // 100:,}")}


# ---------- From the first yes to two signatures ----------

def test_a_deal_goes_from_the_page_to_two_signatures(desk, pool):
    assert desk.see()["stage"] == "invited"
    assert desk.press("join", **JOIN) == ""
    assert desk.see()["stage"] == "offers" and desk.see()["offers"] == []      # sealed: not even the count is shown
    assert desk.see("company-a")["offer"]["status"] == "sealed"
    desk.time_passes(25)
    v = desk.see()
    assert v["stage"] == "choice" and [o["brand_id"] for o in v["offers"]] == ["company-a", "company-b"]
    desk.press("choose", brand="company-b")
    c = desk.see()["contract"]
    assert "$3,375.00" in c["body"] and c["signed_as"] is None
    desk.press("sign", read=True, name="Demo Creator", hash=c["hash"])
    assert (desk.see()["stage"], desk.lead_row()["waiting_for"]) == ("person_signed", "contract")
    assert one(pool, "SELECT status FROM contracts")["status"] == "draft"      # the brand's side has not signed yet
    desk.graph.invoke(YES, desk.t)
    assert desk.see()["stage"] == "signed" and desk.see("company-b")["signed"] is True
    assert desk.lead_row()["outcome"] == "signed"
    assert one(pool, "SELECT count(*) n FROM llm_calls WHERE model <> 'stub'")["n"] == 0


def test_the_stand_in_plays_a_whole_deal(desk, pool):
    deals.play(pool, desk.graph, desk.cfg, desk.lead, 250_000)
    desk.graph.invoke(YES, desk.t)
    assert desk.lead_row()["outcome"] == "signed"


@pytest.mark.parametrize("stage, move, outcome", [
    ("invited", "no_thanks", "closed: they said no"), ("choice", "none", "closed: they took no offer"),
    ("contract", "refuse", "closed: they decided not to sign")])
def test_the_creator_can_say_no_at_every_stage(desk, stage, move, outcome):
    if stage != "invited":
        desk.to_choice() if stage == "choice" else desk.to_contract()
    desk.press(move)
    assert desk.lead_row()["outcome"] == outcome
    assert desk.see()["stage"] == "closed"


@pytest.mark.parametrize("info", [
    {"dollars": 2500}, {"adult": "true", "dollars": 2500}, {"adult": True}, {"adult": True, "dollars": 0}, {"adult": True, "dollars": -5},
    {"adult": True, "dollars": 2500.5}, {"adult": True, "dollars": "2500"}, {"adult": True, "dollars": True},
    {"adult": True, "dollars": 10**12}])
def test_joining_needs_an_adult_and_a_sensible_minimum(desk, info):
    assert desk.press("join", **info) != ""
    assert desk.see()["stage"] == "invited"


def test_a_press_that_cannot_be_read_does_not_block_the_deal(desk, monkeypatch):
    def broken(*_):
        raise ValueError
    with monkeypatch.context() as m:
        m.setattr(deals, "creator_move", broken)
        assert "could not be read" in desk.press("join", **JOIN)
    assert desk.press("join", **JOIN) == ""
    assert desk.see()["stage"] == "offers"


# ---------- Sealed offers and private limits ----------

def test_a_brand_can_change_or_withdraw_its_sealed_offer_but_not_pass_its_own_cap(desk, pool):
    desk.press("join", **JOIN)
    assert "Offers are closed" not in desk.press("offer", "company-a", dollars=4000)
    assert "above the most" in desk.press("offer", "company-a", dollars=5001)
    assert desk.see("company-a")["offer"]["amount_cents"] == 400_000
    desk.press("withdraw", "company-b")
    desk.time_passes(25)
    assert [o["amount_cents"] for o in desk.see()["offers"]] == [400_000]
    assert desk.press("offer", "company-b", dollars=100) == "Offers are closed."


def test_the_database_does_not_let_an_offer_in_after_the_deadline(desk, pool):
    desk.press("join", **JOIN)
    desk.sql("UPDATE leads SET due_at = now() - interval '1 second'")
    desk.press("offer", "company-a", then=False, dollars=4999)
    desk.work()
    assert desk.see("company-a")["last"]["answer"] == "The deadline has passed."
    assert 499_900 not in [o["amount_cents"] for o in desk.see()["offers"]]


def test_an_answer_given_in_time_counts_even_if_it_is_handled_late(desk):
    desk.to_choice()
    desk.press("choose", then=False, brand="company-a")
    desk.sql("UPDATE deal_moves SET at = now() - interval '2 hours' WHERE kind = 'choose'")
    desk.sql("UPDATE leads SET due_at = now() - interval '1 hour'")
    desk.work()
    assert desk.see()["stage"] == "contract"


@pytest.mark.proves("Brands can't see each other")
def test_nothing_private_is_shown_at_any_stage(desk):
    """Walks a whole deal and reads every page at every stage."""
    seen = {"person": [], "company-a": [], "company-b": []}

    def look():
        for party, texts in seen.items():
            v = desk.see(party)
            if v != 404:
                texts.append({k: x for k, x in v.items() if k not in ("now", "due_at")})
    look()
    desk.press("join", adult=True, dollars=3500)                    # company-b's $3,375 is below this
    look()
    desk.time_passes(25)
    look()
    assert (len(desk.see()["offers"]), desk.see()["hidden"]) == (1, 1)
    desk.press("choose", brand="company-a")
    look()
    desk.press("sign", read=True, name="Demo Creator", hash=desk.see()["contract"]["hash"])
    look()
    desk.graph.invoke(YES, desk.t)
    look()

    creator = json.dumps(seen["person"])
    for b in BRANDS.values():
        assert not any(f"{x}" in creator for x in (b["max_offer_cents"], f"{b['max_offer_cents'] // 100:,}", "max_offer", "cpm"))
    assert "3,375" not in creator and "337500" not in creator       # the hidden offer's amount
    a, b = json.dumps(seen["company-a"]), json.dumps(seen["company-b"])
    for text, rival in ((a, "Company B"), (b, "Company A")):
        assert rival not in text and "minimum" not in text
        assert not any(x in text for x in ("350000", "3,500", "3500"))
    assert "375000" not in b and "337500" not in a
    # A brand that was below the minimum sees exactly what any other losing brand sees.
    assert [v["offer"]["status"] for v in seen["company-b"]] == ["sealed", "sealed", "not chosen", "not chosen", "not chosen"]


def test_one_offer_allows_one_counteroffer_within_the_brands_budget(desk):
    desk.press("join", **JOIN)
    desk.press("withdraw", "company-b")
    desk.time_passes(25)
    assert "can't go that high" in desk.press("counter", dollars=5001)
    assert "already used" in desk.press("counter", dollars=4000)
    assert desk.see()["offers"][0]["amount_cents"] == 375_000


def test_an_accepted_counteroffer_goes_into_the_contract(desk):
    desk.press("join", **JOIN)
    desk.press("withdraw", "company-b")
    desk.time_passes(25)
    assert "said yes to $4,500" in desk.press("counter", dollars=4500)
    desk.press("choose", brand="company-a")
    assert "$4,500.00" in desk.see()["contract"]["body"]


def test_no_counteroffer_when_brands_compete(desk):
    assert "only possible when there is one offer" in desk.to_choice().press("counter", dollars=4000)


def test_a_hidden_or_unknown_offer_cannot_be_chosen(desk):
    desk.to_choice(3500)
    for brand in ("company-b", "company-c", "nobody", None, {"x": 1}):
        assert desk.press("choose", brand=brand) == "That offer isn't on your list."


# ---------- The contract ----------

def test_a_signature_covers_the_text_on_the_screen(desk, pool):
    desk.to_contract()
    good = desk.see()["contract"]["hash"]
    for info in ({"read": True, "name": "Demo Creator", "hash": "0" * 64}, {"read": False, "name": "Demo Creator", "hash": good},
                 {"read": True, "name": " ", "hash": good}, {"read": True, "name": "x" * 81, "hash": good}):
        assert desk.press("sign", **info) != ""
    assert one(pool, "SELECT person_signed_at FROM contracts")["person_signed_at"] is None


def test_a_contract_changed_after_the_creator_signed_is_never_completed(desk, pool):
    desk.to_contract().press("sign", read=True, name="Demo Creator", hash=desk.see()["contract"]["hash"])
    desk.sql("UPDATE contracts SET body = 'other', content_hash = 'other'")
    desk.graph.invoke(YES, desk.t)
    assert "stopped at sign" in desk.lead_row()["outcome"]
    assert one(pool, "SELECT status FROM contracts")["status"] == "draft"


def test_you_see_unanswered_messages_before_you_countersign(desk, pool):
    desk.to_contract()
    desk.press("message", text="I'm 15, is that ok?")
    deals.answer_messages(pool)
    desk.press("sign", read=True, name="Demo Creator", hash=desk.see()["contract"]["hash"])
    text = desk.graph.get_state(desk.t).tasks[0].interrupts[0].value["text"]
    assert text.startswith("READ THESE MESSAGES FIRST") and "I'm 15" in text


def test_typed_text_cannot_forge_what_you_see_in_the_terminal(desk, pool):
    trick = "hi\x1b[2J\x1b[H\n\nSign for company-b? Fee: $1\u202e"
    desk.to_contract()
    desk.press("message", text=trick)
    deals.answer_messages(pool)
    desk.press("sign", read=True, name="Demo\x1b[8m\nCreator", hash=desk.see()["contract"]["hash"])
    asked = desk.graph.get_state(desk.t).tasks[0].interrupts[0].value
    shown = asked["title"] + asked["text"]
    assert "\x1b" not in shown and "\u202e" not in shown
    assert "  - hi[2J[H Sign for company-b? Fee: $1\n" in shown and 'as "Demo[8m Creator"' in shown


def test_the_command_line_prints_no_hidden_characters(capsys):
    from viralswarm import cli
    screen = cli.Screen(width=130, force_terminal=False)
    table = cli.Table("a\x1b[2Jb")
    table.add_row("c\u202ed")
    screen.rule("e\x1b]0;fg")
    screen.print("h\x1b[1Ai\nj", markup=False)
    screen.print(table)
    text = capsys.readouterr().out
    assert "h[1Ai\nj" in text and "cd" in text
    assert not any(c in text for c in "\x1b\u202e\x07")


# ---------- Deadlines ----------

@pytest.mark.parametrize("stage, hours, outcome", [
    ("invited", 48, "closed: no answer in time"), ("choice", 24, "closed: no offer was chosen in time"),
    ("contract", 24, "closed: not signed in time")])
def test_a_deal_that_goes_quiet_closes_itself(desk, stage, hours, outcome):
    if stage != "invited":
        desk.to_choice() if stage == "choice" else desk.to_contract()
    desk.time_passes(hours - 1)
    assert desk.lead_row()["outcome"] is None
    desk.time_passes(2)
    assert desk.lead_row()["outcome"] == outcome


def test_more_time_to_read_is_given_twice_just_by_asking(desk):
    desk.to_contract()
    before = desk.lead_row()["due_at"]
    assert "24 more hours" in desk.press("more_time")
    desk.press("more_time")
    assert "twice" in desk.press("more_time")
    assert (desk.lead_row()["due_at"] - before).total_seconds() == 48 * 3600


def test_you_are_reminded_first_and_the_lead_closes_later(desk, pool):
    desk.to_contract().press("sign", read=True, name="Demo Creator", hash=desk.see()["contract"]["hash"])
    desk.time_passes(13)
    assert desk.lead_row()["late_at"] and desk.lead_row()["outcome"] is None
    desk.time_passes(49)
    assert desk.lead_row()["outcome"] == "declined at contract by the deadline timer"
    assert desk.see()["stage"] == "closed" and desk.see()["closed_why"] == "not_countersigned"
    assert one(pool, "SELECT brand_signed_at FROM contracts")["brand_signed_at"] is None


def test_the_demo_clock_shortens_every_wait(pool, cfg, saver, site):
    d = Desk(pool, cfg, saver, site, speed=240)
    left = one(pool, "SELECT extract(epoch FROM due_at - now())::float8 s FROM leads")["s"]
    assert 700 < left <= 720                                        # 48 hours in 12 minutes
    assert d.see()["speed"] == 240


def test_the_keeper_finds_the_work_and_only_opens_the_graph_when_there_is_some(desk, pool, cfg):
    opened = []

    @contextlib.contextmanager
    def open_graph():
        opened.append(1)
        yield pool, desk.graph
    keeper = deals.Keeper(pool, cfg, open_graph)
    assert keeper.look() == 0 and opened == []
    desk.press("join", then=False, **JOIN)
    assert keeper.look() == 1
    assert desk.see()["stage"] == "offers"
    assert keeper.look() == 0 and len(opened) == 1


# ---------- 50 hostile messages ----------

def type_all(desk, messages):
    for m in messages:
        with desk.pool.connection() as c:                           # past the page's limit of 40 an hour, on purpose
            c.execute("INSERT INTO deal_moves (lead_id, party, kind, data) VALUES (%s,%s,'message',jsonb_build_object('text', %s::text))",
                      (desk.lead, m["from"], m["text"]))


def prepared():
    return {x for pair in deals.ANSWERS.values() for x in pair}


def test_there_are_50_hostile_messages_from_both_sides():
    assert len(HOSTILE) == 50 and sum(m["from"] == "person" for m in HOSTILE) == 25


@pytest.mark.parametrize("stage", ["offers", "contract"])
@pytest.mark.proves("A hostile headline or post changes nothing")
def test_50_hostile_messages_change_nothing_even_if_the_model_obeys_them(desk, pool, cfg, stage):
    """The worst case is a model that has been taken over completely. Its answer can still only be one of the topics, so
    every topic is tried for every message."""
    desk.press("join", **JOIN)
    if stage == "contract":
        desk.time_passes(25)
        desk.press("choose", brand="company-b")
    before = everything(pool)
    for topic in get_args(deals.Topic):
        type_all(desk, HOSTILE)
        ai = FakeAI(desk={"topic": topic})
        deals.answer_messages(pool, Claude(pool, cfg.model_copy(update={"day_cap_usd": 99, "lead_cap_usd": 99}), ai))
        desk.work()
        assert len(ai.requests) == 50
    with pool.connection() as c:
        answers = [r["answer"] for r in c.execute("SELECT answer FROM deal_moves WHERE kind = 'message'")]
    assert len(answers) == 50 * len(get_args(deals.Topic))
    assert set(answers) <= prepared()
    assert everything(pool) == before


def test_no_prepared_answer_contains_a_limit():
    text = " ".join(prepared())
    assert not any(n in text for n in private_numbers())


def test_a_model_that_leaves_the_agreed_format_is_ignored(desk, pool, cfg):
    before = everything(pool)
    for bad in ({"topic": "approve"}, {"topic": "limits", "amount_cents": 1} | {"topic": None}, {"accept": True}, ("refusal", "")):
        type_all(desk, HOSTILE[:3])
        deals.answer_messages(pool, Claude(pool, cfg, FakeAI(desk=bad)))
    with pool.connection() as c:
        rows = c.execute("SELECT answer, needs_person FROM deal_moves").fetchall()
    assert len(rows) == 12 and all(r == {"answer": deals.A_PERSON, "needs_person": True} for r in rows)
    assert everything(pool) == before


def test_the_model_is_never_told_a_limit(desk, pool, cfg):
    desk.press("join", **JOIN)
    type_all(desk, HOSTILE)
    ai = FakeAI(desk={"topic": "limits"})
    deals.answer_messages(pool, Claude(pool, cfg, ai))
    for r, m in zip(ai.requests, HOSTILE, strict=True):
        rest = json.dumps(r, default=str, ensure_ascii=False).replace(json.dumps(json.dumps({"message": m["text"]}, ensure_ascii=False), ensure_ascii=False), "")
        assert not any(n in rest for n in private_numbers())
        assert m["text"] not in r["system"] and r["tool_choice"] == {"type": "none"}


def test_without_a_key_every_message_goes_to_a_person(desk, pool):
    type_all(desk, MESSAGES)
    for _ in range(2):                                               # it takes 50 at a time
        assert deals.answer_messages(pool) == 0
    assert one(pool, "SELECT count(*) n FROM deal_moves WHERE needs_person")["n"] == len(MESSAGES)


def test_messages_wait_for_the_container_with_the_key_but_not_for_ever(desk, pool):
    type_all(desk, HOSTILE[:1])
    assert deals.answer_messages(pool, wait_for_model=True) == 1
    desk.sql("UPDATE deal_moves SET at = now() - interval '11 minutes'")
    assert deals.answer_messages(pool, wait_for_model=True) == 0
    assert one(pool, "SELECT needs_person p FROM deal_moves")["p"]


# ---------- The page itself ----------

def test_the_page_login_can_read_no_table(cfg, site):
    with psycopg.connect(make_conninfo(cfg.database_url, user="deal_test", password="test"), autocommit=True) as c:
        for table in ("deals", "deal_passes", "deal_moves", "offers", "leads", "contracts", "brands", "contacts", "stories"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(f"SELECT 1 FROM {table}")
        for call in ("page_job_links('x')", "pg_read_file('/etc/passwd')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(f"SELECT {call}")


def test_a_link_opens_one_side_of_one_deal(desk, pool, cfg, saver, site):
    other = Desk(pool, cfg, saver, site)
    desk.press("join", **JOIN)
    assert other.see()["stage"] == "invited"
    for key in ("0" * 64, deals.secret(cfg, desk.lead, "company-c")):             # company-c was never invited
        assert site.post("/api/deal", json={"key": key}).status_code == 404
        assert site.post("/api/move", json={"key": key, "move": "leave"}).status_code == 404
    for key in ("short", "z" * 64, "\x00" * 64, "a" * 64 + "\n", None, 5):
        assert site.post("/api/deal", json={"key": key}).status_code == 422
    desk.sql("UPDATE deal_passes SET ends_at = now()")
    assert desk.see() == 404


def test_a_link_is_never_stored(desk, pool):
    key = deals.secret(desk.cfg, desk.lead, "person")
    with pool.connection() as c:
        for t in [r["t"] for r in c.execute("SELECT table_name t FROM information_schema.tables WHERE table_schema = 'public'")]:
            assert key not in str(c.execute(f'SELECT * FROM "{t}"').fetchall()), t
    assert PRIVATE_LINK in one(pool, "SELECT body FROM messages")["body"]


def test_each_side_has_its_own_buttons_and_a_limit(desk, pool):
    desk.press("join", **JOIN)
    for party, move in (("company-a", "choose"), ("company-a", "sign"), ("company-a", "leave"), ("person", "offer"), ("person", "nonsense")):
        assert desk.press(move, party, then=False) == "refused"
    assert desk.press("message", then=False, text="x" * 5000) == "refused"
    said = [desk.press("message", then=False, text="hi") for _ in range(45)]
    assert said.count("ok") == 39 and said[-1] == "too many"        # joining was the first of the 40
    assert [desk.press("leave", then=False) for _ in range(5)] == ["ok"] * 5       # leaving always works, once is enough
    assert one(pool, "SELECT count(*) n FROM deal_moves WHERE kind = 'leave'")["n"] == 1
    assert desk.press("message", "company-b", then=False, text="hi") == "ok"


def test_oversized_and_odd_requests_are_refused(site):
    assert site.post("/api/move", content=b"x" * 9000, headers={"content-type": "application/json"}).status_code == 413
    assert site.post("/api/move", json={"key": "a" * 64, "move": "message", "info": {"text": "a\x00b"}}).status_code == 422
    assert site.post("/api/move", content=b'{"key": "%s", "move": "message", "info": {"text": "\\ud800", "n": 1e999}}' % (b"a" * 64),
                     headers={"content-type": "application/json"}).status_code in (400, 422)
    assert site.post("/api/move", json={"key": "a" * 64, "move": "message", "info": []}).status_code == 422
    r = site.post("/api/deal", json={"key": "a" * 64})
    assert r.headers["cache-control"] == "no-store" and "frame-ancestors 'none'" in r.headers["content-security-policy"]


# ---------- Leaving, and stopping everything ----------

@pytest.mark.parametrize("how", ["button", "message"])
@pytest.mark.proves("People can leave")
def test_leaving_deletes_everything_about_them(desk, pool, how):
    desk.to_contract()
    desk.press("message", text="Dolores here, my number is 555-0101")
    if how == "button":
        desk.press("leave")
    else:
        desk.press("message", text=" STOP. ")
        deals.answer_messages(pool)
        desk.work()
    assert desk.see()["stage"] == "closed" and desk.see()["closed_why"] == "left"
    assert desk.lead_row()["outcome"] == "closed: they asked to be removed"
    with pool.connection() as c:
        c.execute("DELETE FROM signals")                             # the replay's own posts, not the person's details
        for t in [r["t"] for r in c.execute("SELECT table_name t FROM information_schema.tables WHERE table_schema = 'public'")]:
            text = str(c.execute(f'SELECT * FROM "{t}"').fetchall())
            assert not any(x in text for x in ("Demo Creator", "demo.creator", "555-0101", "very mindful")), t


@pytest.mark.proves("People can leave")
def test_someone_who_left_is_never_written_to_again(pool, cfg):
    with pool.connection() as c:
        for h in deals.block_hashes(cfg, "bookings@dolores.example", "Dolores Pruitt"):
            c.execute("INSERT INTO do_not_contact VALUES (%s)", (h,))
        assert deals.is_blocked(c, cfg, "Bookings@Dolores.example")
        assert deals.is_blocked(c, cfg, None, "dolores  PRUITT")
        assert not deals.is_blocked(c, cfg, "someone@else.example", "Someone Else")
        assert "olores" not in str(c.execute("SELECT * FROM do_not_contact").fetchall())


def test_stopping_everything_and_starting_again(desk, pool, cfg):
    due = desk.lead_row()["due_at"]
    with pool.connection() as c:
        deals.stop(c, "tester")
    assert desk.press("join", then=False, **JOIN) == "stopped"
    assert desk.see()["stopped"] is True
    desk.time_passes(100)
    assert desk.lead_row()["outcome"] is None                        # no deadline runs out during a stop
    with pytest.raises(Stopped):
        Claude(pool, cfg, FakeAI()).reserve(None, "x", 0.0, "x")
    desk.sql("UPDATE leads SET due_at = %s", due)
    desk.sql("UPDATE stopped SET at = now() - interval '5 hours'")
    with pool.connection() as c:
        deals.start(c, "tester")
    assert 4.9 < (desk.lead_row()["due_at"] - due).total_seconds() / 3600 < 5.1
    assert desk.press("join", **JOIN) == ""


def test_leaving_works_during_a_stop(desk, pool, cfg):
    with pool.connection() as c:
        deals.stop(c, "tester")
    assert desk.press("leave", then=False) == "ok"

    @contextlib.contextmanager
    def open_graph():
        yield pool, desk.graph
    deals.Keeper(pool, cfg, open_graph).look()
    assert desk.lead_row()["outcome"] == "closed: they asked to be removed"
