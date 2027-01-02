"""The Gemini client, the contact finder, and the rules in code. No real model is called."""

import httpx
import pytest
from conftest import IDEA, FakeAI, FakeGemini, one
from rich.console import Console

from viralswarm import evals, outreach
from viralswarm.llm import Busy, CapReached, Claude, Gemini, NoAnswer, NotReady
from viralswarm.pipeline import load

A = load("brands")[0]
KNOWN = [{"text": "She announces every stop like a ring announcer.", "outlet": "a.example"}]


def writer(pool, cfg, *answers, **changes):
    fake = FakeGemini(*answers)
    return fake, Gemini(pool, cfg.model_copy(update=changes), "test-key-123", fake.http, pause=lambda s: None)


def write(ai):
    return outreach.write(ai, None, "Dolores Pruitt", KNOWN, A)


# ---------- The Gemini client ----------

def test_a_request_is_not_stored_and_the_key_is_only_in_a_header(pool, cfg):
    fake, ai = writer(pool, cfg)
    assert write(ai).title == IDEA["title"]
    r, body = fake.requests[0], fake.sent()
    assert str(r.url) == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert r.headers["x-goog-api-key"] == "test-key-123"
    assert "test-key-123" not in r.content.decode()
    assert body["store"] is False and body["model"] == "gemini-4-carbon"
    assert body["generation_config"] == {"thinking_level": "low", "max_output_tokens": 12_000}
    assert body["response_format"]["schema"]["properties"]["shots"]["maxItems"] == 4
    assert "tools" not in body


def test_thinking_is_counted_in_the_cost(pool, cfg):
    write(writer(pool, cfg)[1])
    r = one(pool, "SELECT *, cost_usd::float8 AS usd FROM llm_calls")
    assert (r["model"], r["input_tokens"], r["output_tokens"], r["result"]) == ("gemini-4-carbon", 1000, 5000, "completed")
    assert r["usd"] == pytest.approx(0.104)


def test_the_caps_cover_both_models_together(pool, cfg):
    fake, ai = writer(pool, cfg, day_cap_usd=0.30)
    with pool.connection() as c:
        c.execute("INSERT INTO llm_calls (stage, model, cost_usd) VALUES ('x', 'claude-haiku-5-5', 0.06)")
    with pytest.raises(CapReached, match="daily"):
        write(ai)
    assert fake.requests == []


def test_one_lead_has_room_for_an_idea_and_a_rewrite_at_full_price(pool, cfg):
    """The first call is assumed to use every token it may. The second must still fit, but not a third."""
    with pool.connection() as c:
        lead = c.execute("INSERT INTO leads (case_id) VALUES ('x') RETURNING id").fetchone()["id"]
    ai = writer(pool, cfg)[1]
    most = ai.max_out * 20 / 1e6
    ai.settle(ai.reserve(lead, "write", most, "x"), 0, ai.max_out - 1000, "completed")
    outreach.write(ai, lead, "Dolores Pruitt", KNOWN, A)
    with pytest.raises(CapReached, match="one lead"):
        outreach.write(ai, lead, "Dolores Pruitt", KNOWN, A)


@pytest.mark.parametrize("answer, error, cost", [
    ((200, {"status": "incomplete", "usage": {"total_input_tokens": 0, "total_thought_tokens": 12_000}}), NoAnswer, 0.24),
    ((200, {"status": "completed", "steps": [], "usage": {"total_input_tokens": 0, "total_output_tokens": 1}}), NoAnswer, 0.00002),
    ((400, {"error": {"code": "safety", "message": "m"}}), NoAnswer, 0),
    ((401, {"error": {"code": "authentication", "message": "m"}}), NotReady, 0),
    ((402, {"error": {"code": "payment_required", "message": "m"}}), NotReady, 0),
    ((429, {"error": {"code": "quota_exceeded", "message": "m"}}), NotReady, 0),
    ((400, {"error": {"code": "invalid_request", "message": "m"}}), Busy, 0),
    ((503, "<html>"), Busy, 0),
    ((302, {}), Busy, 0),
    (httpx.ConnectError("no route"), Busy, 0),
])
def test_every_failure_has_a_clear_ending(pool, cfg, answer, error, cost):
    with pytest.raises(error):
        write(writer(pool, cfg, answer)[1])
    assert one(pool, "SELECT cost_usd::float8 AS c FROM llm_calls")["c"] == pytest.approx(cost)


def test_a_call_that_never_answered_is_counted_at_its_highest_cost(pool, cfg):
    fake, ai = writer(pool, cfg, httpx.ReadTimeout("slow"))
    with pytest.raises(Busy):
        write(ai)
    assert len(fake.requests) == 1                          # not repeated, because Google may have billed it
    assert one(pool, "SELECT cost_usd::float8 AS c FROM llm_calls")["c"] > 0.24


def test_a_busy_server_is_tried_again(pool, cfg):
    busy = (429, {"error": {"code": "rate_limit_exceeded"}})
    fake, ai = writer(pool, cfg, busy, busy, IDEA)
    assert write(ai).title == IDEA["title"]
    assert len(fake.requests) == 3
    assert one(pool, "SELECT count(*) n FROM llm_calls")["n"] == 1


def test_googles_error_text_is_never_repeated(pool, cfg):
    with pytest.raises(NotReady) as e:
        write(writer(pool, cfg, (401, [{"error": {"code": "authentication", "message": "key test-key-123 is bad"}}]))[1])
    assert "test-key" not in str(e.value)
    assert "test-key" not in str(one(pool, "SELECT * FROM llm_calls"))


# ---------- Contacts ----------

def page(text, outlet="news.example", n=1):
    return {"n": n, "outlet": outlet, "url": f"https://{outlet}/{n}", "text": text}


@pytest.mark.parametrize("text, found", [
    ("Business enquiries for Dolores Pruitt: Team@Dolores.example.", "team@dolores.example"),
    ("Dolores Pruitt is represented by the agent Kay Lund, kay@lund-talent.example, she says.", "kay@lund-talent.example"),
    ("Dolores Pruitt laughed. Write to dolores@mail.example.", None),              # not said to be for business
    ("Business enquiries: team@someone.example.\nDolores Pruitt laughed.", None),  # a different paragraph
    ("Story ideas about Dolores Pruitt? Email the business desk, tips@news.example.", None),
    ("Bookings for Dolores Pruitt: a@one.example or b@two.example.", None),        # two answers, so a person decides
    ("Dolores Pruitt has a manager.", None),
])
def test_only_a_clear_published_business_address_is_used(text, found):
    got = outreach.published_contact("Dolores Pruitt", [page(text)])
    assert (got and got["address"]) == found


def test_an_address_is_hidden_on_screens():
    assert outreach.mask("bookings@dolores.example") == "b***@dolores.example"


# ---------- Rules in code ----------

def broken(**change):
    return outreach.broken_rules(outreach.Idea(**(IDEA | change)), "Dolores Pruitt", A)


def test_a_good_idea_breaks_no_rule():
    assert broken() == []


@pytest.mark.parametrize("change, rule", [
    ({"title": "one two three four five six seven"}, "title has 7 words"),
    ({"shots": [*IDEA["shots"][:3], "word " * 26]}, "shot 4 has 26 words"),
    ({"last_line": " "}, "last_line is empty"),
    ({"shots": [IDEA["hook"], *IDEA["shots"][1:]]}, "shot 1 repeats the hook"),
    ({"hook": "At her kitchen table, Dolores lifts a ladle."}, "own home"),
    ({"hook": "Outside Dolores\u2019s front door, a parcel waits."}, "own home"),
    ({"hook": "Dolores, at home, lifts a ladle."}, "own home"),
    ({"shots": ["x y z"] * 4, "last_line": "The most boring fight."}, "brand is not visible"),
    ({"message": "Hi Dolores, a phone company would pay you. Change or refuse anything."}, "which brand"),
    ({"message": "Hi Dolores, Company A would love to pay you for a video."}, "change or refuse"),
    ({"message": IDEA["message"] + " We pay $500."}, "amount of money"),
    ({"last_line": "Company A. Only 40 dollars."}, "amount of money"),
    ({"message": IDEA["message"] + " See www.company.example"}, "link or an address"),
    ({"gain": "It will bring her many new followers."}, "promises views"),
    ({"message": IDEA["message"] + " You'll go viral again."}, "promises views"),
])
def test_rules_the_writer_cannot_talk_its_way_past(change, rule):
    assert any(rule in b for b in broken(**change)), broken(**change)


def test_ordinary_wording_is_left_alone():
    assert broken(hook="In a borrowed kitchen, Dolores grips a ladle like a microphone.") == []
    assert broken(message=IDEA["message"].replace("made our week", "went viral for a good reason")) == []


@pytest.mark.parametrize("words", ["yours to tweak or turn down", "yours to shape, or pass on", "yours to reject", "yours to refuse"])
def test_plain_ways_to_say_no_are_understood(words):
    assert broken(message=IDEA["message"].replace("yours to change or refuse", words)) == []


def test_the_writer_is_told_not_to_invent_a_product_for_the_brand():
    assert "never give it an app, a product or a feature they don't mention" in outreach.WRITER


def test_the_terms_and_the_ad_label_do_not_come_from_the_writer():
    idea = outreach.Idea(**IDEA)
    subject, body = outreach.letter(A, idea)
    assert subject == "A paid video idea from Company A"
    for fixed in ("private minimum price", "no exclusivity", "labelled as an ad", "Reply STOP", "[TEST"):
        assert fixed in body
    assert "Paid partnership" in outreach.concept(idea)["disclosure"]


# ---------- Grading ----------

def test_the_review_grader_fails_a_reader_that_never_objects(pool, cfg, capsys):
    assert not evals.run("review", Claude(pool, cfg, FakeAI()), load("brands"), Console(width=200))
    assert "review: 4 of 12" in capsys.readouterr().out


def test_the_writer_can_be_graded_without_a_claude_key(pool, cfg, capsys):
    _, ai = writer(pool, cfg, day_cap_usd=5)
    assert not evals.run_writer(ai, None, load("brands"), Console(width=200))      # one idea can't suit three brands
    text = capsys.readouterr().out
    assert "Dolores Pruitt for Company A" in text and "no problem found" in text
    assert "the brand is not visible in the video" in text
    assert text.count("Its message was: ") == 2                         # the two that had to be written again
    assert one(pool, "SELECT count(*) n FROM llm_calls")["n"] == 5
