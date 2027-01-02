"""The cost comparison counts what really happened, and says which figures are only estimates."""

import json

import pytest
from conftest import one
from typer.testing import CliRunner

from viralswarm import costs


@pytest.fixture
def busy(pool):
    """One day of listening: 900 accounts sent 1,000 posts, 100 articles came in, 40 were kept, 4 stories were grouped and one passed."""
    with pool.connection() as c:
        c.execute("INSERT INTO score_runs VALUES (now() - interval '1 day', 1, 2, 3, 0, 0, 7, 10)")
        c.execute("INSERT INTO term_counts VALUES ('bluesky', '*', now() - interval '2 hours', 900, 1000), "
                  "('bluesky', 'cats', now() - interval '2 hours', 5, 7), ('gdelt', '*', now() - interval '2 hours', 30, 100), ('bluesky', '*', now() - interval '3 days', 900, 5000)")
        for i in range(41):                                          # the last one is older than the first scoring run
            c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, observed_at) VALUES "
                      "('gdelt', %s, 'article', 'x', %s, 'u', now() - %s * interval '1 day')", (str(i), "x" * 100, 0.5 if i < 40 else 3))
        c.execute("INSERT INTO signals (source, external_id, kind, author_hash, body, url, observed_at) "
                  "VALUES ('replay-news', 'r', 'article', 'x', 'made up', 'u', now())")
        for i in range(4):
            c.execute("INSERT INTO stories (id, title, pairs, names, keys, first_seen, last_seen, passed_at, voices, recent, usual, score, "
                      "spreading, links) VALUES (%s,'t','[]','{}','{}', now(), now(), %s, 1, 1, 0, 1, 1, %s)",
                      (i, "now" if i == 0 else None, json.dumps([{"title": "a title", "outlet": "o", "url": "u"}] * 2)))
    return pool


def test_it_counts_what_came_in_and_what_got_through(busy):
    seen, ways, _, billed = costs.compare(busy)
    assert [round(seen[k]) for k in ("received", "kept", "stories", "passed", "leads")] == [1000, 40, 4, 1, 0]
    assert [round(w.calls) for w in ways] == [1000, 1000, 40, 40, 8, 2]             # two checks for each story
    assert billed["calls"] == 0 and billed["usd"] == 0


def test_every_figure_without_a_logged_call_says_so(busy):
    _, ways, lead, _ = costs.compare(busy)
    assert {c.basis for c in lead} == {"estimated"} and all("estimated" in w.basis for w in ways)
    assert all(c.usd > 0 for c in lead) and sum(c.usd for c in lead) < 0.50         # a whole lead fits under its own limit


def test_logged_calls_replace_the_estimates_and_live_ones_come_first(busy):
    with busy.connection() as c:
        lead = c.execute("INSERT INTO leads (case_id, simulated) VALUES ('story-1', false) RETURNING id").fetchone()["id"]
        for stage, who, i, o in (("eval guard", None, 900, 50), ("guard", lead, 1000, 100), ("guard", lead, 2000, 300),
                                 ("eval screen", None, 700, 90), ("write", lead, 0, 0)):     # the last one failed, so it was not billed
            c.execute("INSERT INTO llm_calls (lead_id, stage, model, input_tokens, output_tokens, cost_usd) VALUES (%s,%s,'m',%s,%s,0.01)",
                      (who, stage, i, o))
        c.execute("INSERT INTO llm_calls (lead_id, stage, model) VALUES (%s,'review','stub')", (lead,))
    _, ways, calls, billed = costs.compare(busy)
    by = {c.step: c for c in calls}
    assert (by["guard"].tokens_in, by["guard"].tokens_out, by["guard"].basis) == (1500, 200, "2 live calls")
    assert (by["screen"].tokens_in, by["screen"].basis) == (700, "1 test calls")
    assert by["write"].basis == by["review"].basis == "estimated" and billed["calls"] == 5
    assert ways[-1].usd == pytest.approx((1500 * 0.1 + 200 * 0.5 + 700 * 0.1 + 90 * 0.5) / 1e6, rel=0.01)
    assert "logged tokens" in ways[-1].basis


def test_calls_made_with_older_instructions_do_not_count(busy):
    with busy.connection() as c:
        for prompt, o, ago in (("old", 12_000, 2), ("new", 300, 1), ("new", 500, 0)):
            c.execute("INSERT INTO llm_calls (stage, model, input_tokens, output_tokens, cost_usd, prompt, at) "
                      "VALUES ('eval writer','m',1000,%s,0.01,%s, now() - %s * interval '1 hour')", (o, prompt, ago))
    write = next(c for c in costs.compare(busy)[2] if c.step == "write")
    assert (write.tokens_out, write.basis) == (400, "2 test calls")


def test_fewer_calls_beat_a_cheaper_model(busy):
    ways = costs.compare(busy)[1]
    assert ways[0].usd > ways[2].usd > ways[3].usd > ways[4].usd > ways[5].usd


def test_the_command_prints_it_and_an_empty_database_is_not_an_error(cfg, busy, monkeypatch):
    from viralswarm import cli
    monkeypatch.setattr(cli, "settings", lambda: cfg)
    r = CliRunner().invoke(cli.app, ["costs"])
    assert r.exit_code == 0 and "This project" in r.output and "estimated" in r.output and "Billed so far: nothing" in r.output
    with busy.connection() as c:
        c.execute("DELETE FROM score_runs")
    assert "Nothing has been scored yet" in CliRunner().invoke(cli.app, ["costs"]).output
    assert one(busy, "SELECT count(*) n FROM llm_calls")["n"] == 0                  # asking costs nothing
