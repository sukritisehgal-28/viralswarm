"""HubSpot gets the brand side of every deal, once, and nothing about a creator."""

import json
import re

import httpx
import psycopg
import pytest
from conftest import one
from test_brandside import BID, desk, pitches, told  # noqa: F401  (fixtures)
from test_deals import site  # noqa: F401
from typer.testing import CliRunner

from viralswarm import crm
from viralswarm.db import grant_logins, make_pool


class FakeHubSpot:
    """Follows HubSpot's documentation for version 2026-09: what it knows, what it refuses and what it answers."""

    def __init__(self):
        self.fields = {k: {"name": False, "amount": False, "dealname": False, "pipeline": False, "dealstage": False,
                           "numberofemployees": False} for k in ("companies", "deals")}
        self.records, self.pipelines, self.links = {"companies": {}, "deals": {}}, [], set()
        self.requests, self.trouble, self.next_id = [], [], 100
        self.waits = []
        self.hub = crm.HubSpot("test-key", httpx.Client(transport=httpx.MockTransport(self.answer)), self.waits.append)

    def answer(self, req):
        self.requests.append(req)
        if self.trouble:
            return self.trouble.pop(0)
        body, path = json.loads(req.content or "null"), req.url.path
        if req.headers["authorization"] != "Bearer test-key" or req.url.host != "api.hubapi.com":
            return httpx.Response(401, json={"category": "INVALID_AUTHENTICATION"})
        if m := re.fullmatch(r"/crm/properties/2026-09/(\w+)(?:/(\w+))?", path):
            kind, name = m.groups()
            if req.method == "GET":
                return httpx.Response(200 if name in self.fields[kind] else 404, json={"name": name})
            assert {"groupName", "name", "label", "type", "fieldType"} <= body.keys()
            self.fields[kind][body["name"]] = body["hasUniqueValue"]
            return httpx.Response(201, json=body)
        if path == "/crm/pipelines/2026-09/deals":
            if req.method == "GET":
                return httpx.Response(200, json={"results": self.pipelines})
            made = body | {"id": "p1", "stages": [s | {"id": f"stage-{i}"} for i, s in enumerate(body["stages"])]}
            self.pipelines.append(made)
            return httpx.Response(201, json=made)
        if m := re.fullmatch(r"/crm/objects/2026-09/(\w+)/batch/upsert", path):
            kind, results = m[1], []
            if len(body["inputs"]) > 100:
                return httpx.Response(400, json={"category": "VALIDATION_ERROR"})
            for x in body["inputs"]:
                if not self.fields[kind].get(x["idProperty"]) or x["properties"].keys() - self.fields[kind].keys():
                    return httpx.Response(400, json={"category": "VALIDATION_ERROR", "message": f"no such property {x}"})
                new = x["id"] not in self.records[kind]
                r = self.records[kind].setdefault(x["id"], {"id": str(self.next_id)})
                self.next_id += new
                r.update(x["properties"])
                results.append({"id": r["id"], "new": new, "properties": x["properties"]})
            return httpx.Response(200, json={"status": "COMPLETE", "results": results})
        if path == "/crm/associations/2026-09/deals/companies/batch/associate/default":
            self.links |= {(x["from"]["id"], x["to"]["id"]) for x in body["inputs"]}
            return httpx.Response(200, json={"status": "COMPLETE", "results": []})
        return httpx.Response(404, json={"category": "OBJECT_NOT_FOUND"})

    def stage(self, deal):
        return next(s["label"] for s in self.pipelines[0]["stages"] if s["id"] == self.records["deals"][deal]["dealstage"])


@pytest.fixture
def hubspot():
    return FakeHubSpot()


def test_companies_deals_and_their_links_arrive(told, pool, hubspot):  # noqa: F811
    done = crm.sync(pool, hubspot.hub)
    assert done == {"companies": 19, "deals": 5, "links": 5, "refused": 0}      # 3 brands and 16 companies; 2 bids and 3 messages
    deal = hubspot.records["deals"][f"{told.lead}-{told.first}"]
    assert hubspot.stage(f"{told.lead}-{told.first}") == "Told about it" and "(demo)" in deal["dealname"] and "amount" not in deal
    assert (deal["id"], hubspot.records["companies"][told.first]["id"]) in hubspot.links
    assert hubspot.stage(f"{told.lead}-company-a") == "Offer made"
    assert hubspot.records["companies"][told.first]["swarm_status"] == "contacted"


def test_nothing_changed_means_nothing_is_sent(told, pool, hubspot):  # noqa: F811
    crm.sync(pool, hubspot.hub)
    before = len(hubspot.requests)
    assert crm.waiting(pool) == 0 and sum(crm.sync(pool, hubspot.hub).values()) == 0 and len(hubspot.requests) == before


def test_a_deal_moves_through_the_stages_and_is_never_doubled(told, pool, hubspot):  # noqa: F811
    deal = f"{told.lead}-{told.first}"
    crm.sync(pool, hubspot.hub)
    told.press("bid", told.first, **BID)
    assert crm.waiting(pool) == 2                                    # the company signed up, and its deal has an amount
    crm.sync(pool, hubspot.hub)
    assert hubspot.stage(deal) == "Offer made" and hubspot.records["deals"][deal]["amount"] == "4000"
    told.time_passes(25)
    told.press("choose", brand=told.first)
    crm.sync(pool, hubspot.hub)
    assert hubspot.stage(deal) == "Chosen" and hubspot.stage(f"{told.lead}-company-a") == "Lost"
    told.sql("UPDATE leads SET outcome = 'signed'")
    crm.sync(pool, hubspot.hub)
    assert hubspot.stage(deal) == "Signed" and len(hubspot.records["deals"]) == 5 and len(hubspot.pipelines) == 1


def test_hubspot_learns_nothing_about_the_creator_or_a_private_limit(told, pool, hubspot):  # noqa: F811
    told.press("bid", told.first, **BID | {"most": 6789})
    told.sql("UPDATE deals SET min_price_cents = 251300")
    told.time_passes(25)
    crm.sync(pool, hubspot.hub)
    sent = " ".join(r.content.decode() for r in hubspot.requests).lower()
    for private in ("demo creator", "demure", "6789", "2513", "5000.00", "500000", ".invalid", "minimum", "head of", "manager"):
        assert private not in sent, private


def test_an_offer_under_the_minimum_is_just_lost(told, pool, hubspot):  # noqa: F811
    told.press("bid", told.first, **BID | {"dollars": 100})
    told.time_passes(25)
    assert one(pool, "SELECT status FROM offers WHERE brand_id = %s", told.first)["status"] == "below_minimum"
    crm.sync(pool, hubspot.hub)
    assert hubspot.stage(f"{told.lead}-{told.first}") == "Lost"


def test_a_company_that_opted_out_is_marked_so_nobody_calls_it(told, pool, hubspot):  # noqa: F811
    told.press("never", told.first)
    crm.sync(pool, hubspot.hub)
    assert hubspot.records["companies"][told.first]["swarm_status"] == "do not contact"


def test_it_waits_when_hubspot_is_busy(told, pool, hubspot):  # noqa: F811
    hubspot.trouble = [httpx.Response(429, json={"errorType": "RATE_LIMIT"}), httpx.Response(502)]
    assert crm.sync(pool, hubspot.hub)["deals"] == 5 and hubspot.waits == [2, 10]


def test_a_failure_halfway_loses_nothing_and_repeats_little(told, pool, hubspot):  # noqa: F811
    inner = hubspot.hub.link
    hubspot.hub.link = lambda pairs: (_ for _ in ()).throw(crm.Refused("no"))
    with pytest.raises(crm.Refused):
        crm.sync(pool, hubspot.hub)
    hubspot.hub.link = inner
    assert crm.waiting(pool) == 0
    assert crm.sync(pool, hubspot.hub) == {"companies": 0, "deals": 0, "links": 5, "refused": 0} and len(hubspot.links) == 5


def test_a_refused_key_says_so_without_repeating_it(told, pool, hubspot):  # noqa: F811
    hubspot.hub.key = "wrong-secret"
    with pytest.raises(crm.Refused) as e:
        crm.sync(pool, hubspot.hub)
    assert "401 INVALID_AUTHENTICATION" in str(e.value) and "wrong-secret" not in str(e.value)
    assert crm.waiting(pool) == 24


def test_a_stage_someone_deleted_in_hubspot_is_named(told, pool, hubspot):  # noqa: F811
    crm.sync(pool, hubspot.hub)
    hubspot.pipelines[0]["stages"].pop()
    told.press("not_now", told.first)
    with pytest.raises(crm.Refused, match="lost the stage: Lost"):
        crm.sync(pool, hubspot.hub)


def test_the_container_with_the_key_can_read_no_table_of_ours(told, cfg, hubspot):  # noqa: F811
    with psycopg.connect(cfg.database_url, autocommit=True) as c:
        c.execute("DROP ROLE IF EXISTS crm_test")
        c.execute("CREATE ROLE crm_test LOGIN PASSWORD 'test'")
    grant_logins(cfg.database_url, "", "", "", "crm_test")
    url = psycopg.conninfo.make_conninfo(cfg.database_url, user="crm_test", password="test")
    with make_pool(url, size=2) as limited:
        assert crm.sync(limited, hubspot.hub)["deals"] == 5
        for table in ("leads", "deals", "contacts", "prospects", "pitches", "brands", "offers", "crm_out"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), limited.connection() as c:
                c.execute(f"SELECT * FROM {table}")
    with psycopg.connect(cfg.database_url, autocommit=True) as c:
        c.execute("DROP OWNED BY crm_test")
        c.execute("DROP ROLE crm_test")


def test_the_command_needs_a_key(monkeypatch):
    from viralswarm.cli import app
    monkeypatch.delenv("HUBSPOT_KEY", raising=False)
    r = CliRunner().invoke(app, ["crm"])
    assert r.exit_code == 1 and "scripts/key.sh hubspot" in r.output


def test_a_container_starts_only_when_something_changed(pool, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(crm.time, "monotonic", lambda: clock[0])
    started = []
    look = crm.Starter(pool, lambda: started.append(clock[0])).look
    look()
    look()                                                           # still waiting for the first container: not started twice
    assert started == [1000.0]
    clock[0] += 60
    with pool.connection() as c:
        c.execute("UPDATE prospects SET name = 'Another name' WHERE id = 'pawsome'")
    look()
    assert started == [1000.0, 1060.0]
    clock[0] += crm.Starter.AGAIN + 1                                # nothing got through, so it is tried again later
    look()
    assert len(started) == 3
