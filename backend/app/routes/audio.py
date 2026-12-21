"""Trim and split audio files (remove skits, cut one file into several songs), with undo."""
import json as _json
import os
import re as _re
import shutil as _shutil
import threading as _threading
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import audio as _audio, db, tags as _tags
from ..common import _plex, _rescan, _track_file, auth, now

router = APIRouter()


_edit_lock = _threading.Lock()


@router.get("/audio/{track_id}/analyze", dependencies=[Depends(auth)])
def audio_analyze(track_id: str):
    """Length, silences and guesses at where skits are. Reads the file only."""
    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        dur = _audio.duration_of(path)
        sil = _audio.detect_silences(path, dur)
        conn = db.connect()
        row = conn.execute("SELECT outro_s FROM outro_points WHERE track_id=?", (track_id,)).fetchone()
        from .. import seeks as _seeks
        ev = [(r["from_s"], r["to_s"]) for r in conn.execute("SELECT from_s, to_s FROM seek_events WHERE track_id=?", (track_id,))]
        return {"duration_s": dur, "writable": _tags.check_writable(path) is None,
                "silences": [{"start": a, "end": b} for a, b in sil],
                "suggestions": _seeks.skip_suggestions(ev, dur) + _audio.suggest_cuts(dur, sil, row["outro_s"] if row else None)}
    return _plex(go)


@router.get("/audio/{track_id}/peaks", dependencies=[Depends(auth)])
def audio_peaks(track_id: str, start: float = 0.0, end: float = 0.0, n: int = 700):
    """Waveform of just the visible part, computed from the file, so zooming in shows real detail."""
    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        dur = _audio.duration_of(path)
        s = min(max(0.0, start), dur)
        e = dur if end <= s else min(end, dur)
        return {"start": s, "end": e, "points": _audio.peaks(path, s, e, n)}
    return _plex(go)


@router.get("/audio/{track_id}/snap", dependencies=[Depends(auth)])
def audio_snap(track_id: str, t: float, window: float = 0.5):
    """The quietest nearby moment to cut at."""
    def go():
        tr, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        dur = _audio.duration_of(path)
        return {"t": _audio.quietest(path, t, min(max(window, 0.05), 3.0), dur)}
    return _plex(go)


class TrimBody(BaseModel):
    """The parts of a song to keep (was the first of two classes called EditBody in the old main.py)."""
    keep: list[list[float]]
    confirm_backup: bool = False


@router.post("/audio/{track_id}/edit", dependencies=[Depends(auth)])
def audio_edit(track_id: str, b: TrimBody):
    """Keep only these parts of the song. The untouched original goes to the cleanup trash (undo restores it)."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if not _edit_lock.acquire(blocking=False):
        raise HTTPException(409, "another edit is running")

    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        why = _tags.check_writable(path)
        if why:
            raise HTTPException(400, why)
        old = _audio.duration_of(path)
        try:
            keep = _audio.validate_keep(old, [tuple(k) for k in b.keep])
        except ValueError as e:
            raise HTTPException(400, str(e))
        tmp = _audio.new_tmpdir(_tags.MUSIC_ROOT)
        try:
            edited = _audio.build_edited(path, keep, tmp)
            new = _audio.duration_of(edited)
            trash_path = _audio.replace_file(path, edited, os.path.join(_tags.MUSIC_ROOT, ".pmp-trash"))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)
        conn = db.connect()
        cur = conn.execute(
            "INSERT INTO audio_edits(track_id, title, path, trash_path, keep, old_duration, new_duration, created_at) "
            "VALUES(?,?,?,?,?,?,?,?)", (track_id, t.title, path, trash_path, _json.dumps(keep), old, new, now()))
        conn.commit()
        return {"edit_id": cur.lastrowid, "old_duration": old, "new_duration": new, "rescan": _rescan()}
    try:
        return _plex(go)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"edit failed: {e}")
    finally:
        _edit_lock.release()


class SplitPart(BaseModel):
    start: float
    end: float
    title: str
    tracknumber: int | None = None


class SplitBody(BaseModel):
    parts: list[SplitPart]
    confirm_backup: bool = False


def _safe_name(s: str) -> str:
    return _re.sub(r'[\\/:*?"<>|]+', "_", s).strip().strip(".") or "part"


@router.post("/audio/{track_id}/split", dependencies=[Depends(auth)])
def audio_split(track_id: str, b: SplitBody):
    """Cut one file (a mix, a medley, a song with a hidden track) into separate songs next to it.
    The untouched original goes to the cleanup trash and can be brought back with Undo."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if not _edit_lock.acquire(blocking=False):
        raise HTTPException(409, "another edit is running")

    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        why = _tags.check_writable(path)
        if why:
            raise HTTPException(400, why)
        dur = _audio.duration_of(path)
        try:
            spans = _audio.validate_parts(dur, [(p.start, p.end) for p in b.parts])
        except ValueError as e:
            raise HTTPException(400, str(e))
        by_start = {round(p.start, 3): p for p in b.parts}
        ext = os.path.splitext(path)[1]
        folder = os.path.dirname(path)
        tmp = _audio.new_tmpdir(_tags.MUSIC_ROOT)
        made = []
        try:
            for i, (a, z) in enumerate(spans):
                part = by_start.get(a) or b.parts[i]
                num = part.tracknumber or (i + 1)
                tmp_file = os.path.join(tmp, f"p{i}{ext}")
                _audio.cut_part(path, a, z, tmp_file)
                _tags.write_tags(tmp_file, {"title": part.title.strip() or f"Part {i + 1}", "tracknumber": num})
                target = os.path.join(folder, f"{num:02d} - {_safe_name(part.title)}{ext}")
                if os.path.exists(target):
                    raise HTTPException(409, f"{os.path.basename(target)} already exists in that folder")
                made.append((tmp_file, target))
            trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
            os.makedirs(trash, exist_ok=True)
            trash_path = os.path.join(trash, f"{_uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
            _shutil.move(path, trash_path)
            done = []
            try:
                for tmp_file, target in made:
                    _shutil.move(tmp_file, target)
                    done.append(target)
            except Exception:
                for d in done:
                    os.remove(d)
                _shutil.move(trash_path, path)
                raise
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)
        conn = db.connect()
        cur = conn.execute("INSERT INTO audio_splits(track_id, title, path, trash_path, new_files, created_at) VALUES(?,?,?,?,?,?)",
                           (track_id, t.title, path, trash_path, _json.dumps(done), now()))
        conn.commit()
        return {"split_id": cur.lastrowid, "files": done, "rescan": _rescan()}
    try:
        return _plex(go)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"split failed: {e}")
    finally:
        _edit_lock.release()


@router.post("/audio/split/undo/{split_id}", dependencies=[Depends(auth)])
def audio_split_undo(split_id: int):
    conn = db.connect()
    r = conn.execute("SELECT * FROM audio_splits WHERE id=? AND undone_at IS NULL", (split_id,)).fetchone()
    if not r:
        raise HTTPException(404, "nothing to undo")
    if not os.path.exists(r["trash_path"]):
        raise HTTPException(409, "the original is no longer in the trash")
    for f in _json.loads(r["new_files"]):
        if os.path.exists(f):
            os.remove(f)
    _shutil.move(r["trash_path"], r["path"])
    conn.execute("UPDATE audio_splits SET undone_at=? WHERE id=?", (now(), split_id))
    conn.commit()
    return {"restored": r["path"], "rescan": _rescan()}


@router.get("/audio/edits", dependencies=[Depends(auth)])
def audio_edits():
    rows = db.connect().execute(
        "SELECT id, title, old_duration, new_duration, created_at, undone_at FROM audio_edits ORDER BY id DESC LIMIT 100").fetchall()
    return [{"id": r["id"], "title": r["title"], "old_duration": r["old_duration"], "new_duration": r["new_duration"],
             "created_at": r["created_at"], "undone": r["undone_at"] is not None} for r in rows]


@router.post("/audio/undo/{edit_id}", dependencies=[Depends(auth)])
def audio_undo(edit_id: int):
    conn = db.connect()
    r = conn.execute("SELECT * FROM audio_edits WHERE id=? AND undone_at IS NULL", (edit_id,)).fetchone()
    if not r:
        raise HTTPException(404, "nothing to undo")
    if not os.path.exists(r["trash_path"]):
        raise HTTPException(409, "the original is no longer in the trash")
    if os.path.exists(r["path"]):
        os.remove(r["path"])
    _shutil.move(r["trash_path"], r["path"])
    conn.execute("UPDATE audio_edits SET undone_at=? WHERE id=?", (now(), edit_id))
    conn.commit()
    return {"restored": r["path"], "rescan": _rescan()}
