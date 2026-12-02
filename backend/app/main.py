"""Backend API for the Plex music player (first slice: events, feedback, ranking, emojis)."""
import os
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from . import db
from .ranking import (DEFAULT_EMOJIS, Grade, Tier, TrackHistory, grade_play,
                      learn_outro, rank)

API_KEY = os.environ.get("API_KEY", "")
app = FastAPI(title="Plex Music Player backend")


def auth(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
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
