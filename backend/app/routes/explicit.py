"""Explicit versions: which songs are marked explicit, and swapping clean versions for explicit ones."""
import os
import shutil as _shutil
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, mix_job, plex, tags as _tags
from ..common import _plex, _rescan, _track_file, auth, now

router = APIRouter()


EXPL_SCAN = {"running": False, "done": 0, "total": 0}


def _scan_explicit(force=False):
    from .. import advisory
    if EXPL_SCAN["running"]:
        return
    EXPL_SCAN.update(running=True, done=0, total=0)
    try:
        conn = db.connect()
        have = set() if force else {r["track_id"] for r in conn.execute("SELECT track_id FROM explicit_known")}
        offset = 0
        while True:
            page = plex.page_raw("track", offset, 500)
            EXPL_SCAN["total"] += len(page)
            for t in page:
                tid = str(t.ratingKey)
                EXPL_SCAN["done"] += 1
                if tid in have:
                    continue
                try:
                    pp = t.media[0].parts[0].file
                except Exception:  # noqa: BLE001
                    continue
                path = _tags.resolve_path(pp)
                if not path:
                    continue
                v = advisory.read(path)
                conn.execute("INSERT OR REPLACE INTO explicit_known(track_id, explicit, checked_at) VALUES(?,?,?)",
                             (tid, None if v is None else int(v), now()))
            conn.commit()
            if len(page) < 500:
                break
            offset += 500
    except Exception:  # noqa: BLE001
        pass
    EXPL_SCAN["running"] = False


@router.on_event("startup")
def _explicit_startup():
    import threading as _th
    t = _th.Timer(60, _scan_explicit)
    t.daemon = True
    t.start()


@router.get("/explicit/known", dependencies=[Depends(auth)])
def explicit_known():
    rows = db.connect().execute("SELECT track_id FROM explicit_known WHERE explicit=1").fetchall()
    return {"ids": [r["track_id"] for r in rows], "scan": EXPL_SCAN}


@router.post("/explicit/scan", dependencies=[Depends(auth)])
def explicit_scan(force: bool = False):
    import threading as _th
    if not EXPL_SCAN["running"]:
        _th.Thread(target=_scan_explicit, args=(force,), daemon=True).start()
    return EXPL_SCAN


class ExplicitMark(BaseModel):
    track_id: str
    explicit: bool = True


@router.post("/explicit/mark", dependencies=[Depends(auth)])
def explicit_mark(b: ExplicitMark):
    """You heard which copy is explicit (or clean): write the advisory mark into the file so Prex and other players know."""
    from .. import advisory
    _t, _pp, path = _track_file(b.track_id)
    if not path:
        raise HTTPException(404, "the file is not visible to Prex")
    advisory.write(path, b.explicit)
    v = advisory.read(path)
    if v is None:
        raise HTTPException(500, "could not write the mark into this file type")
    conn = db.connect()
    conn.execute("INSERT OR REPLACE INTO explicit_known(track_id, explicit, checked_at) VALUES(?,?,?)", (b.track_id, int(v), now()))
    conn.commit()
    return {"ok": True, "explicit": bool(v)}


def _trash_one(tid):
    """Moves one song's file to the trash folder (restorable). Returns its folder, file name and track number."""
    conn = db.connect()
    t, _pp, path = _track_file(tid)
    if not path:
        raise RuntimeError("file not found in the music mount")
    why = _tags.check_writable(path)
    if why:
        raise RuntimeError(why)
    trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
    os.makedirs(trash, exist_ok=True)
    dest = os.path.join(trash, f"{_uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
    _shutil.move(path, dest)
    conn.execute("INSERT INTO trashed_files(track_id, title, original_path, trash_path, deleted_at) VALUES(?,?,?,?,?)",
                 (tid, t.title, path, dest, now()))
    conn.execute("DELETE FROM flags WHERE track_id=?", (tid,))
    conn.commit()
    return os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]


@router.post("/explicit/plan", dependencies=[Depends(auth)])
def explicit_plan(album_id: str = ""):
    """Looks at every song marked 'needs explicit' (or just one album's) and works out what to do. Changes nothing."""
    from .. import explicitfix as ef
    conn = db.connect()
    ids = [r["track_id"] for r in conn.execute("SELECT track_id FROM flags WHERE flag='explicit'")]
    if not ids:
        return {"started": False, "total": 0}

    def go():
        library = mix_job.all_tracks()
        by_id = {t["id"]: t for t in library}
        flagged = [by_id[i] for i in ids if i in by_id and (not album_id or by_id[i].get("album_id") == album_id)]
        return ef.start(flagged, library, set(ids)), len(flagged)
    started, n = _plex(go)
    return {"started": started, "total": n}


@router.get("/explicit/plan", dependencies=[Depends(auth)])
def explicit_plan_status():
    from .. import explicitfix as ef
    return ef.PLAN


class ExplicitApply(BaseModel):
    track_ids: list[str]


@router.post("/explicit/apply", dependencies=[Depends(auth)])
def explicit_apply(b: ExplicitApply):
    """Does the planned fix for these songs: trash the marked file, or download the explicit one and then trash it."""
    from .. import explicitfix as ef, ytm
    items = {i["track_id"]: i for i in ef.PLAN["items"]}
    trashed, queued, errors = 0, 0, []
    todo = []
    for tid in b.track_ids:
        it = items.get(tid)
        if not it or it["action"] not in ("trash", "replace"):
            continue
        try:
            if it["action"] == "trash":
                _plex(lambda tid=tid: _trash_one(tid))
                trashed += 1
            else:
                t, _pp, path = _plex(lambda tid=tid: _track_file(tid))
                if not path:
                    raise RuntimeError("file not found in the music mount")
                y = it["ytm"]

                def after(newpath, tid=tid, path=path):
                    folder, stem = _trash_one(tid)
                    ext = os.path.splitext(newpath)[1]
                    final = os.path.join(folder, stem + ext)
                    if os.path.exists(final):
                        final = os.path.join(folder, stem + " (explicit)" + ext)
                    os.replace(newpath, final)
                todo.append({"video_id": y["video_id"], "title": t.title, "artist": y["artist"] or it["artist"], "album": t.parentTitle,
                             "album_artist": t.grandparentTitle, "explicit": True, "number": plex.field(t, "index"), "year": plex.field(t, "year"), "thumb": y.get("thumb"),
                             "dest_dir": os.path.dirname(path), "after": after})
        except Exception as e:  # noqa: BLE001
            errors.append({"track_id": tid, "title": it["title"], "error": str(e)[:160]})
    if todo:
        ytm._on_idle = _rescan
        ytm.enqueue(f"Explicit versions ({len(todo)})", todo)
        queued = len(todo)
    if trashed:
        _rescan()
    return {"trashed": trashed, "queued": queued, "errors": errors}
