"""Turns stories that passed the gate into leads, and carries every open lead as far as it can go.

Runs as one short Cloud Run job, started by the listener only when there is something to do. Leads run side by side,
and each one gets its own page-reading container.
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import anthropic
import httpx
from langgraph.types import Command
from psycopg_pool import ConnectionPool

from .config import Settings
from .db import google_token
from .llm import CapReached, NotReady
from .pages import request_job

log = logging.getLogger("leads")
TRIES = 3
TODO = """
SELECT NOT EXISTS (SELECT 1 FROM stopped) AND (EXISTS (SELECT 1 FROM stories s WHERE s.passed_at > now() - interval '24 hours'
               AND NOT EXISTS (SELECT 1 FROM leads l WHERE l.story_id = s.id))
    OR EXISTS (SELECT 1 FROM leads WHERE NOT simulated AND outcome IS NULL AND waiting_for IS NULL
               AND updated_at < now() - interval '15 minutes')) AS yes
"""


def start_job(name: str, args: list[str]) -> None:
    """Starts a Cloud Run job, signed in as this container's own identity. Does not wait for it."""
    if not name:
        raise RuntimeError("this needs Google Cloud: no job name is set")
    r = httpx.post(f"https://run.googleapis.com/v2/{name}:run", headers={"Authorization": f"Bearer {google_token()}"},
                   json={"overrides": {"containerOverrides": [{"args": args}]}}, timeout=30)
    if r.is_error:
        raise RuntimeError(f"Cloud Run refused to start the job: {r.status_code} {r.text[:300]}")


def wake(pool: ConnectionPool, cfg: Settings) -> bool:
    """Called by the listener after each scoring run."""
    if not (cfg.claude_ready and cfg.gemini_ready and cfg.pipeline_job):
        return False
    with pool.connection() as conn:
        if not conn.execute(TODO).fetchone()["yes"]:
            return False
    start_job(cfg.pipeline_job, ["swarm", "leads"])
    return True


def as_case(story: dict) -> dict:
    links = [x for x in story["links"] if x["url"].startswith(("https://", "http://"))][:5]
    return {"id": f"story-{story['id']}", "live": True, "story_id": story["id"], "title": story["title"], "links": links,
            "voices": story["voices"], "people": story["people"], "passed": story["passed_at"] is not None}


def open_lead(pool: ConnectionPool, story_id: int) -> dict | None:
    """One lead per story, whoever asks. Returns nothing if the story already has one or doesn't exist."""
    with pool.connection() as conn:
        story = conn.execute("SELECT * FROM stories WHERE id = %s", (story_id,)).fetchone()
        lead = story and conn.execute(
            "INSERT INTO leads (case_id, story_id, simulated) VALUES (%s,%s,false) ON CONFLICT (story_id) DO NOTHING "
            "RETURNING id", (f"story-{story_id}", story_id)).fetchone()
    return {"lead_id": lead["id"], "case": as_case(story)} if lead else None


def run_leads(pool: ConnectionPool, graph, cfg: Settings, story_id: int | None = None, wait_s: float = 420,
              pause: Callable[[float], None] = time.sleep) -> list[int]:
    """Starts new leads, waits for their pages, then finishes them. Safe to run twice at once."""
    # A lock that lives as long as this connection. If the container dies, the lock goes with it.
    with pool.connection() as keeper:
        keeper.autocommit = True
        if not keeper.execute("SELECT pg_try_advisory_lock(727004) AS ok").fetchone()["ok"]:
            log.info("another run is already working on the leads")
            return []
        try:
            if story_id is None:
                picked = [r["id"] for r in keeper.execute(
                    "SELECT id FROM stories s WHERE passed_at > now() - interval '24 hours' AND NOT EXISTS "
                    "(SELECT 1 FROM leads l WHERE l.story_id = s.id) ORDER BY score DESC LIMIT %s", (cfg.max_new_leads,))]
            else:
                picked = [story_id]
            new = [x for i in picked if (x := open_lead(pool, i))]
            old = [r["id"] for r in keeper.execute(
                       "SELECT id FROM leads WHERE NOT simulated AND outcome IS NULL AND waiting_for IS NULL ORDER BY id")
                   if r["id"] not in {x["lead_id"] for x in new}]
            with ThreadPoolExecutor(4) as ex:
                list(ex.map(lambda x: advance(pool, graph, x["lead_id"], x), new))
                list(ex.map(lambda i: advance(pool, graph, i), old))
                end, stuck = time.monotonic() + wait_s, set()          # a lead that fails now waits for the next run
                while todo := [r for r in waiting(keeper) if r["lead_id"] not in stuck]:
                    ready = [r["lead_id"] for r in todo if r["ready"]]
                    went = list(ex.map(lambda i: advance(pool, graph, i), ready))
                    stuck |= {i for i, ok in zip(ready, went, strict=True) if not ok}
                    if not ready:
                        if time.monotonic() > end:
                            break
                        pause(2)
            return [x["lead_id"] for x in new] + old
        finally:
            keeper.execute("SELECT pg_advisory_unlock(727004)")
            keeper.autocommit = False


def waiting(conn) -> list[dict]:
    return conn.execute("SELECT j.lead_id, (j.finished_at IS NOT NULL OR now() > j.deadline) AS ready FROM page_jobs j "
                        "JOIN leads l ON l.id = j.lead_id WHERE l.outcome IS NULL AND l.waiting_for IS NULL "
                        "AND l.attempts < %s", (TRIES,)).fetchall()


def try_containers(pool: ConnectionPool, start: Callable[[str], None], count: int, wait_s: float = 180) -> list[dict]:
    """Opens the links of recent stories in several containers at once, to time them. Uses no model."""
    with pool.connection() as conn:
        stories = conn.execute("SELECT * FROM stories WHERE jsonb_array_length(links) > 0 ORDER BY last_seen DESC, score DESC "
                               "LIMIT %s", (count,)).fetchall()
        test = []
        for s in stories:
            lead = conn.execute("INSERT INTO leads (case_id, outcome) VALUES ('container test', 'container test') "
                                "RETURNING id").fetchone()["id"]
            test.append((lead, request_job(conn, lead, as_case(s)["links"])))
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda t: start(t[1]), test))
    end = time.monotonic() + wait_s
    with pool.connection() as conn:
        conn.autocommit = True
        try:
            while True:
                rows = conn.execute(
                    "SELECT lead_id, extract(epoch FROM started_at - requested_at)::float8 AS start_s, "
                    "extract(epoch FROM finished_at - started_at)::float8 AS read_s, pages FROM page_jobs "
                    "WHERE lead_id = ANY(%s) ORDER BY lead_id", ([t[0] for t in test],)).fetchall()
                if all(r["pages"] is not None for r in rows) or time.monotonic() > end:
                    return rows
                time.sleep(1)
        finally:
            conn.autocommit = False


def advance(pool: ConnectionPool, graph, lead: int, first: dict | Command | None = None) -> bool:
    """Moves one lead on. A failure is recorded against that lead only; the others carry on."""
    thread = {"configurable": {"thread_id": f"lead-{lead}"}}
    try:
        if first is None:
            st = graph.get_state(thread)
            if not st.values:                              # it died before its first saved step
                with pool.connection() as conn:
                    story = conn.execute("SELECT s.* FROM stories s JOIN leads l ON l.story_id = s.id WHERE l.id = %s",
                                         (lead,)).fetchone()
                first = {"lead_id": lead, "case": as_case(story)}
            elif any(i.value.get("kind") == "pages" for t in st.tasks for i in t.interrupts):
                with pool.connection() as conn:
                    if not any(r["ready"] for r in waiting(conn) if r["lead_id"] == lead):
                        return True
                first = Command(resume=True)
            elif any(i.value.get("kind") == "deal" for t in st.tasks for i in t.interrupts):
                first = Command(resume=True)
        graph.invoke(first, thread)
        return True
    except NotReady as e:                                  # not the lead's fault: it waits, and keeps its tries
        log.error("lead %s waits: %s", lead, e)
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET updated_at = now() WHERE id = %s", (lead,))
    except CapReached as e:                                # the same, unless this one lead has used up its own limit
        log.warning("lead %s waits: spending reached %s", lead, e)
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET updated_at = now(), attempts = attempts + %s WHERE id = %s",
                         (int("one lead" in str(e)), lead))
            give_up(conn, lead, f"spending reached {e}")
    except Exception as e:
        log.exception("lead %s failed, will retry", lead)
        why = type(e).__name__ if isinstance(e, anthropic.APIError) else f"{type(e).__name__}: {e}"
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET updated_at = now(), attempts = attempts + 1 WHERE id = %s", (lead,))
            conn.execute("INSERT INTO audit_log (lead_id, stage, decision, detail) VALUES (%s,'error','will retry',%s)",
                         (lead, why[:300]))
            give_up(conn, lead, why[:200])
    return False


def retry(conn, lead: int, by: str) -> bool:
    """Gives a lead that failed too often a fresh set of tries. The next run picks it up from its last saved step."""
    again = conn.execute("UPDATE leads SET outcome = NULL, attempts = 0, updated_at = now() - interval '1 hour' "
                         "WHERE id = %s AND outcome LIKE 'held for a person: failed%%' RETURNING id", (lead,)).fetchone()
    if again:
        conn.execute("INSERT INTO audit_log (lead_id, stage, decision, detail) VALUES (%s,'retry','trying again',%s)", (lead, f"by {by}"))
    return bool(again)


def give_up(conn, lead: int, why: str) -> None:
    conn.execute("UPDATE leads SET outcome = %s WHERE id = %s AND attempts >= %s AND outcome IS NULL",
                 (f"held for a person: failed {TRIES} times, last with {why}", lead, TRIES))
