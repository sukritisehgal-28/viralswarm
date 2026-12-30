"""Opens a few news pages for one lead. This runs in its own container, which holds no key and no password.

The container's identity can do two things in the database: collect its own list of links, and save the text it found.
"""

import hashlib
import ipaddress
import secrets
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import psycopg
from psycopg.types.json import Jsonb

from .config import WebSettings
from .db import address

UA = "viralswarm/0.1 (research project; reads a few public news pages)"
MINUTES = 12          # a container that has not answered by then is given up on
MAX_BYTES, MAX_CHARS, MAX_SECONDS, MAX_HOPS = 2_000_000, 6000, 20, 4
PORTS = {None, 80, 443}
KEEP = {"p", "h1", "h2", "h3", "blockquote", "figcaption"}       # no lists: on news sites they are mostly menus
SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "button", "template", "iframe"}


class Blocked(Exception):
    pass


def public_ip(host: str) -> str:
    """The address to connect to, or Blocked. One private answer is enough to refuse the whole name."""
    try:
        found = {a[4][0] for a in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as e:
        raise Blocked("address not found") from e
    if not found or not all(ipaddress.ip_address(a).is_global for a in found):
        raise Blocked("not a public address")
    return min(found)


def get(url: str, kinds: tuple[str, ...] = ("text/html", "application/xhtml")) -> tuple[int, str, str]:
    """Fetches a public page. Every hop is checked again, and we connect to the exact address that was checked."""
    end = time.monotonic() + MAX_SECONDS
    with httpx.Client(timeout=10, trust_env=False, follow_redirects=False) as http:
        for _ in range(MAX_HOPS):
            u = urlsplit(url)
            if u.scheme not in ("http", "https") or not u.hostname or u.username or u.port not in PORTS:
                raise Blocked("only ordinary web addresses are opened")
            target = httpx.URL(url).copy_with(host=public_ip(u.hostname))
            with http.stream("GET", target, headers={"Host": u.netloc, "User-Agent": UA, "Accept": "text/html,text/plain"},
                             extensions={"sni_hostname": u.hostname}) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                if r.status_code == 200 and not r.headers.get("content-type", "").lower().startswith(kinds):
                    raise Blocked("not a web page")
                body = bytearray()
                for chunk in r.iter_bytes(65536):
                    body += chunk
                    if len(body) > MAX_BYTES or time.monotonic() > end:
                        raise Blocked("too big or too slow")
                return r.status_code, url, body.decode(r.encoding or "utf-8", "replace")
    raise Blocked("too many redirects")


def allowed_by_robots(url: str) -> bool:
    u = urlsplit(url)
    try:
        status, _, text = get(f"{u.scheme}://{u.netloc}/robots.txt", kinds=("text/", "application/"))
    except (Blocked, httpx.HTTPError):
        return True              # no rules could be read; the page itself still has to pass every check
    if status != 200:
        return status < 500      # none published, or the site is in trouble
    rules = RobotFileParser()
    rules.parse(text.splitlines())
    return rules.can_fetch("viralswarm", url)


class Reader(HTMLParser):
    """Keeps headings and paragraphs. Nothing on the page is run."""

    def __init__(self):
        super().__init__()
        self.title, self.out, self.skip, self.keep = "", [], [], 0
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if self.skip or tag in SKIP:
            if tag in SKIP:
                self.skip.append(tag)
        elif tag == "title":
            self.in_title = not self.title
        elif tag in KEEP:
            self.keep += 1
            self.out.append("\n")

    def handle_endtag(self, tag):
        if self.skip:
            if tag in self.skip:
                del self.skip[self.skip.index(tag):]
        elif tag == "title":
            self.in_title = False
        elif tag in KEEP:
            self.keep = max(0, self.keep - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif self.keep and not self.skip:
            self.out.append(data)


def read_html(html: str) -> tuple[str, str]:
    r = Reader()
    r.feed(html)
    lines = dict.fromkeys(" ".join(x.split()) for x in "".join(r.out).split("\n"))       # each line once, in order
    return " ".join(r.title.split())[:200], "\n".join(x for x in lines if len(x) > 20).replace("\x00", "")[:MAX_CHARS]


def open_page(n: int, link: dict) -> dict:
    page = {"n": n, "outlet": link["outlet"], "url": link["url"], "title": "", "text": "", "problem": ""}
    try:
        if not allowed_by_robots(link["url"]):
            raise Blocked("the site asks robots not to read this page")
        status, page["url"], html = get(link["url"])
        page["title"], page["text"] = read_html(html)
        if status != 200:
            page["text"], page["problem"] = "", f"the site answered {status}"
        elif len(page["text"]) < 200:
            page["problem"] = "almost no readable text"
    except (Blocked, httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
        page["problem"] = str(e)[:100] if isinstance(e, Blocked) else type(e).__name__
    return page


def open_all(links: list[dict]) -> list[dict]:
    with ThreadPoolExecutor(5) as ex:
        return list(ex.map(open_page, range(1, len(links) + 1), links))


def request_job(conn, lead: int, links: list[dict]) -> str | None:
    """Writes down which links to open and returns a one-time ticket, or nothing if a container already started."""
    ticket = secrets.token_urlsafe(32)
    new = conn.execute(
        "INSERT INTO page_jobs (lead_id, pass_hash, links, deadline) VALUES (%s,%s,%s, now() + make_interval(mins => %s)) "
        "ON CONFLICT (lead_id) DO UPDATE SET pass_hash = excluded.pass_hash, requested_at = now(), "
        "deadline = excluded.deadline WHERE page_jobs.started_at IS NULL RETURNING lead_id",
        (lead, hashlib.sha256(ticket.encode()).hexdigest(), Jsonb(links), MINUTES)).fetchone()
    return ticket if new else None


def run_job(url: str, ticket: str) -> str:
    """The container's whole life: collect the links, open them, save the text, stop."""
    with psycopg.connect(address(url)(), autocommit=True) as conn:
        links = conn.execute("SELECT page_job_links(%s)", (ticket,)).fetchone()[0]
        if links is None:
            return "nothing to do: this ticket is used, expired or unknown"
        pages = open_all(links[:5])
        ok = conn.execute("SELECT page_job_save(%s, %s)", (ticket, Jsonb(pages))).fetchone()[0]
    return f"{'saved' if ok else 'refused'}: {sum(not p['problem'] for p in pages)} of {len(pages)} pages readable"


if __name__ == "__main__":          # a small program of its own, so the container starts quickly
    print(run_job(WebSettings().database_url, sys.argv[1]))
