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

from . import alerts, brandside, costs, crm, deals, evals, events, leads, live, outreach, pipeline
from . import replay as replays
from .config import WebSettings, settings
from .db import address, grant_logins, make_pool, migrate
from .listeners import Chore
from .listeners import listen as run_listeners
from .llm import Claude, Gemini
from .stages import PRIVATE_LINK

app = typer.Typer(no_args_is_help=True, add_completion=False)


class Screen(Console):
    """Prints outside text without hidden characters. In a terminal those could rewrite what you are about to approve."""

    def render_str(self, text: str, **kw):
        return super().render_str("".join(c for c in text if c.isprintable() or c == "\n"), **kw)


out = Screen(width=130)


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


def print_links(pool, cfg, lead: int) -> bool:
    with pool.connection() as conn:
        rows = conn.execute("SELECT p.party, coalesce(b.name, r.name) AS name FROM deal_passes p LEFT JOIN brands b ON b.id = p.party "
                            "LEFT JOIN prospects r ON r.id = p.party WHERE p.lead_id = %s "
                            "ORDER BY p.party <> 'person', p.party", (lead,)).fetchall()
    for r in rows:
        out.print(f"  {r['name'] or 'The creator'}: {deals.link(cfg, lead, r['party'])}", markup=False, soft_wrap=True)
    return bool(rows)


def report(graph, lead: int, pool=None) -> None:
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
    elif any(i.value.get("kind") == "deal" for t in st.tasks for i in t.interrupts):
        out.print(f"Lead {lead} is with the deal desk. Open the page with scripts/deal.sh, then use a private link:")
        print_links(pool, settings(), lead)
    else:
        out.print(f"Lead {lead} finished: {st.values.get('outcome')}", markup=False)


@app.command("migrate")
def migrate_cmd():
    """Create or update the tables."""
    out.print(f"applied: {migrate(settings().database_url) or 'nothing new'}")


SPEED = typer.Option(1, min=1, max=3600, help="Demo clock. 240 makes an hour pass in 15 seconds.")


def halted(pool) -> None:
    with pool.connection() as conn:
        if deals.is_stopped(conn):
            out.print("Everything is stopped. Start again with: start --by NAME")
            raise typer.Exit(1)


@app.command()
def run(case: str, auto: bool = typer.Option(False, help="Approve, and play the creator, automatically. Demo only."),
        speed: int = SPEED):
    """Take a past case from spike towards a signed contract. It waits for you, for the creator's page and for you again."""
    cfg = settings()
    with open_graph() as (pool, graph):
        halted(pool)
        facts = pipeline.load(case)                                # first, so a wrong name leaves no empty lead behind
        lead = pipeline.new_lead(pool, case, speed)
        graph.invoke({"lead_id": lead, "case": facts}, thread(lead))
        if auto:
            yes = Command(resume={"approved": True, "by": "auto (demo)"})
            graph.invoke(yes, thread(lead))
            deals.play(pool, graph, cfg, lead, facts["simulated_person"]["min_price_cents"], companies=True)
            if graph.get_state(thread(lead)).next:
                graph.invoke(yes, thread(lead))
        report(graph, lead, pool)
        if auto:
            show_lead(pool, lead)


def answer(lead: int, by: str, approved: bool, kinds: tuple[str, ...], write: bool = False, speed: int = 0, **extra: str) -> None:
    """Passes on a person's answer. `write` is for answers that make the models work again."""
    if write:
        need_keys()
    with open_graph(live_leads=write) as (pool, graph), deals.alone(pool, lead, patient=True):
        halted(pool)
        st = graph.get_state(thread(lead))
        kind = next((i.value["kind"] for t in st.tasks for i in t.interrupts if "title" in i.value), None)
        if kind not in kinds or ("change" in extra and not st.values["case"].get("live")):
            out.print(f"Lead {lead} is not waiting for that. It is waiting for: {kind or 'nothing'}", markup=False)
            raise typer.Exit(1)
        resume = Command(resume={"approved": approved, "by": by, **extra})
        if speed:
            with pool.connection() as conn:
                conn.execute("UPDATE leads SET speed = %s WHERE id = %s", (speed, lead))
        if not st.values["case"].get("live"):
            graph.invoke(resume, thread(lead))
        elif not leads.advance(pool, graph, lead, resume):
            out.print("Your answer is saved, but the next step failed. The next run tries it again.")
            show_lead(pool, lead)
            raise typer.Exit(1)
        report(graph, lead, pool)


BY = typer.Option(..., help="Your name, kept in the audit log.")


@app.command()
def approve(lead: int, by: str = BY, speed: int = typer.Option(0, min=0, max=3600, help="Change the demo clock. See run --speed.")):
    """Say yes to the message or the contract that a lead is waiting to send or sign."""
    answer(lead, by, True, ("outreach", "contract"), speed=speed)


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
        cfg = settings()
        rows = conn.execute("SELECT m.*, o.delivered_at, a.approver FROM outbox o JOIN messages m ON m.id = o.message_id "
                            "JOIN approvals a ON a.id = m.approval_id ORDER BY o.delivered_at DESC LIMIT %s", (count,)).fetchall()
    for r in rows:
        out.rule(f"Lead {r['lead_id']}, {r['delivered_at']:%d %b %Y %H:%M}, approved by {r['approver']}")
        out.print(f"To: {outreach.mask(r['recipient'])}\nSubject: {r['subject']}\n\n"
                  f"{r['body'].replace(PRIVATE_LINK, deals.link(cfg, r['lead_id'], 'person'))}", markup=False, soft_wrap=True)
    out.print(f"{len(rows)} message(s) shown.")


@app.command()
def companies(lead: int):
    """The messages to companies that have not signed up, about one moment. Read them before you decide."""
    cfg = settings()
    with make_pool(cfg.database_url) as pool, pool.connection() as conn:
        rows = conn.execute("SELECT p.*, r.name, r.address FROM pitches p JOIN prospects r ON r.id = p.prospect_id WHERE p.lead_id = %s "
                            "ORDER BY p.fit DESC, p.id", (lead,)).fetchall()
    for r in rows:
        link = deals.link(cfg, lead, r["prospect_id"]) if r["sent_at"] else PRIVATE_LINK
        out.rule(f"{r['name']}: {r['status'].replace('_', ' ')}, fit {r['fit']}")
        if r["body"]:
            out.print(f"To: {outreach.mask(r['address'])}\nSubject: {r['subject']}\n\n{r['body'].replace(PRIVATE_LINK, link)}\n\n"
                      f"REMINDER, after {brandside.REMIND_HOURS} hours without an answer\n{r['reminder'].split(PRIVATE_LINK)[0].strip()} ...",
                      markup=False, soft_wrap=True)
    out.print(f"{len(rows)} companies." + (f" Answer with: tell-companies {lead} --by NAME, or add --no"
                                           if any(r["status"] == "draft" for r in rows) else ""), markup=False)


@app.command("tell-companies")
def tell_companies(lead: int, by: str = BY, no: bool = typer.Option(False, "--no", help="Refuse them. Nothing is sent.")):
    """Approve these messages, and one reminder each, exactly as `companies` shows them. They go to the test inbox."""
    cfg = settings()
    with make_pool(cfg.database_url) as pool:
        halted(pool)
        with pool.connection() as conn:
            n = brandside.decide(conn, lead, by, not no)
        if n and not no:
            brandside.work(pool, cfg)
    out.print(f"{n} messages {'refused' if no else 'approved'}." if n else f"Lead {lead} has no messages that wait for an answer.")


@app.command()
def links(lead: int):
    """The private links of one deal, for its creator, brands and companies. In a real launch only their owners would have them."""
    cfg = settings()
    with make_pool(cfg.database_url) as pool:
        if not print_links(pool, cfg, lead):
            out.print(f"Lead {lead} has no deal page yet.")


@app.command()
def questions():
    """Messages from the private pages that need a person."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        rows = conn.execute("SELECT id, lead_id, party, data->>'text' AS text FROM deal_moves WHERE needs_person ORDER BY id").fetchall()
    for r in rows:
        out.print(f"{r['id']}. Lead {r['lead_id']}, {'the creator' if r['party'] == 'person' else r['party']}: {deals.typed(r['text'])}", markup=False)
    out.print(f"{len(rows)} waiting." + (" Answer with: reply NUMBER --text WORDS --by NAME" if rows else ""), markup=False)


@app.command()
def reply(number: int, text: str = typer.Option(..., help="Shown on their page, under their message."), by: str = BY):
    """Answer one of those messages."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        done = conn.execute("UPDATE deal_moves SET answer = %s, needs_person = false WHERE id = %s AND kind = 'message' "
                            "RETURNING lead_id", (text[:1000], number)).fetchone()
        if done:
            conn.execute("INSERT INTO audit_log (lead_id, stage, decision, detail) VALUES (%s,'message','answered',%s)",
                         (done["lead_id"], f"by {by}"))
    out.print("Your answer is on their page." if done else f"There is no message {number}.")


@app.command("read-messages")
def read_messages():
    """Sort new messages into topics with Haiku. The listener starts this when needed."""
    need_keys("claude")
    cfg = settings()
    with make_pool(cfg.database_url) as pool:
        deals.answer_messages(pool, Claude(pool, cfg))


@app.command()
def stop(by: str = BY):
    """Stop everything at once: messages, model calls, private pages and deadlines. Recording carries on."""
    migrate(settings().database_url)
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        deals.stop(conn, by)
    out.print("Everything is stopped. Start again with: start --by NAME")


@app.command()
def start(by: str = BY):
    """Start again after a stop. Every deadline moves by as long as the stop lasted."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        deals.start(conn, by)
    out.print("Running again.")


@app.command("alerts")
def alerts_cmd():
    """What needs you now."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        rows = conn.execute("SELECT detail, opened_at FROM alerts WHERE closed_at IS NULL ORDER BY id").fetchall()
    for r in rows:
        out.print(f"{r['opened_at']:%d %b %H:%M}  {r['detail']}", markup=False)
    out.print(f"{len(rows)} open.")


@app.command()
def retry(lead: int, by: str = BY):
    """Give a lead that failed three times another chance. The listener picks it up within a few minutes."""
    with make_pool(settings().database_url) as pool, pool.connection() as conn:
        done = leads.retry(conn, lead, by)
    out.print(f"Lead {lead} will be tried again." if done else f"Lead {lead} was not put aside after failing.")


@app.command("send-events")
def send_events(hours: int = typer.Option(24, min=1, help="How far back to go.")):
    """Send recent events to the warehouse once more, for example after emptying it. Repeats are ignored there."""
    with make_pool(settings().database_url) as pool:
        out.print(f"{events.send_again(pool, hours):,} events will be sent again.")


@app.command("crm")
def crm_cmd():
    """Bring HubSpot up to date: companies, deals and their stages. The listener starts this when something changed."""
    need_keys("hubspot")
    with make_pool(address(WebSettings().database_url), size=2) as pool:
        try:
            done = crm.sync(pool, crm.HubSpot(os.environ["HUBSPOT_KEY"]))
        except crm.Refused as e:
            out.print(str(e), markup=False)
            raise typer.Exit(1) from None
    out.print(", ".join(f"{n} {what}" for what, n in done.items()))
    if done["refused"]:
        raise typer.Exit(1)


@app.command("costs")
def costs_cmd():
    """What the models cost, next to what the same job would cost if a model did the sorting."""
    with make_pool(settings().database_url, size=1) as pool:
        try:
            seen, ways, lead, billed = costs.compare(pool)
        except ValueError as e:
            out.print(str(e))
            return
    out.print(f"Counted over {seen['days']:.1f} days, per day: at least {seen['received']:,.0f} posts and articles came in, {seen['kept']:,.0f} were kept, "
              f"{seen['stories']:,.1f} stories were grouped, {seen['passed']:.1f} passed the gate.", markup=False)
    t = Table("Way to find a story", "Model", "Calls a day", "Tokens a day", "Cost a day", "Basis", title="Finding the stories")
    for w in ways:
        t.add_row(w.name, w.model, f"{w.calls:,.0f}", f"{w.tokens:,.0f}", f"${w.usd:,.4f}" if w.usd < 1 else f"${w.usd:,.2f}", w.basis)
    out.print(t)
    t = Table("Step", "Model", "Calls", "Tokens in", "Tokens out", "Cost", "Basis", title="One lead, all the way to a message")
    for c in lead:
        t.add_row(c.step, c.model, f"{c.times:.1f}", f"{c.tokens_in:,.0f}", f"{c.tokens_out:,.0f}", f"${c.usd:.5f}", c.basis)
    t.add_row("in all", "", f"{sum(c.times for c in lead):.1f}", "", "", f"${sum(c.usd for c in lead):.5f}", "")
    out.print(t)
    out.print(f"Billed so far: {billed['calls']:,} calls, {billed['tokens']:,} tokens, ${billed['usd']:.4f}." if billed["calls"]
              else "Billed so far: nothing. No model has been called yet, so every token count above is an estimate.", markup=False)


@app.command()
def resume(lead: int):
    """Carry on after a crash, from the last saved step."""
    with open_graph() as (pool, graph), deals.alone(pool, lead, patient=True):
        st = graph.get_state(thread(lead))
        if st.next and not any(t.interrupts for t in st.tasks):
            graph.invoke(None, thread(lead))
        report(graph, lead, pool)


def show_lead(pool, lead: int) -> None:
    with pool.connection() as conn:
        rows = conn.execute("SELECT stage, decision, detail FROM audit_log WHERE lead_id = %s ORDER BY id", (lead,)).fetchall()
        calls = conn.execute("SELECT count(*) FILTER (WHERE model <> 'stub') n, count(*) FILTER (WHERE model = 'stub') s, "
                             "coalesce(sum(input_tokens + output_tokens), 0) t, coalesce(sum(cost_usd), 0) c "
                             "FROM llm_calls WHERE lead_id = %s", (lead,)).fetchone()
        models = conn.execute("SELECT stage, model, prompt, result, cost_usd FROM llm_calls WHERE lead_id = %s AND model <> 'stub' "
                              "ORDER BY id", (lead,)).fetchall()
        about = conn.execute("SELECT l.case_id, l.simulated, l.outcome, c.authors, c.sources, s.links "
                             "FROM leads l LEFT JOIN clusters c ON c.id = l.cluster_id LEFT JOIN stories s ON s.id = l.story_id "
                             "WHERE l.id = %s", (lead,)).fetchone()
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
    out.print(f"Signal: {about['authors']} separate voices from {about['sources']} source(s)", markup=False)
    for x in about["links"] or []:
        out.print(f"  {x['outlet']}: {x['url']}", markup=False, soft_wrap=True)
    if models:
        t = Table("Stage", "Model", "Prompt version", "Ended with", "Cost", title="Model calls")
        for r in models:
            t.add_row(r["stage"], r["model"], r["prompt"], r["result"] or "no answer", f"${r['cost_usd']:.5f}")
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
               if not os.environ.get({"claude": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY", "hubspot": "HUBSPOT_KEY"}[n])]
    for n in missing:
        out.print(f"There is no {n.title().replace('spot', 'Spot')} key yet. Store one with: scripts/key.sh {n}")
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
def eval_cmd(stage: str = typer.Argument("all", help="guard, screen, people, real, review, desk or all. Or: writer")):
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
    grant_logins(cfg.database_url, cfg.dashboard_login, cfg.fetcher_login, cfg.deal_login, cfg.crm_login)
    # The key that reads messages lives in the pipeline's container only, so the desk starts one when a message comes in.
    reader = (lambda: leads.start_job(cfg.pipeline_job, ["swarm", "read-messages"])) if cfg.claude_ready and cfg.pipeline_job else None
    with make_pool(cfg.database_url, size=2) as pool, make_pool(cfg.database_url, size=1) as spare:
        chores = [Chore("the deal desk", 2, deals.Keeper(pool, cfg, open_graph, reader).look),
                  Chore("telling companies", 5, lambda: brandside.work(spare, cfg)),
                  Chore("the watch", 60, lambda: alerts.look(spare, cfg))]
        if cfg.events_topic:
            publish = events.to_pubsub(cfg.events_topic)
            chores.append(Chore("sending events", 5, lambda: events.send(spare, publish)))
        if cfg.crm_job:
            chores.append(Chore("HubSpot", 60, crm.Starter(spare, lambda: leads.start_job(cfg.crm_job, ["swarm", "crm"])).look))
        asyncio.run(run_listeners(cfg, chores))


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


@app.command("deal-page")
def deal_page(port: int = typer.Option(8081, envvar="PORT"), host: str = "127.0.0.1"):
    """Serve the private page for creators and brands."""
    uvicorn.run("viralswarm.deal_web:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
