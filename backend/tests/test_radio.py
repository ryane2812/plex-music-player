import random

from app import radio


def T(i, artist):
    return {"id": str(i), "title": f"s{i}", "artist": artist, "artist_id": artist, "album": "a", "album_id": "a"}


def test_songs_close_to_many_seeds_score_highest():
    s = radio.score_candidates([["1", "2", "3"], ["2", "9", "1"]])
    assert s["2"] > s["9"] and s["1"] > s["3"]


def test_pick_drops_never_and_caps_each_artist():
    by_id = {str(i): T(i, "X" if i < 8 else "Y") for i in range(12)}
    score = {str(i): 12 - i for i in range(12)}
    stats = {"0": {"never": True, "grades": []}, "1": {"flag": "broken", "grades": []}}
    out = radio.pick(score, by_id, stats, 10, rng=random.Random(1))
    ids = [t["id"] for t in out]
    assert "0" not in ids and "1" not in ids
    assert sum(1 for t in out if t["artist"] == "X") <= 3
    assert sum(1 for t in out if t["artist"] == "Y") <= 3


def test_pick_skips_excluded_and_seed_songs():
    by_id = {str(i): T(i, f"A{i}") for i in range(6)}
    out = radio.pick({str(i): 1.0 for i in range(6)}, by_id, {}, 10, exclude={"2"}, seed_ids=("3",), rng=random.Random(2))
    assert {"2", "3"}.isdisjoint({t["id"] for t in out})


def test_spread_avoids_back_to_back_artists():
    ts = [T(1, "A"), T(2, "A"), T(3, "B"), T(4, "B"), T(5, "C")]
    out = radio.spread(ts)
    assert all(a["artist"] != b["artist"] for a, b in zip(out, out[1:]))
    assert len(out) == 5


def test_seed_tracks_prefers_liked_and_limits_count():
    by_artist = {"x": [T(i, "X") for i in range(20)]}
    seeds = radio.seed_tracks("artist", "x", by_artist, {}, {"7": {"like": True, "grades": []}}, random.Random(3))
    assert len(seeds) == 6 and "7" in seeds
    assert radio.seed_tracks("track", "5", {}, {}, {}) == ["5"]
