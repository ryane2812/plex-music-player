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


# ---- artist radio: about 75% the artist (own songs, features, collaborators), about 25% similar artists ----

def _lib():
    ts = [T(i, "Logic") for i in range(40)]                       # Logic's own songs: ids 0-39
    ts += [T(100 + i, "Eminem") for i in range(10)]               # a collaborator's songs
    ts += [T(200 + i, f"Sim{i % 8}") for i in range(40)]          # similar artists
    by_id = {t["id"]: t for t in ts}
    by_artist = {}
    for t in ts:
        by_artist.setdefault(t["artist_id"], []).append(t)
    return by_id, by_artist


def _batch(length=40, exclude=(), stats=None, features=(), collab=("Eminem",), sims=True, seed=1):
    by_id, by_artist = _lib()
    lists = [[str(200 + i) for i in range(40)]] if sims else []
    return radio.build_artist("Logic", length, exclude, by_id, by_artist, {}, stats or {}, list(features), [], set(collab),
                              lists, random.Random(seed))


def test_artist_radio_is_about_75_percent_the_artist():
    out = _batch(40)
    own = sum(1 for t in out if t["artist"] == "Logic")
    collab = sum(1 for t in out if t["artist"] == "Eminem")
    sim = sum(1 for t in out if t["artist"].startswith("Sim"))
    assert len(out) == 40
    assert sim == 10 and collab == 4 and own == 26
    assert (own + collab) / len(out) == 0.75


def test_artist_radio_starts_with_the_artist_and_spreads_similar_songs_out():
    out = _batch(40)
    assert out[0]["artist"] == "Logic"
    kinds = ["s" if t["artist"].startswith("Sim") else "x" for t in out]
    # the 25% is not bunched up at the end: every window of 8 songs has at least one
    assert all("s" in kinds[i:i + 8] for i in range(0, len(kinds) - 8))


def test_artist_radio_includes_songs_they_are_a_guest_on():
    feat = [T(500 + i, "Nas") for i in range(30)]
    out = _batch(40, features=feat)
    assert any(t["artist"] == "Nas" for t in out)


def test_artist_radio_leaves_out_never_broken_and_already_queued():
    stats = {"0": {"never": True, "grades": []}, "1": {"flag": "broken", "grades": []}}
    out = _batch(40, exclude=["2", "3"], stats=stats)
    ids = {t["id"] for t in out}
    assert {"0", "1", "2", "3"}.isdisjoint(ids)
    assert len(ids) == len(out)


def test_artist_radio_without_similar_songs_plays_only_the_artist():
    out = _batch(30, sims=False)
    assert len(out) == 30 and not any(t["artist"].startswith("Sim") for t in out)


def test_artist_radio_with_few_songs_repeats_older_ones_instead_of_stopping():
    by_id = {str(i): T(i, "Tiny") for i in range(6)}
    by_artist = {"Tiny": list(by_id.values())}
    queued = ["0", "1", "2", "3", "4", "5"]            # everything is already in the queue, oldest first
    out = radio.build_artist("Tiny", 10, queued, by_id, by_artist, {}, {}, [], [], set(), [], random.Random(4))
    ids = [t["id"] for t in out]
    assert ids and {"4", "5"}.isdisjoint(ids)           # the two most recently queued are left alone


def test_collaborators_are_hosts_of_their_features_and_guests_on_their_songs():
    feats_of_seed = [{"id": "f1", "artist_id": "host"}]
    index = {"guest": [{"id": "g1", "artist_id": "seed"}], "other": [{"id": "o1", "artist_id": "x"}]}
    assert radio.collaborators("seed", index, feats_of_seed) == {"host", "guest"}


def test_artist_shuffle_has_every_song_including_features_and_drops_never_and_broken():
    by_artist = {"a": [T(i, "A") for i in range(6)]}
    by_album = {"sh": [{"id": "90", "title": "x", "artist": "B", "artist_id": "b", "album": "sh", "album_id": "sh"}]}
    stats = {"0": {"never": True, "grades": []}, "1": {"flag": "broken", "grades": []}, "2": {"flag": "explicit", "grades": []}}
    feats = [{"id": "50", "title": "ft", "artist": "C", "artist_id": "c"}]
    out = radio.artist_songs("a", by_artist, by_album, stats, feats, [{"id": "sh"}], random.Random(1))
    assert {t["id"] for t in out} == {"2", "3", "4", "5", "50", "90"}
