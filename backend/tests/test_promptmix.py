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


def test_split_and_albums():
    matched, focus, others = promptmix.split_library(_tracks(), {}, "mostly Logic and Eminem")
    assert set(matched) == {"Logic", "Eminem"}
    assert focus and all(t["artist"] in ("Logic", "Eminem") for t in focus)
    assert "Logic" not in others and "Drake" in others
    albums = promptmix.albums_of(others, ["Drake", "Nas"])
    assert {a["artist"] for a in albums} == {"Drake", "Nas"} and all(a["tracks"] for a in albums)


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


def test_cap_albums_spreads_over_artists():
    albums = [{"artist": f"A{i // 3}", "album": f"al{i}", "tracks": [], "tier": "neutral" if i % 5 else "loved"} for i in range(30)]
    picked = albums[:6]                                                 # the model took six albums of two artists
    out = promptmix.cap_albums(picked, albums, 6)
    assert len(out) == 6 and len({a["artist"] for a in out}) == 6
    assert len(promptmix.cap_albums(picked, albums, 25)) == 25          # relaxes the one-per-artist cap when it must


def test_chunked_and_quota():
    assert promptmix.chunked([], 50) == []
    parts = promptmix.chunked(list(range(130)), 50)
    assert [len(p) for p in parts] == [44, 44, 42] and sum(parts, []) == list(range(130))
    q = promptmix.split_quota(10, [44, 44, 42])
    assert sum(q) == 10 and all(x > 0 for x in q)
    assert promptmix.split_quota(99, [3, 4]) == [3, 4]
    assert promptmix.split_quota(5, []) == []


def _item(i, artist, bucket="other", tier="neutral"):
    return {"id": f"{artist}{i}", "title": f"t{i}", "artist": artist, "bucket": bucket, "tier": tier}


def test_finish_caps_tops_up_and_spreads():
    pool = [_item(i, "Eminem", "focus") for i in range(6)] + [_item(i, f"A{i % 4}") for i in range(20)]
    picked = [_item(i, "A0") for i in range(5)] + pool[:3]              # the model took 5 songs of one other artist
    out = promptmix.finish(picked, pool, 12, 2, 3, random.Random(3))
    assert len(out) == 12 and len({t["id"] for t in out}) == 12
    per = {}
    for t in out:
        if t["bucket"] != "focus":
            per[t["artist"]] = per.get(t["artist"], 0) + 1
    assert max(per.values()) <= 3                                       # cap of 2 only relaxed if the pool runs dry
    assert sum(1 for t in out if t["bucket"] == "focus") == 3           # named artists stay at their share
    assert all(a["artist"] != b["artist"] for a, b in zip(out, out[1:]))


def test_pick_chunk_keeps_valid_ids_and_fills_the_rest(monkeypatch):
    ctx = {"base": "b", "key": "", "model": "m", "ok": 0, "errors": 0, "calls": 0, "short": 0}
    items = [_item(i, f"X{i}", tier="loved" if i == 5 else "neutral") for i in range(10)]
    monkeypatch.setattr(promptmix, "_ask", lambda *a, **k: '{"ids":[2, 99, "x", 2, 4]}')
    got = promptmix.pick_chunk(ctx, items, 4, [])
    assert [t["id"] for t in got[:2]] == ["X11", "X33"] and len(got) == 4 and len({t["id"] for t in got}) == 4
    assert "X55" in {t["id"] for t in got}                               # filled with the best-liked leftover
    assert ctx["ok"] == 1 and ctx["short"] == 1


def test_pick_chunk_gives_up_only_when_the_model_is_unreachable(monkeypatch):
    import pytest
    ctx = {"base": "b", "key": "", "model": "m", "ok": 0, "errors": 0, "calls": 0, "short": 0}

    def boom(*a, **k):
        raise RuntimeError("the model did not answer")
    monkeypatch.setattr(promptmix, "_ask", boom)
    items = [_item(i, "X") for i in range(5)]
    assert len(promptmix.pick_chunk(ctx, items, 2, [])) == 2            # first failure: carry on with a fill
    with pytest.raises(RuntimeError):
        promptmix.pick_chunk(ctx, items, 2, [])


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
    monkeypatch.setattr(promptmix, "_ask", ask)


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
