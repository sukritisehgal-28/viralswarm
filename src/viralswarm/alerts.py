"""Notices what needs a person, and says so once.

Runs inside the always-on listener. Each look writes at most one line to Google's log, and an alert rule there passes it
on (infra/alerts.tf). A process that has died can't say so itself, so a second rule there watches for silence.
"""

import json

from psycopg_pool import ConnectionPool

from .config import Settings

# Lead numbers only: no name, address, headline or message ever goes into an alert.
PROBLEMS = """
SELECT 'quiet ' || source AS key, 'quiet recorder' AS kind,
       format('No new data from %%s since %%s UTC.', source, to_char(updated_at AT TIME ZONE 'UTC', 'HH24:MI')) AS detail
  FROM listener_state WHERE updated_at < now() - CASE source WHEN 'gdelt' THEN interval '60 minutes' ELSE interval '25 minutes' END
UNION ALL
SELECT 'gap ' || id, 'recording gap', format('%%s could not be recorded for %%s minutes.', source,
       ceil(extract(epoch FROM gap_to - gap_from) / 60)) FROM listener_gaps WHERE gap_to > now() - interval '2 hours'
UNION ALL
SELECT format('lead %%s %%s', id, waiting_for), 'waiting for you', format('Lead %%s needs %%s.', id, CASE waiting_for
       WHEN 'contact' THEN 'a business contact' WHEN 'outreach' THEN 'your yes or no to a message' ELSE 'your yes or no to a contract' END)
  FROM leads WHERE outcome IS NULL AND waiting_for IN ('contact', 'outreach', 'contract')
UNION ALL
SELECT 'companies ' || p.lead_id, 'waiting for you', format('Lead %%s: %%s companies could be told that its creator is open to offers. Read the texts with: companies %%s',
       p.lead_id, count(*), p.lead_id) FROM pitches p JOIN deals d USING (lead_id) JOIN leads l ON l.id = p.lead_id
  WHERE p.status = 'draft' AND d.stage = 'offers' AND l.outcome IS NULL GROUP BY p.lead_id
UNION ALL
SELECT format('lead %%s late', id), 'late', format('Lead %%s has waited too long for you. It closes itself at %%s UTC.', id,
       to_char(due_at AT TIME ZONE 'UTC', 'DD Mon HH24:MI')) FROM leads WHERE outcome IS NULL AND late_at IS NOT NULL
UNION ALL
SELECT 'question ' || id, 'question', format('Lead %%s: someone wrote a message that needs a person.', lead_id)
  FROM deal_moves WHERE needs_person
UNION ALL
SELECT 'failed ' || id, 'failed lead', format('Lead %%s failed %%s times and was put aside. Try again with: retry %%s', id, attempts, id)
  FROM leads WHERE outcome LIKE 'held for a person: failed%%'
UNION ALL
SELECT 'spending', 'spending', format('AI spending in the last 24 hours is $%%s of $%%s.', round(sum(cost_usd), 2), %(cap)s::numeric(9, 2))
  FROM llm_calls WHERE at > now() - interval '24 hours' HAVING sum(cost_usd) >= 0.8 * %(cap)s
UNION ALL
SELECT 'events', 'events stuck', format('%%s events have not reached the warehouse.', count(*))
  FROM events WHERE sent_at IS NULL HAVING %(sends)s AND min(saved_at) < now() - interval '15 minutes'
"""


def look(pool: ConnectionPool, cfg: Settings) -> list[str]:
    """Opens an alert for each new problem and closes the ones that are solved. Returns what is new."""
    with pool.connection() as conn:
        now = conn.execute(PROBLEMS, {"cap": cfg.day_cap_usd, "sends": bool(cfg.events_topic)}).fetchall()
        with conn.cursor() as cur:
            new = []
            for p in now:
                cur.execute("INSERT INTO alerts (key, kind, detail) VALUES (%(key)s, %(kind)s, %(detail)s) "
                            "ON CONFLICT (key) WHERE closed_at IS NULL DO NOTHING RETURNING detail", p)
                new += [r["detail"] for r in cur]
        solved = conn.execute("UPDATE alerts SET closed_at = now() WHERE closed_at IS NULL AND key <> ALL(%s)",
                              ([p["key"] for p in now],)).rowcount
        if new or solved:
            conn.execute("NOTIFY scored")                          # open dashboards show it at once
    if new:                                                        # one line, however many there are
        print(json.dumps({"severity": "WARNING", "alert": len(new), "message": " ".join(new)}), flush=True)
    return new
