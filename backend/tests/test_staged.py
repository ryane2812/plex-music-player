import random

from app import staged


def test_cap_albums_spreads_over_artists():
    albums = [{"artist": f"A{i // 3}", "album": f"al{i}", "tracks": [], "tier": "neutral" if i % 5 else "loved"} for i in range(30)]
    picked = albums[:6]                                                 # the model took six albums of two artists
    out = staged.cap_albums(picked, albums, 6)
    assert len(out) == 6 and len({a["artist"] for a in out}) == 6
    assert len(staged.cap_albums(picked, albums, 25)) == 25          # relaxes the one-per-artist cap when it must


def test_chunked_and_quota():
    assert staged.chunked([], 50) == []
    parts = staged.chunked(list(range(130)), 50)
    assert [len(p) for p in parts] == [44, 44, 42] and sum(parts, []) == list(range(130))
    q = staged.split_quota(10, [44, 44, 42])
    assert sum(q) == 10 and all(x > 0 for x in q)
    assert staged.split_quota(99, [3, 4]) == [3, 4]
    assert staged.split_quota(5, []) == []


def _item(i, artist, bucket="other", tier="neutral"):
    return {"id": f"{artist}{i}", "title": f"t{i}", "artist": artist, "bucket": bucket, "tier": tier}


def test_finish_caps_tops_up_and_spreads():
    pool = [_item(i, "Eminem", "focus") for i in range(6)] + [_item(i, f"A{i % 4}") for i in range(20)]
    picked = [_item(i, "A0") for i in range(5)] + pool[:3]              # the model took 5 songs of one other artist
    out = staged.finish(picked, pool, 12, 2, 3, random.Random(3))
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
    monkeypatch.setattr(staged, "_ask", lambda *a, **k: '{"ids":[2, 99, "x", 2, 4]}')
    got = staged.pick_chunk(ctx, items, 4, [])
    assert [t["id"] for t in got[:2]] == ["X11", "X33"] and len(got) == 4 and len({t["id"] for t in got}) == 4
    assert "X55" in {t["id"] for t in got}                               # filled with the best-liked leftover
    assert ctx["ok"] == 1 and ctx["short"] == 1


def test_pick_chunk_gives_up_only_when_the_model_is_unreachable(monkeypatch):
    import pytest
    ctx = {"base": "b", "key": "", "model": "m", "ok": 0, "errors": 0, "calls": 0, "short": 0}

    def boom(*a, **k):
        raise RuntimeError("the model did not answer")
    monkeypatch.setattr(staged, "_ask", boom)
    items = [_item(i, "X") for i in range(5)]
    assert len(staged.pick_chunk(ctx, items, 2, [])) == 2            # first failure: carry on with a fill
    with pytest.raises(RuntimeError):
        staged.pick_chunk(ctx, items, 2, [])


def test_nemotron_and_qwen3_are_told_not_to_think():
    assert staged._nothink("nvidia-nemotron-3.5-bolt-e4b-4gb") and staged._nothink("qwen3:8b")
    assert not staged._nothink("llama3")
    msgs = staged.build_song_messages([{"title": "a", "artist": "b"}], "x", [], 1, "qwen3:8b")
    assert "/no_think" in msgs[0]["content"] and "/no_think" in msgs[1]["content"]


def test_prompts_without_named_artists_do_not_mention_them():
    items = [{"artist": "A", "album": "B", "title": "C", "tier": "neutral"}]
    for msgs in (staged.build_artist_messages(items, "a daily mix", [], 1, "", "Songs you love"),
                 staged.build_album_messages(items, "a daily mix", [], 1, "", "Songs you love"),
                 staged.build_song_messages(items, "a daily mix", [], 1, "", True, "Songs you love")):
        assert "named artists" not in msgs[0]["content"] and "none" not in msgs[0]["content"].lower().split("named")[0]


def test_sample_artists_leans_to_liked():
    others = {f"A{i}": [{"tier": "loved" if i < 5 else "neutral"}] for i in range(50)}
    got = staged.sample_artists(others, 10, 0.6, random.Random(1))
    assert len(got) == 10 and sum(1 for a in got if int(a[1:]) < 5) >= 5
