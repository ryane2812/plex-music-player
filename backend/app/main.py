"""Backend API for the Plex music player (first slice: events, feedback, ranking, emojis)."""
import os
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from . import cleanup, db, plex
from .ranking import (DEFAULT_EMOJIS, Grade, Tier, TrackHistory, grade_play,
                      learn_outro, rank)

API_KEY = os.environ.get("API_KEY", "")
from fastapi.middleware.gzip import GZipMiddleware
app = FastAPI(title="Plex Music Player backend")
app.add_middleware(GZipMiddleware, minimum_size=1000)


def auth(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="bad api key")


def auth_or_query(x_api_key: str = Header(default=""), key: str = ""):
    """For browser checks only: accepts the key as ?key=... as well as the header."""
    if API_KEY and x_api_key != API_KEY and key != API_KEY:
        raise HTTPException(status_code=401, detail="bad api key")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PlayEvent(BaseModel):
    client_id: str
    track_id: str
    album_id: str | None = None
    artist_id: str | None = None
    started_at: str
    listened_s: float
    length_s: float
    end_reason: str            # finished | skipped | error | interrupted
    context: str = "user_collection"
    source: str = "phone"


class Feedback(BaseModel):
    really_like: bool = False
    never_play: bool = False


class Emojis(BaseModel):
    loved: str
    liked: str
    neutral: str
    skipped: str
    avoid: str


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/events/play", dependencies=[Depends(auth)])
def log_play(e: PlayEvent):
    conn = db.connect()
    if e.end_reason == "error":
        grade = None  # errors are logged, never graded as skips
    else:
        outro = conn.execute("SELECT outro_s FROM outro_points WHERE track_id=?", (e.track_id,)).fetchone()
        grade = grade_play(e.listened_s, e.length_s, e.end_reason == "finished",
                           outro["outro_s"] if outro else None).value
    conn.execute(
        "INSERT OR IGNORE INTO plays(client_id, track_id, album_id, artist_id, started_at, listened_s, "
        "length_s, end_reason, context, source, grade) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (e.client_id, e.track_id, e.album_id, e.artist_id, e.started_at, e.listened_s,
         e.length_s, e.end_reason, e.context, e.source, grade),
    )
    conn.commit()
    _relearn_outro(conn, e.track_id, e.length_s)
    return {"grade": grade}


def _relearn_outro(conn, track_id, length_s):
    rows = conn.execute(
        "SELECT listened_s, end_reason FROM plays WHERE track_id=? AND end_reason IN ('finished','skipped') "
        "ORDER BY started_at DESC LIMIT 10", (track_id,)).fetchall()
    skips = [r["listened_s"] for r in rows if r["end_reason"] == "skipped"]
    outro = learn_outro(skips, len(rows), length_s)
    if outro is None:
        conn.execute("DELETE FROM outro_points WHERE track_id=?", (track_id,))
    else:
        conn.execute("INSERT INTO outro_points(track_id, outro_s) VALUES(?,?) "
                     "ON CONFLICT(track_id) DO UPDATE SET outro_s=excluded.outro_s", (track_id, outro))
    conn.commit()


@app.put("/feedback/{track_id}", dependencies=[Depends(auth)])
def set_feedback(track_id: str, f: Feedback):
    conn = db.connect()
    conn.execute(
        "INSERT INTO feedback(track_id, really_like, never_play, updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(track_id) DO UPDATE SET really_like=excluded.really_like, "
        "never_play=excluded.never_play, updated_at=excluded.updated_at",
        (track_id, int(f.really_like), int(f.never_play), now()))
    conn.commit()
    return {"ok": True}


def _emojis(conn) -> dict:
    saved = db.get_setting(conn, "emojis", {})
    return {t.value: saved.get(t.value, DEFAULT_EMOJIS[t]) for t in Tier}


@app.get("/rank/{track_id}", dependencies=[Depends(auth)])
def track_rank(track_id: str):
    conn = db.connect()
    grades = [Grade(r["grade"]) for r in conn.execute(
        "SELECT grade FROM plays WHERE track_id=? AND grade IS NOT NULL", (track_id,))]
    fb = conn.execute("SELECT * FROM feedback WHERE track_id=?", (track_id,)).fetchone()
    tier = rank(TrackHistory(grades, bool(fb and fb["really_like"]), bool(fb and fb["never_play"])))
    return {"tier": tier.value, "emoji": _emojis(conn)[tier.value], "plays": len(grades)}


@app.get("/settings/emojis", dependencies=[Depends(auth)])
def get_emojis():
    return _emojis(db.connect())


@app.put("/settings/emojis", dependencies=[Depends(auth)])
def put_emojis(e: Emojis):
    conn = db.connect()
    db.set_setting(conn, "emojis", e.model_dump())
    return e


@app.delete("/settings/emojis", dependencies=[Depends(auth)])
def reset_emojis():
    conn = db.connect()
    db.set_setting(conn, "emojis", {})
    return _emojis(conn)


# ---- Plex library (read-only) ----

def _plex(fn):
    try:
        return fn()
    except plex.PlexNotConfigured as ex:
        raise HTTPException(status_code=503, detail=str(ex))
    except HTTPException:
        raise
    except Exception as ex:  # unreachable server, bad token, etc.
        raise HTTPException(status_code=502, detail=f"Plex error: {type(ex).__name__}")


@app.get("/plex/status", dependencies=[Depends(auth_or_query)])
def plex_status():
    def go():
        sec = plex.music()
        return {"connected": True, "server": plex.server().friendlyName,
                "library": sec.title, "artists": sec.totalViewSize(libtype="artist"),
                "albums": sec.totalViewSize(libtype="album"),
                "tracks": sec.totalViewSize(libtype="track")}
    return _plex(go)


@app.get("/library/artists", dependencies=[Depends(auth)])
def list_artists(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("artist", offset, limit))


@app.get("/library/albums", dependencies=[Depends(auth)])
def list_albums(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("album", offset, limit))


@app.get("/library/tracks", dependencies=[Depends(auth)])
def list_tracks(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("track", offset, limit))


@app.get("/library/artists/{artist_id}/albums", dependencies=[Depends(auth)])
def artist_albums(artist_id: str):
    return _plex(lambda: [plex.album_dict(a) for a in plex.server().fetchItem(int(artist_id)).albums()])


@app.get("/library/albums/{album_id}/tracks", dependencies=[Depends(auth)])
def album_tracks(album_id: str):
    return _plex(lambda: [plex.track_dict(t) for t in plex.server().fetchItem(int(album_id)).tracks()])


@app.get("/library/tracks/{track_id}/stream", dependencies=[Depends(auth)])
def track_stream(track_id: str):
    return _plex(lambda: {"url": plex.stream_url(track_id)})


# ---- Library cleanup (detection only; no writes yet) ----

@app.get("/cleanup/suspicious-artists", dependencies=[Depends(auth_or_query)])
def suspicious_artists():
    """Artists that look like messy tags, with a guess at the right artist and album.

    Artists the user marked as real (see /cleanup/keep) are left out.
    """
    kept = {r["name"] for r in db.connect().execute("SELECT name FROM keep_artists")}

    def go():
        found, offset = [], 0
        while True:
            page = plex.page("artist", offset, 200)
            for a in page:
                if a.title.strip().lower() in kept:
                    continue
                count = getattr(a, "leafCount", None) or 0
                if not cleanup.name_reasons(a.title) and count != 1:
                    continue
                tracks = a.tracks()
                titles = [t.title for t in tracks]
                reasons = cleanup.is_suspicious(a.title, len(tracks), titles)
                if not reasons:
                    continue
                items = []
                for t in tracks[:20]:
                    path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
                    g_artist, g_album = cleanup.guess_from_path(path) if path else (None, None)
                    items.append({"track_id": str(t.ratingKey), "title": t.title, "file": path,
                                  "suggested_artist": g_artist, "suggested_album": g_album})
                found.append({"artist_id": str(a.ratingKey), "name": a.title, "reasons": reasons,
                              "tracks": items})
            if len(page) < 200:
                break
            offset += 200
        strong = [f for f in found if f["reasons"] != ["only one track"]]
        return {"suspicious": len(found), "strong": len(strong), "artists": found}
    return _plex(go)


class KeepArtist(BaseModel):
    name: str


@app.post("/cleanup/keep", dependencies=[Depends(auth)])
def keep_artist(k: KeepArtist):
    """This artist is real (for example '65' or '50 Cent'). Stop flagging it."""
    conn = db.connect()
    conn.execute("INSERT OR IGNORE INTO keep_artists(name, kept_at) VALUES(?,?)",
                 (k.name.strip().lower(), now()))
    conn.commit()
    return {"kept": k.name}


@app.get("/cleanup/keep", dependencies=[Depends(auth_or_query)])
def list_kept():
    return [r["name"] for r in db.connect().execute("SELECT name FROM keep_artists ORDER BY name")]


@app.delete("/cleanup/keep/{name}", dependencies=[Depends(auth)])
def unkeep_artist(name: str):
    conn = db.connect()
    conn.execute("DELETE FROM keep_artists WHERE name=?", (name.strip().lower(),))
    conn.commit()
    return {"removed": name}


# ---- More library endpoints for the app ----

@app.get("/library/playlists", dependencies=[Depends(auth)])
def list_playlists():
    return _plex(plex.playlists)


@app.get("/library/playlists/{playlist_id}/tracks", dependencies=[Depends(auth)])
def playlist_tracks(playlist_id: str):
    return _plex(lambda: plex.playlist_tracks(playlist_id))


@app.get("/library/recent-albums", dependencies=[Depends(auth)])
def recent_albums():
    return _plex(plex.recent_albums)


@app.get("/library/search", dependencies=[Depends(auth)])
def library_search(q: str):
    return _plex(lambda: plex.search(q))


@app.get("/stream/{track_id}", dependencies=[Depends(auth_or_query)])
def stream(track_id: str):
    """Redirect to the Plex stream. Lets the player use a plain address with ?key=."""
    url = _plex(lambda: plex.stream_url(track_id))
    return RedirectResponse(url, status_code=307)


@app.get("/art", dependencies=[Depends(auth_or_query)])
def art(path: str, size: int = 300):
    data, media_type = _plex(lambda: plex.art_bytes(path, min(max(size, 32), 1200)))
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "max-age=86400"})


class RankBatch(BaseModel):
    ids: list[str]


@app.post("/rank/batch", dependencies=[Depends(auth)])
def rank_batch(b: RankBatch):
    conn = db.connect()
    emojis = _emojis(conn)
    out = {}
    for tid in b.ids[:500]:
        grades = [Grade(r["grade"]) for r in conn.execute(
            "SELECT grade FROM plays WHERE track_id=? AND grade IS NOT NULL", (tid,))]
        fb = conn.execute("SELECT * FROM feedback WHERE track_id=?", (tid,)).fetchone()
        tier = rank(TrackHistory(grades, bool(fb and fb["really_like"]), bool(fb and fb["never_play"])))
        out[tid] = {"tier": tier.value, "emoji": emojis[tier.value], "plays": len(grades)}
    return out
