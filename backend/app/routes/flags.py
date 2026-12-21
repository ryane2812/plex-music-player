"""Flags: mark songs for removal, as needing the explicit version, or as broken."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, plex
from ..common import _plex, auth, now

router = APIRouter()


class FlagBody(BaseModel):
    flag: str
    # set by the player when it finds a damaged file by itself: never replaces a flag you set (explicit, remove, ...)
    only_if_unflagged: bool = False


@router.put("/flags/{track_id}", dependencies=[Depends(auth)])
def set_flag(track_id: str, f: FlagBody):
    if f.flag not in ("removal", "explicit", "broken", "attention"):
        raise HTTPException(400, "flag must be removal, explicit, broken or attention")
    conn = db.connect()
    conflict = ("DO NOTHING" if f.only_if_unflagged else
                "DO UPDATE SET flag=excluded.flag, source=excluded.source, updated_at=excluded.updated_at")
    conn.execute(
        "INSERT INTO flags(track_id, flag, source, updated_at) VALUES(?,?,?,?) ON CONFLICT(track_id) " + conflict,
        (track_id, f.flag, "player" if f.only_if_unflagged else "phone", now()))
    conn.commit()
    return {"track_id": track_id, "flag": f.flag}


@router.delete("/flags/{track_id}", dependencies=[Depends(auth)])
def clear_flag(track_id: str):
    conn = db.connect()
    conn.execute("DELETE FROM flags WHERE track_id=?", (track_id,))
    conn.commit()
    return {"cleared": track_id}


@router.get("/flags/detail", dependencies=[Depends(auth)])
def flags_detail():
    """Flagged songs with their title, artist and cover, newest first."""
    rows = db.connect().execute("SELECT track_id, flag, updated_at FROM flags ORDER BY updated_at DESC LIMIT 300").fetchall()

    def go():
        conn = db.connect()
        out = []
        for r in rows:
            tid = r["track_id"]
            try:
                d = plex.cached(("flagtrack", tid), lambda tid=tid: plex.track_dict(plex.server().fetchItem(int(tid))), ttl=300)
            except Exception as e:  # noqa: BLE001
                if type(e).__name__ == "NotFound":
                    # the file was deleted or replaced, so its flag has nothing left to point at: drop it
                    conn.execute("DELETE FROM flags WHERE track_id=?", (tid,))
                    conn.commit()
                    continue
                d = {"id": tid, "title": "(could not read from Plex)", "artist": None, "album": None, "duration_s": 0.0}
            out.append({**d, "detail": r["flag"], "updated_at": r["updated_at"]})
        return out
    return _plex(go)


@router.get("/flags", dependencies=[Depends(auth)])
def list_flags():
    return [dict(r) for r in db.connect().execute("SELECT track_id, flag, updated_at FROM flags ORDER BY updated_at DESC")]
