"""Server housekeeping: updates, health, emoji and release settings, the Plex connection, the Plex history import and the daily refresh."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, mix_job, plex, releases
from ..common import _plex, _rescan, auth, auth_or_query
from .library import _start_credits
from .playback import _emojis

router = APIRouter()


class ReleaseRules(BaseModel):
    single_max: int
    ep_max: int
    ep_title: bool = True


class Emojis(BaseModel):
    loved: str
    liked: str
    neutral: str
    skipped: str
    avoid: str


@router.get("/update/check", dependencies=[Depends(auth)])
def update_check(fresh: bool = False):
    """Tells the web app whether GitHub has a newer version than this running one (see updatecheck.py)."""
    from .. import updatecheck
    if fresh:
        updatecheck._cache.update(at=0.0)
    return updatecheck.check()


@router.post("/update/apply", dependencies=[Depends(auth)])
def update_apply():
    """Ask Watchtower to update this server now (it pulls the newest image and restarts the container)."""
    from .. import updatecheck
    import threading as _t
    if not updatecheck.apply_enabled():
        raise HTTPException(400, "Watchtower is not set up. Add the watchtower service and WATCHTOWER_TOKEN from docker-compose.yml.")
    _t.Thread(target=updatecheck.apply, daemon=True).start()
    return {"started": True}


@router.get("/plexhistory", dependencies=[Depends(auth)])
def plex_history_status():
    from .. import plexhistory
    return plexhistory.status(db.connect())


@router.post("/plexhistory/import", dependencies=[Depends(auth)])
def plex_history_import():
    """Replace the imported Plex play counts and stars with what Plex has now."""
    from .. import plexhistory
    try:
        return _plex(plexhistory.run)
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@router.delete("/plexhistory", dependencies=[Depends(auth)])
def plex_history_clear():
    from .. import plexhistory
    return plexhistory.clear(db.connect())


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/settings/emojis", dependencies=[Depends(auth)])
def get_emojis():
    return _emojis(db.connect())


@router.put("/settings/emojis", dependencies=[Depends(auth)])
def put_emojis(e: Emojis):
    conn = db.connect()
    db.set_setting(conn, "emojis", e.model_dump())
    return e


@router.delete("/settings/emojis", dependencies=[Depends(auth)])
def reset_emojis():
    conn = db.connect()
    db.set_setting(conn, "emojis", {})
    return _emojis(conn)


# ---- Home layout: the order of the sections on Home, and which are hidden (same on every browser) ----

HOME_SECTIONS = ("tiles", "dailymix", "newartists", "ytnew", "ytalbums", "played", "added")


class HomeLayout(BaseModel):
    order: list[str]
    hidden: list[str] = []


def home_layout(conn) -> dict:
    """The saved layout, cleaned: unknown sections dropped, sections added in later versions put at the end."""
    raw = db.get_setting(conn, "home_layout", {}) or {}
    order = [k for k in dict.fromkeys(raw.get("order") or []) if k in HOME_SECTIONS]
    order += [k for k in HOME_SECTIONS if k not in order]
    hidden = [k for k in dict.fromkeys(raw.get("hidden") or []) if k in HOME_SECTIONS]
    return {"order": order, "hidden": hidden, "default": list(HOME_SECTIONS)}


@router.get("/settings/home", dependencies=[Depends(auth)])
def get_home_layout():
    return home_layout(db.connect())


@router.put("/settings/home", dependencies=[Depends(auth)])
def put_home_layout(b: HomeLayout):
    conn = db.connect()
    db.set_setting(conn, "home_layout", {"order": b.order, "hidden": b.hidden})
    return home_layout(conn)


@router.delete("/settings/home", dependencies=[Depends(auth)])
def reset_home_layout():
    conn = db.connect()
    db.set_setting(conn, "home_layout", {})
    return home_layout(conn)


@router.get("/settings/releases", dependencies=[Depends(auth)])
def get_release_rules():
    return releases.get(db.connect())


@router.put("/settings/releases", dependencies=[Depends(auth)])
def put_release_rules(r: ReleaseRules):
    return releases.save(db.connect(), r.single_max, r.ep_max, r.ep_title)


@router.get("/plex/status", dependencies=[Depends(auth_or_query)])
def plex_status():
    def go():
        sec = plex.music()
        return {"connected": True, "server": plex.server().friendlyName,
                "library": sec.title, "artists": sec.totalViewSize(libtype="artist"),
                "albums": sec.totalViewSize(libtype="album"),
                "tracks": sec.totalViewSize(libtype="track")}
    return _plex(go)


@router.post("/plex/rescan", dependencies=[Depends(auth)])
def plex_rescan():
    return {"rescan": _rescan()}


@router.post("/cache/clear", dependencies=[Depends(auth)])
def clear_cache():
    """Forget cached library lists so the next load reads Plex again (use after a rescan finishes)."""
    plex._cache.clear()
    _start_credits(force=True)  # new songs and edits also change who is credited on what
    return {"cleared": True}


async def _daily_refresh():
    """Every day at 5:15 AM local time (after the Daily Mix window): ask Plex to rescan, then drop cached lists."""
    import asyncio
    last_day = None
    while True:
        try:
            n = mix_job.now_local()
            if n.hour == 5 and n.minute >= 15 and last_day != n.date():
                last_day = n.date()
                await asyncio.to_thread(_rescan)
                await asyncio.sleep(600)       # give Plex time to finish scanning
                plex._cache.clear()
                _start_credits(force=True)
        except Exception:
            pass
        await asyncio.sleep(60)


async def _start_daily_refresh():
    import asyncio
    asyncio.create_task(_daily_refresh())
