from app import db, moods


def test_words_to_moods():
    assert moods.words_to_moods("chill late night") == ["late-night", "chill"] or \
        set(moods.words_to_moods("chill late night")) == {"chill", "late-night"}
    assert moods.words_to_moods("gym bangers") == ["workout", "hype"] or set(moods.words_to_moods("gym bangers")) == {"workout", "hype"}
    assert moods.words_to_moods("Logic") == []


def test_clean_tags():
    assert moods.clean_tags(["Chill", "study", "nope", "dark", "sad", "happy"], "LOW") == (["chill", "focus", "dark"], "low")
    assert moods.clean_tags([], "loud") == ([], None)


def test_parse_reply():
    got = moods.parse_reply('{"songs":[{"id":1,"moods":["chill"],"energy":"low"},{"id":9,"moods":["sad"]},{"id":"2","moods":["x"]}]}', {1, 2})
    assert got == {1: (["chill"], "low")}


def test_user_correction_wins(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "m.db"))
    conn = db.connect()
    moods.save_model(conn, "5", ["chill"], "low")
    conn.commit()
    assert [m["mood"] for m in moods.track_moods(conn, "5")["moods"]] == ["chill"]
    moods.set_user(conn, "5", ["hype"], "high")
    assert not moods.save_model(conn, "5", ["sad"], "low")
    t = moods.track_moods(conn, "5")
    assert t["moods"] == [{"mood": "hype", "source": "user"}] and t["energy"] == "high" and t["edited"]
    assert moods.songs_with(conn, ["hype", "chill"]) == {"5": 1}


def test_tag_songs_marks_and_stops(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "m.db"))
    conn = db.connect()
    songs = [{"id": str(i), "artist": "A", "title": f"t{i}", "album": "x", "album_id": "al"} for i in range(30)]

    def ask(msgs):
        return '{"songs":[{"id":1,"moods":["party"],"energy":"high"}]}'
    n = moods.tag_songs(conn, songs, "", "", "m", {"al": ["Dance"]}, ask=ask)
    assert n == 2                                      # one per chunk of 25
    assert moods.untagged(conn, songs, 100) == []      # skipped songs are marked too, so they are not retried forever
    assert {m["mood"] for m in moods.track_moods(conn, "0")["moods"]} == {"party", "upbeat"}
