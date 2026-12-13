"""Loading speed guards: no hidden per-song Plex requests, cached lists never block once loaded, tables checked once."""
import time
from xml.etree import ElementTree as ET

import pytest

from app import db, plex

plexapi = pytest.importorskip("plexapi")


class _CountingServer:
    _baseurl, _token = "http://x", "t"

    def __init__(self):
        self.calls = 0

    def query(self, *a, **k):
        self.calls += 1
        return ET.fromstring('<MediaContainer/>')

    def url(self, *a, **k):
        return "http://x"


def test_dicts_never_refetch_items_from_plex():
    from plexapi.audio import Album, Artist, Track
    srv = _CountingServer()
    # a song with no separate track artist, an album with no year, an artist with no picture: all values plexapi
    # would otherwise go back to Plex for, one request per item
    t = Track(srv, ET.fromstring('<Track ratingKey="1" key="/library/metadata/1" title="A" grandparentTitle="Art" '
                                 'grandparentRatingKey="2" parentTitle="Alb" parentRatingKey="3" type="track"/>'),
              initpath="/library/sections/1/all?type=10")
    al = Album(srv, ET.fromstring('<Directory ratingKey="3" key="/library/metadata/3/children" title="Alb" '
                                  'parentTitle="Art" parentRatingKey="2" type="album"/>'),
               initpath="/library/sections/1/all?type=9")
    ar = Artist(srv, ET.fromstring('<Directory ratingKey="2" key="/library/metadata/2/children" title="Art" type="artist"/>'),
                initpath="/library/sections/1/all?type=8")
    d = plex.track_dict(t)
    plex.album_dict(al)
    plex.artist_dict(ar)
    assert srv.calls == 0
    assert d["title"] == "A" and d["artist"] == "Art" and d["duration_s"] == 0 and "track_artist" not in d


def test_track_artist_still_read():
    from plexapi.audio import Track
    t = Track(_CountingServer(), ET.fromstring('<Track ratingKey="1" key="/library/metadata/1" title="A" '
                                               'grandparentTitle="Logic" originalTitle="Logic feat. Eminem" type="track"/>'),
              initpath="/library/sections/1/all?type=10")
    assert plex.track_dict(t)["track_artist"] == "Logic feat. Eminem"


def test_expired_cache_answers_old_copy_and_refreshes_behind(monkeypatch):
    plex._cache.clear()
    plex._cache[("t",)] = (time.time() - 10_000, "old")
    seen = []
    assert plex.cached(("t",), lambda: seen.append(1) or "new", ttl=1) == "old"
    for _ in range(100):
        if plex._cache[("t",)][1] == "new":
            break
        time.sleep(0.01)
    assert plex._cache[("t",)][1] == "new" and seen == [1]
    plex._cache.clear()


def test_art_cache_is_bounded(monkeypatch):
    plex._cache.clear()
    monkeypatch.setattr(plex, "ART_KEEP", 5)
    for i in range(12):
        plex.cached(("art", str(i), 300), lambda: b"x")
    assert sum(1 for k in plex._cache if k[0] == "art") == 5
    plex._cache.clear()


def test_tables_checked_once_per_file(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "s.db"))
    db.connect().execute("SELECT * FROM plays").fetchall()
    c = db.connect()
    c.execute("SELECT * FROM feedback").fetchall()
    # a deleted file gets its tables again
    c.close()
    (tmp_path / "s.db").unlink()
    db.connect().execute("SELECT * FROM plays").fetchall()
