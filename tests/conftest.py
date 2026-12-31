import json
import os
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from viralswarm import deals, judge, outreach, pipeline
from viralswarm.config import Settings
from viralswarm.db import make_pool, migrate


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Tests marked @pytest.mark.proves("...") are the evidence for one row of the production table (scripts/proof.py)."""
    report = yield
    if (path := os.environ.get("PROOF")) and (report.when == "call" or not report.passed):
        with open(path, "a") as f:
            f.writelines(f"{m.args[0]}\t{report.outcome}\n" for m in item.iter_markers("proves"))
    return report


@pytest.fixture
def cfg():
    """A fresh, empty schema for every test."""
    base = os.environ.get("TEST_DATABASE_URL")
    if not base:
        pytest.skip("run scripts/test.sh, which starts a throwaway Postgres")
    with psycopg.connect(base, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
    migrate(base)
    return Settings(database_url=base, author_salt="test-salt", _env_file=None)


@pytest.fixture
def pool(cfg):
    with make_pool(cfg.database_url) as p:
        pipeline.seed_brands(p)
        yield p


@pytest.fixture
def saver(cfg):
    with PostgresSaver.from_conn_string(cfg.database_url) as s:
        s.setup()
        yield s


def one(pool, sql, *args):
    with pool.connection() as c:
        return c.execute(sql, args).fetchone()


IDEA = {
    "title": "The Undefeated Phone Bill",
    "hook": "In an empty hall, Dolores grips a desk lamp like a ring microphone: 'Innnn this corner!'",
    "shots": ["A friend holds up an envelope stamped SURPRISE FEE and flexes.", "She presents the champion: a Company A bill.",
              "The bell rings. Both envelopes just lie on the table while she commentates wildly.",
              "She whispers 'exactly the same as last month' and lifts the bill."],
    "last_line": "Company A. The most boring fight in Cleveland.", "brand_role": "Company A is the calm champion.",
    "gain": "She shows she can carry a comedy piece on her own terms.",
    "message": "Hi Dolores, your jokes made our week. I'm writing for Company A, a phone company that would pay you to make one "
               "short video. The idea is yours to change or refuse. Would you like to hear more?"}


class FakeGemini:
    """Stands in for Google's server. Each answer is an idea, a (status code, body) pair, or an error to raise."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers) or [IDEA], []
        self.http = httpx.Client(transport=httpx.MockTransport(self.reply))

    def reply(self, request):
        self.requests.append(request)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        if isinstance(a, tuple):
            return httpx.Response(a[0], json=a[1])
        return httpx.Response(200, json={
            "status": "completed", "usage": {"total_input_tokens": 1000, "total_output_tokens": 500, "total_thought_tokens": 4500},
            "steps": [{"type": "thought", "signature": "x"},
                      {"type": "model_output", "content": [{"type": "text", "text": json.dumps(a)}]}]})

    def sent(self, n=-1):
        return json.loads(self.requests[n].content)


class FakeAI:
    """Stands in for the Claude client. Records every request, and answers by which question is being asked."""

    def __init__(self, **answers):
        self.answers = {"guard": {"attack": False, "quote": ""}, "review": {"concerns": []}, "desk": {"topic": "other"}, **answers}
        self.requests = []
        self.messages = self

    def create(self, **kw):
        self.requests.append(kw)
        kind = {judge.GUARD: "guard", judge.SCREEN: "screen", judge.PEOPLE: "people", outreach.FACTS: "facts",
                outreach.REVIEW: "review", deals.DESK: "desk"}[kw["system"]]
        a = self.answers[kind]
        a = a(kw["messages"][2]["content"][0]["content"]) if callable(a) else a
        if isinstance(a, Exception):
            raise a
        stop, text = a if isinstance(a, tuple) else ("end_turn", json.dumps(a))
        return SimpleNamespace(stop_reason=stop, usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
                               content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)])
