"""YouTube Music: connect, browse, download, the new-music feed, pull jobs and Compare to YouTube Music."""
import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import db, mix_job, plex
from ..common import _plex, _rescan, auth, auth_or_query
from .library import credits_for_artist

router = APIRouter()


def _library_keys():
    from .. import ytm
    return plex.cached(("ytm-library",), lambda: ytm.library_keys(mix_job.all_tracks()), ttl=600)


def _ytm_call(fn):
    """YouTube answers with all kinds of errors; show them as a message instead of a crash."""
    try:
        return fn()
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"YouTube Music: {e}")


class YtmConnect(BaseModel):
    headers: str


@router.get("/ytm/status", dependencies=[Depends(auth)])
def ytm_status():
    from .. import ytm
    return {**ytm.status(), "format": ytm.FORMAT, "folder": ytm.DOWNLOAD_DIR,
            "archive_known": len(ytm.known_video_ids()), "new": ytm.NEW}


@router.post("/ytm/connect", dependencies=[Depends(auth)])
def ytm_connect(b: YtmConnect):
    from .. import ytm
    try:
        return ytm.connect(b.headers)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/ytm/connect", dependencies=[Depends(auth)])
def ytm_disconnect():
    from .. import ytm
    ytm.disconnect()
    return {"connected": False}


@router.get("/ytm/diagnose", dependencies=[Depends(auth)])
def ytm_diagnose():
    from .. import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    return _ytm_call(ytm.diagnose)


@router.get("/ytm/discover", dependencies=[Depends(auth)])
def ytm_discover():
    from .. import ytm
    return _ytm_call(lambda: {"shelves": ytm.discover(_library_keys()), **ytm.LAST_DISCOVER})


def _new_status(conn=None):
    from .. import ytm
    conn = conn or db.connect()
    st = dict(ytm.NEW)
    st["last_day"] = db.get_setting(conn, "ytm_new_last_day")
    st["checked_any"] = ytm.checked_any()
    return st


@router.get("/ytm/new", dependencies=[Depends(auth)])
def ytm_new():
    """Discover's full list: this year's releases by your library artists that are not in your library."""
    from .. import ytm
    conn = db.connect()
    artists = ytm.library_artists(mix_job.all_tracks()) if mix_job.library_loaded() else {}
    return {"items": ytm.new_releases(_library_keys()), "status": _new_status(conn),
            "watched": len(ytm.watched(conn, artists)) if artists else None, "unmatched": ytm.unmatched(conn, artists)}


@router.get("/ytm/new/home", dependencies=[Depends(auth)])
def ytm_new_home():
    """The home page row: releases that newly appeared for your artists since Prex's first check."""
    from .. import ytm
    return {"items": ytm.newly_appeared(_library_keys()), "status": _new_status(), "connected": ytm.connected()}


def run_new_check():
    """Check every watched library artist (nightly, or from the button on Discover)."""
    from .. import ytm
    tracks = mix_job.all_tracks()
    conn = db.connect()
    ytm.refresh_new(ytm.watched(conn, ytm.library_artists(tracks)), ytm.library_keys(tracks))
    plex._cache.pop(("ytm-library",), None)


@router.post("/ytm/new/refresh", dependencies=[Depends(auth)])
def ytm_new_refresh():
    from .. import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    if not ytm.NEW["running"]:
        threading.Thread(target=run_new_check, daemon=True).start()
    return {"started": True}


async def _new_releases_loop():
    """Every night at about 1 AM local time, check the watched artists for new releases (once a day)."""
    import asyncio
    from .. import ytm
    while True:
        try:
            now = mix_job.now_local()
            conn = db.connect()
            today = now.date().isoformat()
            if now.hour == ytm.NEW_HOUR and ytm.connected() and not ytm.NEW["running"] \
                    and db.get_setting(conn, "ytm_new_last_day") != today:
                db.set_setting(conn, "ytm_new_last_day", today)   # once a day, even if this run fails part way
                threading.Thread(target=run_new_check, daemon=True).start()
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(60)


async def _start_new_releases():
    import asyncio
    from .. import ytm
    asyncio.create_task(_new_releases_loop())
    try:
        ytm.warm_home_shelves()   # so the first Home visit after a restart does not wait on YouTube
    except Exception:  # noqa: BLE001
        pass


@router.get("/ytm/home-shelves", dependencies=[Depends(auth)])
def ytm_home_shelves(fresh: bool = False):
    """YouTube Music's own New releases and Albums for you shelves, for the home page. Empty when not connected."""
    from .. import ytm
    if not ytm.connected():
        return {"connected": False, "shelves": []}
    return _ytm_call(lambda: {"connected": True, "shelves": ytm.home_shelves(_library_keys(), fresh)})


class WatchBody(BaseModel):
    name: str
    watch: bool


@router.get("/ytm/watch", dependencies=[Depends(auth)])
def ytm_watch_list(name: str | None = None):
    """Artists not checked for new releases (and, with ?name=, whether that one artist is checked)."""
    from .. import ytm
    conn = db.connect()
    out = {"off": ytm.watch_off(conn)}
    if name is not None:
        out["watched"] = ytm.is_watched(conn, name)
    return out


@router.put("/ytm/watch", dependencies=[Depends(auth)])
def ytm_watch_set(b: WatchBody):
    from .. import ytm
    if not b.name.strip():
        raise HTTPException(400, "artist name is empty")
    ytm.set_watch(db.connect(), b.name.strip(), b.watch)
    return {"ok": True, "watched": b.watch}


class YtmDismiss(BaseModel):
    browse_id: str


@router.post("/ytm/new/dismiss", dependencies=[Depends(auth)])
def ytm_new_dismiss(b: YtmDismiss):
    from .. import ytm
    ytm.dismiss_new(b.browse_id)
    return {"ok": True}


class YtmDownload(BaseModel):
    kind: str                       # song, album or playlist
    title: str
    artist: str = ""
    album: str = ""
    year: int | None = None
    video_id: str | None = None
    browse_id: str | None = None
    playlist_id: str | None = None
    thumb: str | None = None
    number: int | None = None
    explicit: bool = False


class YtmOpen(BaseModel):
    kind: str
    id: str


class PullBody(BaseModel):
    name: str
    id: str | None = None


class PullGo(BaseModel):
    albums: list[str] | None = None


@router.post("/ytm/pull/prepare", dependencies=[Depends(auth)])
def ytm_pull_prepare(b: PullBody):
    """Works out everything this artist has on YouTube Music that you do not have. Downloads nothing yet."""
    from .. import pull, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    started = pull.prepare(b.name, b.id if b.id and b.id != "-" else None, _library_keys())
    return {"started": started}


@router.get("/ytm/pull", dependencies=[Depends(auth)])
def ytm_pull_status():
    from .. import pull
    return pull.PULL


@router.post("/ytm/pull/go", dependencies=[Depends(auth)])
def ytm_pull_go(b: PullGo):
    from .. import pull, ytm
    tracks = pull.selected(b.albums)
    if not tracks:
        raise HTTPException(400, "nothing to download")
    ytm._on_idle = _rescan
    job = ytm.enqueue(f"{pull.PULL['artist']}: everything missing ({len(tracks)})", tracks)
    return {"queued": len(tracks), "job": job}


class CompareCheck(BaseModel):
    name: str
    browse_id: str | None = None


class CompareSearch(BaseModel):
    q: str


class CompareDownload(BaseModel):
    key: str
    browse_id: str
    video_ids: list[str]


class CompareSettings(BaseModel):
    on: bool
    freq: str = "weekly"


@router.get("/compare/settings", dependencies=[Depends(auth)])
def compare_settings_get():
    from .. import compare
    return {**compare.precheck_settings(db.connect()), "status": compare.PRECHECK, "artists": compare.PRECHECK_ARTISTS}


@router.post("/compare/settings", dependencies=[Depends(auth)])
def compare_settings_set(b: CompareSettings):
    from .. import compare
    if b.freq not in ("nightly", "weekly"):
        raise HTTPException(400, "freq must be nightly or weekly")
    conn = db.connect()
    db.set_setting(conn, compare.SETTING_ON, bool(b.on))
    db.set_setting(conn, compare.SETTING_FREQ, b.freq)
    return compare.precheck_settings(conn)


@router.post("/compare/search", dependencies=[Depends(auth)])
def compare_search(b: CompareSearch):
    from .. import compare, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    return _ytm_call(lambda: compare.search_artists(b.q))


@router.get("/compare/{artist_id}", dependencies=[Depends(auth)])
def compare_get(artist_id: str):
    """The artist's YouTube Music releases lined up with the library. Empty until a check has run."""
    from .. import compare, ytm
    s = compare.stored(artist_id)
    out = {"connected": ytm.connected(), "state": compare.STATE.get(artist_id), "checked_at": None, "groups": [], "failed": 0}
    if not s:
        return out
    cr = credits_for_artist(artist_id)
    own = _plex(lambda: [plex.album_dict(a) for a in plex.server().fetchItem(int(artist_id)).albums()])
    songs, albums = compare.library_side(artist_id, mix_job.all_tracks(), own, cr["features"], cr["shared_albums"])
    out.update(checked_at=s["checked_at"], failed=s["data"].get("failed", 0), browse_id=s["browse_id"],
               groups=compare.build_view(s["data"], songs, albums, ytm.known_video_ids()))
    return out


@router.get("/compare/{artist_id}/dupes", dependencies=[Depends(auth)])
def compare_dupes(artist_id: str, pick: str = ""):
    """Duplicates on this artist, with each album checked against its YouTube Music tracklist.
    pick: album_id:browse_id pairs (comma separated) to compare an album with another edition."""
    from .. import checks, compare, releases
    s = compare.stored(artist_id)
    conn = db.connect()
    cr = credits_for_artist(artist_id)
    own = _plex(lambda: [plex.album_dict(a) for a in plex.server().fetchItem(int(artist_id)).albums()])
    albums = {a["id"]: a for a in own + list(cr["shared_albums"])}
    trashed = {r["track_id"] for r in conn.execute("SELECT track_id FROM trashed_files WHERE restored_at IS NULL")}
    rows = [dict(t) for t in mix_job.all_tracks() if t.get("album_id") in albums and t["id"] not in trashed]
    files = {r["track_id"]: r for r in conn.execute("SELECT track_id, bitrate, codec, path FROM check_tracks")}
    expl = {r["track_id"]: r["explicit"] for r in conn.execute("SELECT track_id, explicit FROM explicit_known")}
    for t in rows:
        f = files.get(t["id"])
        a = albums[t["album_id"]]
        t.update(track_id=t["id"], bitrate=f["bitrate"] if f else None, codec=f["codec"] if f else None,
                 path=f["path"] if f else "", explicit=expl.get(t["id"]), year=a.get("year"), thumb=t.get("thumb") or a.get("thumb"))
    kinds = checks.release_kinds(rows, releases.get(conn))
    for t in rows:
        t["kind_rank"] = kinds.get(t["track_id"], checks.ALBUM)
        t["kind"] = checks.KIND_NAMES[t["kind_rank"]]
        t.pop("path", None)
    picks = dict(p.split(":", 1) for p in pick.split(",") if ":" in p)
    out = compare.find_dupes(s["data"] if s else None, rows, picks, db.get_setting(conn, compare.SETTING_NOT_DUPES, []))
    out.update(checked_at=s["checked_at"] if s else None, state=compare.STATE.get(artist_id), files_known=bool(files))
    return out


class NotDupes(BaseModel):
    track_ids: list[str]
    undo: bool = False


@router.post("/compare/not-dupes", dependencies=[Depends(auth)])
def compare_not_dupes(b: NotDupes):
    """Marks songs that share a title as different songs, so the Duplicates view stops grouping them. undo puts them back."""
    from .. import compare
    conn = db.connect()
    sets = [x for x in db.get_setting(conn, compare.SETTING_NOT_DUPES, []) if set(x) != set(b.track_ids)]
    if not b.undo:
        sets.append(sorted(set(b.track_ids)))
    db.set_setting(conn, compare.SETTING_NOT_DUPES, sets)
    return {"groups": len(sets)}


@router.post("/compare/{artist_id}/check", dependencies=[Depends(auth)])
def compare_check(artist_id: str, b: CompareCheck):
    """Reads YouTube Music for this artist again, in the background. Poll GET /compare/{id} for progress."""
    from .. import compare, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    threading.Thread(target=compare.check, args=(artist_id, b.name, b.browse_id), daemon=True).start()
    return {"started": True}


@router.post("/compare/{artist_id}/download", dependencies=[Depends(auth)])
def compare_download(artist_id: str, b: CompareDownload):
    """Downloads the songs you ticked from one release. Anything you already have is still skipped."""
    from .. import compare, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    tracks = compare.download_tracks(artist_id, b.key, b.browse_id, b.video_ids)
    todo, skipped = ytm.plan(tracks, set())
    if not todo:
        return {"queued": 0, "skipped": [{"title": t["title"], "why": w} for t, w in skipped], "job": None}
    ytm._on_idle = _rescan
    job = ytm.enqueue(f"{todo[0].get('album') or 'Songs'} ({len(todo)})", todo, skipped=len(skipped))
    return {"queued": len(todo), "skipped": [{"title": t["title"], "why": w} for t, w in skipped], "job": job}


async def _compare_precheck_loop():
    """From 4 AM local time: checks your most-played artists against YouTube Music, nightly or weekly (Settings)."""
    import asyncio
    from .. import compare, ytm
    while True:
        try:
            conn = db.connect()
            now = mix_job.now_local()
            if ytm.connected() and not compare.PRECHECK["running"] and compare.precheck_due(compare.precheck_settings(conn), now):
                def go(now_iso=now.isoformat(timespec="seconds")):
                    tracks = mix_job.all_tracks()
                    names = {t["artist_id"]: t["artist"] for t in tracks if t.get("artist_id")}
                    compare.run_precheck(compare.top_artist_ids(db.connect(), names), now_iso)
                threading.Thread(target=go, daemon=True).start()
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(300)


async def _start_compare_precheck():
    import asyncio
    asyncio.create_task(_compare_precheck_loop())


@router.post("/ytm/open", dependencies=[Depends(auth)])
def ytm_open(b: YtmOpen):
    """What is inside an album, playlist, mix or artist."""
    from .. import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    return _ytm_call(lambda: ytm.detail(b.kind, b.id, _library_keys()))


@router.post("/ytm/download", dependencies=[Depends(auth)])
def ytm_download(b: YtmDownload):
    """Queues a song, album or playlist. Anything you already have is skipped and reported."""
    from .. import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    ytm._on_idle = _rescan
    tracks = _ytm_call(lambda: ytm.expand(b.kind, b.browse_id, b.playlist_id, b.model_dump()))
    todo, skipped = ytm.plan(tracks, _library_keys())
    if not todo:
        return {"queued": 0, "skipped": [{"title": t["title"], "why": w} for t, w in skipped], "job": None}
    job = ytm.enqueue(b.title, todo, skipped=len(skipped))
    return {"queued": len(todo), "skipped": [{"title": t["title"], "why": w} for t, w in skipped], "job": job}


@router.post("/ytm/tracks", dependencies=[Depends(auth)])
def ytm_tracks(b: YtmDownload):
    """The songs behind a card, so an album or playlist can be listened to."""
    from .. import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    t = _ytm_call(lambda: ytm.expand(b.kind, b.browse_id, b.playlist_id, b.model_dump()))
    return [{k: x.get(k) for k in ("video_id", "title", "artist", "album", "thumb")} for x in t]


@router.get("/ytm/play/{video_id}", dependencies=[Depends(auth_or_query)])
def ytm_play(video_id: str, request: Request):
    """Listen to a YouTube Music song without saving it. Relayed through this server so it works from any device."""
    import requests as _requests
    from starlette.background import BackgroundTask
    from starlette.responses import StreamingResponse
    from .. import ytm
    if not video_id.replace("-", "").replace("_", "").isalnum() or len(video_id) > 20:
        raise HTTPException(400, "bad video id")

    def open_stream(force=False):
        if force:
            ytm._stream_cache.pop(video_id, None)
        info = ytm.stream_info(video_id)
        fwd = dict(info["headers"])
        if request.headers.get("range"):
            fwd["Range"] = request.headers["range"]
        return _requests.get(info["url"], headers=fwd, stream=True, timeout=(5, 60))
    try:
        r = open_stream()
        if r.status_code >= 400:  # the link may have expired
            r.close()
            r = open_stream(force=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"could not get that song from YouTube Music: {e}")
    if r.status_code >= 400:
        r.close()
        raise HTTPException(502, f"YouTube Music answered {r.status_code}")
    headers = {k: r.headers[k] for k in ("Content-Type", "Content-Length", "Content-Range") if k in r.headers}
    headers["Accept-Ranges"] = "bytes"
    headers["Content-Encoding"] = "identity"
    return StreamingResponse(r.iter_content(65536), status_code=r.status_code, headers=headers, background=BackgroundTask(r.close))


@router.get("/ytm/history", dependencies=[Depends(auth)])
def ytm_history(limit: int = 1000):
    rows = db.connect().execute("SELECT * FROM ytm_history ORDER BY id DESC LIMIT ?", (min(max(limit, 1), 5000),)).fetchall()
    return [dict(r) for r in rows]


@router.get("/ytm/jobs", dependencies=[Depends(auth)])
def ytm_jobs():
    from .. import ytm
    return list(reversed(ytm.JOBS))
