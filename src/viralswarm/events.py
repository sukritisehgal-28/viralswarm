"""Sends what happened to Google Pub/Sub, which writes it to the data warehouse in BigQuery.

The database itself writes each event, in the same transaction as the change (migration 006). An event stays here until
Google has confirmed it, so one can arrive twice but never go missing. The warehouse keeps one copy of each number.
"""

import base64
import json
from collections.abc import Callable

import httpx
from psycopg_pool import ConnectionPool

from .db import google_token

BATCH = 500


def send(pool: ConnectionPool, publish: Callable[[list[dict]], None]) -> int:
    """Sends everything that is waiting, oldest first. Two senders at once never take the same events."""
    total = 0
    while True:
        with pool.connection() as conn:                            # not marked as sent unless Google said yes
            rows = conn.execute("SELECT id, at, kind, lead_id, data FROM events WHERE sent_at IS NULL ORDER BY id LIMIT %s "
                                "FOR UPDATE SKIP LOCKED", (BATCH,)).fetchall()
            if rows:
                publish([r | {"at": r["at"].isoformat()} for r in rows])
                conn.execute("UPDATE events SET sent_at = now() WHERE id = ANY(%s)", ([r["id"] for r in rows],))
        total += len(rows)
        if len(rows) < BATCH:
            return total


def to_pubsub(topic: str, http: httpx.Client | None = None, token: Callable[[], str] = google_token) -> Callable[[list[dict]], None]:
    http = http or httpx.Client(timeout=20)

    def publish(events: list[dict]) -> None:
        r = http.post(f"https://pubsub.googleapis.com/v1/{topic}:publish", headers={"Authorization": f"Bearer {token()}"},
                      json={"messages": [{"data": base64.b64encode(json.dumps(e).encode()).decode()} for e in events]})
        if r.is_error:
            raise RuntimeError(f"Pub/Sub refused the events: {r.status_code} {r.text[:300]}")
        if len(r.json().get("messageIds", [])) != len(events):
            raise RuntimeError("Pub/Sub did not confirm every event")
    return publish


def send_again(pool: ConnectionPool, hours: int) -> int:
    """Marks recent events as unsent, for example after the warehouse was emptied. Repeats do no harm there."""
    with pool.connection() as conn:
        return conn.execute("UPDATE events SET sent_at = NULL WHERE sent_at > now() - %s * interval '1 hour'", (hours,)).rowcount
