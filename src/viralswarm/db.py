from collections.abc import Callable
from importlib import resources
from urllib.parse import urlsplit

import httpx
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def migrate(url: str) -> list[str]:
    """Apply any new .sql files in order. Safe to run at the same time from two places."""
    done = []
    with psycopg.connect(url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(727001)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        have = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        files = sorted(
            (f for f in resources.files("viralswarm.migrations").iterdir() if f.name.endswith(".sql")),
            key=lambda f: f.name,
        )
        for f in files:
            if f.name not in have:
                conn.execute(f.read_text())
                conn.execute("INSERT INTO schema_migrations VALUES (%s)", (f.name,))
                done.append(f.name)
    return done


def google_token() -> str:
    """A pass for Google's own services, as this container's identity. Google renews it every hour, so there is no key."""
    return httpx.get("http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                     headers={"Metadata-Flavor": "Google"}, timeout=10).raise_for_status().json()["access_token"]


def address(url: str) -> Callable[[], str]:
    """How to reach the database. An address with no password on Google signs in as the container's own identity,
    with a pass that Google renews every hour. There is then no password to store, or to steal."""
    u = urlsplit(url)
    if u.password or "/cloudsql/" not in url:
        return lambda: url

    return lambda: psycopg.conninfo.make_conninfo(url, password=google_token())


def grant_logins(url: str, dashboard: str, fetcher: str, deal: str = "", crm: str = "") -> None:
    """Puts the limited logins into the groups that the migrations made. Does nothing when they aren't set."""
    with psycopg.connect(url) as conn:
        for group, login in (("dashboard_reader", dashboard), ("page_fetcher", fetcher), ("deal_page", deal), ("crm_sync", crm)):
            if login:
                conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(login)))


def make_pool(url: str, size: int = 8) -> ConnectionPool:
    return ConnectionPool(url, min_size=1, max_size=size, kwargs={"row_factory": dict_row}, open=True)
