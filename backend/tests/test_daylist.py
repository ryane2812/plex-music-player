import sqlite3

from app import daylist, db


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(db.SCHEMA)
    return c


def test_several_are_kept_until_the_day_ends():
    c = _conn()
    song = [{"id": "1", "title": "a"}]
    daylist.add(c, "2030-01-01", "one", song)
    daylist.add(c, "2030-01-01", "two", song)
    daylist.add(c, "2030-01-01", "one", song * 2)          # same title replaces
    got = daylist.today(c, "2030-01-01")
    assert [p["title"] for p in got] == ["two", "one"] and len(got[1]["tracks"]) == 2
    assert daylist.today(c, "2030-01-02") == []
    daylist.add(c, "2030-01-02", "new", song)
    assert daylist.today(c, "2030-01-01") == []
