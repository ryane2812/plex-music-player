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
