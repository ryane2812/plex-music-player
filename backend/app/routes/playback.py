"""Playing and listening: logs plays and seeks, hearts and "never again", rankings, and relays audio, art and waveforms from Plex."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from .. import db, mix_job, plex
from ..common import _plex, auth, auth_or_query, now
from ..ranking import DEFAULT_EMOJIS, Grade, Tier, TrackHistory, grade_play, learn_outro, rank, rank_group

router = APIRouter()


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


class SeekEvent(BaseModel):
    track_id: str
    from_s: float
    to_s: float


@router.post("/events/seek", dependencies=[Depends(auth)])
def log_seek(e: SeekEvent):
    """You jumped inside a song. Repeated jumps over the same stretch become cut suggestions in the trim tool."""
    conn = db.connect()
    conn.execute("INSERT INTO seek_events(track_id, from_s, to_s, at) VALUES(?,?,?,?)", (e.track_id, e.from_s, e.to_s, now()))
    conn.commit()
    return {"ok": True}


@router.post("/events/play", dependencies=[Depends(auth)])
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


@router.put("/feedback/{track_id}", dependencies=[Depends(auth)])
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


@router.get("/rank/{track_id}", dependencies=[Depends(auth)])
def track_rank(track_id: str):
    conn = db.connect()
    history = _track_history(conn, track_id)
    tier = rank(history)
    return {"tier": tier.value, "emoji": _emojis(conn)[tier.value], "plays": _shown_plays(history.grades, tier)}


def _track_history(conn, track_id) -> TrackHistory:
    from .. import plexhistory
    grades = [Grade(r["grade"]) for r in conn.execute(
        "SELECT grade FROM plays WHERE track_id=? AND grade IS NOT NULL", (track_id,))]
    fb = conn.execute("SELECT * FROM feedback WHERE track_id=?", (track_id,)).fetchone()
    old = conn.execute("SELECT plays, rating FROM plex_history WHERE track_id=?", (track_id,)).fetchone()
    return TrackHistory(grades, bool(fb and fb["really_like"]), bool(fb and fb["never_play"]),
                        plexhistory.credit(old["plays"]) if old else 0,
                        bool(old and (old["rating"] or 0) >= plexhistory.STAR_RATING))


def _shown_plays(grades, tier) -> int:
    """The apps only draw an emoji when plays > 0, so a rank that comes from the Plex import counts as 1."""
    return len(grades) or int(tier != Tier.NEUTRAL)


@router.get("/stream/{track_id}", dependencies=[Depends(auth_or_query)])
def stream(track_id: str):
    """Redirect to the Plex stream. Lets the player use a plain address with ?key=."""
    url = _plex(lambda: plex.stream_url(track_id))
    return RedirectResponse(url, status_code=307)


@router.get("/play/{track_id}", dependencies=[Depends(auth_or_query)])
def play_proxy(track_id: str, request: Request):
    """The song itself, relayed through this server (with Range support so seeking works).
    The web app uses this so the computer only has to reach Prex, never Plex directly."""
    import requests as _requests
    from starlette.background import BackgroundTask
    from starlette.responses import StreamingResponse
    url = _plex(lambda: plex.stream_url(track_id))
    fwd = {"Range": request.headers["range"]} if request.headers.get("range") else {}
    try:
        r = _requests.get(url, headers=fwd, stream=True, timeout=(5, 60))
    except Exception as e:
        raise HTTPException(502, f"could not reach Plex: {e}")
    if r.status_code >= 400:
        r.close()
        raise HTTPException(502, f"Plex answered {r.status_code}")
    headers = {k: r.headers[k] for k in ("Content-Type", "Content-Length", "Content-Range") if k in r.headers}
    headers["Accept-Ranges"] = "bytes"
    headers["Content-Encoding"] = "identity"  # keep the gzip middleware away from audio
    return StreamingResponse(r.iter_content(65536), status_code=r.status_code, headers=headers,
                             background=BackgroundTask(r.close))


@router.get("/art", dependencies=[Depends(auth_or_query)])
def art(path: str, size: int = 300):
    data, media_type = _plex(lambda: plex.art_bytes(path, min(max(size, 32), 1200)))
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "max-age=86400"})


class RankBatch(BaseModel):
    ids: list[str]


@router.post("/rank/batch", dependencies=[Depends(auth)])
def rank_batch(b: RankBatch):
    conn = db.connect()
    emojis = _emojis(conn)
    out = {}
    for tid in b.ids[:500]:
        history = _track_history(conn, tid)
        tier = rank(history)
        manual = "never" if history.never_play else ("like" if history.really_like else None)
        out[tid] = {"tier": tier.value, "emoji": emojis[tier.value],
                    "plays": _shown_plays(history.grades, tier), "manual": manual}
    return out


class GroupRankBatch(BaseModel):
    kind: str  # "album" or "artist"
    ids: list[str]


@router.post("/rank/groups", dependencies=[Depends(auth)])
def rank_groups(b: GroupRankBatch):
    """The emoji ranking for albums or artists, worked out from the combined history of their songs."""
    if b.kind not in ("album", "artist"):
        raise HTTPException(400, "kind must be album or artist")
    col = "album_id" if b.kind == "album" else "artist_id"
    conn = db.connect()
    emojis = _emojis(conn)
    out = {}
    explicit = _explicit_by_group(conn, col)
    from .. import plexhistory
    for gid in b.ids[:500]:
        songs = {}
        for r in conn.execute(f"SELECT track_id, grade FROM plays WHERE {col}=? AND grade IS NOT NULL", (gid,)):
            songs.setdefault(r["track_id"], TrackHistory([])).grades.append(Grade(r["grade"]))
        for r in conn.execute(f"SELECT track_id, plays FROM plex_history WHERE {col}=?", (gid,)):
            songs.setdefault(r["track_id"], TrackHistory([])).imported = plexhistory.credit(r["plays"])
        grades = [g for h in songs.values() for g in h.grades]
        tier = rank_group(list(songs.values()))
        out[gid] = {"tier": tier.value, "emoji": emojis[tier.value], "plays": _shown_plays(grades, tier), "manual": None,
                    "explicit": explicit.get(gid, 0)}
    return out


def _explicit_by_group(conn, col):
    """How many songs flagged 'needs explicit version' each album (or artist) has, so the lists can mark it.

    Where each flagged song sits comes from Prex's own tables first. Only songs missing there use the whole-library
    list, and only if it is already loaded; otherwise it is loaded in the background for next time, so the album
    and artist lists never wait on reading all of Plex."""
    ids = {r["track_id"] for r in conn.execute("SELECT track_id FROM flags WHERE flag='explicit'")}
    if not ids:
        return {}
    key = "album_id" if col == "album_id" else "artist_id"
    where = {}
    marks = ",".join("?" * len(ids))
    for tbl in ("check_tracks", "plex_history", "plays"):
        try:
            for r in conn.execute(f"SELECT track_id, {key} AS g FROM {tbl} WHERE track_id IN ({marks})", list(ids)):
                if r["g"] and r["track_id"] not in where:
                    where[r["track_id"]] = r["g"]
        except Exception:  # noqa: BLE001  (table not there yet)
            pass
    missing = ids - set(where)
    if missing:
        if mix_job.library_loaded():
            for t in mix_job.all_tracks():
                if t["id"] in missing and t.get(key):
                    where[t["id"]] = t[key]
        else:
            mix_job.warm_library()
    out = {}
    for g in where.values():
        out[g] = out.get(g, 0) + 1
    return out


@router.get("/waveform/{track_id}", dependencies=[Depends(auth)])
def waveform(track_id: str, points: int = 120):
    """Waveform points (0..1) for the seek bar. Empty list if Plex has not analysed the track."""
    def go():
        try:
            return {"points": plex.waveform(track_id, min(max(points, 20), 600))}
        except Exception:
            return {"points": []}
    return _plex(go)


@router.get("/track/{track_id}", dependencies=[Depends(auth)])
def track_fresh(track_id: str):
    """One track straight from Plex (not cached), so the app can pick up new tags and artwork."""
    return _plex(lambda: plex.track_dict(plex.server().fetchItem(int(track_id))))
