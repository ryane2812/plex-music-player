import os

from app import tags


def test_parse_filename():
    assert tags.parse_filename("/m/A/B/01 - Intro.mp3") == ("Intro", 1)
    assert tags.parse_filename("/m/A/B/12. Blood Of The Goat.flac") == ("Blood Of The Goat", 12)
    assert tags.parse_filename("/m/A/B/03 Greedo.mp3") == ("Greedo", 3)
    assert tags.parse_filename("/m/A/B/Plain Title.mp3") == ("Plain Title", None)


def test_suggest_only_returns_differences():
    cur = {"artist": "1. Intro", "albumartist": None, "album": "Album", "title": "01 - Intro", "tracknumber": None}
    s = tags.suggest("/mnt/user/Music/J. Cole/Album/01 - Intro.mp3", cur)
    assert s["artist"] == "J. Cole" and s["title"] == "Intro" and s["tracknumber"] == 1
    assert "album" not in s


def test_resolve_path_drops_leading_folders(tmp_path):
    f = tmp_path / "Artist" / "Album" / "01 - Song.mp3"
    f.parent.mkdir(parents=True)
    f.write_text("x")
    got = tags.resolve_path("/mnt/user/Music/Artist/Album/01 - Song.mp3", root=str(tmp_path))
    assert got == os.path.join(str(tmp_path), "Artist", "Album", "01 - Song.mp3")
    assert tags.resolve_path("/nope/Missing/x.mp3", root=str(tmp_path)) is None


def test_image_mime():
    from app import tags
    assert tags.image_mime(b"\xff\xd8\xff\xe0abc") == "image/jpeg"
    assert tags.image_mime(b"\x89PNG\r\n\x1a\nxxxx") == "image/png"
    assert tags.image_mime(b"GIF89a") is None
