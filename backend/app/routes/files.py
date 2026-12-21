"""Deleting songs to the cleanup trash, restoring them, and emptying the trash."""
import os
import shutil as _shutil
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, tags as _tags
from ..common import _plex, _rescan, _track_file, auth, now

router = APIRouter()


class DeleteBody(BaseModel):
    track_ids: list[str]
    confirm: bool = False


@router.post("/files/delete", dependencies=[Depends(auth)])
def files_delete(b: DeleteBody):
    """Move these songs' files into a hidden trash folder inside the music mount.

    Nothing is erased here. Restore puts a file back; Empty trash erases for good.
    """
    if not b.confirm:
        raise HTTPException(400, "confirm the delete")
    if len(b.track_ids) > 200:
        raise HTTPException(400, "at most 200 files at a time")

    def go():
        conn = db.connect()
        trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
        moved, errors = 0, []
        for tid in b.track_ids:
            try:
                t, plex_path, path = _track_file(tid)
                if not path:
                    errors.append({"track_id": tid, "error": "file not found in the music mount"})
                    continue
                why = _tags.check_writable(path)
                if why:
                    errors.append({"track_id": tid, "error": why})
                    continue
                os.makedirs(trash, exist_ok=True)
                dest = os.path.join(trash, f"{_uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
                _shutil.move(path, dest)
                conn.execute(
                    "INSERT INTO trashed_files(track_id, title, original_path, trash_path, deleted_at) VALUES(?,?,?,?,?)",
                    (tid, t.title, path, dest, now()))
                conn.execute("DELETE FROM flags WHERE track_id=?", (tid,))  # a deleted song needs no flag
                # and it drops out of the cleanup lists straight away, without waiting for the next checks scan
                conn.execute("DELETE FROM check_tracks WHERE track_id=?", (tid,))
                conn.execute("DELETE FROM check_files WHERE track_id=?", (tid,))
                conn.commit()
                moved += 1
            except Exception as e:
                errors.append({"track_id": tid, "error": str(e)})
        return {"moved": moved, "errors": errors, "rescan": _rescan() if moved else "not needed"}
    return _plex(go)


@router.get("/files/trash", dependencies=[Depends(auth)])
def files_trash():
    rows = db.connect().execute(
        "SELECT id, title, original_path, deleted_at FROM trashed_files "
        "WHERE restored_at IS NULL AND purged_at IS NULL ORDER BY id DESC LIMIT 500").fetchall()
    return [dict(r) for r in rows]


@router.post("/files/restore/{trash_id}", dependencies=[Depends(auth)])
def files_restore(trash_id: int):
    conn = db.connect()
    r = conn.execute("SELECT * FROM trashed_files WHERE id=? AND restored_at IS NULL AND purged_at IS NULL",
                     (trash_id,)).fetchone()
    if not r:
        raise HTTPException(404, "not in the trash")
    if os.path.exists(r["original_path"]):
        raise HTTPException(409, "a file already exists at the original location")
    os.makedirs(os.path.dirname(r["original_path"]), exist_ok=True)
    _shutil.move(r["trash_path"], r["original_path"])
    conn.execute("UPDATE trashed_files SET restored_at=? WHERE id=?", (now(), trash_id))
    conn.commit()
    return {"restored": r["original_path"], "rescan": _rescan()}


@router.post("/files/trash/empty", dependencies=[Depends(auth)])
def files_empty_trash(b: DeleteBody):
    """Erase everything in the trash for good. Cannot be undone."""
    if not b.confirm:
        raise HTTPException(400, "confirm the permanent delete")
    conn = db.connect()
    n = 0
    for r in conn.execute("SELECT * FROM trashed_files WHERE restored_at IS NULL AND purged_at IS NULL").fetchall():
        try:
            if os.path.exists(r["trash_path"]):
                os.remove(r["trash_path"])
            conn.execute("UPDATE trashed_files SET purged_at=? WHERE id=?", (now(), r["id"]))
            n += 1
        except Exception:
            pass
    conn.commit()
    return {"erased": n}
