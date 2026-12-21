"""Leftover folders: folders with no songs left in them after a move."""
import os
import shutil as _shutil
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import rename as _rename, tags as _tags
from ..common import _plex, _rescan, auth
from .rename import _library_roots

router = APIRouter()


class LeftoverBody(BaseModel):
    paths: list[str]
    confirm: bool = False


def _has_audio(d: str) -> bool:
    for _dp, _dn, files in os.walk(d):
        if any(os.path.splitext(f)[1].lower() in _rename.AUDIO for f in files):
            return True
    return False


def _find_leftovers(root: str):
    """Top-most folders under root that hold no song anywhere inside. Hidden folders are skipped."""
    out = []
    for dp, dn, _files in os.walk(root):
        dn[:] = sorted(d for d in dn if not d.startswith("."))
        keep = []
        for d in dn:
            full = os.path.join(dp, d)
            if _has_audio(full):
                keep.append(d)
            else:
                out.append(full)
        dn[:] = keep
    return out


@router.get("/folders/leftovers", dependencies=[Depends(auth)])
def folders_leftovers():
    def go():
        rows = []
        for croot, proot in _library_roots():
            for d in _find_leftovers(croot):
                names = []
                for dp, _dn, files in os.walk(d):
                    names += [os.path.relpath(os.path.join(dp, f), d) for f in files]
                rows.append({"path": d, "plex_path": _rename.to_plex_path(d, croot, proot), "files": names[:20],
                             "file_count": len(names)})
        return rows
    return _plex(go)


@router.post("/folders/leftovers/remove", dependencies=[Depends(auth)])
def folders_leftovers_remove(b: LeftoverBody):
    """Empty folders are removed. A folder with only covers or other non-song files goes to the hidden .pmp-trash folder."""
    if not b.confirm:
        raise HTTPException(400, "confirm first")

    def go():
        roots = [c for c, _ in _library_roots()]
        removed, trashed, errors = 0, 0, []
        for d in b.paths:
            d = os.path.normpath(d)
            if not any(d.startswith(r.rstrip("/") + "/") for r in roots) or "/." in d or not os.path.isdir(d):
                errors.append({"path": d, "error": "not a folder inside the library"})
                continue
            if _has_audio(d):
                errors.append({"path": d, "error": "a song is in there now, left alone"})
                continue
            try:
                if not any(files for _dp, _dn, files in os.walk(d)):
                    _shutil.rmtree(d)
                    removed += 1
                else:
                    trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
                    os.makedirs(trash, exist_ok=True)
                    _shutil.move(d, os.path.join(trash, f"folder_{_uuid.uuid4().hex[:8]}_{os.path.basename(d)}"))
                    trashed += 1
            except Exception as e:
                errors.append({"path": d, "error": str(e)})
        return {"removed": removed, "trashed": trashed, "errors": errors, "rescan": _rescan()}
    return _plex(go)
