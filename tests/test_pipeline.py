import copy

import psycopg
import pytest
from conftest import one
from langgraph.types import Command

from viralswarm import deals, pipeline, stages

YES = Command(resume={"approved": True, "by": "tester"})
NO = Command(resume={"approved": False, "by": "tester"})


def start(pool, cfg, saver, change=None):
    case = copy.deepcopy(pipeline.load("demure"))
    if change:
        change(case)
    graph, lead = pipeline.build(pool, cfg, saver), pipeline.new_lead(pool, "demure")
    t = {"configurable": {"thread_id": f"lead-{lead}"}}
    graph.invoke({"lead_id": lead, "case": case}, t)
    return graph, lead, t


def to_contract(pool, cfg, graph, lead, t, minimum=250_000):
    """Sends the message, then lets the stand-in play the creator as far as the contract."""
    graph.invoke(YES, t)
    deals.play(pool, graph, cfg, lead, minimum)


def test_case_reaches_signed(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 0        # paused before sending
    to_contract(pool, cfg, graph, lead, t)
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 1
    assert one(pool, "SELECT status FROM contracts")["status"] == "draft"  # paused before signing
    graph.invoke(YES, t)
    assert one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"] == "signed"
    assert one(pool, "SELECT status, brand_id FROM contracts") == {"status": "signed", "brand_id": "company-b"}
    assert one(pool, "SELECT count(*) n FROM matches")["n"] == 3
    assert one(pool, "SELECT sum(input_tokens + output_tokens) n FROM llm_calls")["n"] == 0


def test_person_can_pick_a_lower_offer_that_fits_better(pool, cfg, saver):
    to_contract(pool, cfg, *start(pool, cfg, saver))
    chosen = one(pool, "SELECT amount_cents a FROM offers WHERE status = 'chosen'")["a"]
    assert chosen < one(pool, "SELECT max(amount_cents) a FROM offers")["a"]


def test_saying_no_sends_nothing(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    graph.invoke(NO, t)
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 0
    assert "declined" in one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"]


def test_saying_no_to_the_contract_leaves_it_unsigned(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    to_contract(pool, cfg, graph, lead, t)
    graph.invoke(NO, t)
    assert one(pool, "SELECT status, brand_signed_at FROM contracts") == {"status": "draft", "brand_signed_at": None}


def test_database_refuses_an_unapproved_send_or_one_sided_contract(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as c:
        c.execute("UPDATE messages SET sent_at = now() WHERE lead_id = %s", (lead,))
    to_contract(pool, cfg, graph, lead, t)
    signed = "UPDATE contracts SET status = 'signed', brand_signed_at = now()"
    for trick in (", person_signed_at = NULL", ", person_signed_hash = NULL", ", content_hash = 'another text'"):
        with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as c:
            c.execute(f"{signed}{trick} WHERE lead_id = %s", (lead,))


@pytest.mark.proves("Never sends twice")
def test_text_changed_after_approval_is_not_sent(pool, cfg, saver, monkeypatch):
    """The approval covers the exact text, so an edit slipped in before sending blocks the send."""
    real = pipeline.interrupt

    def approve_then_tamper(payload):
        answer = real(payload)
        with pool.connection() as c:
            c.execute("UPDATE messages SET body = 'different', content_hash = 'different'")
        return answer

    monkeypatch.setattr(pipeline, "interrupt", approve_then_tamper)
    graph, lead, t = start(pool, cfg, saver)
    graph.invoke(YES, t)
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 0
    assert "does not match" in one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"]


@pytest.mark.parametrize("broken", ["match", "price", "visible_to_person", "contract"])
def test_crash_resumes_without_repeating_work(pool, cfg, saver, monkeypatch, broken):
    """Fail once inside a stage, rebuild everything as a new process would, then continue."""
    real, state = getattr(stages, broken), {"failed": False}

    def flaky(*a, **k):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("simulated crash")
        return real(*a, **k)

    monkeypatch.setattr(stages, broken, flaky)
    lead, first = pipeline.new_lead(pool, "demure"), {"lead_id": 1, "case": pipeline.load("demure")}
    t = {"configurable": {"thread_id": f"lead-{lead}"}}
    for _ in range(6):
        graph = pipeline.build(pool, cfg, saver)                       # what a new container would have
        try:
            if one(pool, "SELECT count(*) n FROM deals")["n"]:
                with pool.connection() as c:
                    c.execute("UPDATE leads SET updated_at = now() - interval '1 hour'")
                deals.step(pool, graph, cfg, lead)
                deals.play(pool, graph, cfg, lead, 250_000)
            graph.invoke(YES if graph.get_state(t).next and first is None else first, t)
        except RuntimeError:
            first = None
            graph.invoke(None, t)
        first = None
        if one(pool, "SELECT outcome FROM leads")["outcome"]:
            break
    assert state["failed"]
    assert one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"] == "signed"
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 1
    assert one(pool, "SELECT count(*) n FROM offers")["n"] == 2
    assert one(pool, "SELECT count(*) n FROM contracts")["n"] == 1


@pytest.mark.parametrize("flag", stages.EXCLUDED)
def test_excluded_moments_stop_before_anyone_is_identified(pool, cfg, saver, flag):
    _, lead, _ = start(pool, cfg, saver, lambda c: c["moment"]["flags"].append(flag))
    row = one(pool, "SELECT outcome, subject FROM leads WHERE id = %s", lead)
    assert "screen" in row["outcome"]
    assert row["subject"] is None


def test_weak_signal_never_reaches_a_model(pool, cfg, saver):
    _, lead, _ = start(pool, cfg, saver, lambda c: c["simulated_signals"].pop())
    assert "score" in one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"]
    assert one(pool, "SELECT count(*) n FROM llm_calls")["n"] == 0


def test_non_us_contact_is_held_for_a_person(pool, cfg, saver):
    _, lead, _ = start(pool, cfg, saver, lambda c: c["moment"].update(country="CA"))
    assert "held at contact" in one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"]


def test_offers_below_the_minimum_stay_hidden(pool, cfg, saver):
    graph, lead, t = start(pool, cfg, saver)
    to_contract(pool, cfg, graph, lead, t, minimum=99_999_900)
    assert "no offer met" in one(pool, "SELECT outcome FROM leads WHERE id = %s", lead)["outcome"]
    assert one(pool, "SELECT count(*) n FROM offers WHERE status = 'below_minimum'")["n"] == 2


def test_price_never_passes_the_cap_and_limits_never_reach_text():
    for b in pipeline.load("brands"):
        assert stages.price(10**9, b) == b["max_offer_cents"]
        idea = stages.concept("t", b)
        text = " ".join(stages.outreach("p", "t", b, idea)) + str(idea)
        cap = b["max_offer_cents"]
        assert str(cap) not in text
        assert f"{cap // 100:,}" not in text
