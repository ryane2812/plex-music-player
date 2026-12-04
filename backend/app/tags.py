"""Read and write audio-file tags for the library cleanup (step 1 of the addendum).

Everything that touches a file lives here. Writing is only ever called from the
approval endpoints in main.py, and every write is logged first so it can be undone.
"""
import os
import re

from . import cleanup

MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/music")
# Mutagen "easy" tag names. Same names work for MP3, FLAC, M4A, OGG.
FIELDS = ["artist", "albumartist", "album", "title", "tracknumber", "discnumber"]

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


# WAV and AIFF files keep plain ID3 tags, which mutagen's "easy" mode does not wrap, so they are handled by frame.
_ID3_FRAMES = {"artist": "TPE1", "albumartist": "TPE2", "album": "TALB", "title": "TIT2",
               "tracknumber": "TRCK", "discnumber": "TPOS"}


def _is_raw_id3(f) -> bool:
    from mutagen.id3 import ID3
    return isinstance(getattr(f, "tags", None), ID3) or (f.tags is None and type(f).__name__ in ("WAVE", "AIFF"))


def read_tags(path: str) -> dict:
    import mutagen
    f = mutagen.File(path, easy=True)
    if f is None:
        raise ValueError("unsupported file type")
    out = {}
    if _is_raw_id3(f):
        for k in FIELDS:
            fr = f.tags.get(_ID3_FRAMES[k]) if f.tags is not None else None
            out[k] = str(fr.text[0]) if fr is not None and fr.text else None
        return out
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
    if _is_raw_id3(f):
        from mutagen import id3
        for k, v in values.items():
            if k not in FIELDS:
                continue
            name = _ID3_FRAMES[k]
            f.tags.delall(name)
            if v is not None and v != "":
                f.tags.add(getattr(id3, name)(encoding=3, text=[str(v)]))
        f.save()
        return
    for k, v in values.items():
        if k not in FIELDS:
            continue
        if v is None or v == "":
            if k in f:
                del f[k]
        else:
            f[k] = [str(v)]
    f.save()


# ---- cover art ----

def image_mime(data: bytes):
    """'image/jpeg' or 'image/png' from the first bytes, or None if it is neither."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def read_cover(path: str):
    """(bytes, mime) of the embedded cover, or None."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        from mutagen.id3 import ID3, ID3NoHeaderError
        try:
            pics = ID3(path).getall("APIC")
        except ID3NoHeaderError:
            return None
        return (pics[0].data, pics[0].mime) if pics else None
    if ext == ".flac":
        from mutagen.flac import FLAC
        pics = FLAC(path).pictures
        return (pics[0].data, pics[0].mime) if pics else None
    if ext in (".m4a", ".mp4", ".aac"):
        from mutagen.mp4 import MP4, MP4Cover
        covr = (MP4(path).tags or {}).get("covr")
        if covr:
            return bytes(covr[0]), ("image/png" if covr[0].imageformat == MP4Cover.FORMAT_PNG else "image/jpeg")
        return None
    if ext in (".ogg", ".opus"):
        import base64
        import mutagen
        from mutagen.flac import Picture
        f = mutagen.File(path)
        vals = (f.tags or {}).get("metadata_block_picture") if f is not None else None
        if vals:
            p = Picture(base64.b64decode(vals[0]))
            return p.data, p.mime
        return None
    raise ValueError(f"cover art is not supported for {ext} files")


def write_cover(path: str, data, mime: str = "image/jpeg") -> None:
    """Embed this image as the front cover (replacing any other). data=None removes the cover."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        from mutagen.id3 import APIC, ID3, ID3NoHeaderError
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        tags.delall("APIC")
        if data:
            tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
        tags.save(path, v2_version=3)
    elif ext == ".flac":
        from mutagen.flac import FLAC, Picture
        f = FLAC(path)
        f.clear_pictures()
        if data:
            p = Picture()
            p.type, p.mime, p.desc, p.data = 3, mime, "Cover", data
            f.add_picture(p)
        f.save()
    elif ext in (".m4a", ".mp4", ".aac"):
        from mutagen.mp4 import MP4, MP4Cover
        f = MP4(path)
        if data:
            fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            f["covr"] = [MP4Cover(data, imageformat=fmt)]
        elif "covr" in f:
            del f["covr"]
        f.save()
    elif ext in (".ogg", ".opus"):
        import base64
        import mutagen
        from mutagen.flac import Picture
        f = mutagen.File(path)
        if f is None:
            raise ValueError("unsupported file type")
        if f.tags is None:
            f.add_tags()
        if "metadata_block_picture" in f:
            del f["metadata_block_picture"]
        if data:
            p = Picture()
            p.type, p.mime, p.desc, p.data = 3, mime, "Cover", data
            f["metadata_block_picture"] = [base64.b64encode(p.write()).decode("ascii")]
        f.save()
    else:
        raise ValueError(f"cover art is not supported for {ext} files")
