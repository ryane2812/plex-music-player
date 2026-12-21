"""One-step edit (change the tags and move the file to match) and bulk edit of several songs, albums or artists."""
import re as _re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, plex, rename as _rename, tags as _tags
from ..common import _plex, _track_file, auth
from .rename import RenameBody, _rel, _remap_batch, _roots_with, rename_apply, rename_undo
from .tags import ApplyBody, TagChange, _plan, tags_apply, tags_undo

router = APIRouter()


class EditBody(BaseModel):
    track_id: str
    artist: str | None = None
    albumartist: str | None = None
    album: str | None = None
    title: str | None = None
    tracknumber: int | None = None
    discnumber: int | None = None
    move: bool = True
    confirm_backup: bool = False


def _edit_change(b: EditBody) -> TagChange:
    return TagChange(track_id=b.track_id, artist=b.artist, albumartist=b.albumartist, album=b.album,
                     title=b.title, tracknumber=b.tracknumber, discnumber=b.discnumber)


@router.post("/edit/preview", dependencies=[Depends(auth)])
def edit_preview(b: EditBody):
    """What this edit would change and where the file would end up. Writes nothing."""
    def go():
        row, path = _plan(_edit_change(b))
        out = {"status": row["status"], "before": row["before"], "after": row["after"], "from": None, "to": None,
               "move_status": None}
        if row["status"] not in ("ok", "no change") or not path:
            return out
        t, plex_path, _ = _track_file(b.track_id)
        roots = _roots_with([(plex_path, path)])
        before = _tags.read_tags(path)
        merged = {**before, **row["after"]}
        plan = _rename.plan_tracks([{"track_id": b.track_id, "title": t.title, "path": path, "tags": merged}],
                                   [c for c, _ in roots], allow_unnumbered=True)[0]
        out["from"] = _rel(path, roots)
        out["move_status"] = plan["status"]
        pairs = dict(roots)
        croot = next((c for c in pairs if path.startswith(c + "/")), None)
        if croot:  # the same paths as Plex shows them, e.g. /media/Plex/Music/...
            out["from_full"] = _rename.to_plex_path(path, croot, pairs[croot])
        if plan["new"]:
            out["to"] = _rel(plan["new"], roots)
            if croot:
                out["to_full"] = _rename.to_plex_path(plan["new"], croot, pairs[croot])
        return out
    return _plex(go)


@router.post("/edit/apply", dependencies=[Depends(auth)])
def edit_apply(b: EditBody):
    """Write the tags, then (unless move is false) move the file to Artist/Album/NN - Title and re-link history."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    res = tags_apply(ApplyBody(changes=[_edit_change(b)], confirm_backup=True))
    out = {"tag_batch": res["batch_id"], "written": res["written"], "errors": res["errors"], "rename_batch": None,
           "moved": 0, "track_id": b.track_id, "settled": True, "to": None}
    if res["errors"] or not b.move:
        return out
    try:
        mv = rename_apply(RenameBody(scope="track", id=b.track_id, confirm_backup=True))
    except HTTPException as e:
        out["errors"].append({"track_id": b.track_id, "error": e.detail})
        return out
    out["errors"] += mv.get("errors", [])
    out["rename_batch"], out["moved"] = mv.get("batch_id"), mv.get("moved", 0)
    if not out["rename_batch"]:
        return out
    # Plex gives a moved file a new id. Wait a little for it so the player can switch over right away.
    import time
    conn = db.connect()
    for _ in range(20):
        time.sleep(3)
        try:
            done, total = _remap_batch(out["rename_batch"], "new")
        except Exception:
            continue
        if done >= total:
            break
    row = conn.execute("SELECT cur_id, new_path, new_plex_path FROM rename_moves WHERE batch_id=? AND kind='track'",
                       (out["rename_batch"],)).fetchone()
    if row:
        plex_path_new = row["new_plex_path"]
        out["track_id"] = row["cur_id"]
        out["settled"] = row["cur_id"] != b.track_id
        out["to"] = _rel(row["new_path"], _roots_with([(plex_path_new, row["new_path"])] if plex_path_new else []))
    return out


class BulkItem(BaseModel):
    kind: str  # "artist", "album" or "track"
    id: str


class BulkBody(BaseModel):
    items: list[BulkItem]
    artist: str | None = None
    albumartist: str | None = None
    album: str | None = None
    discnumber: int | None = None
    number_from_title: bool = False      # "4. Name" -> track 4, title "Name"
    strip_artist_from_title: bool = False  # "Name - Artist" -> "Name"
    exclude: list[str] = []               # song ids left out of the edit
    overrides: dict[str, dict] = {}       # per-song title / tracknumber typed in by hand
    move: bool = True
    confirm_backup: bool = False


_LEAD_NUM = _re.compile(r"^\s*(\d{1,3})\s*[.\-):]\s*(.+)$")


def _bulk_tracks(items: list[BulkItem]):
    srv = plex.server()
    out, seen = [], set()
    for it in items:
        if it.kind not in ("artist", "album", "track"):
            raise HTTPException(400, "kind must be artist, album or track")
        obj = srv.fetchItem(int(it.id))
        for t in ([obj] if it.kind == "track" else obj.tracks()):
            if t.ratingKey not in seen:
                seen.add(t.ratingKey)
                out.append(t)
    if len(out) > 500:
        raise HTTPException(400, f"{len(out)} songs selected; at most 500 at a time")
    return out


def _bulk_changes(b: BulkBody, tracks) -> list[TagChange]:
    changes = []
    for t in tracks:
        if str(t.ratingKey) in b.exclude:
            continue
        title, num = None, None
        if b.number_from_title or b.strip_artist_from_title:
            cur = t.title or ""
            if b.number_from_title:
                m = _LEAD_NUM.match(cur)
                if m:
                    num, cur = int(m.group(1)), m.group(2).strip()
            if b.strip_artist_from_title:
                for name in (b.artist, b.albumartist):
                    if name and cur.lower().endswith(" - " + name.lower()):
                        cur = cur[: -(len(name) + 3)].strip()
                        break
            if cur != (t.title or ""):
                title = cur
        ov = b.overrides.get(str(t.ratingKey)) or {}
        if str(ov.get("title") or "").strip():
            title = str(ov["title"]).strip()
        if str(ov.get("tracknumber") or "").strip().isdigit():
            num = int(ov["tracknumber"])
        changes.append(TagChange(track_id=str(t.ratingKey), artist=b.artist, albumartist=b.albumartist, album=b.album,
                                 discnumber=b.discnumber, title=title, tracknumber=num))
    return changes


@router.post("/edit/bulk/preview", dependencies=[Depends(auth)])
def edit_bulk_preview(b: BulkBody):
    """Every selected song: how it is now, how it will be, and where the file would go. Writes nothing."""
    def go():
        tracks = _bulk_tracks(b.items)
        by_id = {c.track_id: c for c in _bulk_changes(b, tracks)}
        out = []
        for t in tracks:
            tid = str(t.ratingKey)
            res = {"track_id": tid, "title": t.title, "excluded": tid in b.exclude, "status": "left alone",
                   "now": {}, "final": {}, "from_full": None, "to_full": None, "move_status": None}
            ch = by_id.get(tid)
            if ch is None:
                out.append(res)
                continue
            row, path = _plan(ch)
            res["status"] = row["status"]
            if path and row["status"] in ("ok", "no change"):
                before = _tags.read_tags(path)
                merged = {**before, **row["after"]}
                keys = ("title", "artist", "albumartist", "album", "tracknumber", "discnumber")
                res["now"] = {k: before.get(k) for k in keys}
                res["final"] = {k: merged.get(k) for k in keys}
                _t, plex_path, _p = _track_file(tid)
                roots = _roots_with([(plex_path, path)])
                plan = _rename.plan_tracks([{"track_id": tid, "title": t.title, "path": path, "tags": merged}],
                                           [c for c, _ in roots], allow_unnumbered=True)[0]
                res["move_status"] = plan["status"]
                pairs = dict(roots)
                croot = next((c for c in pairs if path.startswith(c + "/")), None)
                if croot:
                    res["from_full"] = _rename.to_plex_path(path, croot, pairs[croot])
                    if plan["new"]:
                        res["to_full"] = _rename.to_plex_path(plan["new"], croot, pairs[croot])
            out.append(res)
        return {"count": len(out), "rows": out}
    return _plex(go)


@router.post("/edit/bulk/apply", dependencies=[Depends(auth)])
def edit_bulk_apply(b: BulkBody):
    """Write the tags for every selected song, then (unless move is false) move the files and re-link history."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    tracks = _plex(lambda: _bulk_tracks(b.items))
    ids = [str(t.ratingKey) for t in tracks if str(t.ratingKey) not in b.exclude]
    res = tags_apply(ApplyBody(changes=_plex(lambda: _bulk_changes(b, tracks)), confirm_backup=True))
    out = {"tag_batch": res["batch_id"], "written": res["written"], "errors": res["errors"], "rename_batch": None, "moved": 0}
    if not b.move or not ids:
        return out
    try:
        mv = rename_apply(RenameBody(scope="tracks", id=",".join(ids), confirm_backup=True))
    except HTTPException as e:
        out["errors"].append({"track_id": "", "error": e.detail})
        return out
    out["errors"] += mv.get("errors", [])
    out["rename_batch"], out["moved"] = mv.get("batch_id"), mv.get("moved", 0)
    return out


@router.post("/edit/undo", dependencies=[Depends(auth)])
def edit_undo(tag_batch: str | None = None, rename_batch: str | None = None):
    """Undo an edit: move the file back first, then restore the old tags."""
    out = {}
    if rename_batch:
        out["rename"] = rename_undo(rename_batch)
    if tag_batch:
        out["tags"] = tags_undo(tag_batch)
    return out
