import random

from app import mix
from app.ranking import Grade


def tracks(n):
    return [{"id": str(i), "title": f"T{i}", "artist": f"A{i % 7}", "album": "X"} for i in range(n)]


def test_pool_excludes_never_flagged_and_avoid():
    t = tracks(10)
    stats = {
        "0": {"never": True},
        "1": {"flag": "broken"},
        "2": {"flag": "removal"},
        "3": {"flag": "explicit"},  # stays eligible
        "4": {"grades": [Grade.STRONG] * 6},  # avoid
    }
    pool = mix.build_pool(t, stats, "balanced", 5, random.Random(1))
    ids = {p["id"] for p in pool}
    assert not ids & {"0", "1", "2", "4"}
    assert "3" in ids


def test_style_changes_familiar_share():
    t = tracks(300)
    stats = {str(i): {"grades": [Grade.FINISHED] * 10} for i in range(150)}  # 150 loved
    rng = random.Random(2)
    fam = mix.build_pool(t, stats, "familiar", 25, rng)
    exp = mix.build_pool(t, stats, "exploratory", 25, rng)
    share = lambda p: sum(1 for x in p if x["bucket"] == "familiar") / len(p)
    assert share(fam) > 0.7 > 0.3 > share(exp) - 0.01 or share(fam) > share(exp) + 0.4


def test_cold_start_still_fills_pool():
    pool = mix.build_pool(tracks(120), {}, "balanced", 20, random.Random(3))
    assert len(pool) == 60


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
