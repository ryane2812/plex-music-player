import random
from app import promptmix
from app.ranking import Grade


def _tracks():
    out = []
    for a in ("Logic", "Eminem", "Drake", "Kanye West", "J. Cole", "Nas", "Jay-Z", "Future"):
        for i in range(8):
            out.append({"id": f"{a}{i}", "title": f"s{i}", "artist": a, "album": "x"})
    return out


def test_named_artists_whole_words():
    assert set(promptmix.named_artists("mostly Logic and eminem plus similar", ["Logic", "Eminem", "Drake"])) == {"Logic", "Eminem"}
    assert promptmix.named_artists("logical choices", ["Logic"]) == []


def test_pool_focus_and_others():
    pool, matched = promptmix.build_pool(_tracks(), {}, "mostly Logic and Eminem", 10, random.Random(1))
    assert set(matched) == {"Logic", "Eminem"}
    focus = [t for t in pool if t["bucket"] == "focus"]
    assert focus and all(t["artist"] in ("Logic", "Eminem") for t in focus)
    assert any(t["bucket"] == "other" for t in pool)
    assert all(t["artist"] not in ("Logic", "Eminem") for t in pool if t["bucket"] == "other")


def test_never_excluded():
    stats = {"Logic0": {"grades": [], "never": True}}
    pool, _ = promptmix.build_pool(_tracks(), stats, "Logic", 10, random.Random(1))
    assert all(t["id"] != "Logic0" for t in pool)
