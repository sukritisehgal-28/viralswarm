"""Finds more brands for a moment: companies that have not signed up are told about it, reminded once, and can bid at once.

It starts only when the creator has said yes, and never says who they are or which clip it is. Code picks the companies and
fills in fixed texts, so it costs no tokens. A person approves the exact texts, and every one goes to the test inbox.
"""

import logging

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import deals
from .config import Settings
from .outreach import short_name
from .stages import PRIVATE_LINK, Decision, content_hash

log = logging.getLogger("brandside")

MOST = 3                                # companies per moment
REST_DAYS = 7                           # no company hears from us twice within this time
REMIND_HOURS = 8                        # one reminder, and only while offers are still open
MIN_STAFF = 50                          # smaller companies rarely have money for a paid video
NEVER = ("alcohol", "gambling", "tobacco", "politics", "weapons")
OPEN = ("draft", "approved", "sent", "reminded")

# The same company was written to lately. The demo clock shortens this as it does every other wait.
RESTING = ("EXISTS (SELECT 1 FROM pitches q JOIN leads ql ON ql.id = q.lead_id WHERE q.prospect_id = {who} AND q.lead_id <> l.id "
           f"AND q.sent_at > now() - interval '{REST_DAYS} days' / ql.speed)")


def suits(company: dict, country: str, fit: float, min_fit: float) -> Decision:
    """The ideal customer, as rules. Any "no" is final."""
    if "US" not in company["countries"]:
        return Decision(ok=False, rule="not in the US: a person must review the local rules on cold messages first")
    if country not in (*company["countries"], "unknown"):
        return Decision(ok=False, rule=f"does not operate in {country}")
    if company["category"] in NEVER:
        return Decision(ok=False, rule=f"we never work with: {company['category']}")
    if company["staff"] < MIN_STAFF:
        return Decision(ok=False, rule=f"{company['staff']} staff, need {MIN_STAFF}")
    if fit < min_fit:
        return Decision(ok=False, rule=f"fit {fit} is below {min_fit}")
    return Decision(ok=True, rule="fits")


def listed(words: list[str]) -> str:
    return f"{', '.join(words[:-1])} and {words[-1]}" if len(words) > 1 else "".join(words)


def letter(company: dict, topics: list[str], why: str) -> tuple[str, str, str]:
    """The message and its one reminder. Nothing in them could tell a company who the creator is."""
    name, about = short_name(company), listed(topics) or "everyday life"
    links = (f"See it, make an offer or say no here: {PRIVATE_LINK}\n\n"
             "Don't want to hear from us again? Press \"Never write to us\" on that page.\n\n"
             "[TEST: this company is made up. This message goes to a test inbox and to nobody else.]")
    first = (
        f"Hi {company['contact']['role']} at {name},\n\n"
        f"A clip about {about} is spreading right now, and the person behind it has agreed to hear paid offers for one short "
        f"video. It could suit {name}: {why}.\n\n"
        "How it works: every brand sends one sealed offer, and the creator picks one or none. They are 18 or over, they keep the "
        "last word on the idea, and there is no exclusivity. You learn who it is once you have made an offer.\n\n"
        f"Offers close within a day of this message. The page shows the exact time.\n\n{links}")
    again = (f"Hi {company['contact']['role']} at {name},\n\nOffers for the clip about {about} close soon. "
             f"This is our only reminder.\n\n{links}")
    return f"A creator is open to offers today, and {name} could fit", first, again


def draft(conn, cfg: Settings, lead: int, moment: dict, fits: dict[str, tuple[float, str]], min_fit: float) -> int:
    """Writes messages for the companies that fit best. Safe to repeat. `fits` has a number and a reason for each company."""
    rows = conn.execute("SELECT p.* FROM prospects p, leads l WHERE l.id = %s AND p.status = 'new' AND NOT "
                        + RESTING.format(who="p.id") + " ORDER BY p.id", (lead,)).fetchall()
    good = [r for r in rows if r["id"] in fits and suits(r["profile"], moment["country"], fits[r["id"]][0], min_fit).ok
            and not deals.is_blocked(conn, cfg, r["address"])]
    good = sorted(good, key=lambda r: (-fits[r["id"]][0], r["id"]))[:MOST]
    for r in good:
        fit, why = fits[r["id"]]
        subject, body, again = letter(r["profile"], moment["tags"], why)
        conn.execute("INSERT INTO pitches (lead_id, prospect_id, fit, why, subject, body, reminder, content_hash) "
                     "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                     (lead, r["id"], fit, why, subject, body, again, content_hash(r["address"], subject, body, again)))
    say(conn, lead, f"{len(good)} of {len(rows)} companies fit", ", ".join(r["id"] for r in good))
    return len(good)


def say(conn, lead: int, decision: str, detail: str = "") -> None:
    """In the audit log only. The lead itself is at another stage, and that must not change."""
    conn.execute("INSERT INTO audit_log (lead_id, stage, decision, detail) VALUES (%s,'companies',%s,%s)", (lead, decision, detail))


def decide(conn, lead: int, by: str, yes: bool) -> int:
    """One answer for all the texts of a lead, exactly as they stand. Returns how many it covers."""
    rows = conn.execute("SELECT p.id, p.content_hash FROM pitches p JOIN deals d USING (lead_id) WHERE p.lead_id = %s "
                        "AND p.status = 'draft' AND d.stage = 'offers' ORDER BY p.id FOR UPDATE OF p", (lead,)).fetchall()
    if rows:
        conn.execute("INSERT INTO approvals (lead_id, kind, content_hash, approved, approver) VALUES (%s,'companies',%s,%s,%s) "
                     "ON CONFLICT (lead_id, kind) DO NOTHING", (lead, content_hash(*(r["content_hash"] for r in rows)), yes, by))
        conn.execute("UPDATE pitches SET status = %s, approved_hash = CASE WHEN %s THEN content_hash END WHERE id = ANY(%s)",
                     ("approved" if yes else "cancelled", yes, [r["id"] for r in rows]))
        say(conn, lead, "messages approved" if yes else "messages refused", f"{len(rows)} by {by}")
        conn.execute("NOTIFY scored")
    return len(rows)


DUE = f"""
SELECT p.* FROM pitches p JOIN deals d ON d.lead_id = p.lead_id JOIN leads l ON l.id = p.lead_id
WHERE d.stage = 'offers' AND l.outcome IS NULL AND l.due_at > now()
  AND (p.status = 'approved' OR (p.status = 'sent' AND p.sent_at + {REMIND_HOURS} * interval '1 hour' / l.speed < now()))
ORDER BY p.id FOR UPDATE OF p SKIP LOCKED
"""


def work(pool: ConnectionPool, cfg: Settings) -> int:
    """Sends what is due and closes what is over. Each message and its record are one transaction, so none goes out twice."""
    with pool.connection() as conn:
        if deals.is_stopped(conn):
            return 0
        conn.execute("UPDATE pitches p SET status = CASE WHEN p.sent_at IS NULL THEN 'cancelled' ELSE 'no_answer' END "
                     "FROM deals d JOIN leads l ON l.id = d.lead_id WHERE d.lead_id = p.lead_id AND p.status = ANY(%s) "
                     "AND (d.stage NOT IN ('joined', 'offers') OR l.outcome IS NOT NULL)", (list(OPEN),))
        due = conn.execute(DUE).fetchall()
        for p in due:                                              # one by one: the message before may be to the same company
            to = conn.execute("SELECT address FROM prospects WHERE id = %s FOR UPDATE", (p["prospect_id"],)).fetchone()["address"]
            resting = conn.execute(f"SELECT {RESTING.format(who='%s')} AS yes FROM leads l WHERE l.id = %s",
                                   (p["prospect_id"], p["lead_id"])).fetchone()["yes"]
            same = content_hash(to, p["subject"], p["body"], p["reminder"]) == p["approved_hash"]
            first = p["status"] == "approved"
            if not same or (first and resting) or deals.is_blocked(conn, cfg, to):
                conn.execute("UPDATE pitches SET status = 'cancelled' WHERE id = %s", (p["id"],))
                say(conn, p["lead_id"], f"{p['prospect_id']}: not sent",
                    "the text is not the approved one" if not same else "they heard from us lately, or asked us not to write")
                continue
            if first:
                deals.give_pass(conn, cfg, p["lead_id"], p["prospect_id"])
            conn.execute(f"UPDATE pitches SET status = %s, {'sent_at' if first else 'reminded_at'} = now() WHERE id = %s",
                         ("sent" if first else "reminded", p["id"]))
            say(conn, p["lead_id"], f"{p['prospect_id']}: {'message' if first else 'reminder'} put in the test inbox",
                "nothing left the system")
        if due:
            conn.execute("NOTIFY scored")
    return len(due)


# ---------- What a company's buttons do ----------

def company_move(conn, cfg: Settings, d: dict, company: str, kind: str, data: dict) -> str:
    """`d` is the deal. A company's first offer signs it up, and from then on it is a brand like any other."""
    lead = d["lead_id"]
    if kind == "never":                                            # always works, also when the deal is over
        r = conn.execute("SELECT address FROM prospects WHERE id = %s FOR UPDATE", (company,)).fetchone()
        for h in deals.block_hashes(cfg, r["address"]):
            conn.execute("INSERT INTO do_not_contact VALUES (%s) ON CONFLICT DO NOTHING", (h,))
        conn.execute("UPDATE prospects SET status = 'left', address = '' WHERE id = %s", (company,))
        conn.execute("UPDATE pitches SET status = 'left', answered_at = now(), subject = '', body = '', reminder = '' "
                     "WHERE prospect_id = %s AND (lead_id = %s OR status = ANY(%s))", (company, lead, list(OPEN)))
        say(conn, lead, f"{company}: never write again")
        return "Done. We won't write to you again."
    p = conn.execute("SELECT * FROM pitches WHERE lead_id = %s AND prospect_id = %s FOR UPDATE", (lead, company)).fetchone()
    if d["stage"] != "offers" or p["status"] not in ("sent", "reminded"):
        return "Offers are closed."
    if kind == "not_now":
        conn.execute("UPDATE pitches SET status = 'declined', answered_at = now() WHERE id = %s", (p["id"],))
        say(conn, lead, f"{company}: not this time")
        return ""
    amount, most = deals.dollars(data.get("dollars")), deals.dollars(data.get("most"))
    if data.get("may_sign") is not True:
        return "Tick the box to say that you may make this offer for your company."
    if amount is None or most is None:
        return "Both amounts must be a whole number of dollars."
    if amount > most:
        return "Your offer is above the most you said you would pay."
    r = conn.execute("UPDATE prospects SET status = 'joined' WHERE id = %s RETURNING name, profile", (company,)).fetchone()
    profile = {k: r["profile"][k] for k in ("id", "name", "category", "countries", "interests", "about", "staff")} | {
        "banned_topics": ["politics"], "cpm_cents": 4000, "max_offer_cents": most, "usage_months": 3}
    conn.execute("INSERT INTO brands VALUES (%s,%s,%s) ON CONFLICT (id) DO UPDATE SET profile = excluded.profile",
                 (company, r["name"], Jsonb(profile)))
    conn.execute("INSERT INTO matches VALUES (%s,%s,true,'signed up from a message',%s) ON CONFLICT (lead_id, brand_id) DO NOTHING",
                 (lead, company, p["fit"]))
    conn.execute("INSERT INTO offers VALUES (%s,%s,%s,%s,'sealed')", (lead, company, amount, Jsonb(
        {"usage_months": 3, "exclusive": False, "publish_days": 7, "idea": None})))
    conn.execute("UPDATE pitches SET status = 'joined', answered_at = now() WHERE id = %s", (p["id"],))
    deals.note(conn, lead, "offer", f"{company}: signed up with a sealed offer")
    return "Your offer is in. It stays sealed until the deadline."


# ---------- A stand-in for demos ----------

def play(pool: ConnectionPool, graph, cfg: Settings, lead: int) -> None:
    """Approves the messages, and the company that fits best signs up. It presses the same button as the page does."""
    with pool.connection() as conn:
        decide(conn, lead, "auto (demo)", True)
    work(pool, cfg)
    with pool.connection() as conn:
        best = conn.execute("SELECT prospect_id AS id FROM pitches WHERE lead_id = %s AND status = 'sent' ORDER BY fit DESC, id LIMIT 1",
                            (lead,)).fetchone()
        if best:
            conn.execute("SELECT deal_move(%s,'bid',%s)", (deals.secret(cfg, lead, best["id"]),
                                                          Jsonb({"dollars": 3000, "most": 4000, "may_sign": True})))
    deals.step(pool, graph, cfg, lead, patient=True)
