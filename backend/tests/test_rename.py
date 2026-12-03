import os

from app import rename


def trk(i, title, num, album="Album", artist="Artist", aa="Artist", disc=None, path=None):
    return {"track_id": str(i), "title": title,
            "path": path or f"/music/lib/Messy/{i}.mp3",
            "tags": {"title": title, "tracknumber": str(num) if num else "", "album": album, "artist": artist,
                     "albumartist": aa, "discnumber": disc}}


ROOT = ["/music/lib"]


def test_clean():
    assert rename.clean("AC/DC: Back?") == "AC_DC - Back_"
    assert rename.clean("  .Hidden. ") == "Hidden"
    assert rename.clean("...") is None


def test_basic_plan():
    rows = rename.plan_tracks([trk(1, "Intro", 1), trk(2, "Song", 2)], ROOT)
    assert rows[0]["new"] == "/music/lib/Artist/Album/01 - Intro.mp3"
    assert rows[1]["status"] == "ok"


def test_multidisc_and_various_artists():
    rows = rename.plan_tracks([trk(1, "A", 1, disc="1/2", aa="", artist="X"), trk(2, "B", 1, disc="2/2", aa="", artist="Y")], ROOT)
    assert rows[0]["new"] == "/music/lib/Various Artists/Album/1-01 - A.mp3"
    assert rows[1]["new"].endswith("2-01 - B.mp3")


def test_skips_incomplete_and_outside():
    rows = rename.plan_tracks([trk(1, "A", None), trk(2, "B", 1, album=""), trk(3, "C", 1, path="/elsewhere/c.mp3")], ROOT)
    st = {r["track_id"]: r["status"] for r in rows}
    assert st == {"1": "no track number", "2": "no album tag", "3": "outside the library folder"}
    assert all(r["new"] is None for r in rows)


def test_same_name_collision_and_no_change():
    rows = rename.plan_tracks([trk(1, "Same", 1), trk(2, "Same", 1)], ROOT)
    assert all(r["status"] == "two songs would get the same name" for r in rows)
    rows = rename.plan_tracks([trk(1, "Song", 1, path="/music/lib/Artist/Album/01 - Song.mp3")], ROOT)
    assert rows[0]["status"] == "no change"


def test_to_plex_path():
    assert rename.to_plex_path("/music/lib/A/B/01 - C.mp3", "/music/lib", "/mnt/user/Music") == "/mnt/user/Music/A/B/01 - C.mp3"


def test_sidecar_and_prune(tmp_path):
    src = tmp_path / "lib" / "Messy"
    src.mkdir(parents=True)
    (src / "1.mp3").write_text("x")
    (src / "cover.jpg").write_text("x")
    (src / "notes.pdf").write_text("x")
    rows = [{"old": str(src / "1.mp3"), "new": str(tmp_path / "lib" / "A" / "B" / "01 - X.mp3"), "status": "ok"}]
    moves = rename.sidecar_moves(rows)
    assert moves == [(str(src / "cover.jpg"), str(tmp_path / "lib" / "A" / "B" / "cover.jpg"))]
    (src / "1.mp3").unlink()
    (src / "cover.jpg").unlink()
    (src / "notes.pdf").unlink()
    rename.prune_empty([str(src)], str(tmp_path / "lib"))
    assert not src.exists() and (tmp_path / "lib").exists()


def test_single_song_without_track_number_can_move():
    r = rename.plan_tracks([trk(1, "Intro", None)], ROOT)[0]
    assert r["status"] == "no track number"
    r = rename.plan_tracks([trk(1, "Intro", None)], ROOT, allow_unnumbered=True)[0]
    assert r["status"] == "ok" and r["new"].endswith("/Intro.mp3")



def test_companion_files_follow_the_song(tmp_path):
    d = tmp_path / "lib" / "Old"; d.mkdir(parents=True)
    (d / "251 - Song.mp3").write_text("a"); (d / "251 - Song.info.json").write_text("{}"); (d / "other.txt").write_text("x")
    rows = [{"status": "ok", "old": str(d / "251 - Song.mp3"), "new": str(tmp_path / "lib" / "A" / "B" / "01 - Song.mp3")}]
    mv = rename.sidecar_moves(rows)
    assert (str(d / "251 - Song.info.json"), str(tmp_path / "lib" / "A" / "B" / "01 - Song.info.json")) in mv
    assert all(not m[0].endswith("other.txt") for m in mv)
