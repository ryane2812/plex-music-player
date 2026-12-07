import random

from app import mix
from app.ranking import Grade


def tracks(n):
    return [{"id": str(i), "title": f"T{i}", "artist": f"A{i % 7}", "album": "X"} for i in range(n)]


def _all(focus, others):
    return {t["id"] for t in focus} | {t["id"] for v in others.values() for t in v}


def test_candidates_exclude_never_flagged_and_avoid():
    t = tracks(10)
    stats = {
        "0": {"never": True},
        "1": {"flag": "broken"},
        "2": {"flag": "removal"},
        "3": {"flag": "explicit"},  # stays eligible
        "4": {"grades": [Grade.STRONG] * 6},  # avoid
    }
    focus, others, _w = mix.daily_candidates(t, stats, "balanced", 5, random.Random(1))
    ids = _all(focus, others)
    assert not ids & {"0", "1", "2", "4"}
    assert "3" in ids


def test_style_changes_familiar_share_and_pool():
    t = tracks(300)
    stats = {str(i): {"grades": [Grade.FINISHED] * 10} for i in range(150)}  # 150 loved
    fam = mix.daily_candidates(t, stats, "familiar", 25, random.Random(2))
    exp = mix.daily_candidates(t, stats, "exploratory", 25, random.Random(2))
    assert fam[2] == 20 and exp[2] == 5
    assert len(fam[0]) > len(exp[0])                                   # more favourites offered for the familiar style
    assert all(x["tier"] in ("loved", "liked") for x in fam[0])
    assert all(x["tier"] not in ("loved", "liked") for v in exp[1].values() for x in v)


def test_cold_start_has_no_favourites_but_plenty_to_explore():
    focus, others, want_f = mix.daily_candidates(tracks(120), {}, "balanced", 20, random.Random(3))
    assert focus == [] and sum(len(v) for v in others.values()) == 120 and want_f == 10


def test_few_fresh_songs_are_topped_up_with_played_a_lot_ones():
    t = tracks(100)
    stats = {str(i): {"grades": [Grade.NEUTRAL] * 3} for i in range(95)}   # neutral but played a few times, so not "fresh"
    _f, others, _w = mix.daily_candidates(t, stats, "exploratory", 20, random.Random(4))
    assert sum(len(v) for v in others.values()) > 5


def test_parse_ids_handles_think_and_fences():
    text = '<think>hmm {"ids":["x"]}</think>\n```json\n{"ids":["1","2",3]}\n```'
    assert mix.parse_ids(text) == ["1", "2", "3"]
    assert mix.parse_ids("no json here") == []


def test_validate_drops_invalid_dupes_and_fails_when_too_few():
    pool = [{"id": str(i)} for i in range(10)]
    assert mix.validate(["1", "1", "2", "99", "3"], pool, 4) == ["1", "2", "3"]
    assert mix.validate(["99", "98", "1"], pool, 10) is None


def test_unheard_first():
    from app import mix_job
    m = {"tracks": [{"id": "1"}, {"id": "2"}, {"id": "3"}, {"id": "4"}]}
    out, n = mix_job.unheard_first(m, {"1", "3"})
    assert [t["id"] for t in out["tracks"]] == ["2", "4", "1", "3"] and n == 2
    out, n = mix_job.unheard_first(m, {"1", "2", "3", "4"})   # all heard: original order again
    assert [t["id"] for t in out["tracks"]] == ["1", "2", "3", "4"]
    assert mix_job.unheard_first(None, set()) == (None, 0)


def _job(monkeypatch, tmp_path, ask, n_artists=30):
    from app import db, mix_job, staged
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LLM_BASE_URL", "http://x/v1")
    monkeypatch.setenv("LLM_MODEL", "nvidia-nemotron-3.5-bolt-e4b-4gb")
    lib = [{"id": f"{a}-{n}", "title": f"s{n}", "artist": f"Artist{a}", "album": f"al{n // 4}"} for a in range(n_artists) for n in range(12)]
    monkeypatch.setattr(mix_job, "all_tracks", lambda: lib)
    stats = {t["id"]: {"grades": [Grade.FINISHED] * 8} for t in lib[:80]}      # 80 loved songs
    monkeypatch.setattr(mix_job, "load_stats", lambda c: stats)
    monkeypatch.setattr(staged, "_ask", ask)
    return mix_job, lib


def _first_ids(base, key, model, msgs, timeout, max_tokens, retry=True):
    n = len([x for x in msgs[1]["content"].splitlines() if "|" in x])
    return '{"ids":' + str(list(range(1, n + 1))) + "}"


def test_daily_mix_is_built_in_stages(monkeypatch, tmp_path):
    asked = []
    mix_job, lib = _job(monkeypatch, tmp_path, lambda *a, **k: (asked.append(a[3][0]["content"]), _first_ids(*a, **k))[1])
    m = mix_job.generate("test")
    ids = [t["id"] for t in m["tracks"]]
    assert m["source"] == "llm" and len(ids) == 50 and len(set(ids)) == 50
    loved = {t["id"] for t in lib[:80]}
    assert 15 <= len(loved & set(ids)) <= 35                            # balanced style: about half favourites
    arts = [t["artist"] for t in m["tracks"]]
    assert all(a != b for a, b in zip(arts, arts[1:]))
    assert any("number|artist - album" in s for s in asked) and any("number|artist - title" in s for s in asked)
    assert mix_job.state["stage"] == "" and not mix_job.state["generating"]


def test_daily_mix_survives_empty_replies_for_some_chunks(monkeypatch, tmp_path):
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        return "" if calls["n"] % 3 == 0 else _first_ids(*a, **k)       # every third answer is empty (a thinking model)
    mix_job, _lib = _job(monkeypatch, tmp_path, flaky)
    m = mix_job.generate("test")
    assert m["source"] == "llm" and len(m["tracks"]) == 50 and "filled in" in (m["note"] or "")


def test_daily_mix_falls_back_when_every_reply_is_empty(monkeypatch, tmp_path):
    mix_job, _lib = _job(monkeypatch, tmp_path, lambda *a, **k: "")
    m = mix_job.generate("test")                                         # first ever mix: ranked picks, not an error
    assert m["source"] == "fallback" and len(m["tracks"]) == 50 and "could not be read" in m["note"]
