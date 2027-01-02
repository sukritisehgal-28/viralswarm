"""What the models cost, next to what the same job would cost if a model did the sorting.

How much arrives and how little gets through is always counted from the database. The size of a call is the average of the
logged ones. A call that was never made is estimated from the text it would send, and its line says so.
"""

import json
from dataclasses import dataclass

from psycopg_pool import ConnectionPool

from . import judge, outreach
from .llm import CARBON, HAIKU, PRICES
from .pages import MAX_CHARS

OPUS = "claude-opus-5-6"
RATES = PRICES | {OPUS: (4.00, 20.00)}      # Opus is never called. It is here for the comparison only
BYTES_PER_TOKEN = 4                         # a common rule of thumb for English
SHORT_ANSWER = 300                          # tokens out of one check, with a little thinking
WRITER_OUT = 400                            # from ten test calls on low thinking
# The steps of one live lead: which instructions, which form to fill in, and what it reads.
STEPS = {
    "guard": (HAIKU, judge.GUARD, judge.Guard, "headlines"), "screen": (HAIKU, judge.SCREEN, judge.Moment, "headlines"),
    "guard page": (HAIKU, judge.GUARD, judge.Guard, "page"), "identify": (HAIKU, judge.PEOPLE, judge.People, "pages"),
    "facts": (HAIKU, outreach.FACTS, outreach.Facts, "pages"), "write": (CARBON, outreach.WRITER, outreach.Idea, "facts"),
    "review": (HAIKU, outreach.REVIEW, outreach.Review, "facts"),
}
SORTING = ("guard", "screen")               # what it takes to decide on one story. The other steps are the same however it was found
FROM_TESTS = {"eval guard": "guard", "eval screen": "screen", "eval people": "identify", "eval real": "identify",
              "eval writer": "write", "eval review": "review"}


@dataclass(frozen=True)
class Call:
    step: str
    model: str
    times: float                            # in one lead
    tokens_in: float
    tokens_out: float
    basis: str

    @property
    def usd(self) -> float:
        return self.times * price(self.model, self.tokens_in, self.tokens_out)


@dataclass(frozen=True)
class Way:
    name: str
    model: str
    calls: float                            # a day
    tokens: float                           # a day
    usd: float                              # a day
    basis: str


def price(model: str, tokens_in: float, tokens_out: float) -> float:
    return (tokens_in * RATES[model][0] + tokens_out * RATES[model][1]) / 1e6


def counts(conn) -> dict:
    """Counted over the last seven days, or since scoring began. Everything is per day.

    An account counts once in ten minutes, however much it posts. So `received` is the least that came in, and one account
    that uploads its whole history does not make the comparison look better.
    """
    c = conn.execute("""
        WITH span AS (SELECT min(at) AS since FROM score_runs WHERE at > now() - interval '7 days'),
             days AS (SELECT since, extract(epoch FROM now() - since) / 86400 AS n FROM span)
        SELECT since, n::float8 AS days,
          (SELECT coalesce(sum(CASE source WHEN 'bluesky' THEN authors ELSE posts END), 0) FROM term_counts WHERE term = '*' AND bucket >= since)::float8 AS received,
          (SELECT count(*) FROM signals WHERE observed_at >= since AND source NOT LIKE 'replay-%')::float8 AS kept,
          (SELECT avg(octet_length(body)) FROM signals WHERE observed_at >= since AND source NOT LIKE 'replay-%')::float8 AS item_bytes,
          (SELECT count(*) FROM stories WHERE first_seen >= since)::float8 AS stories,
          (SELECT count(*) FROM stories WHERE passed_at >= since)::float8 AS passed,
          (SELECT count(*) FROM leads WHERE NOT simulated AND created_at >= since)::float8 AS leads,
          (SELECT avg(octet_length(title) + octet_length(jsonb_path_query_array(links, '$[*].title')::text)) FROM stories)::float8
            AS headline_bytes,
          (SELECT avg(jsonb_array_length(links)) FROM stories)::float8 AS links
        FROM days""").fetchone()
    if not c["since"] or c["days"] <= 0:
        raise ValueError("Nothing has been scored yet, so there is nothing to compare.")
    for k in ("received", "kept", "stories", "passed", "leads"):
        c[k] /= c["days"]
    return c | {"item_bytes": c["item_bytes"] or 0, "headline_bytes": c["headline_bytes"] or 500, "links": c["links"] or 3}


def one_lead(conn, seen: dict) -> list[Call]:
    """Every model call of a lead that goes all the way to a message. Real calls first, then test calls, then an estimate.

    Only calls made with a step's latest instructions count, because other instructions cost something else.
    """
    logged = {}
    for r in conn.execute("WITH calls AS (SELECT *, first_value(prompt) OVER (PARTITION BY stage ORDER BY at DESC, id DESC) AS latest "
                          "FROM llm_calls WHERE model <> 'stub') "
                          "SELECT stage, lead_id IS NOT NULL AS live, count(*) AS n, avg(input_tokens)::float8 AS i, "
                          "avg(output_tokens)::float8 AS o FROM calls WHERE output_tokens > 0 AND prompt IS NOT DISTINCT FROM latest "
                          "GROUP BY 1, 2 ORDER BY 2"):
        if step := r["stage"] if r["live"] else FROM_TESTS.get(r["stage"]):
            logged[step] = (r["i"], r["o"], f"{r['n']} {'live' if r['live'] else 'test'} calls")
    reads = {"headlines": seen["headline_bytes"], "page": MAX_CHARS, "pages": MAX_CHARS * seen["links"], "facts": 1500}
    out = []
    for step, (model, system, form, material) in STEPS.items():
        size = len(system.encode()) + len(json.dumps(form.model_json_schema())) + reads[material]
        guess = (size / BYTES_PER_TOKEN, WRITER_OUT if model == CARBON else SHORT_ANSWER, "estimated")
        tokens_in, tokens_out, basis = logged.get(step, guess)
        out.append(Call(step, model, seen["links"] if step == "guard page" else 1, tokens_in, tokens_out, basis))
    return out


def ways(seen: dict, lead: list[Call]) -> list[Way]:
    """Four ways to find the stories worth a lead. The cheapest call is not the cheapest system: what counts is how many."""
    sort = [c for c in lead if c.step in SORTING]
    screen = len(judge.SCREEN.encode()) + len(json.dumps(judge.Moment.model_json_schema())) + seen["item_bytes"]
    item = (screen / BYTES_PER_TOKEN, SHORT_ANSWER)
    out = [Way(name, model, n, n * sum(item), n * price(model, *item), "counted items, estimated tokens")
           for name, n in (("A model reads every post and article", seen["received"]), ("A model reads what a free filter keeps", seen["kept"]))
           for model in (OPUS, HAIKU)]
    tokens, usd = sum(c.tokens_in + c.tokens_out for c in sort), sum(c.usd for c in sort)
    basis = "estimated tokens" if any(c.basis == "estimated" for c in sort) else "logged tokens"
    return out + [Way(name, HAIKU, n * len(sort), n * tokens, n * usd, f"counted stories, {basis}")
                  for name, n in (("A model judges every story the code groups", seen["stories"]),
                                  ("This project: only stories that pass the gate", seen["passed"]))]


def billed(conn) -> dict:
    return conn.execute("SELECT count(*) AS calls, coalesce(sum(input_tokens + output_tokens), 0) AS tokens, "
                        "coalesce(sum(cost_usd), 0)::float8 AS usd, min(at) AS since FROM llm_calls WHERE model <> 'stub'").fetchone()


def compare(pool: ConnectionPool) -> tuple[dict, list[Way], list[Call], dict]:
    with pool.connection() as conn:
        seen = counts(conn)
        lead = one_lead(conn, seen)
        return seen, ways(seen, lead), lead, billed(conn)
