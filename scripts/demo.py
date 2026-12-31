"""Records the demo video. One past case goes from its first alarm to a signed contract, on a throwaway copy.

  uv run python scripts/demo.py docs/demo.mp4 [live=http://localhost:8080] [funnel=FILE] [costs=FILE]

Every screen is the real one, in a separate Chrome with an empty profile. The people, brands and money are made up, and the
clock is moved on where a deal would wait a day. `live` adds the dashboard behind scripts/dashboard.sh, and the two files add
what scripts/warehouse.sh and `scripts/cloud.sh costs` printed. Needs Chrome, ffmpeg and a built web/out.
"""

import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

import httpx
from websockets.sync.client import connect

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
FPS, WIDTH, BAND, HEIGHT = 12, 1920, 132, 948          # a caption band on top, the page below: 1920 x 1080 in all
WEB, DEAL = 8093, 8092


class Browser:
    """Drives one Chrome tab through its own debugging port, and photographs it while it moves."""

    def __init__(self, folder: Path):
        self.folder, self.scenes, self.n = folder, [], 0
        self.process = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={folder}/profile",
                                         "--no-first-run", "--hide-scrollbars", "about:blank"], stderr=subprocess.DEVNULL)
        port = folder / "profile/DevToolsActivePort"
        while not port.exists() or not port.read_text().strip():
            time.sleep(0.1)
        tabs = httpx.get(f"http://127.0.0.1:{port.read_text().split()[0]}/json").json()
        self.ws = connect(next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page"), max_size=None, legacy=True)
        self.cmd("Page.enable")
        self.cmd("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])

    def cmd(self, method: str, **params) -> dict:
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while (got := json.loads(self.ws.recv())).get("id") != self.n:
            pass
        if "error" in got:
            raise RuntimeError(f"{method}: {got['error']}")
        return got["result"]

    def js(self, code: str):
        got = self.cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in got:
            raise RuntimeError(f"{code[:80]}: {got['exceptionDetails']}")
        return got["result"].get("value")

    def size(self, width: int, height: int) -> None:
        self.cmd("Emulation.setDeviceMetricsOverride", width=width, height=round(width * height / WIDTH),
                 deviceScaleFactor=WIDTH / width, mobile=False)

    def go(self, url: str, until: str, width: int = 1000) -> None:
        self.size(width, HEIGHT)
        self.cmd("Page.navigate", url="about:blank")               # so that a link that differs only after the # loads afresh
        self.cmd("Page.navigate", url=url)
        self.wait(until)

    def wait(self, text: str) -> None:
        for _ in range(150):
            if self.js(f"document.body?.innerText.includes({json.dumps(text)})"):
                return
            time.sleep(0.1)
        raise RuntimeError(f"never saw: {text}")

    def find(self, what: str) -> str:
        """`#id` or `[attribute]`, or the words on a button or tab."""
        if what.startswith(("#", "[")):
            return f"document.querySelector({json.dumps(what)})"
        return f"[...document.querySelectorAll('button, a, summary')].find((b) => b.innerText.includes({json.dumps(what)}))"

    def place(self, what: str) -> list[float]:
        return self.js(f"(() => {{ const r = {self.find(what)}.getBoundingClientRect(); "
                       "return [r.left + Math.min(r.width / 2, 90), r.top + r.height / 2]; })()")

    def click(self, what: str):
        """Moves a pointer there first, so a viewer can follow."""
        for _ in range(30):
            if self.js(f"!!{self.find(what)}"):
                break
            time.sleep(0.1)
        self.js(f"{self.find(what)}.scrollIntoView({{ block: 'center', behavior: 'smooth' }})")
        yield 0.6
        at = self.place(what)
        while (now := self.place(what)) != at:                    # still scrolling
            yield 1 / FPS
            at = now
        x, y = at
        self.js("(() => { let d = document.getElementById('pointer'); if (!d) { d = document.createElement('div'); d.id = 'pointer'; "
                "Object.assign(d.style, { position: 'fixed', width: '22px', height: '22px', margin: '-11px', borderRadius: '50%', "
                "background: 'rgba(37,125,224,.45)', border: '2px solid #257de0', zIndex: 9, pointerEvents: 'none', left: '50%', top: '50%', "
                "transition: 'left .4s, top .4s' }); document.body.append(d); d.getBoundingClientRect(); } "
                f"d.style.left = '{x}px'; d.style.top = '{y}px'; }})()")
        yield 0.6
        if not self.js(f"{self.find(what)}.contains(document.elementFromPoint({x}, {y}))"):
            raise RuntimeError(f"{what} moved away from the pointer")
        for kind in ("mousePressed", "mouseReleased"):
            self.cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
        yield 0.3

    def type(self, what: str, text: str):
        yield from self.click(what)
        for c in text:
            self.cmd("Input.insertText", text=c)
            yield 0.09
        yield 0.3

    def scene(self, caption: str, steps) -> None:
        """`steps` yields how many seconds to film before its next move."""
        folder = self.folder / f"scene{len(self.scenes)}"
        folder.mkdir()
        n = 0
        for seconds in steps:
            for _ in range(round(seconds * FPS)):
                shot = self.cmd("Page.captureScreenshot", format="jpeg", quality=92)
                (folder / f"{n:05d}.jpg").write_bytes(base64.b64decode(shot["data"]))
                n += 1
        self.scenes.append((folder, caption))
        print(f"{n / FPS:5.1f} s  {caption}")

    def caption(self, text: str, path: Path) -> None:
        self.size(WIDTH, BAND)
        self.show(f"<body style='margin:0;height:{BAND}px;background:#1d3a5f;color:#fff;display:flex;align-items:center;"
                  f"padding:0 60px;font:500 36px/1.3 system-ui;box-sizing:border-box'>{html.escape(text)}")
        path.write_bytes(base64.b64decode(self.cmd("Page.captureScreenshot", format="png")["data"]))

    def show(self, page: str) -> None:
        self.cmd("Page.navigate", url="about:blank")
        self.cmd("Page.setDocumentContent", frameId=self.cmd("Page.getFrameTree")["frameTree"]["frame"]["id"], html=page)

    def card(self, big: str, small: str, seconds: float):
        self.size(1200, HEIGHT)
        self.show("<body style='margin:0;height:100vh;display:grid;place-content:center;gap:18px;padding:0 120px;background:#f6f6f4;"
                  f"color:#191919;font-family:system-ui'><h1 style='margin:0;font-size:52px;line-height:1.15'>{html.escape(big)}</h1>"
                  f"<p style='margin:0;font-size:25px;line-height:1.5;color:#666'>{small}</p>")
        yield seconds

    def text(self, lines: list[str], seconds: float):
        """What a command printed, one line after another. A long text scrolls, so that it stays large enough to read."""
        self.size(1200, HEIGHT)
        lines = [part for x in lines for part in (textwrap.wrap(x, 100) if len(x) > 118 and x[0].isalpha() else [x])]
        size = min(20, 1100 / (max(len(x) for x in lines) * 0.602))
        body = "".join(f"<div class=l style='visibility:hidden'>{html.escape(x) or ' '}</div>" for x in lines)
        self.show(f"<body style='margin:0;padding:28px 50px;background:#111;color:#e8e8e8;font:{size:.1f}px/1.5 Menlo,monospace;"
                  f"white-space:pre'>{body}")
        for _ in lines:
            self.js("(() => { const l = document.querySelector('.l[style*=hidden]'); l.removeAttribute('style'); l.scrollIntoView({ block: 'nearest' }); })()")
            yield 2 / FPS
        yield seconds

    def film(self, out: Path) -> None:
        parts = []
        for i, (folder, caption) in enumerate(self.scenes):
            self.caption(caption, self.folder / f"{i}.png")
            part = self.folder / f"{i}.mp4"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{folder}/%05d.jpg", "-i", f"{self.folder}/{i}.png",
                            "-filter_complex", f"[0]scale={WIDTH}:{HEIGHT}[p];[1][p]vstack,fade=t=in:d=0.25,format=yuv420p", "-r", str(FPS),
                            "-c:v", "libx264", "-crf", "23", "-preset", "slow", part], check=True)
            parts.append(f"file '{part}'\n")
        (self.folder / "parts.txt").write_text("".join(parts))
        out.parent.mkdir(exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", self.folder / "parts.txt", "-c", "copy",
                        "-movflags", "+faststart", out], check=True)
        # The README shows this one, because GitHub plays no video from a repo.
        small = ("fps=5,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];"
                 "[b][p]paletteuse=dither=none:diff_mode=rectangle")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", out, "-vf", small, out.with_suffix(".gif")], check=True)


class Copy:
    """A database of its own, the two web pages and the listener's chores, all gone afterwards."""

    def __init__(self, folder: Path):
        self.children = [subprocess.Popen(["uv", "run", "--quiet", "--no-project", "--python", "3.12", "--with", "pgserver==0.1.4", "python",
                                           "scripts/pg.py", "demo"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)]
        host = self.children[0].stdout.readline().strip().removeprefix("host=")
        self.env = os.environ | {"DATABASE_URL": f"postgresql://postgres@/demo?host={host}", "AUTHOR_SALT": "demo-only",
                                 "DEAL_URL": f"http://localhost:{DEAL}", "NO_COLOR": "1", "COLUMNS": "118"}
        os.environ.update(self.env)
        self.log = (folder / "pages.log").open("w")            # closed with the process

    def start_pages(self) -> None:
        from viralswarm import brandside, cli, deals
        from viralswarm.config import settings
        from viralswarm.db import make_pool
        for name, port in (("web", WEB), ("deal-page", DEAL)):
            self.children.append(subprocess.Popen(["uv", "run", "swarm", name, "--port", str(port)], stdout=self.log, stderr=self.log))
        self.cfg = settings()
        self.pool = make_pool(self.cfg.database_url, size=2)
        self.pool.open()
        keeper = deals.Keeper(self.pool, self.cfg, cli.open_graph)

        def chores():
            while not self.pool.closed:
                keeper.look()
                brandside.work(self.pool, self.cfg)
                time.sleep(0.3)
        threading.Thread(target=chores, daemon=True).start()

    def swarm(self, *args: str) -> str:
        got = subprocess.run(["uv", "run", "swarm", *args], capture_output=True, text=True, check=False)
        if got.returncode:
            raise RuntimeError(f"swarm {' '.join(args)}: {got.stdout[-800:]}{got.stderr[-800:]}")
        return got.stdout

    def link(self, who: str) -> str:
        from viralswarm import deals
        return deals.link(self.cfg, 1, who)

    def day_later(self) -> None:
        with self.pool.connection() as conn:
            conn.execute("UPDATE leads SET due_at = due_at - interval '25 hours', late_at = late_at - interval '25 hours'")

    def close(self) -> None:
        if hasattr(self, "pool"):
            self.pool.close()
        for p in reversed(self.children):
            if p.stdin:
                p.stdin.close()                                    # the database stops when its input closes
            else:
                p.terminate()
            p.wait(20)


def tidy(text: str) -> list[str]:
    lines = [x.rstrip() for x in re.sub(r"\x1b\[[0-9;]*m", "", text).strip().splitlines()]
    return [re.sub("─+", "─" * 8, x) if x.startswith("─") else x for x in lines]


def play(b: Browser, c: Copy, extra: dict[str, str]) -> None:
    c.swarm("run", "demure")
    c.start_pages()
    b.scene("From a viral moment to a signed contract", b.card(
        "viralswarm", "Finds people going viral, matches them to brands, and takes a deal to a contract both sides have signed.<br><br>"
        "Every screen is real. The creator, the brands and the money in this deal are made up.", 5))

    if live := extra.get("live"):
        def dashboard():
            b.go(live, "Bluesky", 1280)
            yield 3
            b.js("window.scrollTo({ top: 430, behavior: 'smooth' })")
            yield 3
        b.scene("Live: code groups and scores Bluesky posts and world news every five minutes. No AI model is used.", dashboard())

    def replay():
        b.go(f"http://localhost:{WEB}/#replay", "Very demure", 1280)
        yield 0.5
        yield from b.click("Very demure")
        b.wait("Strongest stories")
        # Starts four days before the alarm and runs to the first deal, a day each second. React listens to the native setter.
        b.js("""(() => {
          const set = (el, v) => { Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, v);
            el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true })); };
          set(document.querySelector('.player input'), 7 * 24); set(document.querySelector('.player select'), 24); })()""")
        yield from b.click("Play")
        b.js("document.querySelector('.player').scrollIntoView({ block: 'start', behavior: 'smooth' })")
        yield 11
    b.scene("A past case, replayed hour by hour: the alarm came 5 days before the first real brand deal.", replay())

    c.swarm("approve", "1", "--by", "Sam")
    b.scene("A person approves each message before it goes out. Demo messages go to a test inbox.",
            b.text(["$ swarm approve 1 --by Sam", "$ swarm inbox", "", *tidy(c.swarm("inbox"))], 4))

    def join():
        b.go(c.link("person"), "Brands would like", 940)
        yield 2
        yield from b.type("#least", "2500")
        yield from b.click("#adult")
        yield from b.click("Yes, show me offers")
        b.wait("Brands are making")
        yield 2
    b.scene("The creator gets a private page, and sets a minimum that no brand and no AI model sees.", join())

    c.swarm("tell-companies", "1", "--by", "Sam")
    with c.pool.connection() as conn:
        told = conn.execute("SELECT r.id, r.name FROM pitches p JOIN prospects r ON r.id = p.prospect_id WHERE p.status = 'sent' "
                            "ORDER BY p.fit DESC, p.id LIMIT 1").fetchone()

    def bid():
        b.go(c.link(told["id"]), "open to offers", 940)
        yield 3
        yield from b.type("#bid", "4000")
        yield from b.type("#most", "6000")
        yield from b.click("#maysign")
        yield from b.click("Sign up and send")
        b.wait("Your sealed offer")
        yield 2.5
    b.scene("Companies that fit hear about it too, but not who it is. An offer signs them up.", bid())

    c.day_later()

    def choose():
        b.go(c.link("person"), "Choose this offer", 1100)
        yield 3
        yield from b.click(f"[aria-label$='{told['name']}']")
        yield 0.8
        yield from b.click("Yes, go on")
        b.wait("Read this before you sign")
        yield 2
        yield from b.click("#read")
        yield from b.type("#name", "Demo Creator")
        yield from b.click("Sign the contract")
        b.wait("signed")
        yield 2
    b.scene("A day later, all offers open at once. The creator picks one, reads the contract and signs.", choose())

    c.swarm("approve", "1", "--by", "Sam")
    b.scene("You sign last. Every step is kept, with the reason for it.",
            b.text(["$ swarm approve 1 --by Sam", "$ swarm show 1", "", *tidy(c.swarm("show", "1"))], 5))

    if path := extra.get("funnel"):
        b.scene("Each change also lands in BigQuery, where dbt builds and tests the tables every day.", b.text(tidy(Path(path).read_text()), 5))
    if path := extra.get("costs"):
        b.scene("Counted on live data: how much a model would have to read, and how little it reads here.", b.text(tidy(Path(path).read_text()), 7))
    b.scene("Python, LangGraph, FastAPI, Next.js, Postgres, Pub/Sub, BigQuery, dbt, Cloud Run, Terraform", b.card(
        "Built to spend tokens last", "Code finds the stories, sets the prices and keeps the rules. A model is asked only when a story has "
        "already passed.<br><br>github.com/sukritisehgal-28/viralswarm", 5))


def main() -> None:
    out, extra = Path(sys.argv[1]), dict(a.split("=", 1) for a in sys.argv[2:])
    folder = Path(tempfile.mkdtemp(prefix="demo"))
    copy, browser = Copy(folder), None
    try:
        browser = Browser(folder)
        play(browser, copy, extra)
        browser.film(out)
        print(f"{out}: {out.stat().st_size / 1e6:.1f} MB")
    finally:
        if browser:
            browser.process.terminate()
            browser.process.wait(10)
        copy.close()
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
