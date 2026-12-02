"""Read and write audio-file tags for the library cleanup (step 1 of the addendum).

Everything that touches a file lives here. Writing is only ever called from the
approval endpoints in main.py, and every write is logged first so it can be undone.
"""
import os
import re

from . import cleanup

MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/music")
# Mutagen "easy" tag names. Same names work for MP3, FLAC, M4A, OGG.
FIELDS = ["artist", "albumartist", "album", "title", "tracknumber"]

_NUM_SEP = re.compile(r"^\s*(\d{1,3})\s*[-._)]\s*(.+)$")
_NUM_SPACE = re.compile(r"^\s*(\d{1,3})\s+(.+)$")


def resolve_path(plex_path: str, root: str | None = None):
    """Map the path Plex reports to the same file inside this container.

    Tries the path as is, then drops leading folders until it matches under the
    music mount, so Plex's /mnt/user/Music/... finds /music/... without setup.
    """
    root = root or MUSIC_ROOT
    if not plex_path:
        return None
    if plex_path.startswith(root.rstrip("/") + "/") and os.path.exists(plex_path):
        return plex_path
    parts = [p for p in plex_path.replace("\\", "/").split("/") if p]
    for i in range(len(parts)):
        cand = os.path.join(root, *parts[i:])
        if os.path.exists(cand):
            return cand
    return None


def parse_filename(file_path: str):
    """('Title', track_number or None) from a file name like '01 - Title.mp3'."""
    stem = os.path.splitext(os.path.basename(file_path.replace("\\", "/")))[0]
    m = _NUM_SEP.match(stem) or _NUM_SPACE.match(stem)
    if m:
        return m.group(2).strip(), int(m.group(1))
    return stem.strip(), None


def suggest(plex_path: str, current: dict) -> dict:
    """Suggested tags from the folder and file name. Only fields that differ are returned."""
    g_artist, g_album = cleanup.guess_from_path(plex_path)
    title, number = parse_filename(plex_path)
    want = {"artist": g_artist, "albumartist": g_artist, "album": g_album,
            "title": title, "tracknumber": number}
    out = {}
    for k, v in want.items():
        if v in (None, ""):
            continue
        cur = current.get(k)
        if str(cur or "").split("/")[0].strip() != str(v):
            out[k] = v
    return out


def read_tags(path: str) -> dict:
    import mutagen
    f = mutagen.File(path, easy=True)
    if f is None:
        raise ValueError("unsupported file type")
    out = {}
    for k in FIELDS:
        try:
            v = f.get(k)
        except Exception:
            v = None
        out[k] = (v[0] if v else None)
    return out


def check_writable(path: str) -> str | None:
    """None if the file can be written, otherwise a short reason."""
    if not os.path.exists(path):
        return "file not found"
    if not os.access(path, os.W_OK):
        return "read-only (mount the music folder read-write)"
    return None


def write_tags(path: str, values: dict) -> None:
    """Set the given tags; a value of None removes that tag."""
    import mutagen
    f = mutagen.File(path, easy=True)
    if f is None:
        raise ValueError("unsupported file type")
    if f.tags is None:
        f.add_tags()
    for k, v in values.items():
        if k not in FIELDS:
            continue
        if v is None or v == "":
            if k in f:
                del f[k]
        else:
            f[k] = [str(v)]
    f.save()
