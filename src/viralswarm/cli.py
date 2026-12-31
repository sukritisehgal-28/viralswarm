"""Commands. The same ones run on a laptop and as Cloud Run job arguments."""

import asyncio
import logging
import os
from contextlib import contextmanager
from pathlib import Path

import typer
import uvicorn
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from rich.console import Console
from rich.table import Table

from . import evals, leads, live, outreach, pipeline
from . import replay as replays
from .config import settings
from .db import grant_logins, make_pool, migrate
from .listeners import listen as run_listeners
from .llm import Claude, Gemini

app = typer.Typer(no_args_is_help=True, add_completion=False)
out = Console(width=130)


@contextmanager
def open_graph(live_leads: bool = False):
    cfg = settings()
    migrate(cfg.database_url)
    with PostgresSaver.from_conn_string(cfg.database_url) as saver:
        saver.setup()
        with make_pool(cfg.database_url) as pool:
            pipeline.seed_brands(pool)
            yield pool, pipeline.build(pool, cfg, saver, Claude(pool, cfg) if live_leads else None,
                                       lambda ticket: leads.start_job(cfg.pages_job, ["python", "-m", "viralswarm.pages", ticket]),
                                       Gemini(pool, cfg, os.environ["GEMINI_API_KEY"]) if live_leads else None)


def thread(lead: int) -> dict:
    return {"configurable": {"thread_id": f"lead-{lead}"}}


def report(graph, lead: int) -> None:
    st = graph.get_state(thread(lead))
    waiting = [i.value for t in st.tasks for i in t.interrupts if "title" in i.value]
    if waiting:
        w = waiting[0]
        out.rule(f"Waiting for you: {w['title']}")
        out.print(w["text"], markup=False)
        out.rule()
        yes = {"contact": f"contact {lead} --address ADDRESS --url PAGE --by NAME"}.get(w["kind"], f"approve {lead} --by NAME")
        more = f", change {lead} --note WHAT --by NAME" if w["kind"] == "outreach" and st.values["case"].get("live") else ""
        out.print(f"Lead {lead} is paused. Answer with: {yes}{more}, or reject {lead} --by NAME", markup=False)
    else:
        out.print(f"Lead {lead} finished: {st.values.get('outcome')}", markup=False)


@app.command("migrate")
def migrate_cmd():
    """Create or update the tables."""
    out.print(f"applied: {migrate(settings().database_url) or 'nothing new'}")


@app.command()
def run(case: str, auto: bool = typer.Option(False, help="Approve automatically. Demo only.")):
    """Take a past case from spike towards a signed contract. It pauses for approval twice."""
    with open_graph() as (pool, graph):
        lead = pipeline.new_lead(pool, case)
        graph.invoke({"lead_id": lead, "case": pipeline.load(case)}, thread(lead))
        while auto and graph.get_state(thread(lead)).next:
            graph.invoke(Command(resume={"approved": True, "by": "auto (demo)"}), thread(lead))
        report(graph, lead)
        if auto:
            show_lead(pool, lead)


def answer(lead: int, by: str, approved: bool, kinds: tuple[str, ...], write: bool = False, **extra: str) -> None:
    """Passes on a person's answer. `write` is for answers that make the models work again."""
    if write:
        need_keys()
    with open_graph(live_leads=write) as (pool, graph):
        st = graph.get_state(thread(lead))
        kind = next((i.value["kind"] for t in st.tasks for i in t.interrupts if "title" in i.value), None)
        if kind not in kinds or ("change" in extra and not st.values["case"].get("live")):
            out.print(f"Lead {lead} is not waiting for that. It is waiting for: {kind or 'nothing'}", markup=False)
            raise typer.Exit(1)
        resume = Command(resume={"approved": approved, "by": by, **extra})
        if not st.values["case"].get("live"):
            graph.invoke(resume, thread(lead))
        elif not leads.advance(pool, graph, lead, resume):
            out.print("Your answer is saved, but the next step failed. The next run tries it again.")
            show_lead(pool, lead)
            raise typer.Exit(1)
        report(graph, lead)


BY = typer.Option(..., help="Your name, kept in the audit log.")


@app.command()
def approve(lead: int, by: str = BY):
    """Say yes to the message or the contract that a lead is waiting to send or sign."""
    answer(lead, by, True, ("outreach", "contract"))


@app.command()
def reject(lead: int, by: str = BY):
    """Say no. The lead closes."""
    answer(lead, by, False, ("contact", "outreach", "contract"))


@app.command()
def change(lead: int, note: str = typer.Option(..., help="What should be different."), by: str = BY):
    """Ask the writer for another idea before you decide. Costs one or two writing calls."""
    answer(lead, by, False, ("outreach",), write=True, change=note)


@app.command()
def contact(lead: int, address: str = typer.Option(..., help="A business address they publish themselves."),
            url: str = typer.Option(..., help="The https page where you saw it."), by: str = BY):
    """Give a lead the business contact it could not find by itself."""
    if not outreach.is_email(address) or not url.startswith("https://"):
        out.print("That needs an email address, and the https:// page where it is published.")
        raise typer.Exit(1)
    answer(lead, by, True, ("contact",), write=True, address=address, url=url)


@app.command()
def inbox(count: int = 5):
    """The latest messages in the test inbox. Nothing here ever left the system."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        rows = conn.execute("SELECT m.*, o.delivered_at, a.approver FROM outbox o JOIN messages m ON m.id = o.message_id "
                            "JOIN approvals a ON a.id = m.approval_id ORDER BY o.delivered_at DESC LIMIT %s", (count,)).fetchall()
    for r in rows:
        out.rule(f"Lead {r['lead_id']}, {r['delivered_at']:%d %b %Y %H:%M}, approved by {r['approver']}")
        out.print(f"To: {outreach.mask(r['recipient'])}\nSubject: {r['subject']}\n\n{r['body']}", markup=False)
    out.print(f"{len(rows)} message(s) shown.")


@app.command()
def resume(lead: int):
    """Carry on after a crash, from the last saved step."""
    with open_graph() as (_, graph):
        st = graph.get_state(thread(lead))
        if st.next and not any(t.interrupts for t in st.tasks):
            graph.invoke(None, thread(lead))
        report(graph, lead)


def show_lead(pool, lead: int) -> None:
    with pool.connection() as conn:
        rows = conn.execute("SELECT stage, decision, detail FROM audit_log WHERE lead_id = %s ORDER BY id", (lead,)).fetchall()
        calls = conn.execute("SELECT count(*) FILTER (WHERE model <> 'stub') n, count(*) FILTER (WHERE model = 'stub') s, "
                             "coalesce(sum(input_tokens + output_tokens), 0) t, coalesce(sum(cost_usd), 0) c "
                             "FROM llm_calls WHERE lead_id = %s", (lead,)).fetchone()
        about = conn.execute("SELECT case_id, simulated, outcome FROM leads WHERE id = %s", (lead,)).fetchone()
        job = conn.execute("SELECT round(extract(epoch FROM started_at - requested_at)::numeric, 1) AS start, "
                           "round(extract(epoch FROM finished_at - started_at)::numeric, 1) AS work FROM page_jobs "
                           "WHERE lead_id = %s", (lead,)).fetchone()
    if not about:
        out.print(f"There is no lead {lead}.")
        return
    t = Table("Stage", "Decision", "Why", title=f"Lead {lead}: {about['case_id']}{' (simulated)' if about['simulated'] else ''}")
    for r in rows:
        t.add_row(r["stage"], r["decision"], r["detail"])
    out.print(t)
    out.print(f"Outcome: {about['outcome'] or 'still open'}", markup=False)
    out.print(f"Model calls: {calls['n']} real and {calls['s']} placeholders, {calls['t']:,} tokens, ${calls['c']:.5f}")
    if job:
        out.print(f"Page container: {job['start']}s to start, {job['work']}s to read the pages")


@app.command()
def show(lead: int):
    """Every decision made about a lead."""
    with make_pool(settings().database_url) as pool:
        show_lead(pool, lead)


def need_keys(*names: str) -> None:
    """Live leads need both: Claude checks and Gemini writes."""
    missing = [n for n in names or ("claude", "gemini")
               if not os.environ.get({"claude": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}[n])]
    for n in missing:
        out.print(f"There is no {n.title()} key yet. Store one with: scripts/key.sh {n}")
    if missing:
        raise typer.Exit(1)


@app.command("leads")
def leads_cmd():
    """Take every story that passed the gate as far as it can go. The listener starts this when needed."""
    need_keys()
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with open_graph(live_leads=True) as (pool, graph):
        for lead in leads.run_leads(pool, graph, settings()):
            show_lead(pool, lead)


@app.command()
def lead(story: int):
    """Start a lead from one recorded story by hand, even if it has not passed the gate."""
    need_keys()
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with open_graph(live_leads=True) as (pool, graph):
        for n in leads.run_leads(pool, graph, settings(), story_id=story):
            show_lead(pool, n)


@app.command("time-containers")
def time_containers(count: int = 5):
    """Start several page containers at once on recent stories, and time them. Uses no model."""
    cfg = settings()
    migrate(cfg.database_url)
    with make_pool(cfg.database_url) as pool:
        rows = leads.try_containers(pool, lambda t: leads.start_job(cfg.pages_job, ["python", "-m", "viralswarm.pages", t]), count)
    t = Table("Container", "Seconds to start", "Seconds to read", "Pages read", title="Page containers, side by side")
    for r in rows:
        got = r["pages"] or []
        t.add_row(str(r["lead_id"]), *(f"{r[k]:.1f}" if r[k] is not None else "-" for k in ("start_s", "read_s")),
                  f"{sum(not p['problem'] for p in got)} of {len(got)}" if r["pages"] is not None else "no answer")
    out.print(t)
    for r in rows:
        for p in r["pages"] or []:
            if p["problem"]:
                out.print(f"  {r['lead_id']} {p['outlet']}: {p['problem']}", markup=False)


@app.command("eval")
def eval_cmd(stage: str = typer.Argument("all", help="guard, screen, people, real, review or all. Or: writer")):
    """Grade the model steps against labelled cases, for a few cents. `writer` is separate, because Gemini costs more."""
    need_keys("gemini" if stage == "writer" else "claude")
    cfg = settings()
    migrate(cfg.database_url)
    with make_pool(cfg.database_url) as pool:
        if stage == "writer":
            ok = evals.run_writer(Gemini(pool, cfg, os.environ["GEMINI_API_KEY"]),
                                  Claude(pool, cfg, retries=6) if os.environ.get("ANTHROPIC_API_KEY") else None,
                                  pipeline.load("brands"), out)
        else:
            ok = evals.run(stage, Claude(pool, cfg, retries=6), pipeline.load("brands"), out)
    raise typer.Exit(0 if ok else 1)


@app.command()
def status():
    """What has been recorded, how fresh it is, and any gaps."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        t = Table("Source", "Kind", "Rows", "Distinct authors or outlets", "Oldest", "Newest", title="Signals saved")
        for r in conn.execute("SELECT source, kind, count(*) n, count(DISTINCT author_hash) a, min(observed_at) lo, "
                              "max(observed_at) hi FROM signals WHERE video_key IS NULL OR video_key NOT LIKE 'replay:%' "
                              "GROUP BY 1, 2 ORDER BY 1"):
            t.add_row(r["source"], r["kind"], f"{r['n']:,}", f"{r['a']:,}", f"{r['lo']:%d %b %Y %H:%M}", f"{r['hi']:%d %b %Y %H:%M}")
        out.print(t)
        b = conn.execute("SELECT count(DISTINCT bucket) b, count(*) n FROM term_counts WHERE source = 'bluesky'").fetchone()
        k = conn.execute("SELECT count(DISTINCT observed_at) s, count(DISTINCT topic) n FROM trend_snapshots").fetchone()
        g = conn.execute("SELECT count(*) n FROM listener_gaps").fetchone()
        size = conn.execute("SELECT pg_size_pretty(pg_database_size(current_database())) s").fetchone()
        out.print(f"Bluesky hashtags: {b['n']:,} counts over {b['b']} ten-minute buckets")
        out.print(f"Bluesky trends: {k['n']} topics over {k['s']} snapshots")
        for r in conn.execute("SELECT source, now() - updated_at AS age FROM listener_state ORDER BY 1"):
            out.print(f"{r['source']} position saved {int(r['age'].total_seconds())}s ago")
        out.print(f"Gaps: {g['n']}. Database size: {size['s']}")


@app.command()
def listen():
    """Record Bluesky and GDELT until stopped."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = settings()
    migrate(cfg.database_url)
    grant_logins(cfg.database_url, cfg.dashboard_login, cfg.fetcher_login)
    asyncio.run(run_listeners(cfg))


@app.command()
def score():
    """Group and score what has been recorded, once. The listener also does this every five minutes."""
    cfg = settings()
    migrate(cfg.database_url)
    with make_pool(cfg.database_url, size=1) as pool:
        out.print(live.score_once(pool, cfg), markup=False)
        with pool.connection() as conn:
            t = Table("Score", "Outlets", "Bluesky people", "Status", "Story", title="Stories now")
            for r in conn.execute("SELECT * FROM stories WHERE last_seen = (SELECT max(last_seen) FROM stories) "
                                  "ORDER BY score DESC LIMIT 25"):
                state = "passed" if r["passed_at"] else "alarm" if r["alarm_at"] else "watching"
                t.add_row(str(r["score"]), str(r["voices"]), str(r["people"]), state, r["title"][:80])
            out.print(t)


@app.command()
def backfill(days: int = typer.Option(9, min=1, max=30)):
    """Load recent article titles from GDELT's public BigQuery dataset. Runs on GCP only."""
    cfg = settings()
    migrate(cfg.database_url)
    with make_pool(cfg.database_url, size=1) as pool:
        out.print(f"Added {live.backfill(pool, days):,} articles")


@app.command()
def replay(folder: Path = Path("replay"), save: bool = typer.Option(False, help="Also write the dashboard's files.")):
    """Replay six past cases and grade the detector. Needs scripts/fetch_replay.sh first; no database."""
    names = list(replays.cases())
    results, total = replays.play_all(names, str(folder), Path(__file__).parent / "data/replays" if save else None)
    t = Table("Case", "Used to", "First article", "First alarm", "Days before first deal", "Alarms a day")
    for r in results:
        a = r["first_alarm"]
        t.add_row(r["title"], r["use"], r["first_article"][:16], a["at"][:16] if a else "missed",
                  str(r["days_before_deal"]) if a else "-", f"{len(r['alarms']) / r['days']:.1f}")
    out.print(t)
    out.print(f"{total['alarms']} alarms in {total['days']} days: {total['useful']} useful, {total['not_useful']} not, "
              f"{total['unjudged']} unjudged. False alarms a day: {total['false_per_day']}", markup=False)


@app.command()
def web(port: int = typer.Option(8080, envvar="PORT"), host: str = "127.0.0.1"):
    """Serve the dashboard."""
    uvicorn.run("viralswarm.web:app", host=host, port=port, log_level="info", ws_ping_interval=25)


if __name__ == "__main__":
    app()
