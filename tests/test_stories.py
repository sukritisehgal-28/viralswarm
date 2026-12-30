from datetime import UTC, datetime, timedelta

from viralswarm.stories import Tracker, baseline, candidates, count_voices, find_stories, make_item, words

NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)
LINES = ["Baby penguin Pesto goes viral at aquarium", "Why Pesto the penguin has the internet obsessed",
         "Meet Pesto, the viral penguin bigger than his parents", "Pesto penguin: fans queue to see viral chick",
         "Viral penguin Pesto gets his own merchandise", "How a penguin called Pesto became a meme"]


def news(n, text, hours_ago=1.0, outlet=None):
    return make_item(NOW - timedelta(hours=hours_ago), "news", outlet or f"site{n}.com", text, f"https://site{n}.com/{n}")


def pesto(hours_ago=1.0):
    return [news(n, t, hours_ago) for n, t in enumerate(LINES)]


def noise():
    lines = ["Council debates new social media law", "Viral recipe uses three bananas", "Stock market memes amuse traders",
             "Volcano footage spreads across internet", "Instagram adds longer captions", "Influencer apologises to railway staff"]
    return [news(100 + n, x) for n, x in enumerate(lines)]


def test_groups_different_headlines_about_one_thing():
    top = find_stories(pesto() + noise(), {}, NOW)[0]
    assert set(top.pair) == {"penguin", "pesto"}
    assert top.voices == 6 and len(top.items) == 6
    assert top.rising


def test_unrelated_articles_are_not_joined():
    assert find_stories(noise(), {}, NOW) == []


def test_reprints_count_once():
    copies = [news(n, "Baby penguin Pesto goes viral at aquarium") for n in range(20)]
    assert count_voices(copies) == 1
    assert not any(s.rising for s in find_stories(copies, {}, NOW))


def test_one_outlet_writing_many_articles_is_one_voice():
    same = [news(n, t, outlet="loud.com") for n, t in enumerate(LINES)]
    assert count_voices(same) == 1


def test_a_topic_that_is_always_in_the_news_is_not_rising():
    past = [make_item(NOW - timedelta(days=d, hours=1), "news", f"site{n}.com", t, f"https://x/{d}/{n}")
            for d in range(1, 9) for n, t in enumerate(LINES)]
    usual = baseline(past, NOW)
    assert usual["penguin", "pesto"] == 6
    assert not any(s.rising for s in find_stories(pesto(), usual, NOW))


def test_baseline_never_sees_the_current_day_or_the_future():
    items = pesto(hours_ago=2) + pesto(hours_ago=-5)
    assert baseline(items, NOW) == {}


def test_asking_for_fewer_pairs_gives_the_same_baseline():
    past = [make_item(NOW - timedelta(days=3), "news", f"s{n}.com", t, f"https://x/{n}") for n, t in enumerate(LINES)]
    want = candidates(pesto())
    full = baseline(past, NOW)
    assert baseline(past, NOW, only=want) == {k: v for k, v in full.items() if k in want}


def test_future_articles_are_ignored():
    assert find_stories(pesto(hours_ago=-1), {}, NOW) == []


def test_story_raises_one_alarm_only():
    t = Tracker()
    first = t.update(find_stories(pesto(), {}, NOW), NOW)
    later = NOW + timedelta(hours=1)
    again = t.update(find_stories([*pesto(), news(50, "Penguin Pesto meets viral fans", 0)], {}, later), later)
    assert [a for *_, a in first] == [True] and [a for *_, a in again] == [False]
    assert first[0][0].id == again[0][0].id


def test_story_that_returns_after_a_quiet_week_is_new():
    t = Tracker()
    t.update(find_stories(pesto(), {}, NOW), NOW)
    later = NOW + timedelta(days=8)
    items = [make_item(later - timedelta(hours=1), "news", f"s{n}.com", x, f"https://y/{n}") for n, x in enumerate(LINES)]
    assert t.update(find_stories(items, {}, later), later)[0][2] is True


def test_no_alarm_while_learning_what_is_normal():
    t = Tracker()
    assert not any(a for *_, a in t.update(find_stories(pesto(), {}, NOW), NOW, may_alarm=False))
    assert any(a for *_, a in t.update(find_stories(pesto(), {}, NOW), NOW))


def test_filter_words_never_name_a_story():
    assert words("Viral TikTok video goes viral on social media") == []


def test_accents_entities_and_possessives():
    assert words("Beyoncé&#39;s caf\u00e9 &amp; Pesto’s chick") == ["beyoncé", "café", "pesto", "chick"]
