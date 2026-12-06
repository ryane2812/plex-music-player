from app import checks


def row(i, codec="mp3", br=246, plays=0, album="Alb", dur=232000):
    return {"track_id": str(i), "codec": codec, "bitrate": br, "plays": plays, "album": album, "duration_ms": dur,
            "artist": "A", "title": "T", "number": 1}


def test_flac_over_mp3_is_safe():
    b, why, keep = checks.classify([row(1, "flac", 2800), row(2)])
    assert (b, keep) == ("safe", "1")


def test_different_album_needs_review():
    assert checks.classify([row(1, "flac", 2800), row(2, album="Other")])[0] == "review"


def test_lengths_differ_needs_review():
    assert checks.classify([row(1, "flac", 2800), row(2, dur=240000)])[0] == "review"


def test_played_copy_that_would_be_removed_needs_review():
    assert checks.classify([row(1, "flac", 2800), row(2, plays=3)])[0] == "review"


def test_liked_copy_that_would_be_removed_needs_review():
    assert checks.classify([row(1, "flac", 2800), row(2)], liked={"2"})[0] == "review"


def test_flagged_needs_review():
    assert checks.classify([row(1, "flac", 2800), row(2)], flags={"2": "explicit"})[0] == "review"


def test_higher_bitrate_same_format_safe():
    assert checks.classify([row(1, br=320), row(2, br=128)])[:3:2] == ("safe", "1")


def test_close_bitrates_need_review():
    assert checks.classify([row(1, br=256), row(2, br=245)])[0] == "review"


def test_only_played_copy_safe_when_equal_quality():
    assert checks.classify([row(1, plays=4), row(2)])[:3:2] == ("safe", "1")


def test_unknown_album_needs_review():
    assert checks.classify([row(1, "flac", 2800, album="[Unknown Album]"), row(2, album="[Unknown Album]")])[0] == "review"
