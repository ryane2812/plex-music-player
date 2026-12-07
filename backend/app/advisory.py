"""The 'explicit' mark inside a music file: iTunes advisory (MP4 rtng, ID3/Vorbis ITUNESADVISORY). True, False (clean) or None (unmarked)."""
import os


def _from_values(vals):
    for v in vals:
        s = str(v).strip().lower()
        if s in ("1", "4", "explicit", "true", "yes"):
            return True
        if s in ("2", "clean", "false"):
            return False
    return None


def read(path):
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".m4a", ".mp4", ".aac"):
            from mutagen.mp4 import MP4
            r = (MP4(path).tags or {}).get("rtng")
            return _from_values(r) if r else None
        if ext == ".mp3":
            from mutagen.id3 import ID3
            tags = ID3(path)
            vals = []
            for k, fr in tags.items():
                if k.startswith("TXXX") and getattr(fr, "desc", "").upper() in ("ITUNESADVISORY", "EXPLICIT"):
                    vals += list(fr.text)
            return _from_values(vals) if vals else None
        import mutagen
        f = mutagen.File(path, easy=False)
        if f is None or not f.tags:
            return None
        vals = []
        for k in ("itunesadvisory", "ITUNESADVISORY", "explicit", "EXPLICIT"):
            if k in f.tags:
                vals += list(f.tags[k])
        return _from_values(vals) if vals else None
    except Exception:  # noqa: BLE001
        return None


def write(path, explicit=True):
    """Marks a file we downloaded. Best effort: a missing mark only means no E shows."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".m4a", ".mp4"):
            from mutagen.mp4 import MP4
            f = MP4(path)
            f["rtng"] = [1 if explicit else 2]
            f.save()
        elif ext == ".mp3":
            from mutagen.id3 import ID3, TXXX
            t = ID3(path)
            t.setall("TXXX:ITUNESADVISORY", [TXXX(encoding=3, desc="ITUNESADVISORY", text=["1" if explicit else "2"])])
            t.save()
    except Exception:  # noqa: BLE001
        pass
