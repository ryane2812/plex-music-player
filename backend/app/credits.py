"""Who is credited on a song: the artist it is filed under, featured guests, and collaborators.

Plex files each song under one artist. This reads the artist tag, the title and the album artist and works out
the other people on it, so a song "Logic feat. Eminem" also appears under Eminem, and an album by
"JAY-Z & Kanye West" also appears under both of them.
"""
import re
import threading
import time
import unicodedata

_FEAT_TAG = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+", re.I)
_FEAT_TITLE = re.compile(r"[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+([^\)\]]+)[\)\]]", re.I)
_FEAT_TITLE_TAIL = re.compile(r"\s[-–]\s*(?:feat\.?|ft\.?|featuring)\s+(.+)$", re.I)
_SEP = re.compile(r"\s*(?:,|&|\+|/|;|\bx\b|\band\b)\s*", re.I)


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^the\s+", "", s.strip())
    return re.sub(r"[^a-z0-9]", "", s)


def _split(text: str):
    return [p.strip() for p in _SEP.split(text or "") if p.strip()]


def split_known(text: str, known: dict):
    """Names in `text` that are artists in the library. A name that is itself in the library is never split
    ("Earth, Wind & Fire"); a combined name is split only if every part is a library artist."""
    text = (text or "").strip()
    if not text:
        return []
    if norm(text) in known:
        return [text]
    parts = _split(text)
    if len(parts) > 1 and all(norm(p) in known for p in parts):
        return parts
    return []


def feature_names(title: str, artist_tag: str):
    """Guests named in the title ("(feat. X & Y)") or after "feat." in the artist tag. Not checked against the library."""
    out = []
    for m in _FEAT_TITLE.finditer(title or ""):
        out += _split(m.group(1))
    m = _FEAT_TITLE_TAIL.search(title or "")
    if m:
        out += _split(m.group(1))
    parts = _FEAT_TAG.split(artist_tag or "", maxsplit=1)
    if len(parts) == 2:
        out += _split(parts[1])
    seen, res = set(), []
    for n in out:
        k = norm(n)
        if k and k not in seen:
            seen.add(k)
            res.append(n)
    return res


def main_names(artist_tag: str, known: dict):
    """The lead artists in the artist tag, before any "feat."."""
    lead = _FEAT_TAG.split(artist_tag or "", maxsplit=1)[0]
    return split_known(lead, known)


def credited_ids(title, artist_tag, album_artist, known):
    """(ids of artists credited on this song, ids that own the album it is on)."""
    owners = {known[norm(n)] for n in split_known(album_artist, known)}
    ids = []
    for n in main_names(artist_tag, known) + feature_names(title, artist_tag):
        i = known.get(norm(n))
        if i and i not in ids:
            ids.append(i)
    return ids, owners


# ---- the index over the whole library ----

_lock = threading.Lock()
state = {"ready": False, "building": False, "built_at": 0.0, "error": None, "features": {}, "shared": {}}


def build(artists, tracks):
    """artists: [{id, name}]; tracks: iterable of dicts with id, title, artist (artist tag), album_artist,
    album_artist_id, album_id, album, year, thumb, number, duration_s, artist_id."""
    known = {}
    for a in artists:
        known.setdefault(norm(a["name"]), a["id"])
    features, shared, seen_albums = {}, {}, set()
    for t in tracks:
        own = t["artist_id"]
        ids, owners = credited_ids(t["title"], t.get("artist") or "", t.get("album_artist") or "", known)
        for i in ids:
            if i != own and i not in owners:
                features.setdefault(i, []).append(t["dict"])
        if t["album_id"] not in seen_albums:
            seen_albums.add(t["album_id"])
            if len(owners) > 1:
                al = {"id": t["album_id"], "title": t["album"], "artist": t.get("album_artist"), "artist_id": own,
                      "year": t.get("year"), "thumb": t.get("album_thumb")}
                for i in owners:
                    if i != own:
                        shared.setdefault(i, []).append(al)
    return features, shared


def start(load_artists, load_tracks, force=False):
    """Build the index in the background (once, unless forced)."""
    with _lock:
        if state["building"] or (state["ready"] and not force):
            return
        state["building"], state["error"] = True, None

    def run():
        try:
            f, s = build(load_artists(), load_tracks())
            state.update(features=f, shared=s, ready=True, built_at=time.time())
        except Exception as e:  # noqa: BLE001
            state["error"] = str(e)
        finally:
            state["building"] = False
    threading.Thread(target=run, daemon=True).start()
