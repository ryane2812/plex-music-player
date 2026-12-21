"""Tag editing with preview, approval and undo, plus cover art changes and the change log."""
import json as _json
import os
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import db, plex, tags as _tags
from ..common import _plex, _rescan, _track_file, auth, now

router = APIRouter()


class TagChange(BaseModel):
    track_id: str
    artist: str | None = None
    albumartist: str | None = None
    album: str | None = None
    title: str | None = None
    tracknumber: int | None = None
    discnumber: int | None = None

    def wanted(self):
        d = {"artist": self.artist, "albumartist": self.albumartist, "album": self.album,
             "title": self.title, "tracknumber": self.tracknumber, "discnumber": self.discnumber}
        return {k: v for k, v in d.items() if v not in (None, "")}


class ApplyBody(BaseModel):
    changes: list[TagChange]
    confirm_backup: bool = False


def _plan(change: TagChange):
    """What would happen to one file. Reads the file but never writes it."""
    t, plex_path, path = _track_file(change.track_id)
    row = {"track_id": change.track_id, "plex_title": t.title, "path": plex_path, "status": "ok",
           "before": {}, "after": {}}
    if not path:
        row["status"] = "file not found in the music mount"
        return row, None
    why = _tags.check_writable(path)
    if why:
        row["status"] = why
        return row, path
    try:
        before = _tags.read_tags(path)
    except Exception as e:
        row["status"] = f"cannot read tags: {e}"
        return row, path
    want = change.wanted()
    def same(k, v):
        cur = str(before.get(k) or "")
        if k in ("tracknumber", "discnumber"):
            cur = cur.split("/")[0].strip()
        return cur == str(v)
    after = {k: v for k, v in want.items() if not same(k, v)}
    row["before"] = {k: before.get(k) for k in after}
    row["after"] = after
    if not after:
        row["status"] = "no change"
    return row, path


@router.get("/tags/track/{track_id}", dependencies=[Depends(auth)])
def track_tags(track_id: str):
    def go():
        t, plex_path, path = _track_file(track_id)
        out = {"track_id": track_id, "path": plex_path, "found": bool(path), "tags": {}, "writable": False,
               "suggested": {}}
        if path:
            out["tags"] = _tags.read_tags(path)
            out["writable"] = _tags.check_writable(path) is None
            out["suggested"] = _tags.suggest(plex_path, out["tags"])
        return out
    return _plex(go)


@router.post("/tags/preview", dependencies=[Depends(auth)])
def tags_preview(b: ApplyBody):
    return _plex(lambda: [_plan(c)[0] for c in b.changes[:500]])


@router.post("/tags/apply", dependencies=[Depends(auth)])
def tags_apply(b: ApplyBody):
    """Write the approved tag changes. The originals are logged first so the batch can be undone."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if len(b.changes) > 500:
        raise HTTPException(400, "at most 500 files per batch")

    def go():
        conn = db.connect()
        batch = _uuid.uuid4().hex[:12]
        written, skipped, errors = 0, 0, []
        for c in b.changes:
            row, path = _plan(c)
            if row["status"] != "ok":
                skipped += 1
                if row["status"] != "no change":
                    errors.append({"track_id": c.track_id, "error": row["status"]})
                continue
            conn.execute(
                "INSERT INTO tag_changes(batch_id, track_id, path, before, after, applied_at) VALUES(?,?,?,?,?,?)",
                (batch, c.track_id, path, _json.dumps(row["before"]), _json.dumps(row["after"]), now()))
            conn.commit()
            try:
                _tags.write_tags(path, row["after"])
                written += 1
            except Exception as e:
                errors.append({"track_id": c.track_id, "error": str(e)})
                _tags.write_tags(path, row["before"])  # put back whatever was partly written
                conn.execute("DELETE FROM tag_changes WHERE batch_id=? AND track_id=?", (batch, c.track_id))
                conn.commit()
        rescan = _rescan()
        return {"batch_id": batch, "written": written, "skipped": skipped, "errors": errors, "rescan": rescan}
    return _plex(go)


@router.get("/tags/log", dependencies=[Depends(auth)])
def tags_log():
    rows = db.connect().execute(
        "SELECT batch_id, MIN(applied_at) AS at, COUNT(*) AS files, "
        "SUM(CASE WHEN undone_at IS NULL THEN 0 ELSE 1 END) AS undone "
        "FROM tag_changes GROUP BY batch_id ORDER BY at DESC LIMIT 50").fetchall()
    return [{"batch_id": r["batch_id"], "at": r["at"], "files": r["files"],
             "undone": r["undone"] == r["files"]} for r in rows]


@router.post("/tags/undo/{batch_id}", dependencies=[Depends(auth)])
def tags_undo(batch_id: str):
    """Put the original tags back for every file in this batch."""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM tag_changes WHERE batch_id=? AND undone_at IS NULL ORDER BY id DESC",
                        (batch_id,)).fetchall()
    if not rows:
        raise HTTPException(404, "nothing to undo for that batch")
    restored, errors = 0, []
    for r in rows:
        try:
            _tags.write_tags(r["path"], _json.loads(r["before"]))
            conn.execute("UPDATE tag_changes SET undone_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            restored += 1
        except Exception as e:
            errors.append({"track_id": r["track_id"], "error": str(e)})
    return {"restored": restored, "errors": errors, "rescan": _rescan()}


def _art_dir(batch: str) -> str:
    d = os.path.join(os.path.dirname(db.DB_PATH) or ".", "art-backups", batch)
    os.makedirs(d, exist_ok=True)
    return d


def _apply_art(track_id: str, scope: str, data: bytes):
    import tempfile
    mime = _tags.image_mime(data)
    t = plex.server().fetchItem(int(track_id))
    album = None
    try:
        album = plex.server().fetchItem(int(t.parentRatingKey))
    except Exception:
        pass
    tracks = [t] if scope == "track" or album is None else album.tracks()
    conn = db.connect()
    batch = _uuid.uuid4().hex[:12]
    written, errors = 0, []
    prev_poster = None
    if scope != "track" and album is not None:
        try:
            prev_poster = next((str(p.ratingKey) for p in album.posters() if p.selected), None)
        except Exception:
            pass
    for tr in tracks:
        try:
            plex_path = tr.media[0].parts[0].file
        except Exception:
            errors.append({"track_id": str(tr.ratingKey), "error": "no file"})
            continue
        path = _tags.resolve_path(plex_path)
        why = _tags.check_writable(path) if path else "file not found in the music mount"
        if why:
            errors.append({"track_id": str(tr.ratingKey), "error": why})
            continue
        try:
            old = _tags.read_cover(path)
            backup = None
            if old:
                backup = f"{tr.ratingKey}.bin"
                with open(os.path.join(_art_dir(batch), backup), "wb") as f:
                    f.write(old[0])
            conn.execute(
                "INSERT INTO art_changes(batch_id, track_id, title, path, backup, mime, album_id, prev_poster, applied_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (batch, str(tr.ratingKey), tr.title, path, backup, old[1] if old else None,
                 str(t.parentRatingKey), prev_poster, now()))
            conn.commit()
            try:
                _tags.write_cover(path, data, mime)
                written += 1
            except Exception as e:
                conn.execute("DELETE FROM art_changes WHERE batch_id=? AND track_id=?", (batch, str(tr.ratingKey)))
                conn.commit()
                errors.append({"track_id": str(tr.ratingKey), "error": str(e)})
        except Exception as e:
            errors.append({"track_id": str(tr.ratingKey), "error": str(e)})
    poster = False
    if written and album is not None and scope != "track":
        try:  # shows in Plex straight away instead of waiting for a rescan
            with tempfile.NamedTemporaryFile(suffix=".jpg" if mime == "image/jpeg" else ".png", delete=False) as f:
                f.write(data)
            try:
                album.uploadPoster(filepath=f.name)
                poster = True
            finally:
                os.remove(f.name)
        except Exception:
            pass
    plex._cache.clear()
    return {"batch_id": batch, "written": written, "errors": errors, "poster": poster,
            "rescan": _rescan() if written else "skipped"}


@router.post("/tags/art/{track_id}", dependencies=[Depends(auth)])
async def tags_art(track_id: str, request: Request, scope: str = "album", confirm_backup: bool = False):
    """Set the cover art of one song or the whole album. The body is the image (JPEG or PNG)."""
    from starlette.concurrency import run_in_threadpool
    if not confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    data = await request.body()
    if len(data) > 8_000_000:
        raise HTTPException(400, "image is larger than 8 MB")
    if not _tags.image_mime(data):
        raise HTTPException(400, "the image must be a JPEG or PNG")
    return await run_in_threadpool(lambda: _plex(lambda: _apply_art(track_id, scope if scope in ("album", "track") else "album", data)))


@router.get("/tags/art-log", dependencies=[Depends(auth)])
def art_log():
    rows = db.connect().execute(
        "SELECT batch_id, MIN(applied_at) AS at, COUNT(*) AS n, MIN(title) AS title, MAX(undone_at IS NOT NULL) AS undone "
        "FROM art_changes GROUP BY batch_id ORDER BY at DESC LIMIT 50").fetchall()
    return [{"batch_id": r["batch_id"], "at": r["at"], "tracks": r["n"], "title": r["title"], "undone": bool(r["undone"])} for r in rows]


@router.post("/tags/art/undo/{batch_id}", dependencies=[Depends(auth)])
def art_undo(batch_id: str):
    conn = db.connect()
    rows = conn.execute("SELECT * FROM art_changes WHERE batch_id=? AND undone_at IS NULL", (batch_id,)).fetchall()
    if not rows:
        raise HTTPException(404, "nothing to undo for that batch")
    restored, errors = 0, []
    for r in rows:
        try:
            old = None
            if r["backup"]:
                with open(os.path.join(_art_dir(batch_id), r["backup"]), "rb") as f:
                    old = f.read()
            _tags.write_cover(r["path"], old, r["mime"] or "image/jpeg")
            conn.execute("UPDATE art_changes SET undone_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            restored += 1
        except Exception as e:
            errors.append({"track_id": r["track_id"], "error": str(e)})
    poster = False
    first = rows[0]
    if first["prev_poster"]:
        try:
            album = plex.server().fetchItem(int(first["album_id"]))
            prev = next((p for p in album.posters() if str(p.ratingKey) == first["prev_poster"]), None)
            if prev:
                album.setPoster(prev)
                poster = True
        except Exception:
            pass
    plex._cache.clear()
    return {"restored": restored, "errors": errors, "poster": poster, "rescan": _rescan()}
