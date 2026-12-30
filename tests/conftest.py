import json
import os
from types import SimpleNamespace

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from viralswarm import judge, pipeline
from viralswarm.config import Settings
from viralswarm.db import make_pool, migrate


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


class FakeAI:
    """Stands in for the Claude client. Records every request, and answers by which question is being asked."""

    def __init__(self, **answers):
        self.answers = {"guard": {"attack": False, "quote": ""}, **answers}
        self.requests = []
        self.messages = self

    def create(self, **kw):
        self.requests.append(kw)
        kind = {judge.GUARD: "guard", judge.SCREEN: "screen", judge.PEOPLE: "people"}[kw["system"]]
        a = self.answers[kind]
        a = a(kw["messages"][2]["content"][0]["content"]) if callable(a) else a
        if isinstance(a, Exception):
            raise a
        stop, text = a if isinstance(a, tuple) else ("end_turn", json.dumps(a))
        return SimpleNamespace(stop_reason=stop, usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
                               content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)])
