from datetime import datetime, timezone

import pytest

from app import compare, db, ytm


def test_mixes_and_remix_albums_are_left_out():
    for t in ["Club Hits (Dance Mix)", "The Remixes", "Everybody (Remixes)", "DJ Mix Vol. 2", "Karaoke Hits", "Lofi Lullabies",
              "Song (Sped Up)", "Workout Playlist"]:
        assert compare.is_mix(t), t
    for t in ["Everybody", "Bobby Tarantino II", "Young Sinatra: Welcome to Forever", "Mixtape Vol 1"]:
        assert not compare.is_mix(t), t


def test_edition_key_groups_editions():
    k = compare.edition_key("Everybody")
    assert compare.edition_key("Everybody (Deluxe)") == k
    assert compare.edition_key("Everybody [Expanded Edition]") == k
    assert compare.edition_key("Everybody - Deluxe") == k
    assert compare.edition_key("Everybody (2017 Remaster)") == k
    assert compare.edition_key("Under Pressure") != k


def test_song_key_ignores_feat_and_explicit():
    assert compare.song_key("Homicide (feat. Eminem)") == compare.song_key("Homicide")
    assert compare.song_key("Homicide (Explicit)") == compare.song_key("homicide")
    assert compare.song_key("Homicide - feat. Eminem") == compare.song_key("Homicide")


def _rel(bid, title, explicit, n, year=2017):
    return {"browse_id": bid, "title": title, "year": year, "explicit": explicit, "thumb": None,
            "tracks": [{"video_id": f"{bid}{i}", "title": f"Song {i}", "explicit": explicit} for i in range(n)]}


def test_group_drops_clean_when_explicit_exists_and_picks_biggest_explicit():
    g = compare.group_editions([_rel("a", "Everybody", False, 13), _rel("b", "Everybody (Deluxe)", True, 15),
                                _rel("c", "Everybody", True, 13), _rel("d", "Ultra 85", False, 16)])
    assert [x["key"] for x in g] == [compare.edition_key("Everybody"), compare.edition_key("Ultra 85")]
    eds = g[0]["editions"]
    assert [e["browse_id"] for e in eds] == ["b", "c"]            # the clean one is gone, biggest explicit first
    assert [e["browse_id"] for e in g[1]["editions"]] == ["d"]    # no explicit edition at all: keep it


def test_is_feature():
    me = {"id": "UCme", "name": "Logic"}
    other = {"id": "UCem", "name": "Eminem"}
    assert compare.is_feature({"artists": [other, me]}, "UCme", "Logic")
    assert not compare.is_feature({"artists": [me, other]}, "UCme", "Logic")
    assert not compare.is_feature({"artists": [other]}, "UCme", "Logic")
    assert compare.is_feature({"artists": [other, {"name": "logic"}]}, "UCme", "Logic")


def _data():
    return {"groups": [
        {"key": compare.edition_key("Everybody"), "section": "own", "editions": [
            {"browse_id": "b", "title": "Everybody", "year": 2017, "thumb": "t", "explicit": True,
             "tracks": [{"video_id": "v1", "title": "Hallelujah"}, {"video_id": "v2", "title": "Killing Spree (feat. X)"},
                        {"video_id": "v3", "title": "Confess"}]}]},
        {"key": compare.edition_key("Vinyl Days"), "section": "own", "editions": [
            {"browse_id": "c", "title": "Vinyl Days", "year": 2022, "thumb": None, "explicit": True,
             "tracks": [{"video_id": "v4", "title": "Tetris"}]}]},
        {"key": "feat-x", "section": "features", "editions": [
            {"browse_id": "x", "title": "Kamikaze", "year": 2018, "thumb": None, "explicit": True,
             "tracks": [{"video_id": "v5", "title": "Homicide"}]}]},
    ]}


def test_build_view_owned_partial_missing_and_library_only():
    tracks = [{"artist_id": "1", "album_id": "10", "title": "Hallelujah"}, {"artist_id": "1", "album_id": "10", "title": "Killing Spree"},
              {"artist_id": "1", "album_id": "11", "title": "Young Sinatra"}, {"artist_id": "2", "album_id": "20", "title": "Other"}]
    own = [{"id": "10", "title": "Everybody (Deluxe)", "year": 2017, "thumb": "/a", "tracks": 2},
           {"id": "11", "title": "Young Sinatra", "year": 2011, "thumb": "/b", "tracks": 1}]
    feats = [{"title": "Homicide (feat. Logic)"}]
    songs, albums = compare.library_side("1", tracks, own, feats, [])
    v = {x["key"]: x for x in compare.build_view(_data(), songs, albums)}
    ev = v[compare.edition_key("Everybody")]
    assert (ev["status"], ev["have"], ev["total"]) == ("partial", 2, 3)
    assert ev["library_album"]["id"] == "10"
    assert [t["owned"] for t in ev["editions"][0]["tracks"]] == [True, True, False]
    assert v[compare.edition_key("Vinyl Days")]["status"] == "missing"
    assert v["feat-x"]["status"] == "owned" and v["feat-x"]["section"] == "features"
    assert v["lib-11"]["status"] == "lib" and v["lib-11"]["library_album"]["id"] == "11"


def test_known_video_ids_count_as_owned():
    v = {x["key"]: x for x in compare.build_view(_data(), set(), [], {"v4"})}
    assert v[compare.edition_key("Vinyl Days")]["status"] == "owned"


def test_precheck_due():
    tz = timezone.utc
    at = lambda h, d=17: datetime(2026, 12, d, h, 10, tzinfo=tz)  # noqa: E731
    assert not compare.precheck_due({"on": False, "freq": "weekly", "last_run": None}, at(4))
    assert not compare.precheck_due({"on": True, "freq": "weekly", "last_run": None}, at(2))
    assert compare.precheck_due({"on": True, "freq": "weekly", "last_run": None}, at(4))
    last = at(4, 14).isoformat()
    assert not compare.precheck_due({"on": True, "freq": "weekly", "last_run": last}, at(4))
    assert compare.precheck_due({"on": True, "freq": "nightly", "last_run": last}, at(4))
    assert compare.precheck_due({"on": True, "freq": "weekly", "last_run": at(4, 10).isoformat()}, at(4))


class FakeYT:
    def get_artist(self, bid):
        return {"albums": {"results": [{"browseId": "A1", "title": "Everybody"}, {"browseId": "A2", "title": "Everybody (Deluxe)"},
                                       {"browseId": "A3", "title": "Party (Dance Mix)"}]},
                "singles": {"results": [{"browseId": "S1", "title": "Tetris"}]}, "songs": {"browseId": "VLsongs"}}

    def get_playlist(self, pid, limit=None):
        me, em = {"id": "UCme", "name": "Logic"}, {"id": "UCem", "name": "Eminem"}
        return {"tracks": [
            {"videoId": "f1", "title": "Homicide", "artists": [em, me], "album": {"id": "K1", "name": "Kamikaze"}},
            {"videoId": "f2", "title": "Not him", "artists": [em], "album": {"id": "K1", "name": "Kamikaze"}},
            {"videoId": "o1", "title": "Hallelujah", "artists": [me], "album": {"id": "A1", "name": "Everybody"}},
            {"videoId": "f3", "title": "Club song", "artists": [em, me], "album": {"id": "M1", "name": "Club (DJ Mix)"}}]}

    def get_album(self, bid):
        if bid == "K1":
            return {"title": "Kamikaze", "year": "2018", "artists": [{"name": "Eminem"}],
                    "tracks": [{"videoId": "f1", "title": "Homicide", "isExplicit": True, "trackNumber": 4},
                               {"videoId": "f2", "title": "Not him", "isExplicit": True, "trackNumber": 5}]}
        n = {"A1": 2, "A2": 3, "S1": 1}[bid]
        return {"title": {"A1": "Everybody", "A2": "Everybody (Deluxe)", "S1": "Tetris"}[bid], "year": "2017",
                "artists": [{"name": "Logic"}], "isExplicit": True,
                "tracks": [{"videoId": f"{bid}-{i}", "title": f"Song {i}", "isExplicit": True, "trackNumber": i + 1} for i in range(n)]}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(ytm, "client", lambda: FakeYT())
    monkeypatch.setattr(compare, "PAUSE", 0)
    compare.STATE.clear()


def test_check_stores_releases_and_features_without_mixes(fake):
    assert compare.check("1", "Logic", browse_id="UCme")
    st = compare.STATE["1"]
    assert not st["running"] and not st["error"]
    s = compare.stored("1")
    groups = s["data"]["groups"]
    own = [g for g in groups if g["section"] == "own"]
    feats = [g for g in groups if g["section"] == "features"]
    assert [g["editions"][0]["title"] for g in own] == ["Everybody (Deluxe)", "Tetris"]   # editions grouped, dance mix gone
    assert len(own[0]["editions"]) == 2
    assert len(feats) == 1 and [t["video_id"] for t in feats[0]["editions"][0]["tracks"]] == ["f1"]
    t = feats[0]["editions"][0]["tracks"][0]
    assert t["album_artist"] == "Eminem" and t["number"] == 4
    # the hand-picked artist is remembered
    row = db.connect().execute("SELECT browse_id FROM ytm_artist WHERE name_norm='logic'").fetchone()
    assert row["browse_id"] == "UCme"
    got = compare.download_tracks("1", feats[0]["key"], "K1", ["f1", "zzz"])
    assert [x["video_id"] for x in got] == ["f1"]


def test_check_reports_an_unknown_artist(fake, monkeypatch):
    monkeypatch.setattr(ytm, "_browse_id", lambda yt, conn, name: None)
    compare.check("9", "Nobody")
    assert "could not find" in compare.STATE["9"]["error"]
