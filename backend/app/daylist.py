"""Playlists "saved for the day": kept on the server, so the web, phone and TV apps all show them until midnight."""
import json

MAX_SONGS = 200


def add(conn, day, title, tracks):
    """Keep a playlist for `day`. Saving the same title again replaces it; yesterday's are dropped."""
    conn.execute("DELETE FROM day_playlists WHERE day<>? OR title=?", (day, title))
    conn.execute("INSERT INTO day_playlists(title, day, tracks) VALUES(?,?,?)", (title, day, json.dumps(tracks[:MAX_SONGS])))
    conn.commit()


def today(conn, day):
    """[{title, tracks}] saved on `day`, oldest first."""
    rows = conn.execute("SELECT title, tracks FROM day_playlists WHERE day=? ORDER BY rowid", (day,)).fetchall()
    return [{"title": r["title"], "tracks": json.loads(r["tracks"])} for r in rows]
