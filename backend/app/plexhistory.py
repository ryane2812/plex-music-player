"""Import past Plex play counts and star ratings, as a head start for Prex's own history.

Run by hand from Settings, not on a schedule. The data lives in its own table, so Prex's own plays are never
touched and the import can be run again or removed. See claude/spec-prex-addendum-plex-history.md.
"""
from datetime import datetime, timezone

from . import db, plex

PLAYS_PER_CREDIT = 20     # 1-20 Plex plays count as 1 Prex play, 21-40 as 2, ...
STAR_RATING = 8.0         # Plex rates 0-10, so 8 is four stars
PAGE = 500


def credit(plex_plays: int) -> int:
    return -(-max(0, plex_plays) // PLAYS_PER_CREDIT)


def read_track(t):
    """One row from a Plex track, or None if Plex knows nothing about it.

    Reads the listing's own XML: asking plexapi for a missing value would fetch every unplayed song one by one.
    """
    a = t._data.attrib
    plays = int(a.get("viewCount") or 0)
    rating = float(a["userRating"]) if a.get("userRating") else None
    if not plays and (rating is None or rating < STAR_RATING):
        return None
    last = a.get("lastViewedAt")
    return {"track_id": str(a["ratingKey"]), "album_id": a.get("parentRatingKey"),
            "artist_id": a.get("grandparentRatingKey"), "plays": plays, "rating": rating,
            "last_viewed": datetime.fromtimestamp(int(last), timezone.utc).isoformat() if last else None}


def fetch():
    """Read the whole music library. Raises if Plex cannot be read, so nothing gets half-replaced."""
    rows, seen, offset = [], 0, 0
    while True:
        page = plex.page_raw("track", offset, PAGE)
        seen += len(page)
        rows += [r for r in map(read_track, page) if r]
        if len(page) < PAGE:
            break
        offset += PAGE
    if not seen:
        raise RuntimeError("Plex returned no songs, so nothing was changed")
    return rows


def store(conn, rows):
    """Replace the earlier import with `rows`, in one transaction.

    A song Prex moved or renamed has a new Plex entry with no history, so its earlier row is kept.
    """
    moved = {r["cur_id"] for r in conn.execute("SELECT cur_id FROM rename_moves WHERE cur_id IS NOT NULL")}
    new_ids = {r["track_id"] for r in rows}
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:
        for r in conn.execute("SELECT track_id FROM plex_history").fetchall():
            if r["track_id"] not in moved or r["track_id"] in new_ids:
                conn.execute("DELETE FROM plex_history WHERE track_id=?", (r["track_id"],))
        conn.executemany(
            "INSERT INTO plex_history(track_id, album_id, artist_id, plays, rating, last_viewed, imported_at) "
            "VALUES(:track_id, :album_id, :artist_id, :plays, :rating, :last_viewed, :at)",
            [dict(r, at=at) for r in rows])


def run():
    rows = fetch()
    conn = db.connect()
    store(conn, rows)
    return status(conn)


def status(conn):
    r = conn.execute(
        "SELECT COUNT(*) AS songs, COALESCE(SUM(plays > 0), 0) AS played, COALESCE(SUM(rating >= ?), 0) AS starred, "
        "MAX(imported_at) AS imported_at FROM plex_history", (STAR_RATING,)).fetchone()
    return dict(r)


def clear(conn):
    conn.execute("DELETE FROM plex_history")
    conn.commit()
    return status(conn)


def add_to_stats(conn, stats):
    """Add the imported credits and stars to mix_job.load_stats()."""
    for r in conn.execute("SELECT track_id, plays, rating FROM plex_history"):
        s = stats.setdefault(r["track_id"], {"grades": []})
        s["imported"] = credit(r["plays"])
        s["starred"] = (r["rating"] or 0) >= STAR_RATING
    return stats
