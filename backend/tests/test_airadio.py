import json
import random

from app import airadio, db


def T(i, artist, album="a", title=None):
    return {"id": str(i), "title": title or f"song {i}", "artist": artist, "artist_id": "id-" + artist, "album": album,
            "album_id": f"al-{artist}-{album}", "duration_s": 200}


def library():
    tracks, n = [], 0
    for artist, count in (("Logic", 60), ("Big Sean", 40), ("Eminem", 40), ("Drake", 40), ("Nas", 40)) + tuple((f"Sim{k}", 10) for k in range(10)):
        for i in range(count):
            album = "Bobby Tarantino" if artist == "Logic" and i < 12 else "other"
            tracks.append(T(n, artist, album, "1-800" if artist == "Logic" and i == 0 else None))
            n += 1
    lib = {"tracks": tracks, "by_id": {t["id"]: t for t in tracks}, "by_artist": {}, "by_album": {}}
    for t in tracks:
        lib["by_artist"].setdefault(t["artist_id"], []).append(t)
        lib["by_album"].setdefault(t["album_id"], []).append(t)
    return lib


def credits_for(aid):
    # Logic is a guest on one Big Sean song, so Big Sean counts as a collaborator
    lib = library()
    if aid != "id-Logic":
        return {"features": [], "shared_albums": [], "index": {}}
    feat = [lib["by_artist"]["id-Big Sean"][0]]
    return {"features": feat, "shared_albums": [], "index": {"id-Logic": feat}}


def similar_for(tid):
    lib = library()
    return [t["id"] for a in ["Drake", "Nas"] + [f"Sim{k}" for k in range(10)] for t in lib["by_artist"]["id-" + a]]


def batch_for(text, parsed, length=60, rng=None):
    lib = library()
    rec = airadio.make_recipe(text, parsed, lib["tracks"])
    p, score = airadio.pools(rec, lib, {}, credits_for, similar_for, rng=random.Random(1))
    return rec, airadio.build_batch(rec, p, score, {}, length, rng=rng or random.Random(2))


def test_parse_reply_checks_everything():
    r = airadio.parse_reply('sure: {"kind":"artist_friends","artists":["Logic"],"moods":["gym","nonsense"],"energy":"HIGH"}')
    assert r["kind"] == "artist_friends" and r["artists"] == ["Logic"] and r["moods"] == ["workout"] and r["energy"] == "high"
    assert airadio.parse_reply("no json here") is None
    assert airadio.parse_reply('{"kind":"weird"}') is None


def test_logic_and_friends_shares_and_first_song():
    rec, batch = batch_for("Logic and friends", {"kind": "artist_friends", "artists": ["Logic"]})
    assert rec["shares"] == {"seed": 70, "collaborators": 20, "similar": 10}
    buckets = [b for b, _ in batch]
    assert len(batch) == 60 and batch[0][1]["artist"] == "Logic"
    assert 38 <= buckets.count("seed") <= 46 and 10 <= buckets.count("collaborators") <= 14 and 4 <= buckets.count("similar") <= 8
    assert {t["artist"] for b, t in batch if b == "collaborators"} == {"Big Sean"}
    assert {t["artist"] for b, t in batch if b == "similar"} <= {"Drake", "Nas"} | {f"Sim{k}" for k in range(10)}


def test_mostly_gives_more_of_the_artist():
    plain = airadio.make_recipe("Logic and friends", {"kind": "artist_friends", "artists": ["Logic"]}, library()["tracks"])
    mostly = airadio.make_recipe("mostly Logic with some friends", {"kind": "artist_friends", "artists": ["Logic"]}, library()["tracks"])
    assert mostly["shares"]["seed"] > plain["shares"]["seed"]


def test_songs_like_album_and_presets():
    rec, batch = batch_for("songs like Bobby Tarantino", {"kind": "like", "albums": ["Bobby Tarantino"]})
    assert rec["seeds"]["albums"][0]["title"] == "Bobby Tarantino" and rec["preset"] == "mostly_sound"
    assert sum(1 for b, _ in batch if b == "similar") >= 38
    airadio.set_preset(rec, "same_circle")
    assert set(rec["shares"]) >= {"seed", "collaborators"} and rec["shares"].get("similar", 0) == 0
    lib = library()
    p, score = airadio.pools(rec, lib, {}, credits_for, similar_for)
    after = airadio.build_batch(rec, p, score, {}, 40, rng=random.Random(3))
    assert {t["artist"] for _, t in after} <= {"Logic", "Big Sean"}


def test_song_seed_plays_first():
    rec, batch = batch_for("songs like 1-800", {"kind": "like", "songs": ["1-800 by Logic"]})
    assert batch[0][1]["title"] == "1-800"


def test_sliders_and_three_skips():
    rec = airadio.make_recipe("Logic and friends", {"kind": "artist_friends", "artists": ["Logic"]}, library()["tracks"])
    airadio.set_shares(rec, {"seed": 50, "collaborators": 50, "similar": 0})
    assert rec["shares"] == {"seed": 50, "collaborators": 50, "similar": 0}
    rec["bucket_of"] = {"a": "collaborators", "b": "collaborators", "c": "collaborators"}
    assert airadio.feedback(rec, "a", "skip") is None and airadio.feedback(rec, "b", "skip") is None
    note = airadio.feedback(rec, "c", "skip")
    assert note and note.startswith("Fewer collaborators") and rec["shares"]["collaborators"] == 40
    assert sum(rec["shares"].values()) == 100 and rec["shares"]["seed"] == 60


def test_heart_raises_bucket():
    rec = airadio.make_recipe("Logic and friends", {"kind": "artist_friends", "artists": ["Logic"]}, library()["tracks"])
    rec["bucket_of"] = {"x": "similar"}
    assert airadio.feedback(rec, "x", "heart").startswith("More")
    assert rec["shares"]["similar"] == 15 and sum(rec["shares"].values()) == 100


def test_never_and_excluded_left_out():
    lib = library()
    rec = airadio.make_recipe("Logic and friends but no Big Sean", {"kind": "artist_friends", "artists": ["Logic"], "exclude": ["Big Sean"]},
                              lib["tracks"])
    stats = {t["id"]: {"never": True, "grades": []} for t in lib["by_artist"]["id-Logic"][:30]}
    p, score = airadio.pools(rec, lib, stats, credits_for, similar_for)
    batch = airadio.build_batch(rec, p, score, stats, 60, rng=random.Random(4), ex_artists=rec["exclude"])
    assert not any(t["artist"] == "Big Sean" for _, t in batch)
    assert not any(t["id"] in stats for _, t in batch)


def test_looks_like_request():
    names = airadio.library_names(library()["tracks"])
    assert not airadio.looks_like_request("Logic", names)
    assert not airadio.looks_like_request("1-800", names)
    assert airadio.looks_like_request("Logic and friends", names)
    assert airadio.looks_like_request("songs like Bobby Tarantino", names)
    assert airadio.looks_like_request("chill late night", names)
    assert airadio.looks_like_request("stuff I loved in 2024", names)


def test_rule_kind_and_history():
    assert airadio.rule_kind("Logic and friends") == "artist_friends"
    assert airadio.rule_kind("songs like 1-800") == "like"
    assert airadio.rule_kind("stuff I loved in 2024") == "history"
    assert airadio.rule_kind("gym") == "mood"
    assert airadio.rule_history("stuff I loved in 2024") == {"filter": "loved", "from": "2024-01-01", "to": "2024-12-31"}


def test_history_by_year():
    from datetime import datetime, timezone
    lib = library()
    d24, d23 = datetime(2024, 5, 1, tzinfo=timezone.utc), datetime(2023, 5, 1, tzinfo=timezone.utc)
    hist = {"0": {"finished": 3, "last": d24, "dates": [d24]}, "1": {"finished": 3, "last": d23, "dates": [d23]}}
    stats = {"0": {"like": True, "grades": []}, "1": {"like": True, "grades": []}}
    ids = airadio.history_ids({"filter": "loved", "from": "2024-01-01", "to": "2024-12-31"}, hist, stats, lib["tracks"])
    assert ids == ["0"]


def test_offline_falls_back_to_artist_radio(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(airadio, "library", library)

    def down(msgs):
        raise OSError("connection refused")
    out = airadio.start("Logic and friends", credits_for, ask=down)
    assert out["offline"] and out["fallback"]["name"] == "Logic" and "offline" in out["message"]
    out = airadio.start("something chill", credits_for, ask=down)
    assert out["offline"] and out["tracks"] == [] and "Nothing was played" in out["message"]


def test_start_more_update_round_trip(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(airadio, "library", library)
    monkeypatch.setattr(airadio.radio, "_similar_ids", lambda srv, tid: similar_for(tid))
    monkeypatch.setattr("app.plex.server", lambda: None)
    monkeypatch.setattr("app.mix_job.load_stats", lambda conn: {})
    out = airadio.start("Logic and friends", credits_for,
                        ask=lambda m: json.dumps({"kind": "artist_friends", "artists": ["logic"]}), rng=random.Random(5))
    assert out["tracks"][0]["artist"] == "Logic" and out["card"]["shares"][0]["pct"] == 70
    more = airadio.more(out["id"], credits_for, 40, [t["id"] for t in out["tracks"]], rng=random.Random(6))
    assert len(more["tracks"]) == 40 and not ({t["id"] for t in more["tracks"]} & {t["id"] for t in out["tracks"]})
    up = airadio.update(out["id"], preset=None, shares={"seed": 100, "collaborators": 0, "similar": 0})
    assert up["card"]["shares"][0]["pct"] == 100
