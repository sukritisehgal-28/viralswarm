"""The private page for a creator or a brand. A service of its own, apart from the dashboard.

Its database login can call two functions and read no table: one shows a single side of a single deal, the other records
which button was pressed. It holds no key and decides nothing, so breaking into it would give away no other deal.
"""

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from .config import WebSettings
from .db import address
from .web import headers

MOST_BYTES = 8_000


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Opened on the first request, so the page starts fast and holds no connection while nobody is there.
    with ConnectionPool(address(WebSettings().database_url), min_size=0, max_size=4, open=True,
                        kwargs={"options": "-c statement_timeout=10000"}) as app.state.pool:
        yield


app = FastAPI(title="Your deal", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.middleware("http")(headers)


@app.middleware("http")
async def small_and_never_kept(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit() or int(size) > MOST_BYTES:
            return Response(status_code=413)
    r = await call_next(request)
    if request.url.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


class Key(BaseModel):
    key: str = Field(pattern=r"^[0-9a-f]{64}$")          # sent in the body: addresses end up in logs


class Move(Key):
    move: str = Field(pattern=r"^[a-z_]{1,20}$")
    info: dict[str, Any] = {}


def call(sql: str, *args: Any) -> Any:
    with app.state.pool.connection() as conn:
        return conn.execute(sql, args).fetchone()[0]


@app.post("/api/deal")
def deal(k: Key) -> dict:
    seen = call("SELECT deal_view(%s)", k.key)
    if seen is None:
        raise HTTPException(404)
    return seen


@app.post("/api/move")
def move(m: Move) -> dict:
    try:
        said = call("SELECT deal_move(%s,%s,%s::jsonb)", m.key, m.move, json.dumps(m.info))
    except psycopg.DataError:                            # something Postgres can't store, such as a zero character
        raise HTTPException(422) from None
    if said == "unknown":
        raise HTTPException(404)
    return {"said": said}


SITE = Path(os.environ.get("WEB_DIR", "web/out"))


@app.get("/")
def page() -> FileResponse:
    if not (SITE / "deal.html").is_file():
        raise HTTPException(404)
    return FileResponse(SITE / "deal.html")


if (SITE / "_next").is_dir():
    app.mount("/_next", StaticFiles(directory=SITE / "_next"), name="files")
