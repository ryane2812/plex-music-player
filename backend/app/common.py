"""Helpers shared by the route modules: the API key check, timestamps and Plex error handling."""
import os
from fastapi import HTTPException, Header
from . import plex, tags as _tags
from datetime import datetime, timezone


API_KEY = os.environ.get("API_KEY", "")


def auth(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="bad api key")


def auth_or_query(x_api_key: str = Header(default=""), key: str = ""):
    """For browser checks only: accepts the key as ?key=... as well as the header."""
    if API_KEY and x_api_key != API_KEY and key != API_KEY:
        raise HTTPException(status_code=401, detail="bad api key")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _plex(fn):
    try:
        return fn()
    except plex.PlexNotConfigured as ex:
        raise HTTPException(status_code=503, detail=str(ex))
    except HTTPException:
        raise
    except Exception as ex:  # unreachable server, bad token, etc.
        raise HTTPException(status_code=502, detail=f"Plex error: {type(ex).__name__}")


def _track_file(track_id: str):
    t = plex.server().fetchItem(int(track_id))
    plex_path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
    return t, plex_path, _tags.resolve_path(plex_path)


def _rescan():
    """Ask Plex to re-read the music library so the new tags show up."""
    try:
        plex.music().update()
        plex._cache.clear()
        import threading as _th
        from .routes.explicit import _scan_explicit   # here, not at the top: explicit.py imports this module
        t = _th.Timer(240, _scan_explicit)      # pick up new files once Plex has read them
        t.daemon = True
        t.start()
        return "started"
    except Exception as e:
        return f"could not start: {e}"
