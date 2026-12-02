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
            "artist_id": str(a.parentRatingKey), "year": a.year, "thumb": a.thumb}


def track_dict(t):
    return {"id": str(t.ratingKey), "title": t.title, "artist": t.grandparentTitle,
            "artist_id": str(t.grandparentRatingKey), "album": t.parentTitle,
            "album_id": str(t.parentRatingKey), "number": t.index,
            "duration_s": (t.duration or 0) / 1000.0, "thumb": t.thumb or t.parentThumb}


def page(libtype, offset, limit):
    """One page of artists, albums or tracks, sorted by title."""
    items = music().search(libtype=libtype, sort="titleSort",
                           container_start=offset, container_size=limit, maxresults=limit)
    return items


def stream_url(track_id):
    t = server().fetchItem(int(track_id))
    part = t.media[0].parts[0]
    return f"{PLEX_URL.rstrip('/')}{part.key}?X-Plex-Token={PLEX_TOKEN}"


def art_url(path):
    return f"{PLEX_URL.rstrip('/')}{path}?X-Plex-Token={PLEX_TOKEN}" if path else None
