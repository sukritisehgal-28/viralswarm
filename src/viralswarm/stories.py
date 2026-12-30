"""Groups headlines and posts into stories and scores how fast each one spreads.

No model, no database. The replay and the live system both call `find_stories`, so what is measured
on past cases is what runs.

How it works: a story keeps repeating the same two words together ("moo" + "deng", "monkey" + "punch").
Count how many separate voices use each word pair in the last 24 hours, compare that with the previous
week, and join pairs that appear in the same items.
"""

import hashlib
import html
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations

WINDOW = timedelta(hours=24)
RECENT = timedelta(hours=6)
BASELINE_DAYS = 7
MIN_PAIR_VOICES = 3          # below this a pair is not even considered
MIN_SURPRISE = 2.0
ALARM_VOICES = 5
ALARM_SCORE = 45
ALARM_SPREADING = 0.5
FORGET = timedelta(days=7)   # a story quiet for this long counts as new if it returns

# An article must use one of these words to be read at all. Bluesky items link a video instead.
HINT = re.compile(r"\b(viral|tik ?tok(er)?|memes?|instagram|influencers?|youtubers?|netizens?|internet|social media)\b")
# Words that say "this thing itself is spreading", unlike "social media law passes".
SPREADING = re.compile(
    r"\b(viral|virality|memes?|trend(ing)?|sensation|catchphrase|netizens?|fans|obsessed|craze|"
    r"internet('s)? (is|has|sensation|fame|famous|star|loves?|reacts?|divided|obsessed|goes|can't))\b")

STOP = frozenset("""
a about after again against all also am an and any are as at back be became because been before being best but by
can can't come could day days did didn't do does doesn't doing don't down during each even ever every everyone
everything few find first for from get gets getting go goes going gone got had has have he her here here's him his
how i i'm if in into is isn't it it's its just keep know last latest let like look looks made make makes making man
many may me more most mr mrs ms much must my need never new news no not now of off on once one only or other our
out over own part people person put read really reveals revealed right said say saying says see seen set shares
she should show shows since so some still such take takes than that that's the their them then there these they
thing things this those three through time to today too top two under until up update us use used using very want
wants was watch way we week well went were what what's when where which while who who's why will with without woman
won't world would year years you you're your yahoo msn com www http https live video videos photo photos clip post
posts posted online story full here
""".split())
# The filter words appear in every article, so they can never identify a story.
HINT_WORDS = frozenset("""viral tiktok tik tok tiktoker tiktokers meme memes instagram influencer influencers
youtube youtuber youtubers netizen netizens internet social media trend trends trending goes""".split())
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")

Feature = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Item:
    at: datetime
    source: str                  # "news" or "bluesky"
    who: str                     # outlet domain, or a hashed account
    text: str
    url: str = ""
    video: str = ""              # set when a post links a video
    features: frozenset[Feature] = frozenset()
    copy_id: str = ""            # the same for reprints of one headline
    spreading: bool = False


def words(text: str) -> list[str]:
    out = []
    for w in WORD.findall(html.unescape(text).lower().replace("’", "'")):
        w = w.removesuffix("'s")
        if len(w) > 1 and not w.isdigit() and w not in STOP and w not in HINT_WORDS:
            out.append(w)
    return out


def make_item(at: datetime, source: str, who: str, text: str, url: str = "", video: str = "") -> Item:
    ws = list(dict.fromkeys(words(text)))[:16]
    feats = {tuple(sorted(p)) for p in combinations(ws, 2)}
    if video:
        feats.add(("▶", video))
    first = " ".join(sorted(ws[:6])) or url
    return Item(at, source, who, html.unescape(text), url, video, frozenset(feats),
                hashlib.blake2b(first.encode(), digest_size=8).hexdigest(),
                bool(SPREADING.search(html.unescape(text).lower())))


@dataclass
class Story:
    pair: Feature                # the strongest pair; names the story
    pairs: frozenset[Feature]
    items: list[Item]
    voices: int                  # separate outlets or people, reprints counted once
    by_source: dict[str, int]
    recent: int                  # voices in the last 6 hours
    before: int                  # voices in the 6 hours before that
    usual: float                 # voices on a normal day in the previous week
    surprise: float
    spreading: float             # share of items that say the thing itself is spreading
    score: int
    title: str

    @property
    def rising(self) -> bool:
        """Unusual enough to raise an alarm. Limits were chosen on three past cases and tested on three others."""
        return self.voices >= ALARM_VOICES and self.score >= ALARM_SCORE and self.spreading >= ALARM_SPREADING


def count_voices(items: Iterable[Item]) -> int:
    """Separate voices per source. Ten sites printing one headline are one voice."""
    who, copies = defaultdict(set), defaultdict(set)
    for i in items:
        who[i.source].add(i.who)
        copies[i.source].add(i.copy_id)
    return sum(min(len(who[s]), len(copies[s])) for s in who)


def candidates(items: Iterable[Item]) -> set[Feature]:
    """Pairs common enough to matter. Asking for the baseline of only these keeps memory small."""
    n = Counter(f for i in items for f in i.features)
    return {f for f, c in n.items() if c >= MIN_PAIR_VOICES}


def baseline(history: Iterable[Item], now: datetime, days: int = BASELINE_DAYS,
             only: set[Feature] | None = None) -> dict[Feature, float]:
    """Average voices per day for each pair, over the days before the 24-hour window.

    `now` is always the last midnight, so the replay and the live system compare with the same days.
    """
    end = now - WINDOW
    start = end - timedelta(days=days)
    groups: dict[tuple[Feature, int], set] = defaultdict(set)
    for i in history:
        if start <= i.at < end:
            day = (end - i.at).days
            for f in i.features if only is None else i.features & only:
                groups[f, day].add(i.copy_id)
    total: Counter = Counter()
    for (f, _), copies in groups.items():
        if len(copies) > 1:                      # a single mention says nothing about "usual"
            total[f] += len(copies)
    return {f: n / days for f, n in total.items()}


def surprise_of(voices: int, usual: float) -> float:
    return (voices - usual) / math.sqrt(usual + 1)


def score_of(surprise: float, recent: int, before: int) -> int:
    """0 to 100. Mostly how unusual it is, plus how much it sped up in the last six hours."""
    speed_up = max(0, recent - before) / math.sqrt(before + 1)
    return round(100 * (1 - math.exp(-(surprise + speed_up) / 12)))


def find_stories(items: list[Item], usual: dict[Feature, float], now: datetime, limit: int = 40) -> list[Story]:
    """Every story in the 24 hours before `now`, strongest first."""
    items = [i for i in items if now - WINDOW < i.at <= now]
    having: dict[Feature, list[int]] = defaultdict(list)
    for n, i in enumerate(items):
        for f in i.features:
            having[f].append(n)

    ranked = []
    for f, idx in having.items():
        if len(idx) < MIN_PAIR_VOICES:
            continue
        v = count_voices(items[n] for n in idx)
        s = surprise_of(v, usual.get(f, 0.0))
        if v >= MIN_PAIR_VOICES and s >= MIN_SURPRISE:
            ranked.append((s, f, frozenset(idx)))
    ranked.sort(key=lambda r: (-r[0], r[1]))

    stories, used = [], set()
    for s, f, idx in ranked:
        if f in used:
            continue
        # Join pairs that mostly sit inside this story's items, or the other way round.
        joined, members = {f}, set(idx)
        for _, g, other in ranked:
            if g in used or g in joined:
                continue
            both = len(idx & other)
            if both >= 0.5 * len(other) or (both >= 0.5 * len(idx) and set(f) & set(g)):
                joined.add(g)
                if both >= 0.5 * len(other):
                    members |= other
        used |= joined
        mine = [items[n] for n in sorted(members)]
        stories.append(_describe(f, joined, mine, usual, now))
        if len(stories) >= limit * 2:
            break
    stories = _merge_same_items(stories, usual, now)
    stories.sort(key=lambda s: (-s.score, -s.voices, s.pair))
    return stories[:limit]


def _describe(pair: Feature, pairs: set[Feature], mine: list[Item], usual: dict, now: datetime) -> Story:
    voices = count_voices(mine)
    recent = count_voices(i for i in mine if i.at > now - RECENT)
    before = count_voices(i for i in mine if now - 2 * RECENT < i.at <= now - RECENT)
    normal = usual.get(pair, 0.0)
    s = surprise_of(voices, normal)
    by_source = {src: count_voices(i for i in mine if i.source == src) for src in sorted({i.source for i in mine})}
    return Story(pair, frozenset(pairs), mine, voices, by_source, recent, before, round(normal, 2), round(s, 2),
                 round(sum(i.spreading for i in mine) / len(mine), 2), score_of(s, recent, before),
                 _title(mine, pairs))


def _title(mine: list[Item], pairs: set[Feature]) -> str:
    """The headline that covers the most of the story's pairs; shorter wins ties."""
    pool = [i for i in mine if i.source == "news"] or mine
    return min(pool, key=lambda i: (-len(i.features & pairs) / math.sqrt(len(i.features) + 1), len(i.text))).text[:200]


def _merge_same_items(stories: list[Story], usual: dict, now: datetime) -> list[Story]:
    out: list[Story] = []
    for s in sorted(stories, key=lambda s: -s.surprise):
        ids = {id(i) for i in s.items}
        for k, o in enumerate(out):
            shared = ids & {id(i) for i in o.items}
            if len(shared) >= 0.5 * min(len(ids), len(o.items)):
                extra = [i for i in s.items if id(i) not in shared]
                out[k] = _describe(o.pair, set(o.pairs | s.pairs), o.items + extra, usual, now)
                break
        else:
            out.append(s)
    return out


@dataclass
class Tracked:
    id: int
    pairs: set[Feature]          # every pair that has been this story's strongest pair
    names: set[str]              # words in most of its items when first seen; never grows, or old stories swallow new ones
    keys: set[str]               # links already counted
    first_seen: datetime
    last_seen: datetime
    alarm_at: datetime | None = None


def names_of(story: Story) -> set[str]:
    """Words used by at least half of the story's items."""
    n = Counter(w for i in story.items for w in {w for f in i.features for w in f if f[0] != "▶"})
    return {w for w, c in n.items() if c >= 0.5 * len(story.items)}


def match_tracked(story: Story, known: Iterable[Tracked]) -> Tracked | None:
    """Is this a story we already follow? Same strongest pair, shared links, or two shared names."""
    keys, names = {i.url for i in story.items}, names_of(story)
    best, best_share = None, 0.0
    for t in known:
        share = len(keys & t.keys) / len(keys)
        same = story.pair in t.pairs or share >= 0.3 or len(names & t.names) >= 2
        if same and (best is None or share > best_share):
            best, best_share = t, share
    return best


class Tracker:
    """Gives each story one identity over time, so it raises one alarm and not one an hour."""

    def __init__(self, known: Iterable[Tracked] = (), next_id: int = 1):
        self.known = {t.id: t for t in known}
        self.next_id = next_id

    def update(self, stories: list[Story], now: datetime, may_alarm: bool = True) -> list[tuple[Tracked, Story, bool]]:
        """Returns each story with its identity, and whether it raises its alarm right now."""
        self.known = {k: t for k, t in self.known.items() if now - t.last_seen < FORGET}
        out, taken = [], set()
        for s in stories:
            t = match_tracked(s, (t for t in self.known.values() if t.id not in taken))
            if t is None:
                if match_tracked(s, (t for t in self.known.values() if t.id in taken)):
                    continue             # a weaker fragment of a story already handled this round
                t = Tracked(self.next_id, set(), names_of(s), set(), now, now)
                self.known[t.id] = t
                self.next_id += 1
            taken.add(t.id)
            t.pairs.add(s.pair)
            t.keys |= {i.url for i in s.items}
            t.last_seen = now
            alarm = may_alarm and s.rising and t.alarm_at is None
            if alarm:
                t.alarm_at = now
            out.append((t, s, alarm))
        return out
