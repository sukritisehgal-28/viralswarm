"""Companies that have not signed up: who is told, what they learn, and how one of them ends up in the auction."""

import json

import pytest
from conftest import one
from test_deals import JOIN, YES, Desk, site  # noqa: F401  (site is a fixture)

from viralswarm import alerts, brandside, deals, fit, pipeline
from viralswarm.stages import PRIVATE_LINK

COMPANIES = {c["id"]: c for c in pipeline.load("prospects")}
BID = {"dollars": 4000, "most": 6000, "may_sign": True}


def pitches(pool, lead):
    with pool.connection() as c:
        return {r["prospect_id"]: r for r in c.execute("SELECT * FROM pitches WHERE lead_id = %s ORDER BY id", (lead,))}


def decide(pool, lead, yes=True):
    with pool.connection() as c:
        return brandside.decide(c, lead, "tester", yes)


@pytest.fixture
def desk(pool, cfg, saver, site):  # noqa: F811
    """The creator has said yes, offers are open, and messages to companies wait for a person."""
    d = Desk(pool, cfg, saver, site)
    d.press("join", **JOIN)
    return d


@pytest.fixture
def told(desk, pool, cfg):
    """The same, with the messages approved and sent. `told.first` is the company that fits best."""
    decide(pool, desk.lead)
    brandside.work(pool, cfg)
    desk.first, desk.second, *_ = pitches(pool, desk.lead)
    return desk


# ---------- Who is told ----------

def test_nobody_is_told_before_the_creator_says_yes(pool, cfg, saver, site):  # noqa: F811
    d = Desk(pool, cfg, saver, site)
    assert pitches(pool, d.lead) == {}
    d.press("no_thanks")
    brandside.work(pool, cfg)
    assert pitches(pool, d.lead) == {}


@pytest.mark.parametrize(("change", "country", "score", "says"), [
    ({}, "US", 0.5, "fits"), ({}, "unknown", 0.5, "fits"), ({}, "FR", 0.5, "does not operate in FR"),
    ({"countries": ["UK"]}, "UK", 0.9, "a person must review"), ({"category": "alcohol"}, "US", 0.9, "never work with"),
    ({"staff": 12}, "US", 0.9, "12 staff"), ({}, "US", 0.1, "below")])
def test_the_ideal_customer_is_a_set_of_rules(change, country, score, says):
    d = brandside.suits(COMPANIES["brightcup"] | change, country, score, 0.25)
    assert says in d.rule and d.ok == (says == "fits")


def test_at_most_three_companies_and_the_best_fit_first(desk, pool):
    got = list(pitches(pool, desk.lead).values())
    assert len(got) == brandside.MOST and [p["fit"] for p in got] == sorted((p["fit"] for p in got), reverse=True)
    assert all(p["status"] == "draft" and p["sent_at"] is None for p in got)


def test_a_company_hears_from_us_once_a_week_at_most(told, pool, cfg, saver, site):  # noqa: F811
    again = Desk(pool, cfg, saver, site)
    again.press("join", **JOIN)
    assert not set(pitches(pool, again.lead)) & set(pitches(pool, told.lead))
    told.sql("UPDATE pitches SET sent_at = sent_at - interval '8 days'")
    later = Desk(pool, cfg, saver, site)
    later.press("join", **JOIN)
    assert told.first in pitches(pool, later.lead)


def test_two_drafts_for_one_company_never_both_go_out(pool, cfg, saver, site):  # noqa: F811
    both = [Desk(pool, cfg, saver, site) for _ in range(2)]
    for d in both:
        d.press("join", **JOIN)
        decide(pool, d.lead)
    brandside.work(pool, cfg)
    brandside.work(pool, cfg)
    first, second = (pitches(pool, d.lead) for d in both)
    assert first.keys() == second.keys()
    sent = [k for p in (first, second) for k, r in p.items() if r["sent_at"]]
    assert len(sent) == len(set(sent))


# ---------- What they are told ----------

def test_a_message_never_says_who_it_is_or_which_clip(desk, pool):
    name = one(pool, "SELECT subject->>'name' AS n FROM leads")["n"]
    for p in pitches(pool, desk.lead).values():
        text = f"{p['subject']} {p['body']} {p['reminder']} {p['why']}".lower()
        assert name.lower() not in text and "demure" not in text and "2,500" not in text and "2500" not in text
        assert PRIVATE_LINK in p["body"] and PRIVATE_LINK in p["reminder"] and "never write to us" in text and "[test:" in text


def test_a_live_story_gives_the_line_that_matched_as_the_reason():
    got = fit.closest("Office worker's deadpan coffee break video has the whole internet laughing", list(COMPANIES.values()))
    best = max(got, key=lambda k: got[k][0])
    assert got[best][1] in COMPANIES[best]["about"] and best in ("brightcup", "deskmate", "quickfork")
    assert fit.closeness("a coffee break", [COMPANIES["brightcup"]]) == {"brightcup": fit.closest("a coffee break", [COMPANIES["brightcup"]])["brightcup"][0]}


def test_the_page_says_no_more_than_the_message(told):
    seen = told.see(told.first)
    assert (seen["party"], seen["stage"], seen["country"]) == ("company", "pitch", "US") and seen["due_at"]
    text = json.dumps(seen).lower()
    for private in ("demure", "demo creator", "250000", "company a", "hook", "minimum"):
        assert private not in text, private


# ---------- Nothing goes out without a yes to these exact words ----------

def test_nothing_is_sent_without_approval(desk, pool, cfg):
    assert brandside.work(pool, cfg) == 0
    assert "could be told" in " ".join(alerts.look(pool, cfg))
    assert decide(pool, desk.lead, yes=False) == 3
    assert brandside.work(pool, cfg) == 0 and {p["status"] for p in pitches(pool, desk.lead).values()} == {"cancelled"}
    assert decide(pool, desk.lead) == 0                             # a no can't be turned into a yes afterwards


def test_an_approved_message_is_sent_once(told, pool, cfg):
    assert {p["status"] for p in pitches(pool, told.lead).values()} == {"sent"}
    assert brandside.work(pool, cfg) == 0
    assert one(pool, "SELECT count(*) n FROM audit_log WHERE decision LIKE '%%put in the test inbox' AND stage = 'companies'")["n"] == 3


def test_a_text_changed_after_approval_is_not_sent(desk, pool, cfg):
    decide(pool, desk.lead)
    desk.sql("UPDATE pitches SET body = body || ' We promise a million views.'")
    brandside.work(pool, cfg)
    assert {p["status"] for p in pitches(pool, desk.lead).values()} == {"cancelled"}


def test_the_database_refuses_a_sent_message_that_nobody_approved(desk):
    with pytest.raises(Exception, match="pitch_needs_approval"):
        desk.sql("UPDATE pitches SET status = 'sent', sent_at = now()")


def test_a_stop_holds_messages_back(desk, pool, cfg):
    decide(pool, desk.lead)
    with pool.connection() as c:
        deals.stop(c, "tester")
    assert brandside.work(pool, cfg) == 0
    with pool.connection() as c:
        deals.start(c, "tester")
    assert brandside.work(pool, cfg) == 3


# ---------- One reminder, then silence ----------

def test_one_reminder_and_only_to_those_who_have_not_answered(told, pool, cfg):
    told.press("not_now", told.first)
    told.sql("UPDATE pitches SET sent_at = sent_at - interval '9 hours'")
    assert brandside.work(pool, cfg) == 2
    assert brandside.work(pool, cfg) == 0
    got = pitches(pool, told.lead)
    assert got[told.first]["status"] == "declined" and got[told.first]["reminded_at"] is None
    assert got[told.second]["status"] == "reminded" and got[told.second]["reminded_at"]


def test_silence_ends_with_the_offers(told, pool, cfg):
    told.time_passes(25)
    assert brandside.work(pool, cfg) == 0
    assert {p["status"] for p in pitches(pool, told.lead).values()} == {"no_answer"}
    assert told.see(told.first)["stage"] == "over"
    assert told.press("bid", told.first, **BID) == "Offers are closed."
    assert one(pool, "SELECT count(*) n FROM brands WHERE id = %s", told.first)["n"] == 0


# ---------- What a company can do ----------

def test_a_company_that_says_yes_is_in_the_same_auction(told, pool, cfg):
    assert "sealed" in told.press("bid", told.first, **BID)
    seen = told.see(told.first)
    assert (seen["party"], seen["stage"], seen["offer"]["amount_cents"]) == ("brand", "offers", 400_000)
    assert "can't" not in told.press("offer", told.first, dollars=5000)      # the same link, now with a brand's buttons
    assert "above the most" in told.press("offer", told.first, dollars=6001)
    told.time_passes(25)
    offers = {o["brand_id"]: o for o in told.see()["offers"]}
    assert offers[told.first]["amount_cents"] == 500_000
    told.press("choose", brand=told.first)
    assert told.see()["stage"] == "contract" and COMPANIES[told.first]["name"] in told.see()["contract"]["body"]
    assert one(pool, "SELECT status FROM prospects WHERE id = %s", told.first)["status"] == "joined"


def test_a_company_that_signed_up_is_matched_like_any_brand_next_time(told, pool, cfg, saver, site):  # noqa: F811
    told.press("bid", told.first, **BID)
    after = Desk(pool, cfg, saver, site)
    assert one(pool, "SELECT eligible FROM matches WHERE lead_id = %s AND brand_id = %s", after.lead, told.first)["eligible"]
    after.press("join", **JOIN)
    assert told.first not in pitches(pool, after.lead)
    assert one(pool, "SELECT amount_cents a FROM offers WHERE lead_id = %s AND brand_id = %s", after.lead, told.first)["a"] <= 600_000


@pytest.mark.parametrize("change", [{"may_sign": False}, {"dollars": "4000"}, {"dollars": 0}, {"most": 3999}, {"most": None}])
def test_an_unclear_offer_signs_nobody_up(told, pool, change):
    assert told.press("bid", told.first, **BID | change)
    assert one(pool, "SELECT count(*) n FROM brands WHERE id = %s", told.first)["n"] == 0
    assert told.see(told.first)["stage"] == "pitch"


def test_never_again_means_never(told, pool, cfg, saver, site):  # noqa: F811
    told.time_passes(25)                                            # also after everything is over
    assert "won't write" in told.press("never", told.first)
    assert told.see(told.first)["stage"] == "left"
    p, r = pitches(pool, told.lead)[told.first], one(pool, "SELECT * FROM prospects WHERE id = %s", told.first)
    assert (p["body"], p["reminder"], r["address"], r["status"]) == ("", "", "", "left")
    pipeline.seed_brands(pool)                                      # loading the list again does not bring it back
    told.sql("UPDATE pitches SET sent_at = sent_at - interval '30 days'")
    after = Desk(pool, cfg, saver, site)
    after.press("join", **JOIN)
    assert told.first not in pitches(pool, after.lead)


def test_never_again_works_during_a_stop(told, pool, cfg):
    with pool.connection() as c:
        deals.stop(c, "tester")
    assert told.press("not_now", told.first, then=False) == "stopped"
    told.press("never", told.first)
    assert pitches(pool, told.lead)[told.first]["status"] == "left"


def test_an_address_on_the_block_list_is_never_written_to(desk, pool, cfg):
    p = next(iter(pitches(pool, desk.lead)))
    decide(pool, desk.lead)
    for h in deals.block_hashes(cfg, COMPANIES[p]["contact"]["address"]):
        desk.sql("INSERT INTO do_not_contact VALUES (%s)", h)
    brandside.work(pool, cfg)
    assert pitches(pool, desk.lead)[p]["status"] == "cancelled"


def test_a_company_cannot_press_a_creators_or_a_brands_button(told):
    for move in ("join", "choose", "sign", "leave", "offer", "withdraw", "counter"):
        assert told.press(move, told.first, then=False) == "refused", move
    assert told.press("bid", "company-a", then=False, **BID) == "refused"


def test_when_the_creator_leaves_the_messages_about_them_go_too(told, pool, cfg):
    told.press("leave")
    assert {(p["subject"], p["body"], p["why"]) for p in pitches(pool, told.lead).values()} == {("", "", "")}
    assert told.see(told.first)["stage"] == "over"


def test_the_demo_shows_a_new_company_in_the_auction(pool, cfg, saver, site):  # noqa: F811
    d = Desk(pool, cfg, saver, site)
    deals.play(pool, d.graph, cfg, d.lead, 250_000, companies=True)
    d.graph.invoke(YES, d.t)
    assert d.lead_row()["outcome"] == "signed"
    assert one(pool, "SELECT count(*) n FROM offers o JOIN prospects p ON p.id = o.brand_id WHERE o.lead_id = %s", d.lead)["n"] == 1
    assert {p["status"] for p in pitches(pool, d.lead).values()} <= {"joined", "sent", "no_answer"}
