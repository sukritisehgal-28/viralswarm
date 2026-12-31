"""Real failures: a process that is killed outright, and a connection that is cut."""

import asyncio
import json
import subprocess
import sys

import pytest
import websockets
from conftest import one
from psycopg_pool import AsyncConnectionPool
from test_listeners import VIDEO, ev
from test_pipeline import YES, start

from viralswarm import pipeline
from viralswarm.listeners import run_bluesky

# Starting a second Python takes a few seconds here, and up to a minute on Cloud Build's small machine.
pytestmark = pytest.mark.timeout(300)

KILLED = """
import os, signal, sys
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from viralswarm import pipeline
from viralswarm.config import Settings
from viralswarm.db import make_pool

url, lead, when = sys.argv[1], int(sys.argv[2]), sys.argv[3]
real, sending = pipeline.note, []

def note(conn, n, stage, *rest):
    real(conn, n, stage, *rest)
    if stage == "send":
        sending.append(1)
        if when == "before it is saved":
            os.kill(os.getpid(), signal.SIGKILL)

class Saver(PostgresSaver):
    def put_writes(self, *a, **k):
        if sending:                          # the message is saved, but the graph does not know it yet
            os.kill(os.getpid(), signal.SIGKILL)
        super().put_writes(*a, **k)

pipeline.note = note
cfg = Settings(database_url=url, author_salt="test-salt", _env_file=None)
with Saver.from_conn_string(url) as saver, make_pool(url) as pool:
    pipeline.build(pool, cfg, saver).invoke(Command(resume={"approved": True, "by": "tester"}),
                                            {"configurable": {"thread_id": f"lead-{lead}"}})
"""


def kill_while_sending(cfg, lead, when):
    done = subprocess.run([sys.executable, "-c", KILLED, cfg.database_url, str(lead), when],
                          check=False, capture_output=True, text=True, timeout=120)
    assert done.returncode == -9, done.stderr[-2000:]                       # killed, not finished


@pytest.mark.proves("Never sends twice")
@pytest.mark.parametrize("when", ["before it is saved", "after it is saved"])
def test_killing_the_sender_never_loses_or_repeats_a_message(pool, cfg, saver, when):
    graph, lead, t = start(pool, cfg, saver)
    kill_while_sending(cfg, lead, when)
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == (when == "after it is saved")
    pending = graph.get_state(t).tasks[0].interrupts
    graph.invoke(YES if pending else None, t)                              # what `approve` or `resume` does next
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 1
    assert one(pool, "SELECT count(*) n FROM events WHERE kind = 'message sent'")["n"] == 1
    assert one(pool, "SELECT waiting_for w FROM leads")["w"] == "reply"      # and the lead carries on


@pytest.mark.proves("Survives crashes")
def test_a_run_killed_half_way_keeps_every_lead(pool, cfg, saver):
    """The same kill, but two leads were open. Neither is lost."""
    _, first, _ = start(pool, cfg, saver)
    graph, second, t = start(pool, cfg, saver)
    kill_while_sending(cfg, second, "before it is saved")
    for lead in (first, second):
        t = {"configurable": {"thread_id": f"lead-{lead}"}}
        pipeline.build(pool, cfg, saver).invoke(YES if graph.get_state(t).tasks[0].interrupts else None, t)
    assert one(pool, "SELECT count(*) n FROM outbox")["n"] == 2


class Stream:
    """Stands in for Bluesky's server. It cuts the first connection, and can only go back as far as `oldest`."""

    def __init__(self, events, cut_after, oldest=0):
        self.events, self.cut_after, self.oldest, self.asked = events, cut_after, oldest, []

    async def serve(self, ws):
        cursor = next((int(p.split("=")[1]) for p in ws.request.path.split("?")[1].split("&") if p.startswith("cursor=")), 0)
        self.asked.append(cursor)
        first = len(self.asked) == 1
        for n, e in enumerate(x for x in self.events if x["seq"] >= max(cursor, 0 if first else self.oldest)):
            if first and n == self.cut_after:
                ws.transport.abort()                                       # no goodbye, as when a cable is pulled
                return
            await ws.send(json.dumps({"$type": "message", "payload": e}))
        await ws.wait_closed()


def listen_to(cfg, stream, until, pool):
    async def go():
        async with websockets.serve(stream.serve, "127.0.0.1", 0, subprotocols=["xrpc.v1.json"]) as server:
            port = server.sockets[0].getsockname()[1]
            here = cfg.model_copy(update={"jetstream_url": f"ws://127.0.0.1:{port}/x"})
            async with AsyncConnectionPool(cfg.database_url, min_size=1, max_size=2, open=False) as p:
                task = asyncio.create_task(run_bluesky(here, p))
                for _ in range(200):
                    await asyncio.sleep(0.1)
                    if until():
                        break
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    asyncio.run(go())


def posts():
    """Forty minutes of posts by separate people, one a minute."""
    return [ev(100 + i, f"did:plc:{i}", minute=i, tag="demure", link=VIDEO if i % 5 == 0 else None) for i in range(41)]


@pytest.mark.proves("Doesn't miss posts")
def test_a_cut_connection_loses_no_post(cfg, pool):
    stream = Stream(posts(), cut_after=17)
    listen_to(cfg, stream, lambda: one(pool, "SELECT count(*) n FROM term_counts WHERE term = '*'")["n"] == 3, pool)
    assert len(stream.asked) == 2 and stream.asked[1] == 116                # it asked to go on from the last post it saw
    with pool.connection() as c:
        got = c.execute("SELECT authors, posts FROM term_counts WHERE term = 'demure' ORDER BY bucket").fetchall()
    assert got == [{"authors": 10, "posts": 10}] * 3                       # as if nothing had happened
    assert one(pool, "SELECT count(*) n FROM listener_gaps")["n"] == 0


@pytest.mark.proves("Doesn't miss posts")
def test_posts_that_cannot_be_fetched_again_are_reported_as_a_gap(cfg, pool):
    stream = Stream(posts(), cut_after=17, oldest=125)                     # the server has forgotten eight minutes
    listen_to(cfg, stream, lambda: one(pool, "SELECT count(*) n FROM listener_gaps")["n"], pool)
    gap = one(pool, "SELECT source, extract(epoch FROM gap_to - gap_from)::int s FROM listener_gaps")
    assert gap == {"source": "bluesky", "s": 9 * 60}
