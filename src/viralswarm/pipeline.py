"""The deal pipeline as a LangGraph graph, with its state saved in Postgres after every step.

Two rules keep it safe to crash and restart:
- a step that waits for a person only marks the lead as waiting, because it runs again from the top when resumed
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

from . import brandside, deals, fit, judge, outreach
from . import stages as s
from .config import Settings
from .deals import note
from .listeners import UPSERT_SIGNAL, hash_id
from .llm import Claude, Gemini, NoAnswer, Stopped
from .pages import request_job


class State(TypedDict, total=False):
    lead_id: int
    case: dict[str, Any]             # a past case, or a live story with "live": True
    moment: dict[str, Any]           # country, tags and, for live stories, what the model thinks of each brand
    matches: Annotated[list[dict], operator.add]
    brand: dict[str, Any]            # set only inside a parallel branch
    best_brand: str
    person: str                      # from here on, live leads only
    country: str
    reachable: bool                  # a published business contact has been saved
    idea: dict[str, Any]
    problems: list[str]              # what was wrong with the last idea
    tries: int
    asks: str                        # a change the reviewer wants
    deal: str                        # where the deal stood when the graph last carried on
    outcome: str


def load(name: str) -> Any:
    return yaml.safe_load((resources.files("viralswarm.data") / f"{name}.yaml").read_text())


def seed_brands(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        for b in load("brands"):
            conn.execute(
                "INSERT INTO brands VALUES (%s, %s, %s) ON CONFLICT (id) DO UPDATE "
                "SET name = excluded.name, profile = excluded.profile", (b["id"], b["name"], Jsonb(b)))
        for c in load("prospects"):                                # one that has joined or left is never put back
            conn.execute(
                "INSERT INTO prospects (id, name, profile, address) VALUES (%s,%s,%s,%s) ON CONFLICT (id) DO UPDATE "
                "SET name = excluded.name, profile = excluded.profile, address = excluded.address WHERE prospects.status = 'new'",
                (c["id"], c["name"], Jsonb(c), c["contact"]["address"]))


def new_lead(pool: ConnectionPool, case_id: str, speed: int = 1) -> int:
    with pool.connection() as conn:
        return conn.execute("INSERT INTO leads (case_id, speed) VALUES (%s,%s) RETURNING id", (case_id, speed)).fetchone()["id"]


def build(pool: ConnectionPool, cfg: Settings, checkpointer: Any, ai: Claude | None = None,
          open_pages: Callable[[str], None] | None = None, writer: Gemini | None = None):
    """`ai` answers questions about live stories and `writer` drafts for them. `open_pages` starts the container that
    reads web pages."""

    def hold(st: State, stage: str, why: str) -> dict:
        """Stops the lead and says what a person should look at. Nothing is thrown away."""
        with pool.connection() as conn:
            note(conn, st["lead_id"], stage, "held for a person", why)
        return {"outcome": f"held at {stage}: {why}"}

    def wait_for_person(lead: int, what: str) -> None:
        """Can be repeated safely, so it may run before a pause."""
        with pool.connection() as conn:
            deals.wait(conn, lead, what)

    def readable_pages(lead: int) -> list[dict]:
        """The pages that were read and not left out for giving orders."""
        with pool.connection() as conn:
            job = conn.execute("SELECT pages, clean FROM page_jobs WHERE lead_id = %s", (lead,)).fetchone()
        return [p for p in job["pages"] if p["n"] in job["clean"]]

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
                conn.execute("UPDATE leads SET moment = %s WHERE id = %s", (Jsonb(case["moment"]), lead))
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
            conn.execute("UPDATE page_jobs SET clean = %s WHERE lead_id = %s", ([p["n"] for p in clean], lead))
        if found.subject_is == "child" or (who["subject"] and judge.underage(who["subject"]["name"], clean)):
            return hold(st, "identify", "the pages suggest the person is under 18")
        if not who["subject"]:
            return hold(st, "identify", "no name could be proved from the pages")
        if who["subject"]["outlets"] < 2:
            return hold(st, "identify", f"only one outlet names {who['subject']['name']}")
        with pool.connection() as conn:
            if deals.is_blocked(conn, cfg, None, who["subject"]["name"]):
                note(conn, lead, "identify", "stopped", "this person asked us never to write again")
                return {"outcome": "dropped at identify: they asked not to be contacted"}
            note(conn, lead, "identify", "found", f"{who['subject']['name']}, named by {who['subject']['outlets']} outlets")
        known = {c for c in (st["moment"]["country"], found.country) if c != "unknown"}
        if len(known) > 1:
            return hold(st, "identify", f"the headlines and the pages disagree on the country: {', '.join(sorted(known))}")
        return {"person": who["subject"]["name"], "country": next(iter(known), "unknown")}

    def look_for_contact(st: State):
        """Only an address that a page publishes for business. No model, no lookup service and no guessing."""
        d = s.contact_allowed(st["country"])
        if not d.ok:
            return hold(st, "contact", d.rule)
        c = outreach.published_contact(st["person"], readable_pages(st["lead_id"]))
        return save_contact(st, c["address"], c["url"], d.rule) if c else {}

    def save_contact(st: State, address: str, url: str, rule: str) -> dict:
        with pool.connection() as conn:
            if deals.is_blocked(conn, cfg, address):
                note(conn, st["lead_id"], "contact", "stopped", "this address asked us never to write again")
                return {"outcome": "dropped at contact: they asked not to be contacted"}
            conn.execute("INSERT INTO contacts VALUES (%s,%s,%s,%s,true,%s) ON CONFLICT (lead_id) DO NOTHING",
                         (st["lead_id"], address, url, st["country"], rule))
            conn.execute("UPDATE leads SET waiting_for = NULL, due_at = NULL, late_at = NULL WHERE id = %s", (st["lead_id"],))
            note(conn, st["lead_id"], "contact", "found", f"{outreach.mask(address)}. {rule}")
        return {"reachable": True}

    def ask_contact(st: State):
        lead = st["lead_id"]
        wait_for_person(lead, "contact")
        links = "\n".join(f"  {p['outlet']}: {p['url']}" for p in readable_pages(lead))
        answer = interrupt({"kind": "contact", "title": f"Find a business contact for {st['person']}",
                            "text": f"No page gives one clear business address for {st['person']}. Look for one they publish "
                                    f"themselves for work.\n\nPages that were read:\n{links}"})
        if not answer["approved"]:
            with pool.connection() as conn:
                note(conn, lead, "contact", "no", f"by {answer['by']}")
            return {"outcome": f"declined at contact by {answer['by']}"}
        address, url = str(answer.get("address", "")).lower(), str(answer.get("url", ""))
        if not outreach.is_email(address) or not url.startswith("https://"):
            return {}                                              # not usable, so ask again
        return save_contact(st, address, url, f"given by {answer['by']}, who saw it published for business")

    def gather_facts(st: State):
        lead = st["lead_id"]
        try:
            known = outreach.facts(ai, lead, st["case"]["title"], readable_pages(lead))
        except NoAnswer as e:
            return hold(st, "facts", str(e))
        if len(known) < 2:
            return hold(st, "facts", "too few facts could be proved to write from")
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET facts = %s WHERE id = %s", (Jsonb(known), lead))
            note(conn, lead, "facts", "proved", f"{len(known)} quotes found on the pages")
        return {}

    def known_facts(conn, lead: int) -> list[dict]:
        return conn.execute("SELECT facts FROM leads WHERE id = %s", (lead,)).fetchone()["facts"]

    def write_idea(st: State):
        """The one paid creative call. It is a step of its own, so a later crash never pays for it twice."""
        lead = st["lead_id"]
        with pool.connection() as conn:
            b, known = brand_row(conn, st["best_brand"]), known_facts(conn, lead)
        try:
            idea = outreach.write(writer, lead, st["person"], known, b, st.get("problems") or [], st.get("asks") or "")
        except NoAnswer as e:
            return hold(st, "write", str(e))
        return {"idea": idea.model_dump(), "tries": st.get("tries", 0) + 1}

    def check_idea(st: State):
        """Code rules are final. A reader's concerns earn one rewrite, and then the approver sees them."""
        lead, idea = st["lead_id"], outreach.Idea(**st["idea"])
        with pool.connection() as conn:
            b, known = brand_row(conn, st["best_brand"]), known_facts(conn, lead)
        broken = outreach.broken_rules(idea, st["person"], b)
        concerns, unchecked = [], []
        if not broken:                                             # no point paying to review an idea that must change
            try:
                concerns = outreach.review(ai, lead, st["person"], known, idea)
            except NoAnswer as e:                                  # not the idea's fault, so no rewrite is paid for
                unchecked = [f"the second check gave no answer: {e}"]
        if (broken or concerns) and st["tries"] < 2:
            with pool.connection() as conn:
                note(conn, lead, "check", "rewrite", "; ".join(broken + concerns)[:300])
            return {"problems": broken + concerns}
        if broken:
            return hold(st, "check", f"two ideas broke the rules: {'; '.join(broken)}"[:300])
        concerns += unchecked
        subject, body = outreach.letter(b, idea)
        with pool.connection() as conn:
            to = conn.execute("SELECT address FROM contacts WHERE lead_id = %s", (lead,)).fetchone()["address"]
            conn.execute("INSERT INTO concepts VALUES (%s,%s,%s) ON CONFLICT (lead_id, brand_id) DO UPDATE SET body = excluded.body",
                         (lead, b["id"], Jsonb(outreach.concept(idea))))
            conn.execute("INSERT INTO messages (lead_id, kind, recipient, subject, body, content_hash) "
                         "VALUES (%s,'outreach',%s,%s,%s,%s) ON CONFLICT (lead_id, kind) DO UPDATE SET subject = excluded.subject, "
                         "body = excluded.body, content_hash = excluded.content_hash WHERE messages.sent_at IS NULL",
                         (lead, to, subject, body, s.content_hash(to, subject, body)))
            note(conn, lead, "draft", "written", f"concept and message for {b['id']}, attempt {st['tries']}"
                 + (f". For the approver: {'; '.join(concerns)}"[:250] if concerns else ""))
        return {"problems": concerns, "asks": "", "tries": 0}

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
            stub_call(conn, lead, "write", "gemini-4-carbon")
            note(conn, lead, "draft", "written", f"concept and message for {b['id']}")

    def ask(kind: str, st: State, title: str, text: str, digest: str) -> dict:
        """Pause until a person answers. The approval covers this exact text and nothing else."""
        wait_for_person(st["lead_id"], kind)
        answer = interrupt({"kind": kind, "title": title, "text": text})
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET waiting_for = NULL, due_at = NULL, late_at = NULL WHERE id = %s", (st["lead_id"],))
            if answer.get("change"):
                note(conn, st["lead_id"], f"approve {kind}", "asked for a change", f"by {answer['by']}: {answer['change'][:250]}")
                return {"asks": answer["change"], "problems": []}
            conn.execute("INSERT INTO approvals (lead_id, kind, content_hash, approved, approver) "
                         "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (lead_id, kind) DO NOTHING",
                         (st["lead_id"], kind, digest, bool(answer["approved"]), answer["by"]))
            note(conn, st["lead_id"], f"approve {kind}", "yes" if answer["approved"] else "no", f"by {answer['by']}")
        return {} if answer["approved"] else {"outcome": f"declined at {kind} by {answer['by']}"}

    def approve_outreach(st: State):
        with pool.connection() as conn:
            m = conn.execute("SELECT * FROM messages WHERE lead_id = %s AND kind = 'outreach'", (st["lead_id"],)).fetchone()
            text = f"{m['subject']}\n\n{m['body']}"
            if st["case"].get("live"):
                idea = conn.execute("SELECT body FROM concepts WHERE lead_id = %s AND brand_id = %s",
                                    (st["lead_id"], st["best_brand"])).fetchone()["body"]
                text = outreach.for_approval(idea, text, known_facts(conn, st["lead_id"]), st.get("problems") or [])
        return ask("outreach", st, f"Send to {outreach.mask(m['recipient'])}?", text, m["content_hash"])

    def send(st: State):
        """Marks the message sent and writes the outbox row in one transaction, so it can only happen once."""
        with pool.connection() as conn:
            if deals.is_stopped(conn):
                raise Stopped
            sent = conn.execute(
                "UPDATE messages m SET sent_at = now(), approval_id = a.id FROM approvals a "
                "WHERE m.lead_id = %s AND m.kind = 'outreach' AND m.sent_at IS NULL AND a.lead_id = m.lead_id "
                "AND a.kind = m.kind AND a.approved AND a.content_hash = m.content_hash RETURNING m.id",
                (st["lead_id"],)).fetchone()
            if sent:
                conn.execute("INSERT INTO outbox (message_id) VALUES (%s)", (sent["id"],))
                note(conn, st["lead_id"], "send", "put in the test inbox", "nothing left the system")
            done = sent or conn.execute("SELECT 1 FROM messages WHERE lead_id = %s AND kind = 'outreach' "
                                        "AND sent_at IS NOT NULL", (st["lead_id"],)).fetchone()
        return {} if done else {"outcome": "stopped at send: approval does not match the message"}

    def invite(st: State):
        """Opens the creator's private page. Everything here is a test, so whoever tests it plays the creator."""
        with pool.connection() as conn:
            conn.execute("INSERT INTO deals (lead_id) VALUES (%s) ON CONFLICT DO NOTHING", (st["lead_id"],))
            deals.give_pass(conn, cfg, st["lead_id"], "person")
            deals.wait(conn, st["lead_id"], "reply")
            note(conn, st["lead_id"], "invite", "private page opened", "a stand-in plays the creator")

    def wait_for_deal(st: State):
        """The deal desk (deals.py) handles the pages and the deadlines. It wakes this step when there is work to do."""
        interrupt({"kind": "deal"})
        with pool.connection() as conn:
            d = conn.execute("SELECT stage, closed_why FROM deals WHERE lead_id = %s", (st["lead_id"],)).fetchone()
        return {"outcome": f"closed: {deals.CLOSED[d['closed_why']]}"} if d["stage"] == "closed" else {"deal": d["stage"]}

    def carry_on(st: State):
        if st.get("outcome"):
            return "finish"
        if st["deal"] != "joined":
            return {"offers_in": "open_offers", "chosen": "draft_contract", "person_signed": "approve_contract"}.get(
                st["deal"], "wait_for_deal")
        with pool.connection() as conn:
            return [Send("collect_offer", {"lead_id": st["lead_id"], "case": st["case"],
                                           "brand": brand_row(conn, m["brand_id"])}) for m in st["matches"] if m["ok"]]

    def collect_offer(st: State):
        """Bids from the terms each brand agreed beforehand, all at once. The brand can change or withdraw its offer on its
        own page until the deadline. No brand can see another's."""
        lead, b, case = st["lead_id"], st["brand"], st["case"]
        amount = s.price(case.get("simulated_person", {}).get("expected_views", cfg.assumed_views), b)
        with pool.connection() as conn:
            hook = s.concept(case["title"], b)["hook"]
            if case.get("live"):                                   # only the best match has an idea; the rest cost nothing
                mine = conn.execute("SELECT body FROM concepts WHERE lead_id = %s AND brand_id = %s", (lead, b["id"])).fetchone()
                hook = mine["body"]["hook"] if mine else None
            conn.execute("INSERT INTO offers VALUES (%s,%s,%s,%s,'sealed') ON CONFLICT DO NOTHING",
                         (lead, b["id"], amount, Jsonb({"usage_months": b["usage_months"], "exclusive": False,
                                                        "publish_days": 7, "idea": hook})))
            deals.give_pass(conn, cfg, lead, b["id"])
            note(conn, lead, "offer", f"{b['id']}: sealed offer received")

    def start_window(st: State):
        with pool.connection() as conn:
            conn.execute("UPDATE deals SET stage = 'offers' WHERE lead_id = %s AND stage = 'joined'", (st["lead_id"],))
            deals.wait(conn, st["lead_id"], "offers")

    def tell_companies(st: State):
        """The creator has said yes, so more companies may hear that somebody is open to offers. You approve the texts."""
        case, moment, companies = st["case"], st["moment"], load("prospects")
        if case.get("live"):
            fits = {k: (n, f"you care about {why}") for k, (n, why) in fit.closest(". ".join(headlines(case)), companies).items()}
        else:
            shared = {c["id"]: brandside.listed(sorted(set(moment["tags"]) & set(c["interests"]))) for c in companies}
            fits = {c["id"]: (s.shared_interests(moment, c), f"you both have {shared[c['id']]} in common") for c in companies}
        with pool.connection() as conn:
            brandside.draft(conn, cfg, st["lead_id"], moment, fits, cfg.min_closeness if case.get("live") else cfg.min_fit)

    def open_offers(st: State):
        """All offers are opened together. The private minimum is applied here and told to nobody."""
        lead = st["lead_id"]
        with pool.connection() as conn:
            least = conn.execute("SELECT min_price_cents FROM deals WHERE lead_id = %s", (lead,)).fetchone()["min_price_cents"]
            sealed = conn.execute("SELECT brand_id, amount_cents FROM offers WHERE lead_id = %s AND status = 'sealed' "
                                  "ORDER BY brand_id FOR UPDATE", (lead,)).fetchall()
            good = [o["brand_id"] for o in sealed if s.visible_to_person(o["amount_cents"], least)]
            conn.execute("UPDATE offers SET status = CASE WHEN brand_id = ANY(%s) THEN 'visible' ELSE 'below_minimum' END "
                         "WHERE lead_id = %s AND status = 'sealed'", (good, lead))
            for o in sealed:
                note(conn, lead, "open", f"{o['brand_id']}: ${o['amount_cents'] / 100:,.0f}",
                     "shown" if o["brand_id"] in good else "hidden, below minimum")
            if good:
                conn.execute("UPDATE deals SET stage = 'choice' WHERE lead_id = %s", (lead,))
                deals.wait(conn, lead, "choice")
            else:
                deals.close(conn, lead, "no_offer")
        return {} if good else {"outcome": f"closed: {deals.CLOSED['no_offer']}"}

    def draft_contract(st: State):
        lead, case = st["lead_id"], st["case"]
        with pool.connection() as conn:
            o = conn.execute("SELECT * FROM offers WHERE lead_id = %s AND status = 'chosen'", (lead,)).fetchone()
            name = f"{st['person']} (played by a stand-in: the real person has agreed to nothing)" if case.get("live") \
                else case["people"]["subject"]["name"]
            body = s.contract(name, brand_row(conn, o["brand_id"]), o["amount_cents"], o["terms"])
            conn.execute("INSERT INTO contracts (lead_id, brand_id, amount_cents, body, content_hash) VALUES (%s,%s,%s,%s,%s) "
                         "ON CONFLICT DO NOTHING", (lead, o["brand_id"], o["amount_cents"], body, s.content_hash(body)))
            conn.execute("UPDATE deals SET stage = 'contract' WHERE lead_id = %s", (lead,))
            deals.wait(conn, lead, "signature")
            note(conn, lead, "contract", "ready to read", f"{o['brand_id']}, ${o['amount_cents'] / 100:,.0f}")
        return {"best_brand": o["brand_id"]}

    def approve_contract(st: State):
        with pool.connection() as conn:
            c = conn.execute("SELECT * FROM contracts WHERE lead_id = %s", (st["lead_id"],)).fetchone()
            asked = [deals.typed(m["text"], 300) for m in conn.execute("SELECT data->>'text' AS text FROM deal_moves WHERE lead_id = %s "
                                                     "AND needs_person ORDER BY id", (st["lead_id"],))]
        first = "READ THESE MESSAGES FIRST: nobody has answered them\n" + "\n".join(f"  - {x}" for x in asked) + "\n\n" \
            if asked else ""
        return ask("contract", st, f"Sign for {c['brand_id']}? The creator's side has signed as \"{c['person_signed_as']}\"",
                   first + c["body"], c["content_hash"])

    def sign(st: State):
        """Both signatures must be under the very same text. The database refuses anything else."""
        with pool.connection() as conn:
            ok = conn.execute(
                "UPDATE contracts c SET brand_signed_at = coalesce(brand_signed_at, now()), status = 'signed' FROM approvals a "
                "WHERE c.lead_id = %s AND a.lead_id = c.lead_id AND a.kind = 'contract' AND a.approved AND a.content_hash = c.content_hash "
                "AND c.person_signed_at IS NOT NULL AND c.person_signed_hash = c.content_hash RETURNING c.lead_id",
                (st["lead_id"],)).fetchone()
            if ok:
                note(conn, st["lead_id"], "sign", "signed by both sides", "you signed for the brand")
        return {"outcome": "signed" if ok else "stopped at sign: the two signatures are not under the same text"}

    def finish(st: State):
        with pool.connection() as conn:
            conn.execute("UPDATE leads SET outcome = %s, waiting_for = NULL, due_at = NULL, late_at = NULL, updated_at = now() "
                         "WHERE id = %s", (st["outcome"], st["lead_id"]))
            conn.execute("UPDATE deals SET stage = CASE WHEN %s THEN 'signed' ELSE 'closed' END, closed_why = coalesce(closed_why, "
                         "CASE WHEN %s THEN NULL ELSE 'not_countersigned' END) WHERE lead_id = %s",
                         (st["outcome"] == "signed", st["outcome"] == "signed", st["lead_id"]))
            conn.execute("NOTIFY scored")

    def go(nxt: str):
        return lambda st: "finish" if st.get("outcome") else nxt

    g = StateGraph(State)
    for fn in (listen, cluster_and_score, take_story, screen, match_brand, pick_brand, identify, request_pages,
               wait_for_pages, find_people, look_for_contact, ask_contact, gather_facts, write_idea, check_idea, find_contact,
               write_drafts, approve_outreach, send, invite, wait_for_deal, collect_offer, start_window, tell_companies, open_offers,
               draft_contract, approve_contract, sign, finish):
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
    g.add_conditional_edges("find_people", go("look_for_contact"), ["look_for_contact", "finish"])

    def once_reachable(st: State) -> str:
        return "finish" if st.get("outcome") else "gather_facts" if st.get("reachable") else "ask_contact"
    g.add_conditional_edges("look_for_contact", once_reachable, ["gather_facts", "ask_contact", "finish"])
    g.add_conditional_edges("ask_contact", once_reachable, ["gather_facts", "ask_contact", "finish"])
    g.add_conditional_edges("gather_facts", go("write_idea"), ["write_idea", "finish"])
    g.add_conditional_edges("write_idea", go("check_idea"), ["check_idea", "finish"])
    g.add_conditional_edges(                                       # tries goes back to 0 once a draft is saved
        "check_idea", lambda st: "finish" if st.get("outcome") else "write_idea" if st["tries"] else "approve_outreach",
        ["write_idea", "approve_outreach", "finish"])
    g.add_edge("identify", "find_contact")
    g.add_conditional_edges("find_contact", go("write_drafts"), ["write_drafts", "finish"])
    g.add_edge("write_drafts", "approve_outreach")
    g.add_conditional_edges(
        "approve_outreach", lambda st: "finish" if st.get("outcome") else "write_idea" if st.get("asks") else "send",
        ["write_idea", "send", "finish"])
    g.add_conditional_edges("send", go("invite"), ["invite", "finish"])
    g.add_edge("invite", "wait_for_deal")
    g.add_conditional_edges("wait_for_deal", carry_on, ["collect_offer", "open_offers", "draft_contract", "approve_contract",
                                                        "wait_for_deal", "finish"])
    g.add_edge("collect_offer", "start_window")
    g.add_edge("start_window", "tell_companies")
    g.add_edge("tell_companies", "wait_for_deal")
    g.add_conditional_edges("open_offers", go("wait_for_deal"), ["wait_for_deal", "finish"])
    g.add_edge("draft_contract", "wait_for_deal")
    g.add_conditional_edges("approve_contract", go("sign"), ["sign", "finish"])
    g.add_edge("sign", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)
