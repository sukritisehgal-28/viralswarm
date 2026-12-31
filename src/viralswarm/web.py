"""Read-only API for the dashboard. Pushes a new snapshot over WebSocket each time scoring finishes."""

import asyncio
import contextlib
import json
import logging
import os
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psycopg
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import WebSettings
from .db import address

log = logging.getLogger("web")
REPLAYS = resources.files("viralswarm.data").joinpath("replays")
READ_ONLY = "-c default_transaction_read_only=on -c statement_timeout=15000"

STORIES = """
SELECT s.id, s.title, s.first_seen, s.alarm_at, s.passed_at, s.voices, s.people, s.recent, s.usual, s.score,
       s.spreading, s.links, s.last_seen,
       (SELECT coalesce(json_agg(json_build_array(p.at, p.score, p.voices) ORDER BY p.at), '[]')
        FROM story_points p WHERE p.story_id = s.id AND p.at > now() - interval '24 hours') AS points
FROM stories s WHERE s.last_seen > now() - interval '24 hours'
ORDER BY (s.last_seen = (SELECT max(last_seen) FROM stories)) DESC, s.passed_at IS NOT NULL DESC,
         s.alarm_at IS NOT NULL DESC, s.score DESC LIMIT 30
"""
VIDEOS = "SELECT * FROM dashboard_videos"
TOTALS = "SELECT * FROM dashboard_totals"
LEADS = "SELECT * FROM dashboard_leads"


class Hub:
    """One database listener feeds every open browser."""

    def __init__(self, url: str):
        self.address = address(url)
        self.pool = AsyncConnectionPool(self.fresh_address, min_size=0, max_size=3, open=False,
                                        kwargs={"row_factory": dict_row, "options": READ_ONLY})
        self.clients: set[WebSocket] = set()
        self.latest: str | None = None
        self.built_at = 0.0
        self.lock = asyncio.Lock()
        self.check_every = float(os.environ.get("CHECK_EVERY_S", "20"))

    async def fresh_address(self) -> str:
        return await asyncio.to_thread(self.address)

    async def snapshot(self, max_age: float = 20) -> str:
        async with self.lock:          # many browsers opening at once cause one set of queries
            now = asyncio.get_running_loop().time()
            if self.latest is None or now - self.built_at > max_age:
                async with self.pool.connection() as conn:
                    async def rows(sql):
                        return await (await conn.execute(sql)).fetchall()
                    data = {"type": "snapshot", "stories": await rows(STORIES), "videos": await rows(VIDEOS),
                            "totals": (await rows(TOTALS))[0], "leads": await rows(LEADS),
                            "alerts": await rows("SELECT * FROM dashboard_alerts"),
                            "stopped": next(iter(await rows("SELECT * FROM dashboard_stopped")), None),
                            "run": next(iter(await rows("SELECT * FROM score_runs ORDER BY at DESC LIMIT 1")), None),
                            "sources": await rows("SELECT source, updated_at FROM listener_state ORDER BY source")}
                self.latest = json.dumps(data, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else float(o))
                self.built_at = now
            return self.latest

    async def broadcast(self) -> None:
        if not self.clients:
            return
        text = await self.snapshot(max_age=0)
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_text(text), 5)
            except (WebSocketDisconnect, RuntimeError, OSError):     # that browser has gone; carry on with the others
                self.clients.discard(ws)

    async def follow(self) -> None:
        """Waits for the scorer's signal. Also looks every few seconds, in case the connection died while asleep."""
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(await self.fresh_address(), autocommit=True) as conn:
                    await conn.execute("LISTEN scored")
                    sent = None
                    while True:
                        told = [n async for n in conn.notifies(timeout=self.check_every, stop_after=1)]
                        if not self.clients:
                            continue
                        async with asyncio.timeout(10):
                            newest = (await (await conn.execute("SELECT max(at) FROM score_runs")).fetchone())[0]
                        if told or newest != sent:
                            await self.broadcast()
                            sent = newest
            except (psycopg.Error, OSError, httpx.HTTPError) as e:
                log.warning("lost the database listener (%s), reconnecting", type(e).__name__)
            await asyncio.sleep(3)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.hub = hub = Hub(WebSettings().database_url)
    async with hub.pool:
        task = asyncio.create_task(hub.follow())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Viral swarm", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def headers(request, call_next):
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self' ws: wss:; img-src 'self' data:; frame-ancestors 'none'")
    return r


@app.get("/api/live")
async def live() -> Response:
    return Response(await app.state.hub.snapshot(), media_type="application/json")


@app.get("/api/replays")
def replays() -> Response:
    return Response(REPLAYS.joinpath("index.json").read_text(), media_type="application/json")


@app.get("/api/replays/{name}")
def replay(name: str) -> Response:
    if name not in {f.name.removesuffix(".json") for f in REPLAYS.iterdir()} - {"index"}:
        raise HTTPException(404)
    return Response(REPLAYS.joinpath(f"{name}.json").read_text(), media_type="application/json")


@app.websocket("/ws")
async def ws(sock: WebSocket) -> None:
    # Other websites may not read this through a visitor's browser. Localhost is `gcloud run services proxy`.
    origin = urlsplit(sock.headers.get("origin") or "")
    if origin.netloc != sock.headers.get("host") and origin.hostname not in ("localhost", "127.0.0.1"):
        await sock.close(1008)
        return
    hub: Hub = app.state.hub
    await sock.accept()
    try:
        await sock.send_text(await hub.snapshot())
        hub.clients.add(sock)
        while True:
            await sock.receive_text()             # nothing is expected; this notices when the browser leaves
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(sock)


if (site := Path(os.environ.get("WEB_DIR", "web/out"))).is_dir():
    app.mount("/", StaticFiles(directory=site, html=True), name="site")
