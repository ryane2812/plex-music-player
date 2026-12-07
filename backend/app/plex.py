"""Read-only access to the Plex music library through python-plexapi.

Plex is the single source for library, artwork and streaming (spec 6.2).
plexapi is imported lazily so the rest of the backend and its tests work without it.
"""
import os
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
    plex = server()
    if PLEX_MUSIC_SECTION:
        return plex.library.section(PLEX_MUSIC_SECTION)
    for section in plex.library.sections():
        if section.type == "artist":
            return section
    raise PlexNotConfigured("no music library found on this Plex server")


def artist_dict(a):
    return {"id": str(a.ratingKey), "name": a.title, "thumb": a.thumb}


def album_dict(a):
    return {"id": str(a.ratingKey), "title": a.title, "artist": a.parentTitle,
            "artist_id": str(a.parentRatingKey), "year": a.year, "thumb": a.thumb,
            "tracks": getattr(a, "leafCount", None)}


def in_release_order(albums):
    """Oldest release first. Albums with no year go last, and ties keep a stable alphabetical order."""
    return sorted(albums, key=lambda a: (a.get("year") or 9999, (a.get("title") or "").lower()))


def track_dict(t):
    d = {"id": str(t.ratingKey), "title": t.title, "artist": t.grandparentTitle,
            "artist_id": str(t.grandparentRatingKey), "album": t.parentTitle,
            "album_id": str(t.parentRatingKey), "number": t.index,
            "duration_s": (t.duration or 0) / 1000.0, "thumb": t.parentThumb or t.thumb}
    who = getattr(t, "originalTitle", None)      # the song's own artist tag, where features are often listed
    if who and who != d["artist"]:
        d["track_artist"] = who
    return d


def page_raw(libtype, offset, limit):
    """Same as page() but returns live Plex objects (not cached). For code that needs more than a dict."""
    return music().search(libtype=libtype, sort="titleSort",
                          container_start=offset, container_size=limit, maxresults=limit)


_cache = {}
CACHE_TTL = 600  # seconds; library lists are re-read from Plex at most every 10 minutes


def cached(key, fn, ttl=CACHE_TTL):
    """Tiny in-memory cache so repeat loads don't hit Plex again."""
    import time
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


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
    return {"id": str(p.ratingKey), "title": p.title, "count": p.leafCount or 0, "thumb": p.composite}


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
