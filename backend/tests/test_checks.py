from app import checks


def row(i, title="Song", artist="Artist", album="Album", number=1, ms=200000, br=320, codec="mp3"):
    return {"track_id": str(i), "title": title, "artist": artist, "album": album, "number": number,
            "duration_ms": ms, "bitrate": br, "codec": codec}


def test_missing_reasons():
    assert checks.missing_reasons(row(1)) == []
    assert checks.missing_reasons(row(1, album="[Unknown Album]", number=None)) == ["No album", "No track number"]
    assert "No artist" in checks.missing_reasons(row(1, artist=""))


def test_duplicates_pick_best_and_ignore_different_lengths():
    rows = [row(1, br=128), row(2, codec="flac", br=900), row(3, ms=260000), row(4, title="Other")]
    g = checks.find_duplicates(rows, {})
    assert len(g) == 1
    keep = [i["track_id"] for i in g[0]["items"] if i["keep"]]
    assert keep == ["2"] and {i["track_id"] for i in g[0]["items"]} == {"1", "2"}


def test_duplicates_normalise_names_and_use_plays_as_tiebreak():
    rows = [row(1, title="Hello!", artist="The  Artist"), row(2, title="hello", artist="the artist")]
    g = checks.find_duplicates(rows, {"2": 9})
    assert [i["track_id"] for i in g[0]["items"] if i["keep"]] == ["2"]


def test_no_duplicate_for_single_track():
    assert checks.find_duplicates([row(1)], {}) == []


def test_identical_copies_get_no_suggestion():
    # a clean and an explicit copy can be byte-for-byte the same quality: a coin flip is not a suggestion
    g = checks.find_duplicates([row(1, number=108), row(2, number=119)], {})
    assert not any(i["keep"] for i in g[0]["items"])


def test_clean_rule_suggests_the_copy_not_marked_clean():
    items = [row(1), row(2)]
    assert checks.clean_rule(items, clean={"1"}) == ("the other copy is marked clean", "2")
    assert checks.clean_rule(items) is None


def test_album_copy_beats_a_single_when_quality_is_close():
    # Action Bronson: single at 267 kbps (1 play) vs the Blue Chips 7000 copy at 262 kbps
    single = {**row(1, album="The Chairman's Intent", title="The Chairman's Intent", br=267), "album_id": "s"}
    album = {**row(2, album="Blue Chips 7000", title="The Chairman's Intent", number=3, br=262), "album_id": "a"}
    others = [{**row(10 + i, album="Blue Chips 7000", title=f"Other {i}", number=i), "album_id": "a"} for i in range(10)]
    rows = [single, album] + others
    kinds = checks.release_kinds(rows)
    assert kinds["1"] == checks.SINGLE and kinds["2"] == checks.ALBUM
    g = checks.find_duplicates(rows, {"1": 1}, kinds)
    assert [i["track_id"] for i in g[0]["items"] if i["keep"]] == ["2"]


def test_much_better_quality_still_beats_the_album():
    single = {**row(1, album="Song", title="Song", br=320), "album_id": "s"}
    album = {**row(2, album="LP", title="Song", br=128), "album_id": "a"}
    rows = [single, album] + [{**row(10 + i, album="LP", title=f"T{i}"), "album_id": "a"} for i in range(8)]
    g = checks.find_duplicates(rows, {}, checks.release_kinds(rows))
    assert [i["track_id"] for i in g[0]["items"] if i["keep"]] == ["1"]


def test_release_cut_offs():
    rows = [{**row(i, album="EP", title=f"T{i}"), "album_id": "e"} for i in range(5)]
    assert set(checks.release_kinds(rows).values()) == {checks.EP}
    assert set(checks.release_kinds(rows, {"single_max": 5, "ep_max": 6}).values()) == {checks.SINGLE}


def test_album_split_by_plex_still_counts_as_album():
    # every song of the album got its own Plex album id (different album artists), but they share a folder
    rows = [{**row(i, album="Blue Chips 7000", title=f"T{i}", number=i), "album_id": f"x{i}",
             "path": f"/m/Action Bronson/Blue Chips 7000/{i:02} - T{i}.mp3"} for i in range(12)]
    rows.append({**row(99, album="T1", title="T1"), "album_id": "s", "path": "/m/Action Bronson/T1/01 - T1.mp3"})
    k = checks.release_kinds(rows)
    assert k["3"] == checks.ALBUM and k["99"] == checks.SINGLE
