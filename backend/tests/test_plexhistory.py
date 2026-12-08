import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app import db, forgotten, mix_job, plexhistory
from app.ranking import Grade, Tier, TrackHistory, rank, rank_group

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def track(key, **attrib):
    return SimpleNamespace(_data=SimpleNamespace(attrib=dict({"ratingKey": str(key)}, **attrib)))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "p.db"))
    return db.connect()


@pytest.mark.parametrize("plays,want", [(0, 0), (1, 1), (20, 1), (21, 2), (40, 2), (41, 3), (80, 4)])
def test_scale_rounds_up(plays, want):
    assert plexhistory.credit(plays) == want


def test_imported_plays_need_three_credits_and_never_reach_loved():
    assert rank(TrackHistory([], imported=2)) == Tier.NEUTRAL
    assert rank(TrackHistory([], imported=3)) == Tier.LIKED
    assert rank(TrackHistory([], imported=50)) == Tier.LIKED
    assert rank_group([TrackHistory([], imported=50)]) == Tier.LIKED
    assert rank(TrackHistory([Grade.FINISHED] * 8, imported=50)) == Tier.LOVED


def test_prex_plays_replace_imported_ones():
    assert TrackHistory([Grade.STRONG] * 2, imported=5).credit() == 3
    assert rank(TrackHistory([Grade.STRONG] * 5, imported=5)) == Tier.AVOID


def test_star_head_start():
    assert rank(TrackHistory([], starred=True)) == Tier.LIKED
    assert rank(TrackHistory([Grade.STRONG] * 2, starred=True)) == Tier.LIKED
    assert rank(TrackHistory([Grade.STRONG] * 3, starred=True)) == Tier.AVOID
    assert rank(TrackHistory([], never_play=True, starred=True)) == Tier.AVOID


def test_reads_only_songs_plex_knows_something_about():
    assert plexhistory.read_track(track(1)) is None
    assert plexhistory.read_track(track(2, userRating="6.0")) is None
    assert plexhistory.read_track(track(3, userRating="8.0"))["plays"] == 0
    row = plexhistory.read_track(track(4, viewCount="25", lastViewedAt="0"))
    assert row["plays"] == 25 and row["last_viewed"].startswith("1970-01-01")


def test_import_replaces_never_adds_and_keeps_moved_songs(conn, monkeypatch):
    lib = [track(1, viewCount="45"), track(2, userRating="10.0")]
    monkeypatch.setattr(plexhistory.plex, "page_raw", lambda kind, offset, limit: lib)
    first = plexhistory.run()
    assert plexhistory.run()["songs"] == first["songs"] == 2
    stats = mix_job.load_stats(db.connect())
    assert stats["1"]["imported"] == 3 and stats["2"]["starred"]
    conn.execute("INSERT INTO rename_moves(batch_id, kind, cur_id, old_path, new_path) VALUES('b','track','1','a','b')")
    conn.commit()
    lib[:] = [track(1), track(2)]          # Plex now has nothing for either
    assert plexhistory.run()["songs"] == 1 and "1" in mix_job.load_stats(db.connect())


def test_failed_import_changes_nothing(conn, monkeypatch):
    monkeypatch.setattr(plexhistory.plex, "page_raw", lambda *a: [track(1, viewCount="3")])
    plexhistory.run()
    monkeypatch.setattr(plexhistory.plex, "page_raw", lambda *a: [])
    with pytest.raises(RuntimeError):
        plexhistory.run()
    assert plexhistory.status(db.connect())["songs"] == 1


def pick(tracks, stats, hist):
    return {t["id"] for t in forgotten.select(tracks, stats, hist, now=NOW, rng=random.Random(1), length=500)}


def library(n, plays):
    old = NOW - timedelta(days=400)
    tracks = [{"id": str(i), "artist": f"a{i}", "title": "t"} for i in range(n)]
    return tracks, {t["id"]: {"finished": 0, "last": old, "plex": plays} for t in tracks}


def test_forgotten_takes_any_play_until_150_songs_pass_the_strict_bar():
    for strong, expect_weak in ((149, True), (150, False)):
        tracks, hist = library(strong + 1, 21)
        hist[str(strong)]["plex"] = 1
        assert (str(strong) in pick(tracks, {}, hist)) is expect_weak


def test_forgotten_stars_and_recent_plex_plays():
    tracks, hist = library(2, 5)
    hist["1"]["last"] = NOW - timedelta(days=30)
    assert pick(tracks, {}, hist) == {"0"}
    assert pick(tracks[:1], {"0": {"grades": [], "starred": True}}, {}) == {"0"}
