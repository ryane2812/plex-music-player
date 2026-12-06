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


def test_split_and_pool():
    matched, focus, others = promptmix.split_library(_tracks(), {}, "mostly Logic and Eminem")
    assert set(matched) == {"Logic", "Eminem"}
    assert focus and all(t["artist"] in ("Logic", "Eminem") for t in focus)
    assert "Logic" not in others and "Drake" in others
    pool = promptmix.build_pool(focus, others, ["Drake", "Nas"], 10, 50, random.Random(1))
    assert {t["artist"] for t in pool if t["bucket"] == "other"} <= {"Drake", "Nas"}
    assert any(t["bucket"] == "focus" for t in pool)


def test_never_excluded():
    stats = {"Logic0": {"grades": [], "never": True}}
    _m, focus, _o = promptmix.split_library(_tracks(), stats, "Logic")
    assert all(t["id"] != "Logic0" for t in focus)


def test_variety_params_and_sample():
    assert promptmix._params(0)["per_artist"] == 2 and promptmix._params(100)["per_artist"] == 4
    assert promptmix._params(100)["sample"] > promptmix._params(0)["sample"]
    _m, _f, others = promptmix.split_library(_tracks(), {}, "Logic")
    assert set(promptmix.sample_artists(others, 100, random.Random(2))) <= set(others)


def test_named_artists_tolerates_a_typo():
    lib = ["Logic", "Denzel Curry", "Drake", "Eminem"]
    got = promptmix.named_artists("mak a playlist of denzel cury and logic", lib)
    assert set(got) == {"Logic", "Denzel Curry"}
    assert promptmix.named_artists("some drake and eminam", lib) == ["Drake", "Eminem"] or set(promptmix.named_artists("some drake and eminam", lib)) == {"Drake", "Eminem"}
    assert promptmix.named_artists("a calm day", ["Calvin Harris", "Logic"]) == []


def test_focus_share_reads_the_wording():
    assert promptmix.focus_share("mostly logic and eminem", ["Logic"]) == 0.7
    assert promptmix.focus_share("a little bit of logic plus similar", ["Logic"]) == 0.25
    assert promptmix.focus_share("logic, eminem and similar", ["Logic"]) == 0.45
    assert promptmix.focus_share("chill songs", []) == 0.0


def test_rebalance_swaps_surplus_named_songs_for_other_artists():
    pool = [{"id": f"f{i}", "artist": "Eminem", "bucket": "focus"} for i in range(30)]
    pool += [{"id": f"o{i}", "artist": f"Artist{i % 10}", "bucket": "other"} for i in range(40)]
    picked = pool[:30]                                   # the model took only named-artist songs
    out = promptmix.rebalance(picked, pool, 14, 2)
    assert len(out) == 30
    assert sum(1 for t in out if t["bucket"] == "focus") <= 16 + 0
    per = {}
    for t in out:
        if t["bucket"] != "focus":
            per[t["artist"]] = per.get(t["artist"], 0) + 1
    assert max(per.values()) <= 2
    assert len({t["id"] for t in out}) == 30


def test_rebalance_leaves_a_good_mix_alone():
    pool = [{"id": "a", "artist": "X", "bucket": "focus"}, {"id": "b", "artist": "Y", "bucket": "other"}]
    assert promptmix.rebalance(pool, pool, 1, 2) == pool
