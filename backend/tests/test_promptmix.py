import random
from app import promptmix, staged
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


def test_split_and_albums():
    matched, focus, others = promptmix.split_library(_tracks(), {}, "mostly Logic and Eminem")
    assert set(matched) == {"Logic", "Eminem"}
    assert focus and all(t["artist"] in ("Logic", "Eminem") for t in focus)
    assert "Logic" not in others and "Drake" in others
    albums = staged.albums_of(others, ["Drake", "Nas"])
    assert {a["artist"] for a in albums} == {"Drake", "Nas"} and all(a["tracks"] for a in albums)


def test_never_excluded():
    stats = {"Logic0": {"grades": [], "never": True}}
    _m, focus, _o = promptmix.split_library(_tracks(), stats, "Logic")
    assert all(t["id"] != "Logic0" for t in focus)


def test_variety_params_and_sample():
    assert promptmix._params(0)["per_artist"] == 2 and promptmix._params(100)["per_artist"] == 4
    assert promptmix._params(100)["sample"] > promptmix._params(0)["sample"]
    _m, _f, others = promptmix.split_library(_tracks(), {}, "Logic")
    assert set(staged.sample_artists(others, 100, 0, random.Random(2))) <= set(others)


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


def _fake_library(monkeypatch, ask):
    lib = []
    for ai, a in enumerate(["Logic", "Eminem"] + [f"Artist{i}" for i in range(40)]):
        for al in range(3):
            for n in range(6):
                lib.append({"id": f"{ai}-{al}-{n}", "title": f"s{n}", "artist": a, "album": f"al{al}"})
    monkeypatch.setattr(promptmix.db, "connect", lambda: None)
    monkeypatch.setattr(promptmix.mix_job, "llm_config", lambda c: ("http://x/v1", "", "nvidia-nemotron-3.5-bolt-e4b-4gb"))
    monkeypatch.setattr(promptmix.mix_job, "all_tracks", lambda: lib)
    monkeypatch.setattr(promptmix.mix_job, "load_stats", lambda c: {})
    monkeypatch.setattr(staged, "_ask", ask)


def test_run_builds_a_playlist_in_stages(monkeypatch):
    asked = []

    def ask(base, key, model, msgs, timeout, max_tokens, retry=True):
        asked.append((msgs[0]["content"], max_tokens))
        n = len([l for l in msgs[1]["content"].splitlines() if "|" in l])
        return '{"ids":' + str(list(range(1, n + 1))) + "}"            # take the first ones, more than asked for
    _fake_library(monkeypatch, ask)
    out = promptmix._run("Logic and similar", 30, 50, None, False)
    assert len(out["tracks"]) == 30 and len({t["id"] for t in out["tracks"]}) == 30
    assert any(t["artist"] == "Logic" for t in out["tracks"])
    assert all(a != b for a, b in zip([t["artist"] for t in out["tracks"]], [t["artist"] for t in out["tracks"]][1:]))
    assert any("number|artist - album" in m for m, _ in asked) and any("number|artist - title" in m for m, _ in asked)
    assert all(mt >= 2000 for _m, mt in asked)                          # room to think and still answer
    assert all("/no_think" in m for m, _ in asked)                      # nemotron is told to skip thinking


def test_run_fails_clearly_when_every_reply_is_empty(monkeypatch):
    import pytest
    _fake_library(monkeypatch, lambda *a, **k: "")
    with pytest.raises(RuntimeError, match="could not be read"):
        promptmix._run("Logic and similar", 30, 50, None, False)


def test_exclusions_are_parsed_from_the_wording():
    lib = ["Logic", "Nas", "Eminem", "Lil Nas X", "Drake"]
    text, ex = promptmix.parse_exclusions("logic and similar no Nas", lib)
    assert ex == ["Nas"] and "nas" not in text.lower()
    assert set(promptmix.parse_exclusions("mostly logic, without nas or eminem", lib)[1]) == {"Nas", "Eminem"}
    assert promptmix.parse_exclusions("logic but not nas, plus some drake", lib)[1] == ["Nas"]
    assert promptmix.parse_exclusions("songs with no swearing", lib)[1] == []        # nothing in the library named
    assert promptmix.parse_exclusions("logic and drake", lib)[1] == []


def test_excluded_artist_is_left_out_everywhere():
    tr = _tracks() + [{"id": "c1", "title": "Collab (feat. Nas)", "artist": "Logic", "album": "x"},
                      {"id": "c2", "title": "Joint", "artist": "Logic, Nas", "album": "x"},
                      {"id": "ln", "title": "Old Town", "artist": "Lil Nas X", "album": "x"}]
    tr += [{"id": f"nas{i}", "title": f"n{i}", "artist": "Nas", "album": "x"} for i in range(5)]
    matched, focus, others = promptmix.split_library(tr, {}, "logic and similar no Nas")
    assert matched == ["Logic"] and "Nas" not in others
    ids = {t["id"] for t in focus} | {t["id"] for ts in others.values() for t in ts}
    assert not ({"c1", "c2"} | {f"nas{i}" for i in range(5)}) & ids
    assert "ln" in ids                                                      # Lil Nas X is a different artist
    matched, _f, others = promptmix.split_library(tr, {}, "logic and similar")
    assert "Nas" in others


def test_only_the_named_artist_unless_the_request_asks_for_more():
    for p in ("My favorite logic songs", "play some logic", "only logic", "logic songs I like", "best of logic no eminem"):
        assert promptmix.wants_only(p, ["Logic"]), p
    for p in ("logic and similar", "mostly logic", "songs like logic", "chill songs with some logic", "logic plus others"):
        assert not promptmix.wants_only(p, ["Logic"]), p
    assert not promptmix.wants_only("chill songs", [])


def test_features_count_as_the_artists_songs():
    want = {"logic"}
    assert promptmix.is_by({"artist": "Eminem", "title": "Homicide (feat. Logic)"}, want)
    assert promptmix.is_by({"artist": "Eminem", "title": "Homicide feat. Logic"}, want)
    assert promptmix.is_by({"artist": "Various Artists", "track_artist": "Logic", "title": "a"}, want)
    assert promptmix.is_by({"artist": "Juicy J", "track_artist": "Juicy J, Logic", "title": "a"}, want)
    assert not promptmix.is_by({"artist": "Chance the Rapper", "title": "Letters"}, want)
    assert not promptmix.is_by({"artist": "Logical", "title": "a"}, want)


def test_run_only_artist_has_nobody_else(monkeypatch):
    def ask(base, key, model, msgs, timeout, max_tokens, retry=True):
        return ""
    def good(base, key, model, msgs, timeout, max_tokens, retry=True):
        n = len([l for l in msgs[1]["content"].splitlines() if "|" in l])
        return '{"ids":' + str(list(range(1, n + 1))) + "}"
    _fake_library(monkeypatch, good)
    lib = promptmix.mix_job.all_tracks()
    for t in lib:
        t["title"] = t["id"]
    lib.append({"id": "ft", "title": "Guest spot (feat. Logic)", "artist": "Artist1", "album": "al0"})
    out = promptmix._run("My favorite logic songs", 40, 50, None, False)
    assert out["only"] and len(out["tracks"]) == 19          # 18 of Logic's own plus the feature
    assert {t["artist"] for t in out["tracks"]} == {"Logic", "Artist1"}
    assert [t["id"] for t in out["tracks"] if t["artist"] != "Logic"] == ["ft"]
    assert "all of them" in out["note"]
    assert len(promptmix._run("only logic", 10, 50, None, False)["tracks"]) == 10
