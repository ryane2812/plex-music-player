"""New releases from library artists: baseline, newly appeared, this year's list, turning artists off, home shelves."""
from datetime import datetime

import pytest

from app import db, ytm

NOW = datetime(2026, 6, 10, 1, 0)


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    return db.connect()


def rel(bid, title, year, kind="album", typ=None):
    return {"browse_id": bid, "title": title, "year": year, "kind": kind, "type": typ, "thumb": None}


def test_first_check_is_baseline_and_later_ones_are_new(conn):
    assert ytm.record_releases(conn, "Logic", [rel("a1", "Old One", 2015), rel("a2", "This Year", 2026)], set(), NOW) == 0
    assert ytm.newly_appeared() == []
    # this year's release you do not have is still in Discover's full list from the first night
    assert [i["title"] for i in ytm.new_releases()] == ["This Year"]
    later = datetime(2026, 6, 11, 1, 0)
    n = ytm.record_releases(conn, "Logic", [rel("a1", "Old One", 2015), rel("a2", "This Year", 2026), rel("s1", "Brand New", 2026, "single", "Single")], set(), later)
    assert n == 1
    items = ytm.newly_appeared()
    assert [(i["title"], i["type"], i["group"], i["found"]) for i in items] == [("Brand New", "Single", "single", "2026-06-11")]


def test_old_album_youtube_starts_listing_is_not_new(conn):
    ytm.record_releases(conn, "Logic", [rel("a1", "One", 2020)], set(), NOW)
    assert ytm.record_releases(conn, "Logic", [rel("a1", "One", 2020), rel("a9", "Reissue", 2011)], set(), NOW) == 0
    # last year's and undated releases still count
    assert ytm.record_releases(conn, "Logic", [rel("b1", "Late", 2025, typ="EP"), rel("b2", "No year", None)], set(), NOW) == 2
    assert {i["title"]: i["type"] for i in ytm.newly_appeared()} == {"Late": "EP", "No year": "Album"}


def test_in_library_and_dismissed_leave_the_lists(conn):
    ytm.record_releases(conn, "Logic", [], set(), NOW)
    ytm.record_releases(conn, "Logic", [rel("a1", "Got It", 2026), rel("a2", "Hide Me", 2026), rel("a3", "Keep", 2026)], set(), NOW)
    lib = ytm.library_keys([{"artist": "Logic", "album": "Got It", "title": "Song"}])
    assert sorted(i["title"] for i in ytm.newly_appeared(lib)) == ["Hide Me", "Keep"]
    ytm.dismiss_new("a2")
    assert [i["title"] for i in ytm.newly_appeared(lib)] == ["Keep"]
    assert [i["title"] for i in ytm.new_releases(lib)] == ["Keep"]


def test_turning_an_artist_off(conn):
    artists = ytm.library_artists([{"artist": "Logic"}, {"artist": "Russ"}, {"artist": "russ"}, {"artist": None}])
    assert ytm.watched(conn, artists) == ["Logic", "Russ"]
    ytm.record_releases(conn, "Russ", [], set(), NOW)
    ytm.record_releases(conn, "Russ", [rel("r1", "New Russ", 2026)], set(), NOW)
    assert len(ytm.newly_appeared()) == 1
    ytm.set_watch(conn, "Russ", False)
    assert ytm.watched(conn, artists) == ["Logic"] and not ytm.is_watched(conn, "russ")
    assert ytm.newly_appeared() == [] and ytm.new_releases() == []
    assert [o["name"] for o in ytm.watch_off(conn)] == ["Russ"]
    ytm.set_watch(conn, "Russ", True)
    assert len(ytm.newly_appeared()) == 1 and ytm.watch_off(conn) == []


class FakeYt:
    def __init__(self, pages, fail=()):
        self.pages, self.fail = pages, set(fail)

    def search(self, name, filter=None, limit=3):
        if name in self.fail:
            raise RuntimeError("boom")
        return [{"artist": name, "browseId": "id-" + name}] if name in self.pages else []

    def get_artist(self, bid):
        return self.pages[bid[3:]]


def page(*albums, singles=()):
    return {"albums": {"results": [{"browseId": b, "title": t, "year": str(y)} for b, t, y in albums]},
            "singles": {"results": [{"browseId": b, "title": t, "year": str(y), "type": "EP"} for b, t, y in singles]}}


def test_refresh_checks_everyone_and_survives_one_failure(conn):
    yt = FakeYt({"Logic": page(("a1", "Old", 2014)), "Russ": page(singles=[("r1", "Chomp", 2026)])}, fail={"Broken"})
    ytm.refresh_new(["Broken", "Logic", "Nobody", "Russ"], set(), yt=yt, pause=0, now=NOW)
    st = ytm.NEW
    assert st["done"] == 4 and not st["running"] and "Broken" in st["error"]
    assert ytm.checked_any()
    artists = {ytm.norm(n): n for n in ("Logic", "Nobody", "Russ")}
    assert ytm.unmatched(conn, artists) == ["Nobody"]
    # first night: nothing newly appeared, this year's EP is in Discover's list
    assert ytm.newly_appeared() == [] and [i["type"] for i in ytm.new_releases()] == ["EP"]
    yt.pages["Logic"] = page(("a1", "Old", 2014), ("a2", "Fresh", 2026))
    ytm.refresh_new(["Logic", "Russ"], set(), yt=yt, pause=0, now=NOW)
    assert [i["title"] for i in ytm.newly_appeared()] == ["Fresh"] and ytm.NEW["found"] == 1


def test_pick_home_shelves():
    shelves = [{"title": "Quick picks", "items": [1]}, {"title": "Albums for you", "items": [2]},
               {"title": "New releases", "items": [3]}, {"title": "Recommended albums", "items": [4]}, {"title": "New Releases", "items": []}]
    out = ytm.pick_home_shelves(shelves)
    assert [(s["key"], s["title"]) for s in out] == [("new_releases", "New releases"), ("albums_for_you", "Albums for you")]
    assert ytm.pick_home_shelves([{"title": "Listen again", "items": [1]}]) == []


def test_home_shelves_answer_the_saved_copy_and_refresh_in_the_background(monkeypatch):
    calls = []

    class Yt:
        def get_home(self, limit=10):
            calls.append(1)
            return [{"title": "New releases", "contents": [{"title": f"Album {len(calls)}", "browseId": "MPRE1", "artists": [{"name": "SZA"}], "year": "2026"}]}]

    started = []
    monkeypatch.setattr(ytm, "client", lambda: Yt())
    monkeypatch.setattr(ytm.threading, "Thread", lambda target, daemon=True: type("T", (), {"start": lambda self: (started.append(1), target())})())
    ytm._home_cache.update(at=0.0, data=None, refreshing=False)
    clock = [1000.0]
    monkeypatch.setattr(ytm.time, "time", lambda: clock[0])
    first = ytm.home_shelves()
    assert [s["items"][0]["title"] for s in first] == ["Album 1"] and len(calls) == 1
    clock[0] += 60                                    # fresh copy: no YouTube call
    assert ytm.home_shelves()[0]["items"][0]["title"] == "Album 1" and len(calls) == 1
    clock[0] += ytm.HOME_TTL_S                        # stale: answered at once, refreshed in the background
    assert ytm.home_shelves()[0]["items"][0]["title"] == "Album 1" and started == [1] and len(calls) == 2
    assert ytm.home_shelves()[0]["items"][0]["title"] == "Album 2"
    lib = ytm.library_keys([{"artist": "SZA", "album": "Album 2", "title": "x"}])
    assert ytm.home_shelves(lib)[0]["items"][0]["in_library"] is True
    assert ytm._home_cache["data"][0]["items"][0].get("in_library") is None   # the saved copy is not changed
