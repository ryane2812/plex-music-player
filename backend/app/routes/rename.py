"""Renaming files and folders from the tags, in small batches with undo, and re-linking play history after Plex rescans."""
import os
import threading as _threading
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, plex, rename as _rename, tags as _tags
from ..common import _plex, _rescan, auth, now

router = APIRouter()


_rename_lock = _threading.Lock()


def _library_roots():
    """[(container_root, plex_root)] for each library folder that is visible inside this container."""
    out = []
    for loc in plex.music().locations:
        c = _tags.resolve_path(loc.rstrip("/"))
        if c:
            out.append((c.rstrip("/"), loc.rstrip("/")))
    if not out and len(plex.music().locations) == 1 and os.path.isdir(_tags.MUSIC_ROOT):
        # the music mount IS the library folder (Plex's /media/Plex/Music is mounted straight at /music)
        out.append((_tags.MUSIC_ROOT.rstrip("/"), plex.music().locations[0].rstrip("/")))
    return out


def _roots_with(items):
    """Library roots, plus any worked out from songs we actually found: [(plex_path, container_path), ...].
    If Plex says /media/Plex/Music/A/B.mp3 and the file is at /music/A/B.mp3, then /music is that library's root."""
    roots = list(_library_roots())
    have = {c for c, _ in roots}
    locs = [l.rstrip("/") for l in plex.music().locations]
    for pp, cp in items:
        for loc in locs:
            if pp.startswith(loc + "/"):
                rel = pp[len(loc):]
                if cp.endswith(rel):
                    c = cp[: len(cp) - len(rel)].rstrip("/")
                    if c and c not in have:
                        have.add(c)
                        roots.append((c, loc))
    return roots


def _tracks_for(scope: str, item_id: str):
    if scope == "tracks":  # an explicit list of song ids, comma separated (bulk edit)
        srv = plex.server()
        return [srv.fetchItem(int(i)) for i in item_id.split(",") if i.strip()], "selection"
    item = plex.server().fetchItem(int(item_id))
    if scope == "album":
        return item.tracks(), item.title
    if scope == "artist":
        return item.tracks(), item.title
    if scope == "track":
        return [item], item.title
    raise HTTPException(400, "scope must be album, artist, track or tracks")


def _rename_plan(scope: str, item_id: str):
    ptracks, name = _tracks_for(scope, item_id)
    infos, rows_missing = [], []
    for t in ptracks:
        try:
            plex_path = t.media[0].parts[0].file
        except Exception:
            continue
        path = _tags.resolve_path(plex_path)
        if not path:
            rows_missing.append({"track_id": str(t.ratingKey), "title": t.title, "old": plex_path, "new": None,
                                 "status": "file not found in the music mount"})
            continue
        try:
            tags = _tags.read_tags(path)
            try:
                import mutagen
                f = mutagen.File(path, easy=True)
                tags["discnumber"] = (f.get("discnumber") or [None])[0] if f is not None else None
            except Exception:
                tags["discnumber"] = None
        except Exception as e:
            rows_missing.append({"track_id": str(t.ratingKey), "title": t.title, "old": path, "new": None,
                                 "status": f"cannot read tags: {e}"})
            continue
        infos.append({"track_id": str(t.ratingKey), "title": t.title, "path": path, "plex_path": plex_path,
                      "tags": tags, "album_title": t.parentTitle})
    roots = _roots_with([(i["plex_path"], i["path"]) for i in infos])
    if not roots:
        raise HTTPException(409, "the music folder is not visible to the backend (check MUSIC_HOST_PATH)")
    rows = _rename.plan_tracks(infos, [c for c, _ in roots], allow_unnumbered=(scope in ("track", "tracks"))) + rows_missing
    by_id = {i["track_id"]: i for i in infos}
    for r in rows:
        r["plex_path"] = by_id.get(r["track_id"], {}).get("plex_path")
        r["album_title"] = by_id.get(r["track_id"], {}).get("album_title")
    return rows, name, roots


def _rel(path, roots):
    for c, _ in roots:
        if path and path.startswith(c + "/"):
            return path[len(c) + 1:]
    return path


class RenameBody(BaseModel):
    scope: str
    id: str
    confirm_backup: bool = False


@router.post("/rename/preview", dependencies=[Depends(auth)])
def rename_preview(b: RenameBody):
    def go():
        rows, name, roots = _rename_plan(b.scope, b.id)
        side = _rename.sidecar_moves(rows)
        return {"name": name,
                "rows": [{"track_id": r["track_id"], "title": r["title"], "old": _rel(r["old"], roots),
                          "new": _rel(r["new"], roots) if r["new"] else None, "status": r["status"]}
                         for r in sorted(rows, key=lambda r: r["old"] or "")],
                "sidecars": len(side),
                "will_move": len([r for r in rows if r["status"] == "ok"])}
    return _plex(go)


@router.post("/rename/apply", dependencies=[Depends(auth)])
def rename_apply(b: RenameBody):
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if not _rename_lock.acquire(blocking=False):
        raise HTTPException(409, "another rename is running")

    def go():
        rows, name, roots = _rename_plan(b.scope, b.id)  # planned again here, so nothing stale is applied
        todo = [r for r in rows if r["status"] == "ok"]
        if not todo:
            return {"batch_id": None, "moved": 0, "errors": [], "message": "nothing to rename"}
        pairs = dict(roots)
        conn = db.connect()
        batch = _uuid.uuid4().hex[:12]
        conn.execute("INSERT INTO rename_batches(id, scope, name, created_at) VALUES(?,?,?,?)", (batch, b.scope, name, now()))
        conn.commit()
        side = _rename.sidecar_moves(rows)
        moved, errors, old_dirs = 0, [], []
        for r in todo:
            croot = next(c for c, _ in roots if r["old"].startswith(c + "/"))
            proot = pairs[croot]
            cur = conn.execute(
                "INSERT INTO rename_moves(batch_id, kind, track_id, cur_id, title, old_path, new_path, old_plex_path, "
                "new_plex_path, album_title) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (batch, "track", r["track_id"], r["track_id"], r["title"], r["old"], r["new"], r["plex_path"],
                 _rename.to_plex_path(r["new"], croot, proot), r["album_title"]))
            conn.commit()
            try:
                _rename.move_file(r["old"], r["new"])
                moved += 1
                old_dirs.append(os.path.dirname(r["old"]))
            except Exception as e:
                conn.execute("DELETE FROM rename_moves WHERE id=?", (cur.lastrowid,))
                conn.commit()
                errors.append({"track_id": r["track_id"], "error": str(e)})
        for old, new in side:
            cur = conn.execute("INSERT INTO rename_moves(batch_id, kind, title, old_path, new_path) VALUES(?,?,?,?,?)",
                               (batch, "sidecar", os.path.basename(old), old, new))
            conn.commit()
            try:
                _rename.move_file(old, new)
            except Exception as e:
                conn.execute("DELETE FROM rename_moves WHERE id=?", (cur.lastrowid,))
                conn.commit()
                errors.append({"track_id": "", "error": f"{os.path.basename(old)}: {e}"})
        for croot in {c for c, _ in roots}:
            _rename.prune_empty([d for d in old_dirs if d.startswith(croot + "/")], croot)
        rescan = _rescan()
        _threading.Thread(target=_remap_loop, args=(batch, "new"), daemon=True).start()
        return {"batch_id": batch, "moved": moved, "errors": errors, "rescan": rescan}
    try:
        return _plex(go)
    finally:
        _rename_lock.release()


def _drop_old_entry(old_id: str, old_path: str, new_path: str, old_plex_path: str, new_plex_path: str) -> bool:
    """After a move Plex keeps the old song listed as unavailable. Remove that old entry, but only when the old file is
    really gone from disk and the new file is there, so a song that still exists is never touched."""
    try:
        if not old_id or os.path.exists(old_path) or not os.path.exists(new_path) or old_plex_path == new_plex_path:
            return False
        srv = plex.server()
        try:
            it = srv.fetchItem(int(old_id))
        except Exception:
            return True  # already gone from Plex
        if it.media[0].parts[0].file != old_plex_path:
            return False  # that id now belongs to something else
        srv.query(f"/library/metadata/{int(old_id)}", method=srv._session.delete)
        plex._cache.clear()
        return True
    except Exception:
        return False


def _purge_old(batch: str | None = None) -> int:
    """Drop the stale Plex entries left behind by moved files (all batches, or one). Returns how many were removed."""
    conn = db.connect()
    q = "SELECT * FROM rename_moves WHERE kind='track' AND undone_at IS NULL AND track_id != cur_id AND purged_at IS NULL"
    args = ()
    if batch:
        q += " AND batch_id=?"
        args = (batch,)
    n = 0
    for r in conn.execute(q, args).fetchall():
        if _drop_old_entry(r["track_id"], r["old_path"], r["new_path"], r["old_plex_path"], r["new_plex_path"]):
            conn.execute("UPDATE rename_moves SET purged_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            n += 1
    return n


@router.post("/rename/purge_old", dependencies=[Depends(auth)])
def rename_purge_old():
    return {"removed": _purge_old()}


def _remap_batch(batch: str, target: str):
    """Point the play history at the songs' current Plex ids (Plex gives moved files new ids). Returns (done, total)."""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM rename_moves WHERE batch_id=? AND kind='track'", (batch,)).fetchall()
    done = 0
    for r in rows:
        want = r["new_plex_path"] if target == "new" else r["old_plex_path"]
        if not want:
            done += 1
            continue
        cur_id, found = r["cur_id"], None
        try:
            it = plex.server().fetchItem(int(cur_id))
            if it.media[0].parts[0].file == want:
                found = cur_id
        except Exception:
            pass
        if found is None:
            try:
                for al in plex.music().searchAlbums(title=r["album_title"] or ""):
                    for t in al.tracks():
                        if t.media[0].parts[0].file == want:
                            found = str(t.ratingKey)
                            break
                    if found:
                        break
            except Exception:
                pass
        if found is None:
            continue
        if found != cur_id:
            for tbl in ("plays", "feedback", "flags", "outro_points", "plex_history", "song_moods", "song_mood_meta"):
                try:
                    conn.execute(f"UPDATE OR REPLACE {tbl} SET track_id=? WHERE track_id=?", (found, cur_id))
                except Exception:
                    pass
            conn.execute("UPDATE rename_moves SET cur_id=? WHERE id=?", (found, r["id"]))
            conn.commit()
        done += 1
    return done, len(rows)


def _remap_loop(batch: str, target: str):
    import time
    for _ in range(40):  # Plex needs a little while to notice the moved files; try for about 20 minutes
        time.sleep(30)
        try:
            done, total = _remap_batch(batch, target)
            if target == "new":
                _purge_old(batch)
            if done >= total:
                return
        except Exception:
            pass


@router.post("/rename/remap/{batch_id}", dependencies=[Depends(auth)])
def rename_remap(batch_id: str):
    conn = db.connect()
    b = conn.execute("SELECT * FROM rename_batches WHERE id=?", (batch_id,)).fetchone()
    if not b:
        raise HTTPException(404, "unknown batch")
    done, total = _plex(lambda: _remap_batch(batch_id, "old" if b["undone_at"] else "new"))
    return {"linked": done, "total": total}


@router.get("/rename/log", dependencies=[Depends(auth)])
def rename_log():
    conn = db.connect()
    out = []
    for b in conn.execute("SELECT * FROM rename_batches ORDER BY created_at DESC LIMIT 50").fetchall():
        rows = conn.execute("SELECT * FROM rename_moves WHERE batch_id=? AND kind='track'", (b["id"],)).fetchall()
        tgt = "old_plex_path" if b["undone_at"] else "new_plex_path"
        out.append({"batch_id": b["id"], "name": b["name"], "scope": b["scope"], "at": b["created_at"], "files": len(rows),
                    "undone": b["undone_at"] is not None})
    return out


@router.post("/rename/undo/{batch_id}", dependencies=[Depends(auth)])
def rename_undo(batch_id: str):
    conn = db.connect()
    b = conn.execute("SELECT * FROM rename_batches WHERE id=? AND undone_at IS NULL", (batch_id,)).fetchone()
    if not b:
        raise HTTPException(404, "nothing to undo")
    rows = conn.execute("SELECT * FROM rename_moves WHERE batch_id=? AND undone_at IS NULL ORDER BY id DESC", (batch_id,)).fetchall()
    restored, errors, new_dirs = 0, [], []
    for r in rows:
        try:
            if not os.path.exists(r["new_path"]):
                raise FileNotFoundError("the renamed file is no longer there")
            _rename.move_file(r["new_path"], r["old_path"])
            new_dirs.append(os.path.dirname(r["new_path"]))
            conn.execute("UPDATE rename_moves SET undone_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            restored += 1
        except Exception as e:
            errors.append({"file": os.path.basename(r["new_path"]), "error": str(e)})

    def go():
        pairs = [(r["new_plex_path"], r["new_path"]) for r in rows if r["kind"] == "track" and r["new_plex_path"]]
        for c, _ in _roots_with(pairs):
            _rename.prune_empty([d for d in new_dirs if d.startswith(c + "/")], c)
    try:
        _plex(go)
    except HTTPException:
        pass
    if not errors:
        conn.execute("UPDATE rename_batches SET undone_at=? WHERE id=?", (now(), batch_id))
        conn.commit()
    rescan = _rescan()
    _threading.Thread(target=_remap_loop, args=(batch_id, "old"), daemon=True).start()
    return {"restored": restored, "errors": errors, "rescan": rescan}
