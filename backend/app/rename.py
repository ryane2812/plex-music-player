"""Cleanup step 3: rename files and folders to Artist/Album/NN - Title.ext from the tags.

The planning functions are pure and unit tested. Nothing here is called without an approved request from main.py,
and every move is logged so a batch can be undone.
"""
import os
import re
import shutil
from collections import Counter

AUDIO = {".mp3", ".flac", ".m4a", ".mp4", ".ogg", ".opus", ".aac", ".wav", ".wma", ".aiff", ".ape", ".wv"}
SIDECAR = {".jpg", ".jpeg", ".png", ".lrc", ".cue", ".log", ".txt", ".nfo", ".m3u", ".m3u8"}
_BAD = re.compile(r'[<>"/\\|?*\x00-\x1f]')


def clean(name, limit=120):
    """A safe file or folder name, or None if nothing is left."""
    s = (name or "").replace(":", " -")
    s = _BAD.sub("_", s)
    s = re.sub(r"\s+", " ", s).strip().lstrip(".").rstrip(". ")
    return s[:limit].rstrip(". ") or None


def _num(v):
    try:
        n = int(str(v).split("/")[0].strip())
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def artist_folder(tracks):
    aas = [(t["tags"].get("albumartist") or "").strip() for t in tracks]
    aas = [a for a in aas if a]
    if aas:
        return Counter(aas).most_common(1)[0][0]
    arts = {(t["tags"].get("artist") or "").strip() for t in tracks} - {""}
    if len(arts) == 1:
        return next(iter(arts))
    return "Various Artists" if arts else None


def plan_tracks(tracks, roots, allow_unnumbered=False):
    """What each song would be renamed to.

    tracks: dicts with track_id, title, path (inside this container) and tags
    (artist, albumartist, album, title, tracknumber, discnumber).
    roots: library folders inside this container. Songs are only moved within their own library folder.
    Returns rows {track_id, title, old, new, status}. status is "ok", "no change" or the reason it is skipped.
    """
    by_album = {}
    for t in tracks:
        by_album.setdefault(((t["tags"].get("album") or "").strip().lower()), []).append(t)
    out = []
    for key, group in by_album.items():
        artist = artist_folder(group)
        discs = {_num(t["tags"].get("discnumber")) or 1 for t in group}
        multi = len(discs) > 1
        width = 3 if max([_num(t["tags"].get("tracknumber")) or 0 for t in group] + [0]) > 99 else 2
        for t in group:
            row = {"track_id": t["track_id"], "title": t["title"], "old": t["path"], "new": None, "status": "ok"}
            out.append(row)
            tags = t["tags"]
            root = next((r for r in roots if t["path"].startswith(r.rstrip("/") + "/")), None)
            album = clean(tags.get("album"))
            title = clean(tags.get("title"))
            number = _num(tags.get("tracknumber"))
            folder = clean(artist)
            if not root:
                row["status"] = "outside the library folder"
            elif not album:
                row["status"] = "no album tag"
            elif not folder:
                row["status"] = "no artist tag"
            elif not title:
                row["status"] = "no title tag"
            elif not number and not allow_unnumbered:
                row["status"] = "no track number"
            else:
                ext = os.path.splitext(t["path"])[1].lower()
                if not number:
                    name = f"{title}{ext}"
                else:
                    prefix = f"{_num(tags.get('discnumber')) or 1}-{number:0{width}d}" if multi else f"{number:0{width}d}"
                    name = f"{prefix} - {title}{ext}"
                row["new"] = os.path.join(root, folder, album, name)
    seen = Counter(r["new"] for r in out if r["new"])
    for r in out:
        if r["status"] != "ok":
            r["new"] = None
        elif r["new"] == r["old"]:
            r["status"] = "no change"
        elif seen[r["new"]] > 1:
            r["status"] = "two songs would get the same name"
        elif os.path.exists(r["new"]):
            r["status"] = "a file with that name already exists"
    return out


def sidecar_moves(rows):
    """Cover images, lyrics and the like that travel with an album when all of its songs move to one new folder."""
    moves = []
    # Files named after the song (Song.info.json, Song.description, Song.webp...) follow it, renamed to match.
    for r in rows:
        if r["status"] != "ok" or not r.get("new"):
            continue
        d, base = os.path.split(r["old"])
        stem = os.path.splitext(base)[0]
        new_stem = os.path.splitext(os.path.basename(r["new"]))[0]
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n == base or not n.startswith(stem + ".") or os.path.splitext(n)[1].lower() in AUDIO:
                continue
            p = os.path.join(d, n)
            tgt = os.path.join(os.path.dirname(r["new"]), new_stem + n[len(stem):])
            if os.path.isfile(p) and not os.path.exists(tgt) and (p, tgt) not in moves:
                moves.append((p, tgt))
    by_dir = {}
    for r in rows:
        by_dir.setdefault(os.path.dirname(r["old"]), []).append(r)
    for d, rs in by_dir.items():
        try:
            names = os.listdir(d)
        except OSError:
            continue
        audio = [n for n in names if os.path.splitext(n)[1].lower() in AUDIO]
        moving = {os.path.basename(r["old"]): r for r in rs if r["status"] == "ok"}
        if not audio or any(n not in moving for n in audio):
            continue
        dests = {os.path.dirname(r["new"]) for r in moving.values()}
        if len(dests) != 1:
            continue
        dest = next(iter(dests))
        if dest == d:
            continue
        for n in names:
            p = os.path.join(d, n)
            if not n.startswith(".") and os.path.isfile(p) and os.path.splitext(n)[1].lower() in SIDECAR:
                tgt = os.path.join(dest, n)
                if not os.path.exists(tgt) and all(m[0] != p for m in moves):
                    moves.append((p, tgt))
    return moves


def to_plex_path(container_path, container_root, plex_root):
    """The path Plex will report for a file we moved, from the library folder as the container and Plex see it."""
    return plex_root.rstrip("/") + container_path[len(container_root.rstrip("/")):]


def prune_empty(dirs, stop_at):
    """Remove folders that are now empty, and their empty parents, never going above stop_at."""
    for d in sorted(set(dirs), key=len, reverse=True):
        cur = d
        while cur.startswith(stop_at.rstrip("/") + "/") and cur != stop_at:
            try:
                os.rmdir(cur)
            except OSError:
                break
            cur = os.path.dirname(cur)


def move_file(old, new):
    os.makedirs(os.path.dirname(new), exist_ok=True)
    if os.path.exists(new):
        raise FileExistsError(new)
    shutil.move(old, new)
