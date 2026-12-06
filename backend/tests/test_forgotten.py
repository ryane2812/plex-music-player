import random
from datetime import datetime, timedelta, timezone

from app import forgotten

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=400)
RECENT = NOW - timedelta(days=10)


def T(i, a="A"):
    return {"id": str(i), "artist": a, "title": f"s{i}"}


def run(tracks, stats, hist, **kw):
    return forgotten.select(tracks, stats, hist, now=NOW, rng=random.Random(1), **kw)


def test_old_favorite_included_recent_excluded():
    hist = {"1": {"finished": 5, "last": OLD}, "2": {"finished": 5, "last": RECENT}}
    assert [t["id"] for t in run([T(1), T(2)], {}, hist)] == ["1"]


def test_needs_enough_plays_unless_liked():
    hist = {"1": {"finished": 1, "last": OLD}, "2": {"finished": 1, "last": OLD}}
    ids = {t["id"] for t in run([T(1), T(2), T(3)], {"2": {"grades": [], "like": True}}, hist)}
    assert ids == {"2"}


def test_liked_never_played_counts():
    assert [t["id"] for t in run([T(1)], {"1": {"grades": [], "like": True}}, {})] == ["1"]


def test_never_and_flagged_dropped():
    hist = {str(i): {"finished": 6, "last": OLD} for i in (1, 2, 3)}
    stats = {"1": {"grades": [], "never": True}, "2": {"grades": [], "flag": "broken"}}
    assert [t["id"] for t in run([T(1), T(2), T(3)], stats, hist)] == ["3"]


def test_artist_cap_and_length():
    tr = [T(i, "same") for i in range(10)] + [T(100 + i, f"x{i}") for i in range(5)]
    hist = {t["id"]: {"finished": 6, "last": OLD} for t in tr}
    out = run(tr, {}, hist, length=8)
    assert sum(1 for t in out if t["artist"] == "same") == 3 and len(out) == 8
