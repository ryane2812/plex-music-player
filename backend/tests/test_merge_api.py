"""The merge job with Plex and the file writes faked: duplicate choices, batches, undo."""
import time

import pytest

from app import db
from app.routes import merge as routes

TRACKS = [
    {"id": "10", "title": "Contemporary Man", "artist": "Action Bronson", "artist_id": "1", "album": "Blue Chips 2", "album_id": "a1", "number": 3},
    {"id": "11", "title": "Terry", "artist": "Action Bronson", "track_artist": "Action Bronson feat. Big Body Bes", "artist_id": "1", "album": "Mr. Wonderful", "album_id": "a2", "number": 4},
    {"id": "20", "title": "Baby Blue", "artist": "Action Bronson Feat. Chance the Rapper", "artist_id": "2", "album": "Mr. Wonderful", "album_id": "a3", "number": 5},
    {"id": "30", "title": "Contemporary Man", "artist": "Action Bronson x Party Supplies", "artist_id": "3", "album": "Blue Chips 2", "album_id": "a4", "number": 3},
] + [{"id": str(100 + i), "title": f"Song {i}", "artist": "Action Bronson x Party Supplies", "artist_id": "3", "album": "Blue Chips", "album_id": "a5", "number": i}
     for i in range(1, 31)]


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    c = db.connect()   # a library that has had a Checks scan (the preview once crashed on these rows)
    c.execute("INSERT INTO check_tracks(track_id, bitrate, codec, path) VALUES('10', 320, 'mp3', '/m/a.mp3'), ('30', 128, 'opus', '/m/b.opus')")
    c.commit()
    monkeypatch.setattr(routes, "_merge_artist_list", lambda: [
        {"id": "1", "name": "Action Bronson", "count": 2}, {"id": "2", "name": "Action Bronson Feat. Chance the Rapper", "count": 1},
        {"id": "3", "name": "Action Bronson x Party Supplies", "count": 31}])
    monkeypatch.setattr(routes.mix_job, "all_tracks", lambda: TRACKS)
    calls = {"tags": [], "moves": [], "trash": [], "undo": []}
    monkeypatch.setattr(routes, "tags_apply", lambda b: calls["tags"].append([c.track_id for c in b.changes]) or
                        {"batch_id": f"t{len(calls['tags'])}", "written": len(b.changes), "errors": []})
    monkeypatch.setattr(routes, "rename_apply", lambda b: calls["moves"].append(b.id.split(",")) or
                        {"batch_id": f"r{len(calls['moves'])}", "moved": 1, "errors": []})
    monkeypatch.setattr(routes, "files_delete", lambda b: calls["trash"].append(list(b.track_ids)) or {"moved": len(b.track_ids), "errors": []})
    monkeypatch.setattr(routes, "edit_undo", lambda tag_batch=None, rename_batch=None: calls["undo"].append((tag_batch, rename_batch)) or {})
    monkeypatch.setattr(routes, "_start_credits", lambda force=False: None)
    monkeypatch.setattr(routes.threading, "Timer", lambda *a, **k: type("T", (), {"daemon": True, "start": lambda self: None})())
    return calls


def _wait(mid):
    for _ in range(200):
        r = routes.merge_status(mid)
        if r["status"] != "running":
            return r
        time.sleep(0.02)
    raise AssertionError("merge did not finish")


def _run(**kw):
    body = routes.MergeApplyBody(main_id="1", artist_ids=["2", "3"], confirm_backup=True, **kw)
    return _wait(routes.merge_apply(body)["id"])


def test_needs_backup_tick(fake):
    with pytest.raises(routes.HTTPException):
        routes.merge_apply(routes.MergeApplyBody(main_id="1", artist_ids=["2"], song_ids=["20"]))


def test_batches_of_25_and_tag_fixes(fake):
    ids = ["20"] + [str(100 + i) for i in range(1, 31)]
    r = _run(song_ids=ids, tag_fix_ids=["11"])
    assert r["status"] == "done" and r["songs"] == 31 and r["tag_fixes"] == 1
    assert [len(x) for x in fake["tags"]] == [25, 7]
    # the tag fix is written but its file is not moved
    assert "11" in fake["tags"][1] and all("11" not in m for m in fake["moves"])
    assert len(r["batches"]) == 2


def test_unanswered_duplicate_is_left_alone(fake):
    _run(song_ids=["30"])
    assert fake["tags"] == [] and fake["trash"] == []


@pytest.mark.parametrize("act,trashed,merged", [("old", ["30"], False), ("new", ["10"], True),
                                                ("both", [], True), ("all", ["30", "10"], False)])
def test_duplicate_choices(fake, act, trashed, merged):
    _run(song_ids=["30"], dup_actions={"30": act})
    assert (fake["trash"][0] if fake["trash"] else []) == trashed
    assert any("30" in t for t in fake["tags"]) == merged


def test_undo_whole_merge_newest_first(fake):
    r = _run(song_ids=["20"] + [str(100 + i) for i in range(1, 31)])
    routes.merge_undo(r["id"])
    assert fake["undo"] == [("t2", "r2"), ("t1", "r1")]
    assert routes.merge_status(r["id"])["undone"]


def test_preview_with_scan_data(fake):
    p = routes._merge_plan("1", ["2", "3"], with_paths=False)
    dup = [s for s in p["songs"] if s["track_id"] == "30"][0]["dup"]
    assert dup["existing"]["codec"] == "mp3" and dup["incoming"]["bitrate"] == 128
