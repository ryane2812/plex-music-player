"""Home layout: the saved order is cleaned, and new sections are added at the end."""
import pytest

from app import db
from app.routes import system


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    return db.connect()


def test_default_layout(conn):
    r = system.home_layout(conn)
    assert r["order"] == list(system.HOME_SECTIONS) and r["hidden"] == []


def test_saved_layout_is_cleaned(conn):
    db.set_setting(conn, "home_layout", {"order": ["added", "bogus", "ytnew", "added"], "hidden": ["ytalbums", "nope", "ytalbums"]})
    r = system.home_layout(conn)
    assert r["order"][:2] == ["added", "ytnew"]
    assert sorted(r["order"]) == sorted(system.HOME_SECTIONS)        # every section once, new ones at the end
    assert r["hidden"] == ["ytalbums"]


def test_put_and_reset(conn):
    r = system.put_home_layout(system.HomeLayout(order=["played", "tiles"], hidden=["dailymix"]))
    assert r["order"][:2] == ["played", "tiles"] and r["hidden"] == ["dailymix"]
    assert system.reset_home_layout()["order"] == list(system.HOME_SECTIONS)
