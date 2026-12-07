from datetime import datetime

from app import ytm

COOKIE = "SID=a; SAPISID=abc123; __Secure-3PAPISID=def456; HSID=zz"


def test_parse_header_lines():
    h = ytm.parse_headers(f":authority: music.youtube.com\nuser-agent: Mozilla/5.0\ncookie: {COOKIE}\nx-goog-authuser: 1")
    assert h["cookie"] == COOKIE and h["x-goog-authuser"] == "1" and ":authority" not in h


def test_parse_alternating_lines():
    h = ytm.parse_headers(f"cookie\n{COOKIE}\nuser-agent\nMozilla/5.0")
    assert h["cookie"] == COOKIE


def test_parse_curl():
    h = ytm.parse_headers(f"curl 'https://music.youtube.com/x' -H 'user-agent: Mozilla/5.0' -H 'cookie: {COOKIE}' --compressed")
    assert h["cookie"] == COOKIE and h["user-agent"] == "Mozilla/5.0"


def test_parse_rejects_missing_or_signed_out_cookie():
    import pytest
    with pytest.raises(ValueError):
        ytm.parse_headers("user-agent: x")
    with pytest.raises(ValueError):
        ytm.parse_headers("cookie: SID=a; HSID=b")


def test_auth_has_sapisidhash():
    a = ytm.build_auth(ytm.parse_headers(f"cookie: {COOKIE}"))
    assert a["authorization"].startswith("SAPISIDHASH ") and a["x-origin"] == ytm.ORIGIN


def test_netscape_cookies():
    out = ytm.netscape_cookies("A=1; B=2")
    assert ".youtube.com\tTRUE\t/\tTRUE" in out and "\tA\t1" in out and "\tB\t2" in out


def test_archive_ids():
    assert ytm.parse_archive("youtube abc\nyoutube def\nsoundcloud x\n\nbad") == {"abc", "def"}


def test_clean_edit_filter():
    assert ytm.is_clean_edit("Song (Clean)") and ytm.is_clean_edit("Song - clean version")
    assert not ytm.is_clean_edit("Cleaning House") and not ytm.is_clean_edit("Song (Explicit)")


def test_target_path_layout():
    p = ytm.target_path("A/B", "Alb: 1", "Song?", 3, "m4a")
    assert p.endswith("/AB/Alb 1/03 - Song.m4a")


def test_recent_release():
    assert ytm.is_recent(2026, datetime(2026, 12, 6)) and not ytm.is_recent(2025, datetime(2026, 12, 6))
    assert ytm.is_recent(2025, datetime(2026, 2, 1)) and not ytm.is_recent(None)


def test_library_match():
    lib = ytm.library_keys([{"artist": "Kendrick Lamar", "title": "Count Me Out", "album": "Mr. Morale"}])
    assert ytm.in_library(lib, "Kendrick Lamar", title="count me out!")
    assert ytm.in_library(lib, "Kendrick Lamar, SZA", album="Mr Morale")
    assert not ytm.in_library(lib, "Kendrick Lamar", title="Other")


def test_plan_skips_known_clean_and_library(monkeypatch, tmp_path):
    arch = tmp_path / "a.txt"
    arch.write_text("youtube old1\n")
    monkeypatch.setattr(ytm, "IMPORT_ARCHIVE", str(arch))
    monkeypatch.setattr(ytm, "ARCHIVE", str(tmp_path / "ours.txt"))
    monkeypatch.setattr(ytm, "DOWNLOAD_DIR", str(tmp_path / "dl"))
    ytm._have_cache["at"] = 0
    lib = ytm.library_keys([{"artist": "A", "title": "Owned", "album": "X"}])
    t = lambda vid, title: {"video_id": vid, "title": title, "artist": "A"}  # noqa: E731
    todo, skipped = ytm.plan([t("old1", "Old"), t("n1", "Owned"), t("n2", "Song (Clean)"), t("n3", "Fresh")], lib)
    assert [x["video_id"] for x in todo] == ["n3"]
    assert {r for _, r in skipped} == {"already downloaded before", "already in your library", "clean edit"}


def test_info_json_ids_count_as_downloaded(monkeypatch, tmp_path):
    d = tmp_path / "dl" / "Art" / "Alb"
    d.mkdir(parents=True)
    (d / "01 - Song.info.json").write_text('{"id": "vid9"}')
    monkeypatch.setattr(ytm, "IMPORT_ARCHIVE", str(tmp_path / "none.txt"))
    monkeypatch.setattr(ytm, "ARCHIVE", str(tmp_path / "ours.txt"))
    monkeypatch.setattr(ytm, "DOWNLOAD_DIR", str(tmp_path / "dl"))
    assert "vid9" in ytm.known_video_ids(force=True)


def test_stream_info_is_cached_for_an_hour():
    calls = []
    fetch = lambda vid: (calls.append(vid), {"url": "u", "headers": {}})[1]
    ytm._stream_cache.clear()
    t = [1000.0]
    a = ytm.stream_info("abc", fetch=fetch, now=lambda: t[0])
    b = ytm.stream_info("abc", fetch=fetch, now=lambda: t[0] + 100)
    assert a["url"] == b["url"] and calls == ["abc"]
    ytm.stream_info("abc", fetch=fetch, now=lambda: t[0] + 4000)
    assert calls == ["abc", "abc"]


def test_cards_for_artists_carry_ids():
    a = ytm.normalize_item({"title": "Mac Miller", "browseId": "UCabc"})
    assert a["kind"] == "artist" and a["browse_id"] == "UCabc"
    s = ytm.normalize_item({"title": "S", "videoId": "v1", "artists": [{"name": "A", "id": "UCx"}]})
    assert s["artist_id"] == "UCx"


def test_explicit_fix_rules():
    from app import explicitfix as ef
    flagged = {"id": "1", "title": "Song (Clean)", "artist": "Logic", "album": "A", "duration_s": 200}
    lib = [flagged, {"id": "2", "title": "Song", "artist": "Logic", "album": "B", "duration_s": 201.5},
           {"id": "3", "title": "Song - Clean", "artist": "Logic", "album": "C", "duration_s": 200}]
    assert ef.find_copy(flagged, lib, {"1"})["id"] == "2"
    assert ef.find_copy(flagged, lib, {"1", "2"}) is None          # the other copy is marked too
    assert ef.find_copy(dict(flagged, duration_s=260), lib, {"1"}) is None   # a different length is a different song
    res = [{"videoId": "a", "title": "Song", "artists": [{"name": "Logic"}], "isExplicit": False, "duration_seconds": 200},
           {"videoId": "b", "title": "Song", "artists": [{"name": "Logic"}], "isExplicit": True, "duration_seconds": 201, "album": {"name": "A"}},
           {"videoId": "c", "title": "Other", "artists": [{"name": "Logic"}], "isExplicit": True, "duration_seconds": 200}]
    assert ef.pick_explicit(res, "Logic", "Song", "A", 200)["videoId"] == "b"
    assert ef.pick_explicit(res[:1] + res[2:], "Logic", "Song", "A", 200) is None
    p = ef.plan_one({"id": "9", "title": "Nope", "artist": "X", "duration_s": 100}, [], set(), search=lambda a, t: [])
    assert p["action"] == "none"


def test_pull_keeps_one_copy_and_prefers_explicit():
    from app import pull
    c = [{"title": "Song", "explicit": False, "release": "Album"}, {"title": "Song (Explicit)", "explicit": True, "release": "Deluxe"},
         {"title": "Other", "explicit": False, "release": "Album"}, {"title": "Other", "explicit": False, "release": "Single"}]
    out = pull.choose(c)
    assert len(out) == 2
    assert [t for t in out if t["title"].startswith("Song")][0]["explicit"] is True


def test_parse_curl_with_windows_line_ends_and_quotes_in_body():
    t = ("curl 'https://music.youtube.com/youtubei/v1/browse' \\\r\n  -H 'Accept: */*' \\\r\n  -H 'Cookie: SID=abc; SAPISID=q' \\\r\n"
         "  --data-raw $'{\"a\":\"Don\\'t\"}'")
    h = ytm.parse_headers(t)
    assert h["cookie"] == "SID=abc; SAPISID=q" and h["accept"] == "*/*"


def test_skip_suggestions_group_repeated_skips():
    from app import seeks
    ev = [(130.0, 165.0), (131.5, 164.0), (60.0, 63.0), (20.0, 90.0)]   # the 3 s hop is scrubbing, not a skip
    s = seeks.skip_suggestions(ev, 200)
    assert s[0]["count"] == 2 and 130 <= s[0]["start"] <= 132 and 164 <= s[0]["end"] <= 165
    assert len(s) == 2
