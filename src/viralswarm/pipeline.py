"""The deal pipeline as a LangGraph graph, with its state saved in Postgres after every step.

Two rules keep it safe to crash and restart:
- a step that waits for a person does nothing else, because it runs again from the top when resumed
- every write can be repeated without changing the result
"""

import operator
from collections.abc import Callable
from datetime import datetime, timedelta
from importlib import resources
from typing import Annotated, Any, TypedDict

import yaml
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import fit, judge
from . import stages as s
from .config import Settings
from .listeners import UPSERT_SIGNAL, hash_id
from .llm import Claude, NoAnswer
from .pages import request_job


class State(TypedDict, total=False):
    lead_id: int
    case: dict[str, Any]             # a past case, or a live story with "live": True
    moment: dict[str, Any]           # country, tags and, for live stories, what the model thinks of each brand
    matches: Annotated[list[dict], operator.add]
    offers: Annotated[list[dict], operator.add]
    brand: dict[str, Any]            # set only inside a parallel branch
    best_brand: str
    outcome: str


def load(name: str) -> Any:
    return yaml.safe_load((resources.files("viralswarm.data") / f"{name}.yaml").read_text())


def seed_brands(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        for b in load("brands"):
            conn.execute(
                "INSERT INTO brands VALUES (%s, %s, %s) ON CONFLICT (id) DO UPDATE "
                "SET name = excluded.name, profile = excluded.profile", (b["id"], b["name"], Jsonb(b)))


def new_lead(pool: ConnectionPool, case_id: str) -> int:
    with pool.connection() as conn:
        return conn.execute("INSERT INTO leads (case_id) VALUES (%s) RETURNING id", (case_id,)).fetchone()["id"]


def build(pool: ConnectionPool, cfg: Settings, checkpointer: Any, ai: Claude | None = None,
          open_pages: Callable[[str], None] | None = None):
    """`ai` answers questions about live stories. `open_pages` starts the container that reads web pages."""

    def note(conn, lead: int, stage: str, decision: str, detail: str = "") -> None:
        conn.execute("INSERT INTO audit_log (lead_id, stage, decision, detail) VALUES (%s,%s,%s,%s)",
                     (lead, stage, decision, detail))
        conn.execute("UPDATE leads SET stage = %s, updated_at = now() WHERE id = %s", (stage, lead))

    def hold(st: State, stage: str, why: str) -> dict:
        """Stops the lead and says what a person should look at. Nothing is thrown away."""
        with pool.connection() as conn:
            note(conn, st["lead_id"], stage, "held for a person", why)
        return {"outcome": f"held at {stage}: {why}"}

    def headlines(case: dict) -> list[str]:
        return list(dict.fromkeys([case["title"], *(x["title"] for x in case["links"])]))

    def stub_call(conn, lead: int, stage: str, planned: str) -> None:
        conn.execute("INSERT INTO llm_calls (lead_id, stage, model, planned_model) VALUES (%s,%s,'stub',%s)",
                     (lead, stage, planned))

    def brand_row(conn, brand_id: str) -> dict:
        return conn.execute("SELECT profile FROM brands WHERE id = %s", (brand_id,)).fetchone()["profile"]

    def listen(st: State):
        """Loads the case's simulated posts into the same table the live listener fills."""
        case, n = st["case"], 0
        with pool.connection() as conn:
            for group in case["simulated_signals"]:
                start = datetime.fromisoformat(group["start"])
                for i in range(group["authors"]):
                    ident = f"{case['id']}/{group['source']}/{i}"
                    conn.execute(UPSERT_SIGNAL, (
                        f"replay-{group['source']}", ident, group["kind"], hash_id(cfg.author_salt, ident),
                        f"[simulated] {case['title']}", f"https://example.invalid/{ident}", None,
                        f"replay:{case['id']}", None, start + timedelta(minutes=7 * i), Jsonb({"synthetic": True})))
                    n += 1
            note(conn, st["lead_id"], "listen", "loaded", f"{n} simulated signals")

    def cluster_and_score(st: State):
        lead, case = st["lead_id"], st["case"]
        with pool.connection() as conn:
            c = conn.execute("SELECT count(DISTINCT author_hash) AS authors, count(DISTINCT source) AS sources "
                             "FROM signals WHERE video_key = %s", (f"replay:{case['id']}",)).fetchone()
            d = s.gate(c["sources"], c["authors"], cfg.gate_min_sources, cfg.gate_min_authors)
            cid = conn.execute("INSERT INTO clusters (title, authors, sources, passed_gate, detail) "
                               "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                               (case["title"], c["authors"], c["sources"], d.ok, Jsonb({"rule": d.rule}))).fetchone()["id"]
            conn.execute("UPDATE leads SET cluster_id = %s WHERE id = %s", (cid, lead))
            note(conn, lead, "score", "passed" if d.ok else "dropped", d.rule)
        return {} if d.ok else {"outcome": f"dropped at score: {d.rule}"}

    def take_story(st: State):
        """A live story has already passed the scorer's gate. This records the numbers it passed with."""
        c = st["case"]
        with pool.connection() as conn:
            cid = conn.execute("INSERT INTO clusters (title, authors, sources, passed_gate, detail) VALUES (%s,%s,%s,%s,%s) "
                               "RETURNING id", (c["title"], c["voices"] + c["people"], 1 + (c["people"] > 0), c["passed"],
                                                Jsonb({"story": c["story_id"]}))).fetchone()["id"]
            conn.execute("UPDATE leads SET cluster_id = %s WHERE id = %s", (cid, st["lead_id"]))
            note(conn, st["lead_id"], "score", "passed" if c["passed"] else "started by hand",
                 f"{c['voices']} news outlets, {c['people']} Bluesky accounts")

    def screen(st: State):
        lead, case = st["lead_id"], st["case"]
        if not case.get("live"):
            d = s.screen(case["moment"]["flags"])
            with pool.connection() as conn:
                stub_call(conn, lead, "screen", "claude-haiku-5-5")
                note(conn, lead, "screen", "passed" if d.ok else "excluded", d.rule)
            return {"moment": case["moment"]} if d.ok else {"outcome": f"dropped at screen: {d.rule}"}

        said = headlines(case)
        with pool.connection() as conn:
            brands = [r["profile"] for r in conn.execute("SELECT profile FROM brands ORDER BY id")]
        close = fit.closeness(". ".join(said), brands)                     # free, so it picks who is worth asking about
        top = sorted((b for b in brands if close[b["id"]] >= cfg.min_closeness), key=lambda b: -close[b["id"]])[:3]
        try:
            g = judge.guard(ai, lead, said)
            if g.attack:
                return hold(st, "guard", f"a headline may be giving orders to an AI: {g.quote[:200]!r}")
            m = judge.screen(ai, lead, said, top)
        except NoAnswer as e:
            return hold(st, "screen", str(e))
        d, watch = s.screen(m.flags), judge.watch_words(said)
        moment = {"country": m.country, "tags": m.topics, "flags": m.flags, "why": m.why, "fit": close,
                  "verdicts": {v.brand_id: v.model_dump() for v in m.brands}}
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET moment = %s WHERE id = %s", (Jsonb(moment), lead))
            if not d.ok or not watch:
                note(conn, lead, "screen", "passed" if d.ok else "excluded", f"{d.rule}. {m.why[:200]}")
        if not d.ok:
            return {"outcome": f"dropped at screen: {d.rule}"}
        if watch:
            return hold(st, "screen", f"the model saw no problem, but the headlines suggest: {', '.join(watch)}")
        return {"moment": moment}

    def each_brand(st: State):
        if st.get("outcome"):
            return "finish"
        with pool.connection() as conn:
            brands = [r["profile"] for r in conn.execute("SELECT profile FROM brands ORDER BY id")]
        return [Send("match_brand", {"lead_id": st["lead_id"], "moment": st["moment"], "brand": b}) for b in brands]

    def match_brand(st: State):
        lead, b, m = st["lead_id"], st["brand"], st["moment"]
        close = m["fit"][b["id"]] if "fit" in m else s.shared_interests(m, b)
        d = s.match(m, b, close, cfg.min_closeness if "fit" in m else cfg.min_fit)
        with pool.connection() as conn:
            conn.execute("INSERT INTO matches VALUES (%s,%s,%s,%s,%s) ON CONFLICT (lead_id, brand_id) DO NOTHING",
                         (lead, b["id"], d.ok, d.rule, close))
            note(conn, lead, "match", f"{b['id']}: {'fits' if d.ok else 'no'}", d.rule)
        return {"matches": [{"brand_id": b["id"], "ok": d.ok, "fit": close}]}

    def pick_brand(st: State):
        good = sorted((m for m in st["matches"] if m["ok"]), key=lambda m: (-m["fit"], m["brand_id"]))
        if not good:
            return {"outcome": "dropped at match: no brand fits"}
        return {"best_brand": good[0]["brand_id"]}

    def identify(st: State):
        lead, people = st["lead_id"], {k: s.Party(**v) for k, v in st["case"]["people"].items()}
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET uploader = %s, subject = %s, rights_holder = %s WHERE id = %s",
                         (*(Jsonb(people[k].model_dump()) for k in ("uploader", "subject", "rights_holder")), lead))
            stub_call(conn, lead, "identify", "claude-haiku-5-5")
            note(conn, lead, "identify", "found", people["subject"].name)

    def request_pages(st: State):
        """Starts one container for this lead. It gets a one-time ticket, not a password."""
        with pool.connection() as conn:
            ticket = request_job(conn, st["lead_id"], st["case"]["links"])
        if ticket:
            open_pages(ticket)
            with pool.connection() as conn:
                note(conn, st["lead_id"], "pages", "container started", f"{len(st['case']['links'])} links to open")

    def wait_for_pages(st: State):
        interrupt({"kind": "pages"})

    def find_people(st: State):
        """Reads the saved pages. Names are kept only when code finds the quoted proof on the page."""
        lead, case = st["lead_id"], st["case"]
        with pool.connection() as conn:
            job = conn.execute("SELECT pages, finished_at FROM page_jobs WHERE lead_id = %s", (lead,)).fetchone()
        pages = [p for p in job["pages"] or [] if p["text"] and not p["problem"]]
        if not pages:
            return hold(st, "identify", "no page could be read" if job["finished_at"] else "the page container never answered")
        try:
            clean = []
            for p in pages:                                  # each page alone, so one bad page can't vouch for another
                g = judge.guard(ai, lead, {"title": p["title"], "text": p["text"]}, "guard page")
                if not g.attack:
                    clean.append(p)
                    continue
                with pool.connection() as conn:
                    note(conn, lead, "guard", "page left out", f"{p['outlet']}: {g.quote[:200]!r}")
            if not clean:
                return hold(st, "guard", "every page seems to be giving orders to an AI")
            found = judge.people(ai, lead, case["title"], clean)
        except NoAnswer as e:
            return hold(st, "identify", str(e))
        who = {k: judge.verify(getattr(found, k), clean) for k in ("uploader", "subject", "rights_holder")}
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET uploader = %s, subject = %s, rights_holder = %s WHERE id = %s",
                         (*(Jsonb(v) if v else None for v in who.values()), lead))
        if found.subject_is == "child" or (who["subject"] and judge.underage(who["subject"]["name"], clean)):
            return hold(st, "identify", "the pages suggest the person is under 18")
        if not who["subject"]:
            return hold(st, "identify", "no name could be proved from the pages")
        if who["subject"]["outlets"] < 2:
            return hold(st, "identify", f"only one outlet names {who['subject']['name']}")
        with pool.connection() as conn:
            note(conn, lead, "identify", "found", f"{who['subject']['name']}, named by {who['subject']['outlets']} outlets")
        return {"outcome": f"ready for contact: {who['subject']['name']} for {st['best_brand']} (step 4 is not built yet)"}

    def find_contact(st: State):
        lead, c, country = st["lead_id"], st["case"]["contact"], st["moment"]["country"]
        d = s.contact_allowed(country)
        with pool.connection() as conn:
            conn.execute("INSERT INTO contacts VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (lead_id) DO NOTHING",
                         (lead, c["address"], c["published_at_url"], country, d.ok, d.rule))
            note(conn, lead, "contact", "allowed" if d.ok else "held", d.rule)
        return {} if d.ok else {"outcome": f"held at contact: {d.rule}"}

    def write_drafts(st: State):
        lead, case = st["lead_id"], st["case"]
        with pool.connection() as conn:
            b = brand_row(conn, st["best_brand"])
            idea = s.concept(case["title"], b)
            subject, body = s.outreach(case["people"]["subject"]["name"], case["title"], b, idea)
            conn.execute("INSERT INTO concepts VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (lead, b["id"], Jsonb(idea)))
            conn.execute("INSERT INTO messages (lead_id, kind, recipient, subject, body, content_hash) "
                         "VALUES (%s,'outreach',%s,%s,%s,%s) ON CONFLICT (lead_id, kind) DO NOTHING",
                         (lead, case["contact"]["address"], subject, body,
                          s.content_hash(case["contact"]["address"], subject, body)))
            stub_call(conn, lead, "concept", "claude-opus-5-6")
            stub_call(conn, lead, "draft", "claude-opus-5-6")
            note(conn, lead, "draft", "written", f"concept and message for {b['id']}")

    def ask(kind: str, st: State, title: str, text: str, digest: str) -> dict:
        """Pause until a person answers. The approval covers this exact text and nothing else."""
        answer = interrupt({"kind": kind, "title": title, "text": text})
        with pool.connection() as conn:
            conn.execute("INSERT INTO approvals (lead_id, kind, content_hash, approved, approver) "
                         "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (lead_id, kind) DO NOTHING",
                         (st["lead_id"], kind, digest, bool(answer["approved"]), answer["by"]))
            note(conn, st["lead_id"], f"approve {kind}", "yes" if answer["approved"] else "no", f"by {answer['by']}")
        return {} if answer["approved"] else {"outcome": f"declined at {kind} by {answer['by']}"}

    def approve_outreach(st: State):
        with pool.connection() as conn:
            m = conn.execute("SELECT * FROM messages WHERE lead_id = %s AND kind = 'outreach'", (st["lead_id"],)).fetchone()
        return ask("outreach", st, f"Send to {m['recipient']}?", f"{m['subject']}\n\n{m['body']}", m["content_hash"])

    def send(st: State):
        """Marks the message sent and writes the outbox row in one transaction, so it can only happen once."""
        with pool.connection() as conn:
            sent = conn.execute(
                "UPDATE messages m SET sent_at = now(), approval_id = a.id FROM approvals a "
                "WHERE m.lead_id = %s AND m.kind = 'outreach' AND m.sent_at IS NULL AND a.lead_id = m.lead_id "
                "AND a.kind = m.kind AND a.approved AND a.content_hash = m.content_hash RETURNING m.id",
                (st["lead_id"],)).fetchone()
            if sent:
                conn.execute("INSERT INTO outbox (message_id) VALUES (%s)", (sent["id"],))
                note(conn, st["lead_id"], "send", "written to local outbox", "nothing left the system")
                return {}
            done = conn.execute("SELECT 1 FROM messages WHERE lead_id = %s AND kind = 'outreach' "
                                "AND sent_at IS NOT NULL", (st["lead_id"],)).fetchone()
        return {} if done else {"outcome": "stopped at send: approval does not match the message"}

    def opt_in(st: State):
        with pool.connection() as conn:
            note(conn, st["lead_id"], "opt-in", "joined (simulated)", "private minimum price set")

    def each_bidder(st: State):
        with pool.connection() as conn:
            brands = {m["brand_id"]: brand_row(conn, m["brand_id"]) for m in st["matches"] if m["ok"]}
        fits = {m["brand_id"]: m["fit"] for m in st["matches"]}
        return [Send("collect_offer", {"lead_id": st["lead_id"], "case": st["case"], "brand": {**b, "fit": fits[i]}})
                for i, b in sorted(brands.items())]

    def collect_offer(st: State):
        """Each brand bids without seeing the others. The minimum is applied here and never revealed."""
        lead, b, person = st["lead_id"], st["brand"], st["case"]["simulated_person"]
        amount = s.price(person["expected_views"], b)
        shown = s.visible_to_person(amount, person["min_price_cents"])
        with pool.connection() as conn:
            conn.execute("INSERT INTO offers VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                         (lead, b["id"], amount, Jsonb({"usage_months": b["usage_months"], "exclusive": False}),
                          "visible" if shown else "below_minimum"))
            note(conn, lead, "offer", f"{b['id']}: ${amount / 100:,.0f}", "shown" if shown else "hidden, below minimum")
        return {"offers": [{"brand_id": b["id"], "amount_cents": amount, "fit": b["fit"], "shown": shown}]}

    def choose(st: State):
        shown = [o for o in st["offers"] if o["shown"]]
        if not shown:
            return {"outcome": "closed: no offer met the minimum"}
        pick, lead, case = s.choose(shown), st["lead_id"], st["case"]
        amount = next(o["amount_cents"] for o in shown if o["brand_id"] == pick)
        with pool.connection() as conn:
            conn.execute("UPDATE offers SET status = CASE WHEN brand_id = %s THEN 'chosen' ELSE 'not_chosen' END "
                         "WHERE lead_id = %s AND status = 'visible'", (pick, lead))
            b = brand_row(conn, pick)
            idea = s.concept(case["title"], b)
            conn.execute("INSERT INTO concepts VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (lead, pick, Jsonb(idea)))
            body = s.contract(case["people"]["subject"]["name"], b, amount, idea)
            conn.execute("INSERT INTO contracts (lead_id, brand_id, amount_cents, body, content_hash) "
                         "VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                         (lead, pick, amount, body, s.content_hash(body)))
            note(conn, lead, "choose", f"person picked {pick} (simulated)", f"${amount / 100:,.0f}")
        return {"best_brand": pick}

    def approve_contract(st: State):
        with pool.connection() as conn:
            c = conn.execute("SELECT * FROM contracts WHERE lead_id = %s", (st["lead_id"],)).fetchone()
        return ask("contract", st, f"Sign for {c['brand_id']}?", c["body"], c["content_hash"])

    def sign(st: State):
        with pool.connection() as conn:
            ok = conn.execute(
                "UPDATE contracts c SET brand_signed_at = coalesce(brand_signed_at, now()), "
                "person_signed_at = coalesce(person_signed_at, now()), status = 'signed' FROM approvals a "
                "WHERE c.lead_id = %s AND a.lead_id = c.lead_id AND a.kind = 'contract' AND a.approved "
                "AND a.content_hash = c.content_hash RETURNING c.lead_id", (st["lead_id"],)).fetchone()
            if ok:
                note(conn, st["lead_id"], "sign", "signed", "you signed for the brand; the person's side is simulated")
        return {"outcome": "signed" if ok else "stopped at sign: approval does not match the contract"}

    def finish(st: State):
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET outcome = %s, updated_at = now() WHERE id = %s", (st["outcome"], st["lead_id"]))

    def go(nxt: str):
        return lambda st: "finish" if st.get("outcome") else nxt

    g = StateGraph(State)
    for fn in (listen, cluster_and_score, take_story, screen, match_brand, pick_brand, identify, request_pages,
               wait_for_pages, find_people, find_contact, write_drafts, approve_outreach, send, opt_in, collect_offer, choose,
               approve_contract, sign, finish):
        g.add_node(fn.__name__, fn)
    g.add_conditional_edges(START, lambda st: "take_story" if st["case"].get("live") else "listen", ["take_story", "listen"])
    g.add_edge("take_story", "screen")
    g.add_edge("listen", "cluster_and_score")
    g.add_conditional_edges("cluster_and_score", go("screen"), ["screen", "finish"])
    g.add_conditional_edges("screen", each_brand, ["match_brand", "finish"])
    g.add_edge("match_brand", "pick_brand")
    g.add_conditional_edges(
        "pick_brand", lambda st: "finish" if st.get("outcome") else "request_pages" if st["case"].get("live") else "identify",
        ["identify", "request_pages", "finish"])
    g.add_edge("request_pages", "wait_for_pages")
    g.add_edge("wait_for_pages", "find_people")
    g.add_conditional_edges("find_people", go("finish"), ["finish"])      # live leads stop here until step 4
    g.add_edge("identify", "find_contact")
    g.add_conditional_edges("find_contact", go("write_drafts"), ["write_drafts", "finish"])
    g.add_edge("write_drafts", "approve_outreach")
    g.add_conditional_edges("approve_outreach", go("send"), ["send", "finish"])
    g.add_conditional_edges("send", go("opt_in"), ["opt_in", "finish"])
    g.add_conditional_edges("opt_in", each_bidder, ["collect_offer"])
    g.add_edge("collect_offer", "choose")
    g.add_conditional_edges("choose", go("approve_contract"), ["approve_contract", "finish"])
    g.add_conditional_edges("approve_contract", go("sign"), ["sign", "finish"])
    g.add_edge("sign", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)
