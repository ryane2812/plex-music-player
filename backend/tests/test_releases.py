import sqlite3

from app import db, releases


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(db.SCHEMA)
    return c


def test_defaults_then_saved_values():
    c = _conn()
    assert releases.get(c) == {"single_max": 3, "ep_max": 6, "ep_title": True}
    releases.save(c, 2, 8, False)
    assert releases.get(c) == {"single_max": 2, "ep_max": 8, "ep_title": False}


def test_numbers_are_kept_sensible():
    c = _conn()
    assert releases.save(c, 5, 2, True)["ep_max"] == 5          # an EP limit below the single limit is raised to it
    assert releases.save(c, -1, 99, True) == {"single_max": 0, "ep_max": 30, "ep_title": True}
