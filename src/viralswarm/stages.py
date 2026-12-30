"""What each stage decides. Plain functions with no database or graph code.

STUB marks a stage that later steps replace with a model or a better method. The rest is real. Replays of past
cases use the case file in place of a model, so they are free and always give the same result.
"""

import hashlib
from typing import Any

from pydantic import BaseModel

EXCLUDED = ("minor", "tragedy", "crime", "health", "humiliation", "unnamed")
FLOOR_CENTS = 30_000


class Party(BaseModel):
    name: str
    confidence: float
    evidence: str


class Decision(BaseModel):
    ok: bool
    rule: str


def content_hash(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def gate(sources: int, authors: int, min_sources: int, min_authors: int) -> Decision:
    """Enough separate voices, from enough places. Speed and baselines are checked in stories.py."""
    if sources < min_sources:
        return Decision(ok=False, rule=f"only {sources} source(s), need {min_sources}")
    if authors < min_authors:
        return Decision(ok=False, rule=f"only {authors} distinct authors, need {min_authors}")
    return Decision(ok=True, rule=f"{sources} sources, {authors} distinct authors")


def screen(flags: list[str]) -> Decision:
    """The exclusion list. Flags come from the model for live stories, and from the case file for replays."""
    hit = [f for f in EXCLUDED if f in flags]
    return Decision(ok=not hit, rule=f"excluded: {', '.join(hit)}" if hit else "no exclusion applies")


def shared_interests(moment: dict, brand: dict) -> float:
    """Fit for replays, whose case file lists tags. Live stories use fit.closeness instead."""
    tags, wants = set(moment["tags"]), set(brand["interests"])
    return round(len(tags & wants) / len(tags | wants), 2)


def match(moment: dict, brand: dict, fit: float, min_fit: float) -> Decision:
    """Brand rules first, then fit, then the model's opinion if there is one. Any "no" is final."""
    if moment["country"] not in (*brand["countries"], "unknown"):
        return Decision(ok=False, rule=f"brand does not operate in {moment['country']}")
    if banned := set(moment["tags"]) & set(brand["banned_topics"]):
        return Decision(ok=False, rule=f"banned topic: {', '.join(sorted(banned))}")
    if fit < min_fit:
        return Decision(ok=False, rule=f"fit {fit} is below {min_fit}")
    if "verdicts" in moment:
        v = moment["verdicts"].get(brand["id"])
        if not v or not v["suits"]:
            return Decision(ok=False, rule=f"doesn't suit: {v['why'] if v else 'no opinion given'}"[:200])
        return Decision(ok=True, rule=v["why"][:200])
    return Decision(ok=True, rule=f"shares {', '.join(sorted(set(moment['tags']) & set(brand['interests'])))}")


def contact_allowed(country: str) -> Decision:
    if country == "US":
        return Decision(ok=True, rule="US: allowed under CAN-SPAM conditions")
    return Decision(ok=False, rule=f"{country}: a person must review the local rules first")


def concept(title: str, brand: dict) -> dict:
    """STUB: fixed template. Step 4 asks Opus."""
    return {
        "hook": f"The same calm delivery as {title}, in a new everyday setting",
        "shots": ["Deadpan opening line", "Everyday moment that suits the brand", "Callback to the catchphrase"],
        "brand_role": f"{brand['name']} is clearly visible, but never the punchline",
        "for_the_creator": "Keeps their voice, and they can veto any line",
        "disclosure": "Paid partnership label, plus 'ad' said out loud",
    }


def outreach(person: str, title: str, brand: dict, idea: dict) -> tuple[str, str]:
    """STUB: fixed template. Step 4 asks Opus. No price or limit is mentioned."""
    body = (
        f"Hi {person},\n\nWe loved {title}. {brand['name']} would like to make one paid video with you.\n\n"
        f"The idea: {idea['hook']}. {idea['for_the_creator']}.\n\n"
        "If you're interested, you set your own private minimum price and choose between offers. "
        "There's no exclusivity, and you'd have at least 24 hours with any contract.\n\n"
        "Reply STOP and we'll delete your details and never write again.\n\n[SIMULATED: not sent to anyone]"
    )
    return "A paid collab idea for you", body


def price(views: int, brand: dict) -> int:
    """Whole cents. The brand's cap is applied here, in code, and nowhere else."""
    base = max(FLOOR_CENTS, views * brand["cpm_cents"] // 1000)
    usage_pct = 25 if brand["usage_months"] >= 3 else 0
    return min(base * (100 + usage_pct) // 100, brand["max_offer_cents"])


def visible_to_person(amount: int, minimum: int) -> bool:
    return amount >= minimum


def choose(offers: list[dict[str, Any]]) -> str:
    """Simulated person: cares about fit a little more than money. In real use, they decide."""
    top = max(o["amount_cents"] for o in offers)
    return max(offers, key=lambda o: (0.6 * o["fit"] + 0.4 * o["amount_cents"] / top, o["brand_id"]))["brand_id"]


def contract(person: str, brand: dict, amount: int, idea: dict) -> str:
    """Filled from a fixed template, never written by a model."""
    return (
        f"# Collaboration agreement (SIMULATED, not legally binding)\n\n"
        f"Between {brand['name']} and {person}\n\n"
        f"1. Work: one short video. Concept: {idea['hook']}.\n"
        f"2. Fee: ${amount / 100:,.2f}.\n"
        f"3. Usage: the brand may use the video for {brand['usage_months']} month(s). No exclusivity.\n"
        f"4. Original clip: not included. It needs a separate licence from its rights holder.\n"
        f"5. Disclosure: {idea['disclosure']}.\n"
        f"6. Creative control: the creator may veto any line or shot.\n"
        f"7. Review: at least 24 hours before signing, with an adviser if wanted.\n"
        f"8. Nothing is binding until both sides sign.\n"
    )
