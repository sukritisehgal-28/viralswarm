"""One Gemini 4 Carbon sample on the brief the Claude models were given (reports/Creative model samples.md).

Run: uv run python scripts/gemini_sample.py
The key is typed here, hidden. It goes only to Google, in a header, and is never shown, logged or written to disk.
"""

import getpass
import json
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = "gemini-4-carbon"
PRICES = (4.00, 20.00)      # dollars per million tokens in and out; thinking is billed as output
MAX_OUT = 32_768            # Google's suggested minimum for this model. It also caps one run at about $0.66.
REPORTS = Path(__file__).resolve().parent.parent / "reports"
BRIEF = """\
This is a writing task. Answer from your own imagination only: use no tools, read no files, search nothing. Your final message is the deliverable, so return only the text in the format below, with no introduction or notes.

You write short vertical video concepts (15 to 30 seconds) for brand collaborations with people or animals who went viral a few days ago. A good concept is funny or warm in the way the original moment was, could only work with THIS person and THIS brand, can be filmed on a phone in under two hours, and leaves the viral person looking good.

Moment 1: Dolores, 61, a city bus driver in Cleveland, went viral because she announces every stop like a boxing ring announcer ("Innnn this corner... Euclid and East Ninth!"). Passengers now cheer. She says she started doing it to keep a nervous kid calm on his first ride to school alone.
Brand 1: Company A, a US phone plan company. Selling point: no surprise fees, the price stays the same every month. It wants comedy, and no politics or alcohol.

Moment 2: Gerald, a goose in Leeds, has walked postman Imran along his whole round every morning for three weeks, and hisses at anyone who stops Imran to chat. The clip has millions of views.
Brand 2: Company C, a UK grocery chain. Selling point: delivery in a one-hour slot you choose. It wants family-friendly comedy.

For each moment write exactly this:
CONCEPT TITLE (6 words or fewer)
HOOK: what we see and hear in the first 2 seconds (30 words or fewer)
SHOTS: exactly 4 numbered shots, each 25 words or fewer
LAST LINE: the final spoken or on-screen line (12 words or fewer)
WHAT THEY GAIN: one sentence on what Dolores, or Imran, gets beyond money
FIRST MESSAGE: the message that would be sent to Dolores, or to Imran, 80 words or fewer. Say that a brand is behind it and that the idea is theirs to change or refuse. Promise no views or virality. Mention no price.
"""


class StayPut(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):     # a redirect could carry the key to another address
        return None


def ask(key: str) -> dict:
    body = {"model": MODEL, "input": BRIEF, "store": False,
            "generation_config": {"thinking_level": "high", "max_output_tokens": MAX_OUT}}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "content-type": "application/json", "api-revision": "2026-05-20", "x-goog-api-key": key})
    with urllib.request.build_opener(StayPut).open(req, timeout=600) as r:
        return json.load(r)


def reason(e: urllib.error.HTTPError) -> str:
    try:
        found = json.load(e)
        found = found[0] if isinstance(found, list) else found
        return str(found["error"]["message"])[:400]
    except (ValueError, KeyError, IndexError, TypeError):
        return "no reason given"


def main() -> None:
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal, so the key can be typed hidden.")
    key = getpass.getpass("Paste your Gemini API key (it stays hidden), then press Enter: ").strip()
    if not key or not key.isascii() or any(c.isspace() for c in key):
        sys.exit("That doesn't look like a key. Nothing was sent.")
    print("Asking Gemini 4 Carbon. This can take a few minutes.")
    try:
        got = ask(key)
    except urllib.error.HTTPError as e:
        sys.exit(f"Google said no ({e.code}): {reason(e).replace(key, '[key]')}")
    except OSError as e:
        sys.exit(f"Could not finish the call: {type(e).__name__}")
    text = "\n".join(c["text"] for s in got.get("steps", []) if s.get("type") == "model_output"
                     for c in s.get("content", []) if c.get("type") == "text").strip()
    use = got.get("usage", {})
    tokens_in = use.get("total_input_tokens", 0)
    tokens_out = use.get("total_output_tokens", 0) + use.get("total_thought_tokens", 0)
    cost = (tokens_in * PRICES[0] + tokens_out * PRICES[1]) / 1e6
    print(f"Status: {got.get('status')}. Tokens: {tokens_in:,} in, {tokens_out:,} out. Cost: about ${cost:.3f}.")
    if not text:
        sys.exit("Gemini returned no text, so nothing was saved.")
    path = REPORTS / "Gemini 4 Carbon sample.md"
    n = 2
    while path.exists():
        path, n = REPORTS / f"Gemini 4 Carbon sample {n}.md", n + 1
    path.write_text(f"# Gemini 4 Carbon sample\n\nWritten {date.today():%-d %B %Y}. One attempt, thinking level high, "
                    f"the same brief as the Claude samples, no edits. Status: {got.get('status')}. "
                    f"{tokens_in:,} tokens in, {tokens_out:,} out, about ${cost:.3f}.\n\n{text}\n")
    print(f"Saved to reports/{path.name}")


if __name__ == "__main__":
    main()
