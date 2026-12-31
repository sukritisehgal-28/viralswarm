"""Keeps HubSpot in step with the brand side: one record per company, and one deal per company and moment.

The database decides what HubSpot may see (the view `crm_out`, migration 007): nothing about a creator and no private limit.
Only rows that changed are sent, by a key of our own, so a repeat updates a record and never makes a second one.
"""

import time
from collections.abc import Callable, Iterator

import httpx
from psycopg_pool import ConnectionPool

API, VERSION, BATCH = "https://api.hubapi.com", "2026-09", 100      # HubSpot takes at most 100 records at once
PIPELINE = "Viral moments"
# Each stage and its chance of being won, which HubSpot uses for its forecast. 1 and 0 also close the deal.
STAGES = {"Told about it": "0.1", "Offer made": "0.4", "Chosen": "0.8", "Signed": "1.0", "Lost": "0.0"}
FIELDS = {
    "companies": ("companyinformation", {"swarm_id": "Swarm ID", "swarm_category": "Swarm category", "swarm_status": "Swarm status"}),
    "deals": ("dealinformation", {"swarm_id": "Swarm ID"}),
}


class Refused(Exception):
    """HubSpot said no, and asking again would not help."""


class HubSpot:
    def __init__(self, key: str, http: httpx.Client | None = None, pause: Callable[[float], None] = time.sleep):
        self.key, self.pause = key, pause
        # Redirects are refused, because one could carry the key to another address.
        self.http = http or httpx.Client(timeout=30, follow_redirects=False, trust_env=False)

    def call(self, method: str, path: str, body: dict | None = None, missing_is_fine: bool = False) -> dict | None:
        """One request. Waits and tries again when HubSpot is busy: its limit is 100 requests in 10 seconds."""
        for wait in (2, 10, None):
            r = self.http.request(method, API + path, json=body, headers={"Authorization": f"Bearer {self.key}"})
            if (r.status_code in (423, 429) or r.status_code >= 500) and wait:
                self.pause(wait)
                continue
            break
        if r.status_code == 404 and missing_is_fine:
            return None
        if r.is_error:                                             # its long message can repeat what was sent, so it is left out
            try:
                kind = str(r.json().get("category") or r.json().get("errorType") or "")[:60]
            except ValueError:
                kind = ""
            raise Refused(f"HubSpot answered {r.status_code} {kind} to {method} {path.split('?')[0]}")
        return r.json() if r.content else {}

    def prepare(self) -> tuple[str, dict[str, str]]:
        """Makes our fields and our pipeline the first time. Returns the pipeline and its stages by name."""
        for kind, (group, fields) in FIELDS.items():
            for name, label in fields.items():
                if self.call("GET", f"/crm/properties/{VERSION}/{kind}/{name}", missing_is_fine=True) is None:
                    self.call("POST", f"/crm/properties/{VERSION}/{kind}", {
                        "groupName": group, "name": name, "label": label, "type": "string", "fieldType": "text",
                        "hasUniqueValue": name == "swarm_id"})
        there = self.call("GET", f"/crm/pipelines/{VERSION}/deals")["results"]
        ours = next((p for p in there if p["label"] == PIPELINE), None) or self.call("POST", f"/crm/pipelines/{VERSION}/deals", {
            "label": PIPELINE, "displayOrder": len(there),
            "stages": [{"label": s, "displayOrder": i, "metadata": {"probability": p}} for i, (s, p) in enumerate(STAGES.items())]})
        stages = {s["label"]: s["id"] for s in ours["stages"]}
        if gone := STAGES.keys() - stages.keys():
            raise Refused(f"the pipeline '{PIPELINE}' in HubSpot has lost the stage: {', '.join(sorted(gone))}")
        return ours["id"], stages

    def upsert(self, kind: str, rows: list[dict]) -> dict[str, str]:
        """Creates or updates by our own ID. Returns HubSpot's ID for each of ours that it confirmed."""
        got = self.call("POST", f"/crm/objects/{VERSION}/{kind}/batch/upsert", {
            "inputs": [{"id": r["swarm_id"], "idProperty": "swarm_id", "properties": r["properties"]} for r in rows]})
        return {x["properties"]["swarm_id"]: x["id"] for x in got.get("results", []) if x.get("properties", {}).get("swarm_id")}

    def link(self, pairs: list[tuple[str, str]]) -> None:
        self.call("POST", f"/crm/associations/{VERSION}/deals/companies/batch/associate/default",
                  {"inputs": [{"from": {"id": deal}, "to": {"id": company}} for deal, company in pairs]})


def waiting(pool: ConnectionPool) -> int:
    """How many records HubSpot has not been told about."""
    with pool.connection() as conn:
        return conn.execute("SELECT count(*) AS n FROM crm_waiting").fetchone()["n"]


def in_batches(rows: list) -> Iterator[list]:
    return (rows[i:i + BATCH] for i in range(0, len(rows), BATCH))


def sync(pool: ConnectionPool, hub: HubSpot) -> dict[str, int]:
    """Sends what changed: companies first, then deals, then which deal belongs to which company."""
    done = {"companies": 0, "deals": 0, "links": 0, "refused": 0}
    with pool.connection() as lock:                                # two at once would do everything twice
        lock.autocommit = True
        if not lock.execute("SELECT pg_try_advisory_lock(727020) AS mine").fetchone()["mine"]:
            return done
        try:
            with pool.connection() as conn:
                rows = conn.execute("SELECT * FROM crm_waiting ORDER BY kind, swarm_id").fetchall()
            if rows:
                pipeline, stages = hub.prepare()
            for kind in ("companies", "deals"):
                for batch in in_batches([r for r in rows if r["kind"] == kind]):
                    for r in batch:
                        if kind == "deals":
                            r["properties"] |= {"pipeline": pipeline, "dealstage": stages[r["stage"]]}
                    ids = hub.upsert(kind, batch)
                    with pool.connection() as conn, conn.cursor() as cur:     # saved at once, so a later failure repeats little
                        cur.executemany(
                            "INSERT INTO crm_rows (kind, swarm_id, hash, hubspot_id) VALUES (%s,%s,%s,%s) ON CONFLICT (kind, swarm_id) "
                            "DO UPDATE SET hash = excluded.hash, hubspot_id = excluded.hubspot_id, sent_at = now()",
                            [(kind, r["swarm_id"], r["hash"], ids[r["swarm_id"]]) for r in batch if r["swarm_id"] in ids])
                    done[kind] += len(ids)
                    done["refused"] += len(batch) - len(ids)
            with pool.connection() as conn:
                todo = conn.execute(
                    "SELECT d.swarm_id, d.hubspot_id AS deal, c.hubspot_id AS company FROM crm_rows d JOIN crm_rows c ON c.kind = 'companies' "
                    "AND c.swarm_id = substr(d.swarm_id, strpos(d.swarm_id, '-') + 1) WHERE d.kind = 'deals' AND NOT d.linked").fetchall()
            for batch in in_batches(todo):
                hub.link([(r["deal"], r["company"]) for r in batch])
                with pool.connection() as conn:
                    conn.execute("UPDATE crm_rows SET linked = true WHERE kind = 'deals' AND swarm_id = ANY(%s)", ([r["swarm_id"] for r in batch],))
                done["links"] += len(batch)
        finally:
            lock.execute("SELECT pg_advisory_unlock(727020)")
            lock.autocommit = False
    return done


class Starter:
    """Runs inside the listener, which has no HubSpot key. It starts the container that has one, when there is news."""

    AGAIN = 1800                       # seconds until the same news is tried again, so a refused key costs little

    def __init__(self, pool: ConnectionPool, start: Callable[[], None]):
        self.pool, self.start, self.news, self.at = pool, start, "", 0.0

    def look(self) -> None:
        with self.pool.connection() as conn:
            news = conn.execute("SELECT md5(string_agg(kind || swarm_id || hash, ',' ORDER BY kind, swarm_id)) AS x FROM crm_waiting").fetchone()["x"]
        if news and (news != self.news or time.monotonic() - self.at > self.AGAIN):
            self.start()                                           # if this fails, the next look tries again
            self.news, self.at = news, time.monotonic()
