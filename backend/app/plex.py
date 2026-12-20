"""Read-only access to the Plex music library through python-plexapi.

Plex is the single source for library, artwork and streaming (spec 6.2).
plexapi is imported lazily so the rest of the backend and its tests work without it.
"""
import os
import threading
import time
from functools import lru_cache

PLEX_URL = os.environ.get("PLEX_URL", "")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
PLEX_MUSIC_SECTION = os.environ.get("PLEX_MUSIC_SECTION", "")  # empty = first music library


class PlexNotConfigured(Exception):
    pass


@lru_cache(maxsize=1)
def server():
    if not PLEX_URL or not PLEX_TOKEN:
        raise PlexNotConfigured("PLEX_URL and PLEX_TOKEN must be set")
    from plexapi.server import PlexServer
    return PlexServer(PLEX_URL, PLEX_TOKEN, timeout=30)


def music():
    """The music library section. Looked up once an hour, not on every request (each lookup is a Plex round trip)."""
    return cached(("section",), _find_music, ttl=3600)


def _find_music():
    plex = server()
    if PLEX_MUSIC_SECTION:
        return plex.library.section(PLEX_MUSIC_SECTION)
    for section in plex.library.sections():
        if section.type == "artist":
            return section
    raise PlexNotConfigured("no music library found on this Plex server")


def field(obj, name, default=None):
    """An attribute exactly as Plex sent it.

    Plain `obj.attr` on a search result makes plexapi fetch the whole item again from Plex whenever the value is
    empty (a song with no separate track artist, an album with no year). Over a library list that was one extra
    Plex request per song, which made every big load crawl. Reading the loaded value directly never does that."""
    d = getattr(obj, "__dict__", None)
    if d is not None and name in d:
        v = d[name]
    else:
        try:
            v = getattr(obj, name)
        except AttributeError:
            v = None
    return default if v is None else v


def artist_dict(a):
    return {"id": str(field(a, "ratingKey")), "name": field(a, "title"), "thumb": field(a, "thumb")}


def album_dict(a):
    return {"id": str(field(a, "ratingKey")), "title": field(a, "title"), "artist": field(a, "parentTitle"),
            "artist_id": str(field(a, "parentRatingKey")), "year": field(a, "year"), "thumb": field(a, "thumb"),
            "tracks": field(a, "leafCount")}


def in_release_order(albums):
    """Oldest release first. Albums with no year go last, and ties keep a stable alphabetical order."""
    return sorted(albums, key=lambda a: (a.get("year") or 9999, (a.get("title") or "").lower()))


def track_dict(t):
    d = {"id": str(field(t, "ratingKey")), "title": field(t, "title"), "artist": field(t, "grandparentTitle"),
            "artist_id": str(field(t, "grandparentRatingKey")), "album": field(t, "parentTitle"),
            "album_id": str(field(t, "parentRatingKey")), "number": field(t, "index"),
            "duration_s": field(t, "duration", 0) / 1000.0, "thumb": field(t, "parentThumb") or field(t, "thumb")}
    who = field(t, "originalTitle")      # the song's own artist tag, where features are often listed
    if who and who != d["artist"]:
        d["track_artist"] = who
    return d


def page_raw(libtype, offset, limit):
    """Same as page() but returns live Plex objects (not cached). For code that needs more than a dict."""
    return music().search(libtype=libtype, sort="titleSort",
                          container_start=offset, container_size=limit, maxresults=limit)


_cache = {}
CACHE_TTL = 600  # seconds; library lists are re-read from Plex at most every 10 minutes
_refreshing = set()
_lock = threading.Lock()
ART_KEEP = 3000   # covers kept in memory; the oldest are dropped past this (browsers and the phone keep their own copy)


def cached(key, fn, ttl=CACHE_TTL):
    """Tiny in-memory cache so repeat loads don't hit Plex again.

    Once an entry is older than `ttl` the old value is still answered straight away while a fresh copy is read from
    Plex in the background, so a page never waits on Plex just because ten minutes passed. Only the very first load
    (or one after /cache/clear) waits."""
    hit = _cache.get(key)
    if hit:
        if time.time() - hit[0] >= ttl:
            with _lock:
                start = key not in _refreshing
                if start:
                    _refreshing.add(key)
            if start:
                threading.Thread(target=_refresh, args=(key, fn), daemon=True).start()
        return hit[1]
    val = fn()
    _store(key, val)
    return val


def _refresh(key, fn):
    try:
        _store(key, fn())
    except Exception:  # noqa: BLE001  (Plex unreachable: keep answering the old copy and try again next time)
        pass
    finally:
        with _lock:
            _refreshing.discard(key)


def _store(key, val):
    _cache[key] = (time.time(), val)
    if key and key[0] == "art":
        arts = [k for k in list(_cache) if k and k[0] == "art"]
        if len(arts) > ART_KEEP:
            for k in sorted(arts, key=lambda k: _cache.get(k, (0,))[0])[:len(arts) - ART_KEEP]:
                _cache.pop(k, None)


def page(libtype, offset, limit):
    """One page of artists, albums or tracks, sorted by title (as plain dicts, cached)."""
    def load():
        items = music().search(libtype=libtype, sort="titleSort",
                               container_start=offset, container_size=limit, maxresults=limit)
        conv = {"artist": artist_dict, "album": album_dict, "track": track_dict}[libtype]
        return [conv(i) for i in items]
    return cached(("page", libtype, offset, limit), load)


def stream_url(track_id):
    t = server().fetchItem(int(track_id))
    part = t.media[0].parts[0]
    return f"{PLEX_URL.rstrip('/')}{part.key}?X-Plex-Token={PLEX_TOKEN}"


def art_url(path):
    return f"{PLEX_URL.rstrip('/')}{path}?X-Plex-Token={PLEX_TOKEN}" if path else None


def playlist_dict(p):
    return {"id": str(field(p, "ratingKey")), "title": field(p, "title"), "count": field(p, "leafCount", 0),
            "thumb": field(p, "composite")}


def playlists():
    return [playlist_dict(p) for p in server().playlists(playlistType="audio")]


def playlist_tracks(playlist_id):
    return [track_dict(t) for t in server().fetchItem(int(playlist_id)).items()]


def recent_albums(n=20):
    return [album_dict(a) for a in music().search(libtype="album", sort="addedAt:desc", maxresults=n)]


def search(q, n=15):
    sec = music()
    return {
        "artists": [artist_dict(a) for a in sec.searchArtists(title=q, maxresults=n)],
        "albums": [album_dict(a) for a in sec.searchAlbums(title=q, maxresults=n)],
        "tracks": [track_dict(t) for t in sec.searchTracks(title=q, maxresults=n)],
    }


def art_bytes(path, size=300):
    """Fetch artwork through Plex's photo transcoder (cached) so the phone gets small images."""
    return cached(("art", path, size), lambda: _art_fetch(path, size), ttl=86400)


def _art_fetch(path, size):
    import urllib.parse
    import urllib.request
    url = (f"{PLEX_URL.rstrip('/')}/photo/:/transcode?width={size}&height={size}&minSize=1"
           f"&url={urllib.parse.quote(path, safe='')}&X-Plex-Token={PLEX_TOKEN}")
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read(), r.headers.get("Content-Type", "image/jpeg")


def waveform(track_id, points=120):
    """Loudness shape of a track (0..1 per point) from Plex's own audio analysis, like Plexamp's seek bar."""
    return cached(("wave", track_id, points), lambda: _waveform_fetch(track_id, points), ttl=86400)


def _waveform_fetch(track_id, points):
    import json
    import urllib.request
    t = server().fetchItem(int(track_id))
    stream = next((s for s in t.media[0].parts[0].streams if s.streamType == 2), None)
    if stream is None:
        return []
    url = f"{PLEX_URL.rstrip('/')}/library/streams/{stream.id}/levels?subSample={points}&X-Plex-Token={PLEX_TOKEN}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read().decode("utf-8", "replace")
    vals = []
    try:
        data = json.loads(body)
        levels = data.get("MediaContainer", {}).get("Level", [])
        vals = [float(l.get("v", 0)) for l in levels]
    except Exception:
        import re
        vals = [float(x) for x in re.findall(r'<Level[^>]*\bv="(-?[\d.]+)"', body)]
    if not vals:
        return []
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    return [round((v - lo) / span, 3) for v in vals]


def album_genres():
    """album id -> its Plex genre names (as Plex lists them on the album). Cached for a day. Used as mood hints."""
    def load():
        out, offset = {}, 0
        while True:
            page = page_raw("album", offset, 500)
            for a in page:
                try:
                    names = [g.tag for g in (field(a, "genres") or [])]
                except Exception:  # noqa: BLE001
                    names = []
                if names:
                    out[str(field(a, "ratingKey"))] = names
            if len(page) < 500:
                return out
            offset += 500
    return cached(("album_genres",), load, ttl=86400)
