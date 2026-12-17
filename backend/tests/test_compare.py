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


def _row(tid, title, album_id, album, number, explicit=None, kind="album", rank=2, dur=200, bitrate=256):
    return {"track_id": tid, "id": tid, "title": title, "album_id": album_id, "album": album, "number": number,
            "explicit": explicit, "kind": kind, "kind_rank": rank, "duration_s": dur, "bitrate": bitrate, "codec": "aac", "year": 2021}


def _yt():
    tr = lambda names: [{"video_id": n, "title": n, "number": i + 1} for i, n in enumerate(names)]  # noqa: E731
    return {"groups": [
        {"key": compare.edition_key("The Off-Season"), "section": "own", "editions": [
            {"browse_id": "OS", "title": "The Off-Season", "explicit": True, "tracks": tr(["95 south", "amari", "my life"])},
            {"browse_id": "OSD", "title": "The Off-Season (Deluxe)", "explicit": True, "tracks": tr(["95 south", "amari", "my life", "bonus"])}]},
        {"key": compare.edition_key("Single A"), "section": "own", "editions": [
            {"browse_id": "SA", "title": "Single A", "explicit": True, "tracks": tr(["amari"])}]},
    ]}


def test_find_dupes_flags_merged_album_extras_numbers_and_copies():
    rows = [_row("1", "95 South", "A", "The Off-Season", 1, explicit=1), _row("2", "95 South", "A", "The Off-Season", 1, explicit=0),
            _row("3", "My Life", "A", "The Off-Season", 2), _row("4", "Amari (Explicit)", "A", "The Off-Season", 2),
            _row("5", "Stray Song", "A", "The Off-Season", 9),
            _row("6", "Amari", "B", "Single A", 1, kind="single", rank=0)]
    out = compare.find_dupes(_yt(), rows)
    a = next(x for x in out["albums"] if x["album_id"] == "A")
    assert a["yt"]["browse_id"] == "OS" and a["too_many"] and a["repeats"] == 1 and not a["ok"]
    assert [t["track_id"] for t in a["extra"]] == ["5"]
    assert {(r["track_id"], r["from"], r["to"]) for r in a["renumber"]} == {("3", 2, 3)}
    d = {x["key"].split("#")[0]: x for x in out["dupes"]}
    south = d[compare.song_key("95 South")]
    assert south["keep"] == "1" and south["same_album"]                # the explicit copy is suggested
    amari = d[compare.song_key("Amari")]
    assert amari["keep"] == "4" and not amari["same_album"]          # the album copy over the single
    single = next(x for x in out["albums"] if x["album_id"] == "B")
    assert single["ok"] and single["yt"]["browse_id"] == "SA"


def test_find_dupes_uses_the_picked_edition_and_works_without_youtube():
    rows = [_row("1", "95 South", "A", "The Off-Season", 1), _row("2", "Amari", "A", "The Off-Season", 2),
            _row("3", "My Life", "A", "The Off-Season", 3)]
    a = compare.find_dupes(_yt(), rows, {"A": "OSD"})["albums"][0]
    assert a["yt"]["browse_id"] == "OSD" and a["missing"] == 1 and a["ok"]
    none = compare.find_dupes(None, rows)
    assert none["albums"][0]["yt"] is None and none["dupes"] == []


def test_suggest_keep_has_no_favourite_for_equal_copies():
    assert compare.suggest_keep([_row("1", "x", "A", "a", 1), _row("2", "x", "B", "b", 1)]) is None


def test_a_single_matched_by_its_song_does_not_take_the_albums_release():
    rows = [_row("9", "Amari", "S", "Amari", 1, kind="single", rank=0)]
    rows += [_row("1", "95 South", "A", "The Off-Season", 1), _row("2", "Amari", "A", "The Off-Season", 2), _row("3", "My Life", "A", "The Off-Season", 3)]
    for r in rows:
        r["year"] = 2020 if r["album_id"] == "S" else 2021      # the single comes first
    data = _yt()
    data["groups"] = data["groups"][:1]
    alb = {x["album_id"]: x for x in compare.find_dupes(data, rows)["albums"]}
    assert alb["A"]["yt"]["browse_id"] == "OS" and alb["A"]["ok"]


def test_same_title_different_lengths_are_different_songs():
    rows = [_row("1", "interlude", "A", "The Off-Season", 9, dur=133), _row("2", "Interlude", "B", "Cole World", 0, dur=100, bitrate=232),
            _row("3", "Interlude", "B", "Cole World", 5, dur=100.4)]
    d = compare.find_dupes(None, rows)["dupes"]
    assert len(d) == 1 and {c["track_id"] for c in d[0]["copies"]} == {"2", "3"} and not d[0]["lengths_differ"]


def test_not_duplicates_hides_the_group():
    rows = [_row("2", "Interlude", "B", "Cole World", 0, dur=100), _row("3", "Interlude", "B", "Cole World", 5, dur=100)]
    assert compare.find_dupes(None, rows, ignored=[["2", "3"]])["dupes"] == []
    rows.append(_row("4", "Interlude", "C", "Other", 1, dur=101))
    assert len(compare.find_dupes(None, rows, ignored=[["2", "3"]])["dupes"]) == 1     # a new copy shows the group again


def test_split_by_length_keeps_unknown_lengths_with_the_first_group():
    parts = compare.split_by_length([_row("1", "x", "A", "a", 1, dur=0), _row("2", "x", "A", "a", 1, dur=200), _row("3", "x", "A", "a", 1, dur=300)])
    assert [[c["track_id"] for c in p] for p in parts] == [["1", "2"], ["3"]]
