"""Backend API for the Plex music player (first slice: events, feedback, ranking, emojis)."""
import os
import threading
import time
import re as _re
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from . import cleanup, db, mix_job, plex
from . import releases
from .ranking import (DEFAULT_EMOJIS, Grade, Tier, TrackHistory, grade_play,
                      learn_outro, rank, rank_group)

API_KEY = os.environ.get("API_KEY", "")
from fastapi.middleware.gzip import GZipMiddleware
app = FastAPI(title="Prex backend")
app.add_middleware(GZipMiddleware, minimum_size=1000)


def auth(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="bad api key")


def auth_or_query(x_api_key: str = Header(default=""), key: str = ""):
    """For browser checks only: accepts the key as ?key=... as well as the header."""
    if API_KEY and x_api_key != API_KEY and key != API_KEY:
        raise HTTPException(status_code=401, detail="bad api key")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PlayEvent(BaseModel):
    client_id: str
    track_id: str
    album_id: str | None = None
    artist_id: str | None = None
    started_at: str
    listened_s: float
    length_s: float
    end_reason: str            # finished | skipped | error | interrupted
    context: str = "user_collection"
    source: str = "phone"


class Feedback(BaseModel):
    really_like: bool = False
    never_play: bool = False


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


@app.get("/update/check", dependencies=[Depends(auth)])
def update_check(fresh: bool = False):
    """Tells the web app whether GitHub has a newer version than this running one (see updatecheck.py)."""
    from . import updatecheck
    if fresh:
        updatecheck._cache.update(at=0.0)
    return updatecheck.check()


@app.post("/update/apply", dependencies=[Depends(auth)])
def update_apply():
    """Ask Watchtower to update this server now (it pulls the newest image and restarts the container)."""
    from . import updatecheck
    import threading as _t
    if not updatecheck.apply_enabled():
        raise HTTPException(400, "Watchtower is not set up. Add the watchtower service and WATCHTOWER_TOKEN from docker-compose.yml.")
    _t.Thread(target=updatecheck.apply, daemon=True).start()
    return {"started": True}


class RadioIn(BaseModel):
    kind: str
    id: str
    length: int = 60
    exclude: list[str] = []


@app.post("/radio", dependencies=[Depends(auth)])
def radio_start(body: RadioIn):
    """Songs that sound like a seed song, album or artist. Send `exclude` (what is already queued) to get more."""
    from . import radio
    try:
        def go():
            credits = _artist_credits(body.id) if body.kind == "artist" else None
            return radio.build(body.kind, body.id, min(max(body.length, 10), 150), body.exclude, credits=credits)
        return _plex(go)
    except RuntimeError as e:
        raise HTTPException(502, str(e))


def _artist_credits(artist_id):
    """Features and shared albums for an artist (hand-made overrides included), plus the whole guest index."""
    try:
        c = credits_for_artist(artist_id)
    except Exception:  # noqa: BLE001  (credits not ready: the radio still plays the artist's own songs)
        c = {"features": [], "shared_albums": []}
    c["index"] = _credits.state["features"]
    return c


@app.get("/library/artists/{artist_id}/shuffle", dependencies=[Depends(auth)])
def artist_shuffle(artist_id: str):
    """Artist Shuffle: all of an artist's songs in random order, including songs they are a guest on and shared albums.
    Purely random, like Shuffle library; only never-play and broken/removal-flagged songs are left out."""
    from . import radio

    def go():
        by_artist, by_album = {}, {}
        for t in mix_job.all_tracks():
            by_artist.setdefault(t["artist_id"], []).append(t)
            by_album.setdefault(t["album_id"], []).append(t)
        c = _artist_credits(artist_id)
        return radio.artist_songs(artist_id, by_artist, by_album, mix_job.load_stats(db.connect()),
                                  c.get("features", []), c.get("shared_albums", []))
    tracks = _plex(go)
    if not tracks:
        raise HTTPException(404, "no songs found for this artist")
    return {"tracks": tracks}


class ForgottenIn(BaseModel):
    months: int = 6
    length: int = 50


@app.post("/forgotten", dependencies=[Depends(auth)])
def forgotten_favorites(body: ForgottenIn):
    """Songs you loved or played a lot but have not played for `months` months."""
    from . import forgotten
    return _plex(lambda: forgotten.build(min(max(body.months, 1), 60), min(max(body.length, 10), 150)))


# ---------- Plex history import ----------
@app.get("/plexhistory", dependencies=[Depends(auth)])
def plex_history_status():
    from . import plexhistory
    return plexhistory.status(db.connect())


@app.post("/plexhistory/import", dependencies=[Depends(auth)])
def plex_history_import():
    """Replace the imported Plex play counts and stars with what Plex has now."""
    from . import plexhistory
    try:
        return _plex(plexhistory.run)
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@app.delete("/plexhistory", dependencies=[Depends(auth)])
def plex_history_clear():
    from . import plexhistory
    return plexhistory.clear(db.connect())


# ---------- YouTube Music ----------

def _library_keys():
    from . import ytm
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


@app.get("/ytm/status", dependencies=[Depends(auth)])
def ytm_status():
    from . import ytm
    return {**ytm.status(), "format": ytm.FORMAT, "folder": ytm.DOWNLOAD_DIR,
            "archive_known": len(ytm.known_video_ids()), "new": ytm.NEW}


@app.post("/ytm/connect", dependencies=[Depends(auth)])
def ytm_connect(b: YtmConnect):
    from . import ytm
    try:
        return ytm.connect(b.headers)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/ytm/connect", dependencies=[Depends(auth)])
def ytm_disconnect():
    from . import ytm
    ytm.disconnect()
    return {"connected": False}


@app.get("/ytm/diagnose", dependencies=[Depends(auth)])
def ytm_diagnose():
    from . import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    return _ytm_call(ytm.diagnose)


@app.get("/ytm/discover", dependencies=[Depends(auth)])
def ytm_discover():
    from . import ytm
    return _ytm_call(lambda: {"shelves": ytm.discover(_library_keys()), **ytm.LAST_DISCOVER})


@app.get("/ytm/new", dependencies=[Depends(auth)])
def ytm_new():
    from . import ytm
    return {"items": ytm.new_releases(_library_keys()), "status": ytm.NEW}


@app.post("/ytm/new/refresh", dependencies=[Depends(auth)])
def ytm_new_refresh():
    from . import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")

    def go():
        tracks = mix_job.all_tracks()
        names = {t["artist_id"]: t["artist"] for t in tracks if t.get("artist_id")}
        ytm.refresh_new(ytm.top_artists(db.connect(), names), ytm.library_keys(tracks))
    threading.Thread(target=go, daemon=True).start()
    return {"started": True}


class YtmDismiss(BaseModel):
    browse_id: str


@app.post("/ytm/new/dismiss", dependencies=[Depends(auth)])
def ytm_new_dismiss(b: YtmDismiss):
    from . import ytm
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


# ---- which songs are known to be explicit (the advisory mark inside the files) ----
EXPL_SCAN = {"running": False, "done": 0, "total": 0}


def _scan_explicit(force=False):
    from . import advisory
    if EXPL_SCAN["running"]:
        return
    EXPL_SCAN.update(running=True, done=0, total=0)
    try:
        conn = db.connect()
        have = set() if force else {r["track_id"] for r in conn.execute("SELECT track_id FROM explicit_known")}
        offset = 0
        while True:
            page = plex.page_raw("track", offset, 500)
            EXPL_SCAN["total"] += len(page)
            for t in page:
                tid = str(t.ratingKey)
                EXPL_SCAN["done"] += 1
                if tid in have:
                    continue
                try:
                    pp = t.media[0].parts[0].file
                except Exception:  # noqa: BLE001
                    continue
                path = _tags.resolve_path(pp)
                if not path:
                    continue
                v = advisory.read(path)
                conn.execute("INSERT OR REPLACE INTO explicit_known(track_id, explicit, checked_at) VALUES(?,?,?)",
                             (tid, None if v is None else int(v), now()))
            conn.commit()
            if len(page) < 500:
                break
            offset += 500
    except Exception:  # noqa: BLE001
        pass
    EXPL_SCAN["running"] = False


@app.on_event("startup")
def _explicit_startup():
    import threading as _th
    t = _th.Timer(60, _scan_explicit)
    t.daemon = True
    t.start()


@app.get("/explicit/known", dependencies=[Depends(auth)])
def explicit_known():
    rows = db.connect().execute("SELECT track_id FROM explicit_known WHERE explicit=1").fetchall()
    return {"ids": [r["track_id"] for r in rows], "scan": EXPL_SCAN}


@app.post("/explicit/scan", dependencies=[Depends(auth)])
def explicit_scan(force: bool = False):
    import threading as _th
    if not EXPL_SCAN["running"]:
        _th.Thread(target=_scan_explicit, args=(force,), daemon=True).start()
    return EXPL_SCAN


class ExplicitMark(BaseModel):
    track_id: str
    explicit: bool = True


@app.post("/explicit/mark", dependencies=[Depends(auth)])
def explicit_mark(b: ExplicitMark):
    """You heard which copy is explicit (or clean): write the advisory mark into the file so Prex and other players know."""
    from . import advisory
    _t, _pp, path = _track_file(b.track_id)
    if not path:
        raise HTTPException(404, "the file is not visible to Prex")
    advisory.write(path, b.explicit)
    v = advisory.read(path)
    if v is None:
        raise HTTPException(500, "could not write the mark into this file type")
    conn = db.connect()
    conn.execute("INSERT OR REPLACE INTO explicit_known(track_id, explicit, checked_at) VALUES(?,?,?)", (b.track_id, int(v), now()))
    conn.commit()
    return {"ok": True, "explicit": bool(v)}


# ---- songs marked "needs explicit version" ----

def _trash_one(tid):
    """Moves one song's file to the trash folder (restorable). Returns its folder, file name and track number."""
    conn = db.connect()
    t, _pp, path = _track_file(tid)
    if not path:
        raise RuntimeError("file not found in the music mount")
    why = _tags.check_writable(path)
    if why:
        raise RuntimeError(why)
    trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
    os.makedirs(trash, exist_ok=True)
    dest = os.path.join(trash, f"{_uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
    _shutil.move(path, dest)
    conn.execute("INSERT INTO trashed_files(track_id, title, original_path, trash_path, deleted_at) VALUES(?,?,?,?,?)",
                 (tid, t.title, path, dest, now()))
    conn.execute("DELETE FROM flags WHERE track_id=?", (tid,))
    conn.commit()
    return os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]


@app.post("/explicit/plan", dependencies=[Depends(auth)])
def explicit_plan(album_id: str = ""):
    """Looks at every song marked 'needs explicit' (or just one album's) and works out what to do. Changes nothing."""
    from . import explicitfix as ef
    conn = db.connect()
    ids = [r["track_id"] for r in conn.execute("SELECT track_id FROM flags WHERE flag='explicit'")]
    if not ids:
        return {"started": False, "total": 0}

    def go():
        library = mix_job.all_tracks()
        by_id = {t["id"]: t for t in library}
        flagged = [by_id[i] for i in ids if i in by_id and (not album_id or by_id[i].get("album_id") == album_id)]
        return ef.start(flagged, library, set(ids)), len(flagged)
    started, n = _plex(go)
    return {"started": started, "total": n}


@app.get("/explicit/plan", dependencies=[Depends(auth)])
def explicit_plan_status():
    from . import explicitfix as ef
    return ef.PLAN


class ExplicitApply(BaseModel):
    track_ids: list[str]


@app.post("/explicit/apply", dependencies=[Depends(auth)])
def explicit_apply(b: ExplicitApply):
    """Does the planned fix for these songs: trash the marked file, or download the explicit one and then trash it."""
    from . import explicitfix as ef, ytm
    items = {i["track_id"]: i for i in ef.PLAN["items"]}
    trashed, queued, errors = 0, 0, []
    todo = []
    for tid in b.track_ids:
        it = items.get(tid)
        if not it or it["action"] not in ("trash", "replace"):
            continue
        try:
            if it["action"] == "trash":
                _plex(lambda tid=tid: _trash_one(tid))
                trashed += 1
            else:
                t, _pp, path = _plex(lambda tid=tid: _track_file(tid))
                if not path:
                    raise RuntimeError("file not found in the music mount")
                y = it["ytm"]

                def after(newpath, tid=tid, path=path):
                    folder, stem = _trash_one(tid)
                    ext = os.path.splitext(newpath)[1]
                    final = os.path.join(folder, stem + ext)
                    if os.path.exists(final):
                        final = os.path.join(folder, stem + " (explicit)" + ext)
                    os.replace(newpath, final)
                todo.append({"video_id": y["video_id"], "title": t.title, "artist": y["artist"] or it["artist"], "album": t.parentTitle,
                             "album_artist": t.grandparentTitle, "explicit": True, "number": plex.field(t, "index"), "year": plex.field(t, "year"), "thumb": y.get("thumb"),
                             "dest_dir": os.path.dirname(path), "after": after})
        except Exception as e:  # noqa: BLE001
            errors.append({"track_id": tid, "title": it["title"], "error": str(e)[:160]})
    if todo:
        ytm._on_idle = _rescan
        ytm.enqueue(f"Explicit versions ({len(todo)})", todo)
        queued = len(todo)
    if trashed:
        _rescan()
    return {"trashed": trashed, "queued": queued, "errors": errors}


class PullBody(BaseModel):
    name: str
    id: str | None = None


class PullGo(BaseModel):
    albums: list[str] | None = None


@app.post("/ytm/pull/prepare", dependencies=[Depends(auth)])
def ytm_pull_prepare(b: PullBody):
    """Works out everything this artist has on YouTube Music that you do not have. Downloads nothing yet."""
    from . import pull, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    started = pull.prepare(b.name, b.id if b.id and b.id != "-" else None, _library_keys())
    return {"started": started}


@app.get("/ytm/pull", dependencies=[Depends(auth)])
def ytm_pull_status():
    from . import pull
    return pull.PULL


@app.post("/ytm/pull/go", dependencies=[Depends(auth)])
def ytm_pull_go(b: PullGo):
    from . import pull, ytm
    tracks = pull.selected(b.albums)
    if not tracks:
        raise HTTPException(400, "nothing to download")
    ytm._on_idle = _rescan
    job = ytm.enqueue(f"{pull.PULL['artist']}: everything missing ({len(tracks)})", tracks)
    return {"queued": len(tracks), "job": job}


# ---------- Compare to YouTube Music (artist page) ----------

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


@app.get("/compare/settings", dependencies=[Depends(auth)])
def compare_settings_get():
    from . import compare
    return {**compare.precheck_settings(db.connect()), "status": compare.PRECHECK, "artists": compare.PRECHECK_ARTISTS}


@app.post("/compare/settings", dependencies=[Depends(auth)])
def compare_settings_set(b: CompareSettings):
    from . import compare
    if b.freq not in ("nightly", "weekly"):
        raise HTTPException(400, "freq must be nightly or weekly")
    conn = db.connect()
    db.set_setting(conn, compare.SETTING_ON, bool(b.on))
    db.set_setting(conn, compare.SETTING_FREQ, b.freq)
    return compare.precheck_settings(conn)


@app.post("/compare/search", dependencies=[Depends(auth)])
def compare_search(b: CompareSearch):
    from . import compare, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    return _ytm_call(lambda: compare.search_artists(b.q))


@app.get("/compare/{artist_id}", dependencies=[Depends(auth)])
def compare_get(artist_id: str):
    """The artist's YouTube Music releases lined up with the library. Empty until a check has run."""
    from . import compare, ytm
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


@app.get("/compare/{artist_id}/dupes", dependencies=[Depends(auth)])
def compare_dupes(artist_id: str, pick: str = ""):
    """Duplicates on this artist, with each album checked against its YouTube Music tracklist.
    pick: album_id:browse_id pairs (comma separated) to compare an album with another edition."""
    from . import checks, compare, releases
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


@app.post("/compare/not-dupes", dependencies=[Depends(auth)])
def compare_not_dupes(b: NotDupes):
    """Marks songs that share a title as different songs, so the Duplicates view stops grouping them. undo puts them back."""
    from . import compare
    conn = db.connect()
    sets = [x for x in db.get_setting(conn, compare.SETTING_NOT_DUPES, []) if set(x) != set(b.track_ids)]
    if not b.undo:
        sets.append(sorted(set(b.track_ids)))
    db.set_setting(conn, compare.SETTING_NOT_DUPES, sets)
    return {"groups": len(sets)}


@app.post("/compare/{artist_id}/check", dependencies=[Depends(auth)])
def compare_check(artist_id: str, b: CompareCheck):
    """Reads YouTube Music for this artist again, in the background. Poll GET /compare/{id} for progress."""
    from . import compare, ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    threading.Thread(target=compare.check, args=(artist_id, b.name, b.browse_id), daemon=True).start()
    return {"started": True}


@app.post("/compare/{artist_id}/download", dependencies=[Depends(auth)])
def compare_download(artist_id: str, b: CompareDownload):
    """Downloads the songs you ticked from one release. Anything you already have is still skipped."""
    from . import compare, ytm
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
    from . import compare, ytm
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


@app.on_event("startup")
async def _start_compare_precheck():
    import asyncio
    asyncio.create_task(_compare_precheck_loop())


@app.post("/ytm/open", dependencies=[Depends(auth)])
def ytm_open(b: YtmOpen):
    """What is inside an album, playlist, mix or artist."""
    from . import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    return _ytm_call(lambda: ytm.detail(b.kind, b.id, _library_keys()))


@app.post("/ytm/download", dependencies=[Depends(auth)])
def ytm_download(b: YtmDownload):
    """Queues a song, album or playlist. Anything you already have is skipped and reported."""
    from . import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    ytm._on_idle = _rescan
    tracks = _ytm_call(lambda: ytm.expand(b.kind, b.browse_id, b.playlist_id, b.model_dump()))
    todo, skipped = ytm.plan(tracks, _library_keys())
    if not todo:
        return {"queued": 0, "skipped": [{"title": t["title"], "why": w} for t, w in skipped], "job": None}
    job = ytm.enqueue(b.title, todo, skipped=len(skipped))
    return {"queued": len(todo), "skipped": [{"title": t["title"], "why": w} for t, w in skipped], "job": job}


@app.post("/ytm/tracks", dependencies=[Depends(auth)])
def ytm_tracks(b: YtmDownload):
    """The songs behind a card, so an album or playlist can be listened to."""
    from . import ytm
    if not ytm.connected():
        raise HTTPException(400, "connect YouTube Music first")
    t = _ytm_call(lambda: ytm.expand(b.kind, b.browse_id, b.playlist_id, b.model_dump()))
    return [{k: x.get(k) for k in ("video_id", "title", "artist", "album", "thumb")} for x in t]


@app.get("/ytm/play/{video_id}", dependencies=[Depends(auth_or_query)])
def ytm_play(video_id: str, request: Request):
    """Listen to a YouTube Music song without saving it. Relayed through this server so it works from any device."""
    import requests as _requests
    from starlette.background import BackgroundTask
    from starlette.responses import StreamingResponse
    from . import ytm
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


@app.get("/ytm/history", dependencies=[Depends(auth)])
def ytm_history(limit: int = 1000):
    rows = db.connect().execute("SELECT * FROM ytm_history ORDER BY id DESC LIMIT ?", (min(max(limit, 1), 5000),)).fetchall()
    return [dict(r) for r in rows]


@app.get("/ytm/jobs", dependencies=[Depends(auth)])
def ytm_jobs():
    from . import ytm
    return list(reversed(ytm.JOBS))


@app.get("/health")
def health():
    return {"ok": True}


class SeekEvent(BaseModel):
    track_id: str
    from_s: float
    to_s: float


@app.post("/events/seek", dependencies=[Depends(auth)])
def log_seek(e: SeekEvent):
    """You jumped inside a song. Repeated jumps over the same stretch become cut suggestions in the trim tool."""
    conn = db.connect()
    conn.execute("INSERT INTO seek_events(track_id, from_s, to_s, at) VALUES(?,?,?,?)", (e.track_id, e.from_s, e.to_s, now()))
    conn.commit()
    return {"ok": True}


@app.post("/events/play", dependencies=[Depends(auth)])
def log_play(e: PlayEvent):
    conn = db.connect()
    if e.end_reason == "error":
        grade = None  # errors are logged, never graded as skips
    else:
        outro = conn.execute("SELECT outro_s FROM outro_points WHERE track_id=?", (e.track_id,)).fetchone()
        grade = grade_play(e.listened_s, e.length_s, e.end_reason == "finished",
                           outro["outro_s"] if outro else None).value
    conn.execute(
        "INSERT OR IGNORE INTO plays(client_id, track_id, album_id, artist_id, started_at, listened_s, "
        "length_s, end_reason, context, source, grade) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (e.client_id, e.track_id, e.album_id, e.artist_id, e.started_at, e.listened_s,
         e.length_s, e.end_reason, e.context, e.source, grade),
    )
    conn.commit()
    _relearn_outro(conn, e.track_id, e.length_s)
    return {"grade": grade}


def _relearn_outro(conn, track_id, length_s):
    rows = conn.execute(
        "SELECT listened_s, end_reason FROM plays WHERE track_id=? AND end_reason IN ('finished','skipped') "
        "ORDER BY started_at DESC LIMIT 10", (track_id,)).fetchall()
    skips = [r["listened_s"] for r in rows if r["end_reason"] == "skipped"]
    outro = learn_outro(skips, len(rows), length_s)
    if outro is None:
        conn.execute("DELETE FROM outro_points WHERE track_id=?", (track_id,))
    else:
        conn.execute("INSERT INTO outro_points(track_id, outro_s) VALUES(?,?) "
                     "ON CONFLICT(track_id) DO UPDATE SET outro_s=excluded.outro_s", (track_id, outro))
    conn.commit()


@app.put("/feedback/{track_id}", dependencies=[Depends(auth)])
def set_feedback(track_id: str, f: Feedback):
    conn = db.connect()
    conn.execute(
        "INSERT INTO feedback(track_id, really_like, never_play, updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(track_id) DO UPDATE SET really_like=excluded.really_like, "
        "never_play=excluded.never_play, updated_at=excluded.updated_at",
        (track_id, int(f.really_like), int(f.never_play), now()))
    conn.commit()
    return {"ok": True}


def _emojis(conn) -> dict:
    saved = db.get_setting(conn, "emojis", {})
    return {t.value: saved.get(t.value, DEFAULT_EMOJIS[t]) for t in Tier}


@app.get("/rank/{track_id}", dependencies=[Depends(auth)])
def track_rank(track_id: str):
    conn = db.connect()
    history = _track_history(conn, track_id)
    tier = rank(history)
    return {"tier": tier.value, "emoji": _emojis(conn)[tier.value], "plays": _shown_plays(history.grades, tier)}


def _track_history(conn, track_id) -> TrackHistory:
    from . import plexhistory
    grades = [Grade(r["grade"]) for r in conn.execute(
        "SELECT grade FROM plays WHERE track_id=? AND grade IS NOT NULL", (track_id,))]
    fb = conn.execute("SELECT * FROM feedback WHERE track_id=?", (track_id,)).fetchone()
    old = conn.execute("SELECT plays, rating FROM plex_history WHERE track_id=?", (track_id,)).fetchone()
    return TrackHistory(grades, bool(fb and fb["really_like"]), bool(fb and fb["never_play"]),
                        plexhistory.credit(old["plays"]) if old else 0,
                        bool(old and (old["rating"] or 0) >= plexhistory.STAR_RATING))


def _shown_plays(grades, tier) -> int:
    """The apps only draw an emoji when plays > 0, so a rank that comes from the Plex import counts as 1."""
    return len(grades) or int(tier != Tier.NEUTRAL)


@app.get("/settings/emojis", dependencies=[Depends(auth)])
def get_emojis():
    return _emojis(db.connect())


@app.put("/settings/emojis", dependencies=[Depends(auth)])
def put_emojis(e: Emojis):
    conn = db.connect()
    db.set_setting(conn, "emojis", e.model_dump())
    return e


@app.delete("/settings/emojis", dependencies=[Depends(auth)])
def reset_emojis():
    conn = db.connect()
    db.set_setting(conn, "emojis", {})
    return _emojis(conn)


@app.get("/settings/releases", dependencies=[Depends(auth)])
def get_release_rules():
    return releases.get(db.connect())


@app.put("/settings/releases", dependencies=[Depends(auth)])
def put_release_rules(r: ReleaseRules):
    return releases.save(db.connect(), r.single_max, r.ep_max, r.ep_title)


# ---- Plex library (read-only) ----

def _plex(fn):
    try:
        return fn()
    except plex.PlexNotConfigured as ex:
        raise HTTPException(status_code=503, detail=str(ex))
    except HTTPException:
        raise
    except Exception as ex:  # unreachable server, bad token, etc.
        raise HTTPException(status_code=502, detail=f"Plex error: {type(ex).__name__}")


@app.get("/plex/status", dependencies=[Depends(auth_or_query)])
def plex_status():
    def go():
        sec = plex.music()
        return {"connected": True, "server": plex.server().friendlyName,
                "library": sec.title, "artists": sec.totalViewSize(libtype="artist"),
                "albums": sec.totalViewSize(libtype="album"),
                "tracks": sec.totalViewSize(libtype="track")}
    return _plex(go)


@app.get("/library/artists", dependencies=[Depends(auth)])
def list_artists(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("artist", offset, limit))


@app.get("/library/albums", dependencies=[Depends(auth)])
def list_albums(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("album", offset, limit))


@app.get("/library/tracks", dependencies=[Depends(auth)])
def list_tracks(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("track", offset, limit))


@app.get("/library/random", dependencies=[Depends(auth)])
def random_tracks(limit: int = 300):
    """A random slice of the whole library, for the Shuffle library tile.

    KEEP THIS PURELY RANDOM (the user's rule): no ranking, no skip history, no never-play filter, no "heard today".
    Hearing songs Plex would never pick is the point of this button."""
    limit = max(1, min(limit, 1000))
    def go():
        try:
            tracks = plex.music().searchTracks(sort="random", maxresults=limit)
        except Exception:
            import random as _random
            tracks = plex.music().searchTracks()
            _random.shuffle(tracks)
            tracks = tracks[:limit]
        return [plex.track_dict(t) for t in tracks]
    return _plex(go)


# ---- credits: features and shared albums ----

from . import credits as _credits  # noqa: E402


def _credit_artists():
    return [{"id": str(a.ratingKey), "name": a.title} for a in plex.music().searchArtists()]


def _credit_tracks():
    offset, size = 0, 1000
    while True:
        page = plex.music().search(libtype="track", sort="titleSort", container_start=offset,
                                   container_size=size, maxresults=size)
        for t in page:
            d = plex.track_dict(t)
            yield {"id": d["id"], "title": d["title"], "artist": d.get("track_artist") or d["artist"],
                   "album_artist": d["artist"], "artist_id": d["artist_id"], "album_id": d["album_id"],
                   "album": d["album"], "year": plex.field(t, "parentYear"), "album_thumb": plex.field(t, "parentThumb"),
                   "dict": d}
        if len(page) < size:
            return
        offset += size


def _start_credits(force=False):
    _credits.start(_credit_artists, _credit_tracks, force=force)


@app.on_event("startup")
def _warm_startup():
    """Read the whole song list once at start, so the first radio, mix or Forgotten favorites does not wait on Plex."""
    mix_job.warm_library()


@app.on_event("startup")
def _credits_startup():
    try:
        _start_credits()
    except Exception:
        pass


class CreditOverride(BaseModel):
    kind: str          # "song" or "album"
    item_id: str
    artist_id: str
    action: str        # "add", "remove" or "clear" (back to what the automatic index says)


@app.post("/credits/override", dependencies=[Depends(auth)])
def credits_override(b: CreditOverride):
    """Fix the features and shared albums by hand: show a song or album under another artist, or hide it from one."""
    if b.kind not in ("song", "album") or b.action not in ("add", "remove", "clear"):
        raise HTTPException(400, "kind must be song or album; action add, remove or clear")
    conn = db.connect()
    if b.action == "clear":
        conn.execute("DELETE FROM credit_overrides WHERE kind=? AND item_id=? AND artist_id=?", (b.kind, b.item_id, b.artist_id))
    else:
        conn.execute("INSERT INTO credit_overrides(kind,item_id,artist_id,action,created_at) VALUES(?,?,?,?,?) "
                     "ON CONFLICT(kind,item_id,artist_id) DO UPDATE SET action=excluded.action, created_at=excluded.created_at",
                     (b.kind, b.item_id, b.artist_id, b.action, now()))
    conn.commit()
    return {"ok": True}


@app.get("/credits/artist/{artist_id}", dependencies=[Depends(auth)])
def credits_for_artist(artist_id: str):
    """Songs this artist is a guest or collaborator on (filed under someone else), and shared albums.
    The automatic index is adjusted by the hand-made overrides."""
    _start_credits()
    s = _credits.state
    features = list(s["features"].get(artist_id, []))
    shared = list(s["shared"].get(artist_id, []))
    rows = db.connect().execute("SELECT kind, item_id, action FROM credit_overrides WHERE artist_id=?", (artist_id,)).fetchall()
    hide_songs = {r["item_id"] for r in rows if r["kind"] == "song" and r["action"] == "remove"}
    hide_albums = {r["item_id"] for r in rows if r["kind"] == "album" and r["action"] == "remove"}
    features = [t for t in features if t["id"] not in hide_songs]
    shared = [a for a in shared if a["id"] not in hide_albums]
    have_t, have_a = {t["id"] for t in features}, {a["id"] for a in shared}
    for r in rows:
        if r["action"] != "add":
            continue
        try:
            if r["kind"] == "song" and r["item_id"] not in have_t:
                t = plex.track_dict(plex.server().fetchItem(int(r["item_id"])))
                if t["artist_id"] != artist_id:
                    features.append(t)
            elif r["kind"] == "album" and r["item_id"] not in have_a:
                a = plex.album_dict(plex.server().fetchItem(int(r["item_id"])))
                if a["artist_id"] != artist_id:
                    shared.append(a)
        except Exception:  # noqa: BLE001  (the song or album is gone)
            pass
    return {"ready": s["ready"], "building": s["building"], "error": s["error"],
            "features": features, "shared_albums": shared}


@app.post("/credits/rebuild", dependencies=[Depends(auth)])
def credits_rebuild():
    _start_credits(force=True)
    return {"started": True}


@app.get("/library/letters", dependencies=[Depends(auth)])
def library_letters(kind: str = "track"):
    """Where each starting letter begins in the sorted list: [{letter, count, offset}]. Used by the A-Z rail."""
    types = {"artist": 8, "album": 9, "track": 10}
    if kind not in types:
        raise HTTPException(400, "kind must be artist, album or track")
    def go():
        sec = plex.music()
        root = plex.server().query(f"/library/sections/{sec.key}/firstCharacter?type={types[kind]}")
        out, total = [], 0
        for d in root:
            n = int(d.attrib.get("size", 0))
            out.append({"letter": (d.attrib.get("title") or d.attrib.get("key") or "#").upper(), "count": n, "offset": total})
            total += n
        return out
    return _plex(lambda: plex.cached(("letters", kind), go, 3600))


@app.get("/library/artists/{artist_id}/albums", dependencies=[Depends(auth)])
def artist_albums(artist_id: str):
    albums = _plex(lambda: [plex.album_dict(a) for a in plex.server().fetchItem(int(artist_id)).albums()])
    return plex.in_release_order(albums)


@app.get("/library/albums/{album_id}/tracks", dependencies=[Depends(auth)])
def album_tracks(album_id: str):
    return _plex(lambda: [plex.track_dict(t) for t in plex.server().fetchItem(int(album_id)).tracks()])


@app.get("/library/tracks/{track_id}/stream", dependencies=[Depends(auth)])
def track_stream(track_id: str):
    return _plex(lambda: {"url": plex.stream_url(track_id)})


# ---- Library cleanup (detection only; no writes yet) ----

@app.get("/cleanup/suspicious-artists", dependencies=[Depends(auth_or_query)])
def suspicious_artists():
    """Artists that look like messy tags, with a guess at the right artist and album.

    Artists the user marked as real (see /cleanup/keep) are left out.
    """
    kept = {r["name"] for r in db.connect().execute("SELECT name FROM keep_artists")}

    def go():
        found, offset = [], 0
        while True:
            page = plex.page_raw("artist", offset, 200)
            for a in page:
                if a.title.strip().lower() in kept:
                    continue
                count = plex.field(a, "leafCount", 0)
                if not cleanup.name_reasons(a.title) and count != 1:
                    continue
                tracks = a.tracks()
                titles = [t.title for t in tracks]
                reasons = cleanup.is_suspicious(a.title, len(tracks), titles)
                if not reasons:
                    continue
                items = []
                for t in tracks[:20]:
                    path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
                    g_artist, g_album = cleanup.guess_from_path(path) if path else (None, None)
                    items.append({"track_id": str(t.ratingKey), "title": t.title, "file": path,
                                  "suggested_artist": g_artist, "suggested_album": g_album})
                found.append({"artist_id": str(a.ratingKey), "name": a.title, "reasons": reasons,
                              "tracks": items})
            if len(page) < 200:
                break
            offset += 200
        strong = [f for f in found if f["reasons"] != ["only one track"]]
        return {"suspicious": len(found), "strong": len(strong), "artists": found}
    return _plex(go)


class KeepArtist(BaseModel):
    name: str


@app.post("/cleanup/keep", dependencies=[Depends(auth)])
def keep_artist(k: KeepArtist):
    """This artist is real (for example '65' or '50 Cent'). Stop flagging it."""
    conn = db.connect()
    conn.execute("INSERT OR IGNORE INTO keep_artists(name, kept_at) VALUES(?,?)",
                 (k.name.strip().lower(), now()))
    conn.commit()
    return {"kept": k.name}


@app.get("/cleanup/keep", dependencies=[Depends(auth_or_query)])
def list_kept():
    return [r["name"] for r in db.connect().execute("SELECT name FROM keep_artists ORDER BY name")]


@app.delete("/cleanup/keep/{name}", dependencies=[Depends(auth)])
def unkeep_artist(name: str):
    conn = db.connect()
    conn.execute("DELETE FROM keep_artists WHERE name=?", (name.strip().lower(),))
    conn.commit()
    return {"removed": name}


# ---- More library endpoints for the app ----

@app.get("/library/playlists", dependencies=[Depends(auth)])
def list_playlists():
    return _plex(plex.playlists)


@app.get("/library/playlists/{playlist_id}/tracks", dependencies=[Depends(auth)])
def playlist_tracks(playlist_id: str):
    return _plex(lambda: plex.playlist_tracks(playlist_id))


@app.get("/library/recent-albums", dependencies=[Depends(auth)])
def recent_albums():
    return _plex(plex.recent_albums)


@app.get("/library/search", dependencies=[Depends(auth)])
def library_search(q: str):
    return _plex(lambda: plex.search(q))


@app.get("/stream/{track_id}", dependencies=[Depends(auth_or_query)])
def stream(track_id: str):
    """Redirect to the Plex stream. Lets the player use a plain address with ?key=."""
    url = _plex(lambda: plex.stream_url(track_id))
    return RedirectResponse(url, status_code=307)


@app.get("/play/{track_id}", dependencies=[Depends(auth_or_query)])
def play_proxy(track_id: str, request: Request):
    """The song itself, relayed through this server (with Range support so seeking works).
    The web app uses this so the computer only has to reach Prex, never Plex directly."""
    import requests as _requests
    from starlette.background import BackgroundTask
    from starlette.responses import StreamingResponse
    url = _plex(lambda: plex.stream_url(track_id))
    fwd = {"Range": request.headers["range"]} if request.headers.get("range") else {}
    try:
        r = _requests.get(url, headers=fwd, stream=True, timeout=(5, 60))
    except Exception as e:
        raise HTTPException(502, f"could not reach Plex: {e}")
    if r.status_code >= 400:
        r.close()
        raise HTTPException(502, f"Plex answered {r.status_code}")
    headers = {k: r.headers[k] for k in ("Content-Type", "Content-Length", "Content-Range") if k in r.headers}
    headers["Accept-Ranges"] = "bytes"
    headers["Content-Encoding"] = "identity"  # keep the gzip middleware away from audio
    return StreamingResponse(r.iter_content(65536), status_code=r.status_code, headers=headers,
                             background=BackgroundTask(r.close))


@app.get("/art", dependencies=[Depends(auth_or_query)])
def art(path: str, size: int = 300):
    data, media_type = _plex(lambda: plex.art_bytes(path, min(max(size, 32), 1200)))
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "max-age=86400"})


class RankBatch(BaseModel):
    ids: list[str]


@app.post("/rank/batch", dependencies=[Depends(auth)])
def rank_batch(b: RankBatch):
    conn = db.connect()
    emojis = _emojis(conn)
    out = {}
    for tid in b.ids[:500]:
        history = _track_history(conn, tid)
        tier = rank(history)
        manual = "never" if history.never_play else ("like" if history.really_like else None)
        out[tid] = {"tier": tier.value, "emoji": emojis[tier.value],
                    "plays": _shown_plays(history.grades, tier), "manual": manual}
    return out


class GroupRankBatch(BaseModel):
    kind: str  # "album" or "artist"
    ids: list[str]


@app.post("/rank/groups", dependencies=[Depends(auth)])
def rank_groups(b: GroupRankBatch):
    """The emoji ranking for albums or artists, worked out from the combined history of their songs."""
    if b.kind not in ("album", "artist"):
        raise HTTPException(400, "kind must be album or artist")
    col = "album_id" if b.kind == "album" else "artist_id"
    conn = db.connect()
    emojis = _emojis(conn)
    out = {}
    explicit = _explicit_by_group(conn, col)
    from . import plexhistory
    for gid in b.ids[:500]:
        songs = {}
        for r in conn.execute(f"SELECT track_id, grade FROM plays WHERE {col}=? AND grade IS NOT NULL", (gid,)):
            songs.setdefault(r["track_id"], TrackHistory([])).grades.append(Grade(r["grade"]))
        for r in conn.execute(f"SELECT track_id, plays FROM plex_history WHERE {col}=?", (gid,)):
            songs.setdefault(r["track_id"], TrackHistory([])).imported = plexhistory.credit(r["plays"])
        grades = [g for h in songs.values() for g in h.grades]
        tier = rank_group(list(songs.values()))
        out[gid] = {"tier": tier.value, "emoji": emojis[tier.value], "plays": _shown_plays(grades, tier), "manual": None,
                    "explicit": explicit.get(gid, 0)}
    return out


def _explicit_by_group(conn, col):
    """How many songs flagged 'needs explicit version' each album (or artist) has, so the lists can mark it.

    Where each flagged song sits comes from Prex's own tables first. Only songs missing there use the whole-library
    list, and only if it is already loaded; otherwise it is loaded in the background for next time, so the album
    and artist lists never wait on reading all of Plex."""
    ids = {r["track_id"] for r in conn.execute("SELECT track_id FROM flags WHERE flag='explicit'")}
    if not ids:
        return {}
    key = "album_id" if col == "album_id" else "artist_id"
    where = {}
    marks = ",".join("?" * len(ids))
    for tbl in ("check_tracks", "plex_history", "plays"):
        try:
            for r in conn.execute(f"SELECT track_id, {key} AS g FROM {tbl} WHERE track_id IN ({marks})", list(ids)):
                if r["g"] and r["track_id"] not in where:
                    where[r["track_id"]] = r["g"]
        except Exception:  # noqa: BLE001  (table not there yet)
            pass
    missing = ids - set(where)
    if missing:
        if mix_job.library_loaded():
            for t in mix_job.all_tracks():
                if t["id"] in missing and t.get(key):
                    where[t["id"]] = t[key]
        else:
            mix_job.warm_library()
    out = {}
    for g in where.values():
        out[g] = out.get(g, 0) + 1
    return out


# ---- Library cleanup step 1: tag editing with approval and undo ----

import json as _json
import uuid as _uuid
from . import tags as _tags


class TagChange(BaseModel):
    track_id: str
    artist: str | None = None
    albumartist: str | None = None
    album: str | None = None
    title: str | None = None
    tracknumber: int | None = None
    discnumber: int | None = None

    def wanted(self):
        d = {"artist": self.artist, "albumartist": self.albumartist, "album": self.album,
             "title": self.title, "tracknumber": self.tracknumber, "discnumber": self.discnumber}
        return {k: v for k, v in d.items() if v not in (None, "")}


class ApplyBody(BaseModel):
    changes: list[TagChange]
    confirm_backup: bool = False


def _track_file(track_id: str):
    t = plex.server().fetchItem(int(track_id))
    plex_path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
    return t, plex_path, _tags.resolve_path(plex_path)


def _plan(change: TagChange):
    """What would happen to one file. Reads the file but never writes it."""
    t, plex_path, path = _track_file(change.track_id)
    row = {"track_id": change.track_id, "plex_title": t.title, "path": plex_path, "status": "ok",
           "before": {}, "after": {}}
    if not path:
        row["status"] = "file not found in the music mount"
        return row, None
    why = _tags.check_writable(path)
    if why:
        row["status"] = why
        return row, path
    try:
        before = _tags.read_tags(path)
    except Exception as e:
        row["status"] = f"cannot read tags: {e}"
        return row, path
    want = change.wanted()
    def same(k, v):
        cur = str(before.get(k) or "")
        if k in ("tracknumber", "discnumber"):
            cur = cur.split("/")[0].strip()
        return cur == str(v)
    after = {k: v for k, v in want.items() if not same(k, v)}
    row["before"] = {k: before.get(k) for k in after}
    row["after"] = after
    if not after:
        row["status"] = "no change"
    return row, path


@app.get("/tags/track/{track_id}", dependencies=[Depends(auth)])
def track_tags(track_id: str):
    def go():
        t, plex_path, path = _track_file(track_id)
        out = {"track_id": track_id, "path": plex_path, "found": bool(path), "tags": {}, "writable": False,
               "suggested": {}}
        if path:
            out["tags"] = _tags.read_tags(path)
            out["writable"] = _tags.check_writable(path) is None
            out["suggested"] = _tags.suggest(plex_path, out["tags"])
        return out
    return _plex(go)


@app.get("/cleanup/artist/{artist_id}/suggest", dependencies=[Depends(auth)])
def artist_suggest(artist_id: str):
    """Every track of this artist with its current file tags and a suggested fix."""
    def go():
        rows = []
        for t in plex.server().fetchItem(int(artist_id)).tracks():
            plex_path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
            path = _tags.resolve_path(plex_path)
            cur = _tags.read_tags(path) if path else {}
            rows.append({"track_id": str(t.ratingKey), "plex_title": t.title, "path": plex_path,
                         "found": bool(path), "writable": bool(path) and _tags.check_writable(path) is None,
                         "current": cur, "suggested": _tags.suggest(plex_path, cur) if path else {}})
        return rows
    return _plex(go)


# ---- AI help for messy tags (suggestions only; the Fix tags screen saves nothing until you press Save) ----

@app.post("/cleanup/artist/{artist_id}/ai", dependencies=[Depends(auth)])
def artist_ai_start(artist_id: str):
    from . import tagai, staged, llmcfg
    base, key, model = llmcfg.effective(db.connect())
    if not base or not model:
        raise HTTPException(400, "set up the AI model in Settings > AI model first")

    def go():
        songs = []
        for t in plex.server().fetchItem(int(artist_id)).tracks()[:200]:
            plex_path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
            path = _tags.resolve_path(plex_path)
            cur = _tags.read_tags(path) if path else {}
            g_artist, g_album = cleanup.guess_from_path(plex_path) if plex_path else (None, None)
            g_title, g_num = _tags.parse_filename(plex_path) if plex_path else (None, None)
            songs.append({"id": str(t.ratingKey), "path": plex_path, "current": cur,
                          "guess": {k: v for k, v in {"artist": g_artist, "album": g_album, "title": g_title, "track": g_num}.items() if v}})
        return songs
    songs = _plex(go)
    msgs = lambda text: [{"role": "system", "content": tagai.SYSTEM + (" /no_think" if staged._nothink(model) else "")},
                         {"role": "user", "content": text}]
    ask = lambda text: staged._ask(base, key, model, msgs(text), timeout=600, max_tokens=staged.REPLY_TOKENS)
    return {"started": tagai.start("artist:" + artist_id, songs, ask), "total": len(songs)}


@app.get("/cleanup/artist/{artist_id}/ai", dependencies=[Depends(auth)])
def artist_ai_status(artist_id: str):
    from . import tagai
    return tagai.status("artist:" + artist_id)


@app.post("/tags/preview", dependencies=[Depends(auth)])
def tags_preview(b: ApplyBody):
    return _plex(lambda: [_plan(c)[0] for c in b.changes[:500]])


@app.post("/tags/apply", dependencies=[Depends(auth)])
def tags_apply(b: ApplyBody):
    """Write the approved tag changes. The originals are logged first so the batch can be undone."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if len(b.changes) > 500:
        raise HTTPException(400, "at most 500 files per batch")

    def go():
        conn = db.connect()
        batch = _uuid.uuid4().hex[:12]
        written, skipped, errors = 0, 0, []
        for c in b.changes:
            row, path = _plan(c)
            if row["status"] != "ok":
                skipped += 1
                if row["status"] != "no change":
                    errors.append({"track_id": c.track_id, "error": row["status"]})
                continue
            conn.execute(
                "INSERT INTO tag_changes(batch_id, track_id, path, before, after, applied_at) VALUES(?,?,?,?,?,?)",
                (batch, c.track_id, path, _json.dumps(row["before"]), _json.dumps(row["after"]), now()))
            conn.commit()
            try:
                _tags.write_tags(path, row["after"])
                written += 1
            except Exception as e:
                errors.append({"track_id": c.track_id, "error": str(e)})
                _tags.write_tags(path, row["before"])  # put back whatever was partly written
                conn.execute("DELETE FROM tag_changes WHERE batch_id=? AND track_id=?", (batch, c.track_id))
                conn.commit()
        rescan = _rescan()
        return {"batch_id": batch, "written": written, "skipped": skipped, "errors": errors, "rescan": rescan}
    return _plex(go)


def _rescan():
    """Ask Plex to re-read the music library so the new tags show up."""
    try:
        plex.music().update()
        plex._cache.clear()
        import threading as _th
        t = _th.Timer(240, _scan_explicit)      # pick up new files once Plex has read them
        t.daemon = True
        t.start()
        return "started"
    except Exception as e:
        return f"could not start: {e}"


@app.get("/tags/log", dependencies=[Depends(auth)])
def tags_log():
    rows = db.connect().execute(
        "SELECT batch_id, MIN(applied_at) AS at, COUNT(*) AS files, "
        "SUM(CASE WHEN undone_at IS NULL THEN 0 ELSE 1 END) AS undone "
        "FROM tag_changes GROUP BY batch_id ORDER BY at DESC LIMIT 50").fetchall()
    return [{"batch_id": r["batch_id"], "at": r["at"], "files": r["files"],
             "undone": r["undone"] == r["files"]} for r in rows]


@app.post("/tags/undo/{batch_id}", dependencies=[Depends(auth)])
def tags_undo(batch_id: str):
    """Put the original tags back for every file in this batch."""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM tag_changes WHERE batch_id=? AND undone_at IS NULL ORDER BY id DESC",
                        (batch_id,)).fetchall()
    if not rows:
        raise HTTPException(404, "nothing to undo for that batch")
    restored, errors = 0, []
    for r in rows:
        try:
            _tags.write_tags(r["path"], _json.loads(r["before"]))
            conn.execute("UPDATE tag_changes SET undone_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            restored += 1
        except Exception as e:
            errors.append({"track_id": r["track_id"], "error": str(e)})
    return {"restored": restored, "errors": errors, "rescan": _rescan()}


@app.post("/plex/rescan", dependencies=[Depends(auth)])
def plex_rescan():
    return {"rescan": _rescan()}


# ---- Delete files from the cleanup (moved to a trash folder first, so it can be undone) ----

import shutil as _shutil


class DeleteBody(BaseModel):
    track_ids: list[str]
    confirm: bool = False


@app.post("/files/delete", dependencies=[Depends(auth)])
def files_delete(b: DeleteBody):
    """Move these songs' files into a hidden trash folder inside the music mount.

    Nothing is erased here. Restore puts a file back; Empty trash erases for good.
    """
    if not b.confirm:
        raise HTTPException(400, "confirm the delete")
    if len(b.track_ids) > 200:
        raise HTTPException(400, "at most 200 files at a time")

    def go():
        conn = db.connect()
        trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
        moved, errors = 0, []
        for tid in b.track_ids:
            try:
                t, plex_path, path = _track_file(tid)
                if not path:
                    errors.append({"track_id": tid, "error": "file not found in the music mount"})
                    continue
                why = _tags.check_writable(path)
                if why:
                    errors.append({"track_id": tid, "error": why})
                    continue
                os.makedirs(trash, exist_ok=True)
                dest = os.path.join(trash, f"{_uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
                _shutil.move(path, dest)
                conn.execute(
                    "INSERT INTO trashed_files(track_id, title, original_path, trash_path, deleted_at) VALUES(?,?,?,?,?)",
                    (tid, t.title, path, dest, now()))
                conn.execute("DELETE FROM flags WHERE track_id=?", (tid,))  # a deleted song needs no flag
                # and it drops out of the cleanup lists straight away, without waiting for the next checks scan
                conn.execute("DELETE FROM check_tracks WHERE track_id=?", (tid,))
                conn.execute("DELETE FROM check_files WHERE track_id=?", (tid,))
                conn.commit()
                moved += 1
            except Exception as e:
                errors.append({"track_id": tid, "error": str(e)})
        return {"moved": moved, "errors": errors, "rescan": _rescan() if moved else "not needed"}
    return _plex(go)


@app.get("/files/trash", dependencies=[Depends(auth)])
def files_trash():
    rows = db.connect().execute(
        "SELECT id, title, original_path, deleted_at FROM trashed_files "
        "WHERE restored_at IS NULL AND purged_at IS NULL ORDER BY id DESC LIMIT 500").fetchall()
    return [dict(r) for r in rows]


@app.post("/files/restore/{trash_id}", dependencies=[Depends(auth)])
def files_restore(trash_id: int):
    conn = db.connect()
    r = conn.execute("SELECT * FROM trashed_files WHERE id=? AND restored_at IS NULL AND purged_at IS NULL",
                     (trash_id,)).fetchone()
    if not r:
        raise HTTPException(404, "not in the trash")
    if os.path.exists(r["original_path"]):
        raise HTTPException(409, "a file already exists at the original location")
    os.makedirs(os.path.dirname(r["original_path"]), exist_ok=True)
    _shutil.move(r["trash_path"], r["original_path"])
    conn.execute("UPDATE trashed_files SET restored_at=? WHERE id=?", (now(), trash_id))
    conn.commit()
    return {"restored": r["original_path"], "rescan": _rescan()}


@app.post("/files/trash/empty", dependencies=[Depends(auth)])
def files_empty_trash(b: DeleteBody):
    """Erase everything in the trash for good. Cannot be undone."""
    if not b.confirm:
        raise HTTPException(400, "confirm the permanent delete")
    conn = db.connect()
    n = 0
    for r in conn.execute("SELECT * FROM trashed_files WHERE restored_at IS NULL AND purged_at IS NULL").fetchall():
        try:
            if os.path.exists(r["trash_path"]):
                os.remove(r["trash_path"])
            conn.execute("UPDATE trashed_files SET purged_at=? WHERE id=?", (now(), r["id"]))
            n += 1
        except Exception:
            pass
    conn.commit()
    return {"erased": n}


@app.get("/waveform/{track_id}", dependencies=[Depends(auth)])
def waveform(track_id: str, points: int = 120):
    """Waveform points (0..1) for the seek bar. Empty list if Plex has not analysed the track."""
    def go():
        try:
            return {"points": plex.waveform(track_id, min(max(points, 20), 600))}
        except Exception:
            return {"points": []}
    return _plex(go)


# ---- Daily Mix ----

@app.on_event("startup")
async def _start_mix_scheduler():
    import asyncio
    asyncio.create_task(mix_job.scheduler())


class MixSettings(BaseModel):
    style: str | None = None
    length: int | None = None
    model: str | None = None
    base_url: str | None = None      # model server address (saved in the app, overrides .env)
    api_key: str | None = None       # None = leave alone, "" = no key, otherwise the new key (write-only)
    reset: list[str] = []            # any of base_url, api_key, model: go back to the Dockge .env default


class LlmTest(BaseModel):
    base_url: str | None = None      # anything left out is taken from the saved settings
    api_key: str | None = None
    model: str | None = None


@app.get("/mix/settings", dependencies=[Depends(auth)])
def mix_settings():
    from . import llmcfg
    conn = db.connect()
    base, key, model = mix_job.llm_config(conn)
    out = mix_job.settings(conn)
    models = llmcfg.list_models(base, key) if base else None
    out.update(llmcfg.describe(conn))      # never contains the key itself
    out.update({"endpoint": base, "endpoint_reachable": models is not None, "models": models or []})
    return out


@app.put("/mix/settings", dependencies=[Depends(auth)])
def put_mix_settings(s: MixSettings):
    from . import llmcfg
    conn = db.connect()
    if s.style is not None:
        if s.style not in ("familiar", "balanced", "exploratory"):
            raise HTTPException(400, "style must be familiar, balanced or exploratory")
        db.set_setting(conn, "mix_style", s.style)
    if s.length is not None:
        db.set_setting(conn, "mix_length", str(min(max(s.length, 10), 200)))
    try:
        llmcfg.save(conn, base_url=s.base_url, api_key=s.api_key, model=s.model, reset=s.reset)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out = mix_job.settings(conn)
    out.update(llmcfg.describe(conn))
    return out


@app.post("/mix/settings/test", dependencies=[Depends(auth)])
def test_mix_model(t: LlmTest):
    """Test connection with the values typed on the Settings page (before they are saved)."""
    from . import llmcfg
    conn = db.connect()
    base, key, model = mix_job.llm_config(conn)
    if t.base_url is not None and t.base_url.strip():
        try:
            base = llmcfg.clean_base(t.base_url)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if t.api_key is not None:
        key = t.api_key.strip()
    if t.model is not None and t.model.strip():
        model = t.model.strip()
    out = llmcfg.check(base, key, model)
    out.update(base_url=base, model=model)
    return out


@app.post("/mix/settings/models", dependencies=[Depends(auth)])
def mix_settings_models(t: LlmTest):
    """Get models: ask the server typed on the Settings page which models it has. Works with a wrong or empty model name."""
    from . import llmcfg
    conn = db.connect()
    base, key, _model = mix_job.llm_config(conn)
    if t.base_url is not None and t.base_url.strip():
        try:
            base = llmcfg.clean_base(t.base_url)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if t.api_key is not None:
        key = t.api_key.strip()
    out = llmcfg.get_models(base, key)
    out["base_url"] = base
    return out


@app.get("/mix/activity", dependencies=[Depends(auth)])
def mix_activity():
    """Live tokens and tokens per second while the model works, plus the last finished run."""
    from . import activity
    return activity.snapshot()


@app.get("/mix/latest", dependencies=[Depends(auth_or_query)])
def mix_latest():
    conn = db.connect()
    m, heard = mix_job.unheard_first(mix_job.latest(conn), mix_job.heard_today(conn))
    return {"generating": mix_job.state["generating"], "stage": mix_job.state.get("stage", ""), "error": mix_job.state["last_error"], "mix": m, "heard_today": heard,
            "last_run": db.get_setting(conn, "mix_last_run")}


@app.post("/mix/generate", dependencies=[Depends(auth)])
def mix_generate():
    """Make a mix now (the nightly job does this by itself). Runs in the background."""
    return {"started": mix_job.start_background()}


# ---- playlists saved for the day ----

class DayBody(BaseModel):
    title: str
    tracks: list[dict]


@app.get("/playlists/day", dependencies=[Depends(auth)])
def day_playlists():
    """Today's "saved for the day" playlists. The day ends at midnight, server time."""
    from . import daylist
    return daylist.today(db.connect(), mix_job.now_local().date().isoformat())


@app.post("/playlists/day", dependencies=[Depends(auth)])
def day_playlist_save(b: DayBody):
    from . import daylist
    if not b.title.strip() or not b.tracks or any(not t.get("id") or not t.get("title") for t in b.tracks):
        raise HTTPException(400, "a playlist needs a title and songs")
    daylist.add(db.connect(), mix_job.now_local().date().isoformat(), b.title.strip(), b.tracks)
    return {"ok": True}


# ---- AI playlist from a typed request ----

class PromptBody(BaseModel):
    prompt: str
    length: int = 40
    variety: int = 50     # 0 stay closer to artists you like .. 100 widest mix
    save: bool = True     # False: just play it, do not create a Plex playlist


@app.post("/playlists/ai", dependencies=[Depends(auth)])
def ai_playlist_start(b: PromptBody):
    """Start building a playlist from a typed request. Poll /playlists/ai/status."""
    from . import promptmix
    if len(b.prompt.strip()) < 3:
        raise HTTPException(400, "say what you want, like: mostly Logic and Eminem plus similar songs")
    return {"started": promptmix.start(b.prompt.strip(), min(max(b.length, 10), 100), min(max(b.variety, 0), 100), b.save)}


@app.post("/playlists/ai/save", dependencies=[Depends(auth)])
def ai_playlist_save():
    """Save the last AI playlist that was only played, as a Plex playlist."""
    from . import promptmix
    try:
        return _plex(promptmix.save_last)
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.post("/playlists/ai/cancel", dependencies=[Depends(auth)])
def ai_playlist_cancel():
    from . import promptmix
    promptmix.cancel()
    return {"ok": True}


@app.get("/playlists/ai/status", dependencies=[Depends(auth)])
def ai_playlist_status():
    from . import promptmix
    st = promptmix.state
    return {"running": st["running"], "error": st["error"], "result": st["result"], "step": st["step"], "steps": st["steps"], "sub": st.get("sub", 0.0),
            "stage": st["stage"], "elapsed_s": int(time.time() - st["started"]) if st["running"] else 0}


# ---- AI search radio ("Logic and friends", "songs like ...", moods, history) ----

_hint_cache = {"n": -1, "names": set()}


def _library_names():
    from . import airadio
    tracks = mix_job.all_tracks()
    if _hint_cache["n"] != len(tracks) or not _hint_cache["names"]:
        _hint_cache.update(n=len(tracks), names=airadio.library_names(tracks))
    return _hint_cache["names"]


@app.get("/ai/search/hint", dependencies=[Depends(auth)])
def ai_search_hint(q: str):
    """Should the search box offer "Play as AI search"? Only when the text reads like a request, not a plain name."""
    from . import airadio
    names = _plex(_library_names) if mix_job.library_loaded() else set()
    ai = airadio.looks_like_request(q, names)
    return {"ai": ai, "kind": airadio.rule_kind(q) if ai else None}


class AiRadioIn(BaseModel):
    text: str
    length: int = 60


class AiMoreIn(BaseModel):
    length: int = 40
    exclude: list[str] = []


class AiUpdateIn(BaseModel):
    preset: str | None = None
    shares: dict[str, float] | None = None
    track_id: str | None = None
    kind: str | None = None          # skip | heart | finish


class AiSaveIn(BaseModel):
    track_ids: list[str]
    title: str | None = None


@app.post("/ai/radio", dependencies=[Depends(auth)])
def ai_radio_start(b: AiRadioIn):
    """Start an AI search radio. If the model is offline, says so and (when an artist is named) plays that artist's radio."""
    from . import airadio, radio
    text = " ".join(b.text.split())
    if len(text) < 2:
        raise HTTPException(400, "say what you want to hear, like: Logic and friends")
    try:
        out = _plex(lambda: airadio.start(text, _artist_credits, min(max(b.length, 10), 150)))
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    fb = out.get("fallback")
    if fb:
        try:
            r = _plex(lambda: radio.build("artist", fb["id"], min(max(b.length, 10), 150), credits=_artist_credits(fb["id"])))
            out.update(title=r["title"], tracks=r["tracks"])
        except RuntimeError as e:
            out.update(tracks=[], message=f"{out['message']} ({e})")
    return out


@app.post("/ai/radio/{rid}/next", dependencies=[Depends(auth)])
def ai_radio_next(rid: str, b: AiMoreIn):
    from . import airadio
    if airadio.load(db.connect(), rid) is None:
        raise HTTPException(404, "this AI radio has ended; start the search again")
    return _plex(lambda: airadio.more(rid, _artist_credits, min(max(b.length, 10), 150), b.exclude))


@app.patch("/ai/radio/{rid}", dependencies=[Depends(auth)])
def ai_radio_update(rid: str, b: AiUpdateIn):
    """Move the shares, pick a preset, or tell it about a skip/heart (live learning for this radio only)."""
    from . import airadio
    fb = {"track_id": b.track_id, "kind": b.kind} if b.track_id and b.kind in ("skip", "heart", "finish") else None
    try:
        return airadio.update(rid, b.preset, b.shares, fb)
    except KeyError:
        raise HTTPException(404, "this AI radio has ended")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/ai/radio/{rid}", dependencies=[Depends(auth)])
def ai_radio_get(rid: str):
    from . import airadio
    rec = airadio.load(db.connect(), rid)
    if rec is None:
        raise HTTPException(404, "this AI radio has ended")
    return {"card": airadio.card(rec), "title": f"AI: {rec['label']}"}


@app.post("/ai/radio/{rid}/save", dependencies=[Depends(auth)])
def ai_radio_save(rid: str, b: AiSaveIn):
    """Save what played plus what is queued as a Plex playlist named after the search."""
    from . import airadio, promptmix
    rec = airadio.load(db.connect(), rid)
    if rec is None:
        raise HTTPException(404, "this AI radio has ended")
    if not b.track_ids:
        raise HTTPException(400, "nothing to save yet")
    title = (b.title or "").strip() or promptmix._title(rec["text"])
    ids = list(dict.fromkeys(b.track_ids))[:500]
    out = _plex(lambda: promptmix.save_playlist(title, [{"id": i} for i in ids]))
    return dict(out, title=title, songs=len(ids))


# ---- Moods (used by AI search; kept in Prex only) ----

class MoodsIn(BaseModel):
    moods: list[str]
    energy: str | None = None


@app.get("/moods", dependencies=[Depends(auth)])
def moods_list():
    from . import moods
    out = moods.summary(db.connect())
    out.update(all=list(moods.MOODS), energy=list(moods.ENERGY), job={k: moods.state[k] for k in ("running", "done", "last", "error")},
               library=len(mix_job.all_tracks()) if mix_job.library_loaded() else None)
    return out


@app.get("/moods/{mood}/songs", dependencies=[Depends(auth)])
def mood_songs(mood: str):
    from . import moods
    conn = db.connect()
    src = {r["track_id"]: r["source"] for r in conn.execute("SELECT track_id, source FROM song_moods WHERE mood=?", (mood,))}
    by_id = {t["id"]: t for t in _plex(mix_job.all_tracks)}
    return {"mood": mood, "tracks": [dict(by_id[i], mood_source=s) for i, s in src.items() if i in by_id]}


@app.get("/moods/track/{track_id}", dependencies=[Depends(auth)])
def mood_track(track_id: str):
    from . import moods
    return moods.track_moods(db.connect(), track_id)


@app.put("/moods/track/{track_id}", dependencies=[Depends(auth)])
def mood_track_set(track_id: str, b: MoodsIn):
    from . import moods
    return moods.set_user(db.connect(), track_id, b.moods, b.energy)


@app.post("/moods/tag-now", dependencies=[Depends(auth)])
def moods_tag_now(limit: int = 100):
    from . import moods
    return {"started": moods.start_now(min(max(limit, 10), 1000))}


@app.on_event("startup")
async def _start_mood_scheduler():
    import asyncio
    from . import moods
    asyncio.create_task(moods.scheduler())


# ---- Flags: mark songs for removal / needs explicit version / broken file ----

class FlagBody(BaseModel):
    flag: str
    # set by the player when it finds a damaged file by itself: never replaces a flag you set (explicit, remove, ...)
    only_if_unflagged: bool = False


@app.put("/flags/{track_id}", dependencies=[Depends(auth)])
def set_flag(track_id: str, f: FlagBody):
    if f.flag not in ("removal", "explicit", "broken", "attention"):
        raise HTTPException(400, "flag must be removal, explicit, broken or attention")
    conn = db.connect()
    conflict = ("DO NOTHING" if f.only_if_unflagged else
                "DO UPDATE SET flag=excluded.flag, source=excluded.source, updated_at=excluded.updated_at")
    conn.execute(
        "INSERT INTO flags(track_id, flag, source, updated_at) VALUES(?,?,?,?) ON CONFLICT(track_id) " + conflict,
        (track_id, f.flag, "player" if f.only_if_unflagged else "phone", now()))
    conn.commit()
    return {"track_id": track_id, "flag": f.flag}


@app.delete("/flags/{track_id}", dependencies=[Depends(auth)])
def clear_flag(track_id: str):
    conn = db.connect()
    conn.execute("DELETE FROM flags WHERE track_id=?", (track_id,))
    conn.commit()
    return {"cleared": track_id}


@app.get("/flags/detail", dependencies=[Depends(auth)])
def flags_detail():
    """Flagged songs with their title, artist and cover, newest first."""
    rows = db.connect().execute("SELECT track_id, flag, updated_at FROM flags ORDER BY updated_at DESC LIMIT 300").fetchall()

    def go():
        conn = db.connect()
        out = []
        for r in rows:
            tid = r["track_id"]
            try:
                d = plex.cached(("flagtrack", tid), lambda tid=tid: plex.track_dict(plex.server().fetchItem(int(tid))), ttl=300)
            except Exception as e:  # noqa: BLE001
                if type(e).__name__ == "NotFound":
                    # the file was deleted or replaced, so its flag has nothing left to point at: drop it
                    conn.execute("DELETE FROM flags WHERE track_id=?", (tid,))
                    conn.commit()
                    continue
                d = {"id": tid, "title": "(could not read from Plex)", "artist": None, "album": None, "duration_s": 0.0}
            out.append({**d, "detail": r["flag"], "updated_at": r["updated_at"]})
        return out
    return _plex(go)


@app.get("/flags", dependencies=[Depends(auth)])
def list_flags():
    return [dict(r) for r in db.connect().execute("SELECT track_id, flag, updated_at FROM flags ORDER BY updated_at DESC")]


@app.post("/cache/clear", dependencies=[Depends(auth)])
def clear_cache():
    """Forget cached library lists so the next load reads Plex again (use after a rescan finishes)."""
    plex._cache.clear()
    _start_credits(force=True)  # new songs and edits also change who is credited on what
    return {"cleared": True}


# ---- Daily library refresh ----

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


@app.on_event("startup")
async def _start_daily_refresh():
    import asyncio
    asyncio.create_task(_daily_refresh())


# ---- Trim / cut audio (remove skits) ----

import threading as _threading
from . import audio as _audio

_edit_lock = _threading.Lock()


@app.get("/audio/{track_id}/analyze", dependencies=[Depends(auth)])
def audio_analyze(track_id: str):
    """Length, silences and guesses at where skits are. Reads the file only."""
    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        dur = _audio.duration_of(path)
        sil = _audio.detect_silences(path, dur)
        conn = db.connect()
        row = conn.execute("SELECT outro_s FROM outro_points WHERE track_id=?", (track_id,)).fetchone()
        from . import seeks as _seeks
        ev = [(r["from_s"], r["to_s"]) for r in conn.execute("SELECT from_s, to_s FROM seek_events WHERE track_id=?", (track_id,))]
        return {"duration_s": dur, "writable": _tags.check_writable(path) is None,
                "silences": [{"start": a, "end": b} for a, b in sil],
                "suggestions": _seeks.skip_suggestions(ev, dur) + _audio.suggest_cuts(dur, sil, row["outro_s"] if row else None)}
    return _plex(go)


@app.get("/audio/{track_id}/peaks", dependencies=[Depends(auth)])
def audio_peaks(track_id: str, start: float = 0.0, end: float = 0.0, n: int = 700):
    """Waveform of just the visible part, computed from the file, so zooming in shows real detail."""
    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        dur = _audio.duration_of(path)
        s = min(max(0.0, start), dur)
        e = dur if end <= s else min(end, dur)
        return {"start": s, "end": e, "points": _audio.peaks(path, s, e, n)}
    return _plex(go)


@app.get("/audio/{track_id}/snap", dependencies=[Depends(auth)])
def audio_snap(track_id: str, t: float, window: float = 0.5):
    """The quietest nearby moment to cut at."""
    def go():
        tr, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        dur = _audio.duration_of(path)
        return {"t": _audio.quietest(path, t, min(max(window, 0.05), 3.0), dur)}
    return _plex(go)


class EditBody(BaseModel):
    keep: list[list[float]]
    confirm_backup: bool = False


@app.post("/audio/{track_id}/edit", dependencies=[Depends(auth)])
def audio_edit(track_id: str, b: EditBody):
    """Keep only these parts of the song. The untouched original goes to the cleanup trash (undo restores it)."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if not _edit_lock.acquire(blocking=False):
        raise HTTPException(409, "another edit is running")

    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        why = _tags.check_writable(path)
        if why:
            raise HTTPException(400, why)
        old = _audio.duration_of(path)
        try:
            keep = _audio.validate_keep(old, [tuple(k) for k in b.keep])
        except ValueError as e:
            raise HTTPException(400, str(e))
        tmp = _audio.new_tmpdir(_tags.MUSIC_ROOT)
        try:
            edited = _audio.build_edited(path, keep, tmp)
            new = _audio.duration_of(edited)
            trash_path = _audio.replace_file(path, edited, os.path.join(_tags.MUSIC_ROOT, ".pmp-trash"))
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)
        conn = db.connect()
        cur = conn.execute(
            "INSERT INTO audio_edits(track_id, title, path, trash_path, keep, old_duration, new_duration, created_at) "
            "VALUES(?,?,?,?,?,?,?,?)", (track_id, t.title, path, trash_path, _json.dumps(keep), old, new, now()))
        conn.commit()
        return {"edit_id": cur.lastrowid, "old_duration": old, "new_duration": new, "rescan": _rescan()}
    try:
        return _plex(go)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"edit failed: {e}")
    finally:
        _edit_lock.release()


# ---- Split one file into several songs ----

class SplitPart(BaseModel):
    start: float
    end: float
    title: str
    tracknumber: int | None = None


class SplitBody(BaseModel):
    parts: list[SplitPart]
    confirm_backup: bool = False


def _safe_name(s: str) -> str:
    return _re.sub(r'[\\/:*?"<>|]+', "_", s).strip().strip(".") or "part"


@app.post("/audio/{track_id}/split", dependencies=[Depends(auth)])
def audio_split(track_id: str, b: SplitBody):
    """Cut one file (a mix, a medley, a song with a hidden track) into separate songs next to it.
    The untouched original goes to the cleanup trash and can be brought back with Undo."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if not _edit_lock.acquire(blocking=False):
        raise HTTPException(409, "another edit is running")

    def go():
        t, plex_path, path = _track_file(track_id)
        if not path:
            raise HTTPException(404, "file not found in the music mount")
        why = _tags.check_writable(path)
        if why:
            raise HTTPException(400, why)
        dur = _audio.duration_of(path)
        try:
            spans = _audio.validate_parts(dur, [(p.start, p.end) for p in b.parts])
        except ValueError as e:
            raise HTTPException(400, str(e))
        by_start = {round(p.start, 3): p for p in b.parts}
        ext = os.path.splitext(path)[1]
        folder = os.path.dirname(path)
        tmp = _audio.new_tmpdir(_tags.MUSIC_ROOT)
        made = []
        try:
            for i, (a, z) in enumerate(spans):
                part = by_start.get(a) or b.parts[i]
                num = part.tracknumber or (i + 1)
                tmp_file = os.path.join(tmp, f"p{i}{ext}")
                _audio.cut_part(path, a, z, tmp_file)
                _tags.write_tags(tmp_file, {"title": part.title.strip() or f"Part {i + 1}", "tracknumber": num})
                target = os.path.join(folder, f"{num:02d} - {_safe_name(part.title)}{ext}")
                if os.path.exists(target):
                    raise HTTPException(409, f"{os.path.basename(target)} already exists in that folder")
                made.append((tmp_file, target))
            trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
            os.makedirs(trash, exist_ok=True)
            trash_path = os.path.join(trash, f"{_uuid.uuid4().hex[:8]}_{os.path.basename(path)}")
            _shutil.move(path, trash_path)
            done = []
            try:
                for tmp_file, target in made:
                    _shutil.move(tmp_file, target)
                    done.append(target)
            except Exception:
                for d in done:
                    os.remove(d)
                _shutil.move(trash_path, path)
                raise
        finally:
            _shutil.rmtree(tmp, ignore_errors=True)
        conn = db.connect()
        cur = conn.execute("INSERT INTO audio_splits(track_id, title, path, trash_path, new_files, created_at) VALUES(?,?,?,?,?,?)",
                           (track_id, t.title, path, trash_path, _json.dumps(done), now()))
        conn.commit()
        return {"split_id": cur.lastrowid, "files": done, "rescan": _rescan()}
    try:
        return _plex(go)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"split failed: {e}")
    finally:
        _edit_lock.release()


@app.post("/audio/split/undo/{split_id}", dependencies=[Depends(auth)])
def audio_split_undo(split_id: int):
    conn = db.connect()
    r = conn.execute("SELECT * FROM audio_splits WHERE id=? AND undone_at IS NULL", (split_id,)).fetchone()
    if not r:
        raise HTTPException(404, "nothing to undo")
    if not os.path.exists(r["trash_path"]):
        raise HTTPException(409, "the original is no longer in the trash")
    for f in _json.loads(r["new_files"]):
        if os.path.exists(f):
            os.remove(f)
    _shutil.move(r["trash_path"], r["path"])
    conn.execute("UPDATE audio_splits SET undone_at=? WHERE id=?", (now(), split_id))
    conn.commit()
    return {"restored": r["path"], "rescan": _rescan()}


@app.get("/audio/edits", dependencies=[Depends(auth)])
def audio_edits():
    rows = db.connect().execute(
        "SELECT id, title, old_duration, new_duration, created_at, undone_at FROM audio_edits ORDER BY id DESC LIMIT 100").fetchall()
    return [{"id": r["id"], "title": r["title"], "old_duration": r["old_duration"], "new_duration": r["new_duration"],
             "created_at": r["created_at"], "undone": r["undone_at"] is not None} for r in rows]


@app.post("/audio/undo/{edit_id}", dependencies=[Depends(auth)])
def audio_undo(edit_id: int):
    conn = db.connect()
    r = conn.execute("SELECT * FROM audio_edits WHERE id=? AND undone_at IS NULL", (edit_id,)).fetchone()
    if not r:
        raise HTTPException(404, "nothing to undo")
    if not os.path.exists(r["trash_path"]):
        raise HTTPException(409, "the original is no longer in the trash")
    if os.path.exists(r["path"]):
        os.remove(r["path"])
    _shutil.move(r["trash_path"], r["path"])
    conn.execute("UPDATE audio_edits SET undone_at=? WHERE id=?", (now(), edit_id))
    conn.commit()
    return {"restored": r["path"], "rescan": _rescan()}


# ---- Fresh track info and cover art ----

@app.get("/track/{track_id}", dependencies=[Depends(auth)])
def track_fresh(track_id: str):
    """One track straight from Plex (not cached), so the app can pick up new tags and artwork."""
    return _plex(lambda: plex.track_dict(plex.server().fetchItem(int(track_id))))


def _art_dir(batch: str) -> str:
    d = os.path.join(os.path.dirname(db.DB_PATH) or ".", "art-backups", batch)
    os.makedirs(d, exist_ok=True)
    return d


def _apply_art(track_id: str, scope: str, data: bytes):
    import tempfile
    mime = _tags.image_mime(data)
    t = plex.server().fetchItem(int(track_id))
    album = None
    try:
        album = plex.server().fetchItem(int(t.parentRatingKey))
    except Exception:
        pass
    tracks = [t] if scope == "track" or album is None else album.tracks()
    conn = db.connect()
    batch = _uuid.uuid4().hex[:12]
    written, errors = 0, []
    prev_poster = None
    if scope != "track" and album is not None:
        try:
            prev_poster = next((str(p.ratingKey) for p in album.posters() if p.selected), None)
        except Exception:
            pass
    for tr in tracks:
        try:
            plex_path = tr.media[0].parts[0].file
        except Exception:
            errors.append({"track_id": str(tr.ratingKey), "error": "no file"})
            continue
        path = _tags.resolve_path(plex_path)
        why = _tags.check_writable(path) if path else "file not found in the music mount"
        if why:
            errors.append({"track_id": str(tr.ratingKey), "error": why})
            continue
        try:
            old = _tags.read_cover(path)
            backup = None
            if old:
                backup = f"{tr.ratingKey}.bin"
                with open(os.path.join(_art_dir(batch), backup), "wb") as f:
                    f.write(old[0])
            conn.execute(
                "INSERT INTO art_changes(batch_id, track_id, title, path, backup, mime, album_id, prev_poster, applied_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (batch, str(tr.ratingKey), tr.title, path, backup, old[1] if old else None,
                 str(t.parentRatingKey), prev_poster, now()))
            conn.commit()
            try:
                _tags.write_cover(path, data, mime)
                written += 1
            except Exception as e:
                conn.execute("DELETE FROM art_changes WHERE batch_id=? AND track_id=?", (batch, str(tr.ratingKey)))
                conn.commit()
                errors.append({"track_id": str(tr.ratingKey), "error": str(e)})
        except Exception as e:
            errors.append({"track_id": str(tr.ratingKey), "error": str(e)})
    poster = False
    if written and album is not None and scope != "track":
        try:  # shows in Plex straight away instead of waiting for a rescan
            with tempfile.NamedTemporaryFile(suffix=".jpg" if mime == "image/jpeg" else ".png", delete=False) as f:
                f.write(data)
            try:
                album.uploadPoster(filepath=f.name)
                poster = True
            finally:
                os.remove(f.name)
        except Exception:
            pass
    plex._cache.clear()
    return {"batch_id": batch, "written": written, "errors": errors, "poster": poster,
            "rescan": _rescan() if written else "skipped"}


@app.post("/tags/art/{track_id}", dependencies=[Depends(auth)])
async def tags_art(track_id: str, request: Request, scope: str = "album", confirm_backup: bool = False):
    """Set the cover art of one song or the whole album. The body is the image (JPEG or PNG)."""
    from starlette.concurrency import run_in_threadpool
    if not confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    data = await request.body()
    if len(data) > 8_000_000:
        raise HTTPException(400, "image is larger than 8 MB")
    if not _tags.image_mime(data):
        raise HTTPException(400, "the image must be a JPEG or PNG")
    return await run_in_threadpool(lambda: _plex(lambda: _apply_art(track_id, scope if scope in ("album", "track") else "album", data)))


@app.get("/tags/art-log", dependencies=[Depends(auth)])
def art_log():
    rows = db.connect().execute(
        "SELECT batch_id, MIN(applied_at) AS at, COUNT(*) AS n, MIN(title) AS title, MAX(undone_at IS NOT NULL) AS undone "
        "FROM art_changes GROUP BY batch_id ORDER BY at DESC LIMIT 50").fetchall()
    return [{"batch_id": r["batch_id"], "at": r["at"], "tracks": r["n"], "title": r["title"], "undone": bool(r["undone"])} for r in rows]


@app.post("/tags/art/undo/{batch_id}", dependencies=[Depends(auth)])
def art_undo(batch_id: str):
    conn = db.connect()
    rows = conn.execute("SELECT * FROM art_changes WHERE batch_id=? AND undone_at IS NULL", (batch_id,)).fetchall()
    if not rows:
        raise HTTPException(404, "nothing to undo for that batch")
    restored, errors = 0, []
    for r in rows:
        try:
            old = None
            if r["backup"]:
                with open(os.path.join(_art_dir(batch_id), r["backup"]), "rb") as f:
                    old = f.read()
            _tags.write_cover(r["path"], old, r["mime"] or "image/jpeg")
            conn.execute("UPDATE art_changes SET undone_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            restored += 1
        except Exception as e:
            errors.append({"track_id": r["track_id"], "error": str(e)})
    poster = False
    first = rows[0]
    if first["prev_poster"]:
        try:
            album = plex.server().fetchItem(int(first["album_id"]))
            prev = next((p for p in album.posters() if str(p.ratingKey) == first["prev_poster"]), None)
            if prev:
                album.setPoster(prev)
                poster = True
        except Exception:
            pass
    plex._cache.clear()
    return {"restored": restored, "errors": errors, "poster": poster, "rescan": _rescan()}


# ---- Cleanup checks: duplicates, songs that won't play, missing tags ----

from . import checks as _checks


@app.on_event("startup")
def _resume_checks():
    """If the container restarted in the middle of a scan, carry on (finished files are skipped)."""
    try:
        if db.get_setting(db.connect(), "check_running") == "1":
            _checks.start()
    except Exception:
        pass


def _trashed_ids() -> set:
    return {r["track_id"] for r in db.connect().execute("SELECT track_id FROM trashed_files WHERE restored_at IS NULL")}


def _ignored(kind: str) -> set:
    return {r["key"] for r in db.connect().execute("SELECT key FROM check_ignore WHERE kind=?", (kind,)).fetchall()}


def _item(r, **extra):
    return {"id": r["track_id"], "title": r["title"] or "", "artist": r["artist"], "artist_id": r["artist_id"],
            "album": r["album"], "album_id": r["album_id"], "number": r["number"],
            "duration_s": (r["duration_ms"] or 0) / 1000.0, "thumb": r["thumb"],
            "codec": r["codec"], "bitrate": r["bitrate"], "size": r["size"], **extra}


@app.get("/checks/progress", dependencies=[Depends(auth)])
def checks_progress():
    """Just the scan's progress. No database work, so it answers at once even while a scan is busy."""
    return _checks.status()


@app.get("/checks/status", dependencies=[Depends(auth)])
def checks_status():
    conn = db.connect()
    s = _checks.status()
    have = conn.execute("SELECT COUNT(*) AS n FROM check_tracks").fetchone()["n"]
    s["have_results"] = have > 0
    if have:
        ign_bad = _ignored("unplayable")
        bad = [r["track_id"] for r in conn.execute("SELECT track_id FROM check_files WHERE ok=0").fetchall()]
        s["unplayable"] = len([b for b in bad if b not in ign_bad])
        ign_m = _ignored("missing")
        rows = [dict(r) for r in conn.execute("SELECT * FROM check_tracks").fetchall()]
        s["missing_tags"] = len([r for r in rows if _checks.missing_reasons(r) and r["track_id"] not in ign_m])
        plays = {r["track_id"]: r["n"] for r in conn.execute("SELECT track_id, COUNT(*) AS n FROM plays GROUP BY track_id").fetchall()}
        ign_d = _ignored("duplicate")
        s["duplicates"] = len([g for g in _checks.find_duplicates(rows, plays) if g["key"] not in ign_d])
    return s


@app.post("/checks/start", dependencies=[Depends(auth)])
def checks_start():
    return {"started": _checks.start()}


@app.post("/checks/cancel", dependencies=[Depends(auth)])
def checks_cancel():
    _checks.cancel()
    return {"ok": True}


@app.get("/checks/unplayable", dependencies=[Depends(auth)])
def checks_unplayable():
    ign = _ignored("unplayable") | _trashed_ids()
    rows = db.connect().execute(
        "SELECT t.*, f.error AS err FROM check_files f JOIN check_tracks t ON t.track_id=f.track_id "
        "WHERE f.ok=0 ORDER BY t.artist, t.album, t.number").fetchall()
    return [_item(r, detail=r["err"]) for r in rows if r["track_id"] not in ign]


@app.get("/checks/missing-tags", dependencies=[Depends(auth)])
def checks_missing():
    ign = _ignored("missing") | _trashed_ids()
    rows = [dict(r) for r in db.connect().execute("SELECT * FROM check_tracks ORDER BY artist, album, number").fetchall()]
    return [_item(r, detail=", ".join(_checks.missing_reasons(r))) for r in rows
            if _checks.missing_reasons(r) and r["track_id"] not in ign][:1000]


def _dup_groups():
    conn = db.connect()
    # songs already trashed (or trashed and erased) before this fix are still in the scan snapshot: leave them out
    gone = _trashed_ids()
    rows = [dict(r) for r in conn.execute("SELECT * FROM check_tracks").fetchall() if r["track_id"] not in gone]
    plays = {r["track_id"]: r["n"] for r in conn.execute("SELECT track_id, COUNT(*) AS n FROM plays GROUP BY track_id").fetchall()}
    flags = {r["track_id"]: r["flag"] for r in conn.execute("SELECT track_id, flag FROM flags")}
    liked = {r["track_id"] for r in conn.execute("SELECT track_id FROM feedback WHERE really_like=1")}
    explicit = {r["track_id"] for r in conn.execute("SELECT track_id FROM explicit_known WHERE explicit=1")}
    clean = {r["track_id"] for r in conn.execute("SELECT track_id FROM explicit_known WHERE explicit=0")}
    guesses = {r["group_key"]: dict(r) for r in conn.execute("SELECT * FROM clean_guess")}
    ai = {r["group_key"]: dict(r) for r in conn.execute("SELECT * FROM dup_ai")}
    ign = _ignored("duplicate")
    out = []
    from . import releases as _releases
    kinds = _checks.release_kinds(rows, _releases.get(conn))
    for g in _checks.find_duplicates(rows, plays, kinds):
        if g["key"] in ign:
            continue
        its = [{**r, "plays": r["plays"]} for r in g["items"]]
        tie = False
        ex = _checks.explicit_rule(its, flags, liked, explicit, kinds)
        if ex:
            bucket, reason, keep, remove = "safe", ex[0], ex[1], ex[2]
        else:
            bucket, reason, keep = _checks.classify(its, flags, liked)
            remove = [r["track_id"] for r in its if r["track_id"] != keep] if keep else []
            if not keep and any(r["keep"] for r in its):
                k = next(r for r in its if r["keep"])
                if any(kinds.get(r["track_id"]) != kinds.get(k["track_id"]) for r in its):
                    reason = f"the {_checks.KIND_NAMES[kinds[k['track_id']]]} copy (quality is close)"
            cr = _checks.clean_rule(its, flags, liked, clean)
            if cr:
                bucket, reason, keep, remove = "review", cr[0], cr[1], []
            elif not keep and not any(r["keep"] for r in its):
                tie = True
                reason = "same quality: listen and mark the explicit copy"
                gs = guesses.get(g["key"])
                if gs and not gs["explicit_id"]:
                    reason = "Prex listened: " + (gs["how"] or "could not tell")
            gs = guesses.get(g["key"])
            if gs and gs["explicit_id"] and not cr:
                # Prex heard which copy is clean: the explicit one wins over album or quality. Only a suggestion.
                keep, reason, remove, bucket = gs["explicit_id"], "sounds explicit: " + (gs["how"] or ""), [], "review"
        gs = guesses.get(g["key"]) or {}
        durs = [r.get("duration_ms") or 0 for r in its]
        # pairs of about the same length could be a clean and an explicit version: worth a listen
        listenable = bool(not ex and len(its) == 2 and max(durs) - min(durs) <= 1500
                          and not any(r["track_id"] in clean for r in its))
        if listenable and not gs and bucket == "safe":
            # never settle a pair in bulk before Prex has checked it isn't a clean and an explicit version
            bucket, reason = "review", "waiting for Prex to listen for a clean version"
        out.append({"key": g["key"], "bucket": bucket, "reason": reason, "safe_keep": keep, "safe_remove": remove,
                    "tie": tie, "listened": bool(gs), "listenable": listenable,
                    "ai": ({"verdict": ai[g["key"]]["verdict"], "keep": ai[g["key"]]["keep_id"], "sure": ai[g["key"]]["sure"],
                            "reason": ai[g["key"]]["reason"]} if g["key"] in ai else None),
                    "items": [_item(r, plays=r["plays"], keep=(r["track_id"] == keep) if keep else r["keep"], path=r.get("path"), flag=flags.get(r["track_id"]),
                                    explicit=r["track_id"] in explicit, clean=r["track_id"] in clean, release=_checks.KIND_NAMES.get(kinds.get(r["track_id"])),
                                    guess="explicit" if gs.get("explicit_id") == r["track_id"] else "clean" if gs.get("clean_id") == r["track_id"] else None)
                              for r in its]})
    return out


def _clean_detect_start(groups, redo=False):
    """Listen to the same-length two-copy groups Prex has not compared yet, in the background."""
    from . import cleandetect
    pairs = [(g["key"], g["items"][0]["id"], g["items"][1]["id"]) for g in groups
             if g.get("listenable") and (redo or not g.get("listened"))]
    if not pairs:
        return False

    def resolve(tid):
        try:
            return _track_file(tid)[2]
        except Exception:  # noqa: BLE001
            return None

    def save(key, ex, cl, how):
        c = db.connect()
        c.execute("INSERT OR REPLACE INTO clean_guess(group_key, explicit_id, clean_id, how, checked_at) VALUES(?,?,?,?,?)",
                  (key, ex, cl, how, now()))
        c.commit()
    return cleandetect.run(pairs, resolve, save)


@app.post("/checks/duplicates/ai", dependencies=[Depends(auth)])
def dup_ai_start():
    """Ask the model about every 'needs a look' group it hasn't answered yet, a few groups at a time (background)."""
    from . import dupai, staged, llmcfg
    base, key, model = llmcfg.effective(db.connect())
    if not base or not model:
        raise HTTPException(400, "set up the AI model in Settings > AI model first")
    groups = [g for g in _dup_groups() if g["bucket"] == "review" and not g.get("ai")]
    msgs = lambda text: [{"role": "system", "content": dupai.SYSTEM + (" /no_think" if staged._nothink(model) else "")},
                         {"role": "user", "content": text}]
    ask = lambda text: staged._ask(base, key, model, msgs(text), timeout=600, max_tokens=staged.REPLY_TOKENS)

    def save(gkey, a):
        c = db.connect()
        c.execute("INSERT OR REPLACE INTO dup_ai(group_key, verdict, keep_id, sure, reason, checked_at) VALUES(?,?,?,?,?,?)",
                  (gkey, a["verdict"], a["keep"], a["sure"], a["reason"], now()))
        c.commit()
    return {"started": dupai.start(groups, ask, save) if groups else False, "total": len(groups)}


@app.get("/checks/duplicates/ai", dependencies=[Depends(auth)])
def dup_ai_status():
    from . import dupai
    return dupai.status()


@app.post("/checks/duplicates/ai/stop", dependencies=[Depends(auth)])
def dup_ai_stop():
    from . import dupai
    dupai.stop()
    return {"ok": True}


@app.get("/checks/clean-detect", dependencies=[Depends(auth)])
def clean_detect_status():
    from . import cleandetect
    return cleandetect.status()


@app.post("/checks/clean-detect", dependencies=[Depends(auth)])
def clean_detect_redo():
    """Listen again to the tied groups Prex could not decide (for example after Whisper became available)."""
    conn = db.connect()
    conn.execute("DELETE FROM clean_guess WHERE explicit_id IS NULL")
    conn.commit()
    return {"started": _clean_detect_start(_dup_groups())}


@app.get("/checks/duplicates", dependencies=[Depends(auth)])
def checks_duplicates(bucket: str = "all"):
    groups = _dup_groups()
    _clean_detect_start(groups)      # identical-looking pairs: listen for which one is clean (background)
    counts = {"safe": sum(1 for g in groups if g["bucket"] == "safe"), "review": sum(1 for g in groups if g["bucket"] == "review")}
    shown = [g for g in groups if bucket == "all" or g["bucket"] == bucket]
    from . import cleandetect
    from . import dupai
    return {"counts": counts, "groups": shown[:300], "listening": cleandetect.status(), "ai": dupai.status(),
            "ai_answered": sum(1 for g in groups if g.get("ai")), "ai_left": sum(1 for g in groups if g["bucket"] == "review" and not g.get("ai"))}


@app.get("/checks/duplicates/safe", dependencies=[Depends(auth)])
def checks_duplicates_safe():
    """The files to remove if every safe group is settled: everything but the clearly better copy."""
    groups = [g for g in _dup_groups() if g["bucket"] == "safe"]
    remove = [i for g in groups for i in g["safe_remove"]]
    return {"groups": len(groups), "remove": remove, "sample": [
        {"keep": next(i for i in g["items"] if i["id"] == g["safe_keep"]), "reason": g["reason"],
         "remove": [i for i in g["items"] if i["id"] in g["safe_remove"]]} for g in groups[:5]]}


class IgnoreBody(BaseModel):
    kind: str
    key: str


@app.post("/checks/ignore", dependencies=[Depends(auth)])
def checks_ignore(b: IgnoreBody):
    if b.kind not in ("unplayable", "missing", "duplicate"):
        raise HTTPException(400, "unknown kind")
    conn = db.connect()
    conn.execute("INSERT OR IGNORE INTO check_ignore(kind, key) VALUES(?,?)", (b.kind, b.key))
    conn.commit()
    return {"ok": True}


# ---- Rename files and folders from the tags (cleanup step 3) ----

from . import rename as _rename

_rename_lock = _threading.Lock()


def _library_roots():
    """[(container_root, plex_root)] for each library folder that is visible inside this container."""
    out = []
    for loc in plex.music().locations:
        c = _tags.resolve_path(loc.rstrip("/"))
        if c:
            out.append((c.rstrip("/"), loc.rstrip("/")))
    if not out and len(plex.music().locations) == 1 and os.path.isdir(_tags.MUSIC_ROOT):
        # the music mount IS the library folder (Plex's /media/Plex/Music is mounted straight at /music)
        out.append((_tags.MUSIC_ROOT.rstrip("/"), plex.music().locations[0].rstrip("/")))
    return out


def _roots_with(items):
    """Library roots, plus any worked out from songs we actually found: [(plex_path, container_path), ...].
    If Plex says /media/Plex/Music/A/B.mp3 and the file is at /music/A/B.mp3, then /music is that library's root."""
    roots = list(_library_roots())
    have = {c for c, _ in roots}
    locs = [l.rstrip("/") for l in plex.music().locations]
    for pp, cp in items:
        for loc in locs:
            if pp.startswith(loc + "/"):
                rel = pp[len(loc):]
                if cp.endswith(rel):
                    c = cp[: len(cp) - len(rel)].rstrip("/")
                    if c and c not in have:
                        have.add(c)
                        roots.append((c, loc))
    return roots


def _tracks_for(scope: str, item_id: str):
    if scope == "tracks":  # an explicit list of song ids, comma separated (bulk edit)
        srv = plex.server()
        return [srv.fetchItem(int(i)) for i in item_id.split(",") if i.strip()], "selection"
    item = plex.server().fetchItem(int(item_id))
    if scope == "album":
        return item.tracks(), item.title
    if scope == "artist":
        return item.tracks(), item.title
    if scope == "track":
        return [item], item.title
    raise HTTPException(400, "scope must be album, artist, track or tracks")


def _rename_plan(scope: str, item_id: str):
    ptracks, name = _tracks_for(scope, item_id)
    infos, rows_missing = [], []
    for t in ptracks:
        try:
            plex_path = t.media[0].parts[0].file
        except Exception:
            continue
        path = _tags.resolve_path(plex_path)
        if not path:
            rows_missing.append({"track_id": str(t.ratingKey), "title": t.title, "old": plex_path, "new": None,
                                 "status": "file not found in the music mount"})
            continue
        try:
            tags = _tags.read_tags(path)
            try:
                import mutagen
                f = mutagen.File(path, easy=True)
                tags["discnumber"] = (f.get("discnumber") or [None])[0] if f is not None else None
            except Exception:
                tags["discnumber"] = None
        except Exception as e:
            rows_missing.append({"track_id": str(t.ratingKey), "title": t.title, "old": path, "new": None,
                                 "status": f"cannot read tags: {e}"})
            continue
        infos.append({"track_id": str(t.ratingKey), "title": t.title, "path": path, "plex_path": plex_path,
                      "tags": tags, "album_title": t.parentTitle})
    roots = _roots_with([(i["plex_path"], i["path"]) for i in infos])
    if not roots:
        raise HTTPException(409, "the music folder is not visible to the backend (check MUSIC_HOST_PATH)")
    rows = _rename.plan_tracks(infos, [c for c, _ in roots], allow_unnumbered=(scope in ("track", "tracks"))) + rows_missing
    by_id = {i["track_id"]: i for i in infos}
    for r in rows:
        r["plex_path"] = by_id.get(r["track_id"], {}).get("plex_path")
        r["album_title"] = by_id.get(r["track_id"], {}).get("album_title")
    return rows, name, roots


def _rel(path, roots):
    for c, _ in roots:
        if path and path.startswith(c + "/"):
            return path[len(c) + 1:]
    return path


class RenameBody(BaseModel):
    scope: str
    id: str
    confirm_backup: bool = False


@app.post("/rename/preview", dependencies=[Depends(auth)])
def rename_preview(b: RenameBody):
    def go():
        rows, name, roots = _rename_plan(b.scope, b.id)
        side = _rename.sidecar_moves(rows)
        return {"name": name,
                "rows": [{"track_id": r["track_id"], "title": r["title"], "old": _rel(r["old"], roots),
                          "new": _rel(r["new"], roots) if r["new"] else None, "status": r["status"]}
                         for r in sorted(rows, key=lambda r: r["old"] or "")],
                "sidecars": len(side),
                "will_move": len([r for r in rows if r["status"] == "ok"])}
    return _plex(go)


# ---- one-step edit: change the tags, move the file to where they say it belongs, keep the player pointing at it ----

class EditBody(BaseModel):
    track_id: str
    artist: str | None = None
    albumartist: str | None = None
    album: str | None = None
    title: str | None = None
    tracknumber: int | None = None
    discnumber: int | None = None
    move: bool = True
    confirm_backup: bool = False


def _edit_change(b: EditBody) -> TagChange:
    return TagChange(track_id=b.track_id, artist=b.artist, albumartist=b.albumartist, album=b.album,
                     title=b.title, tracknumber=b.tracknumber, discnumber=b.discnumber)


@app.post("/edit/preview", dependencies=[Depends(auth)])
def edit_preview(b: EditBody):
    """What this edit would change and where the file would end up. Writes nothing."""
    def go():
        row, path = _plan(_edit_change(b))
        out = {"status": row["status"], "before": row["before"], "after": row["after"], "from": None, "to": None,
               "move_status": None}
        if row["status"] not in ("ok", "no change") or not path:
            return out
        t, plex_path, _ = _track_file(b.track_id)
        roots = _roots_with([(plex_path, path)])
        before = _tags.read_tags(path)
        merged = {**before, **row["after"]}
        plan = _rename.plan_tracks([{"track_id": b.track_id, "title": t.title, "path": path, "tags": merged}],
                                   [c for c, _ in roots], allow_unnumbered=True)[0]
        out["from"] = _rel(path, roots)
        out["move_status"] = plan["status"]
        pairs = dict(roots)
        croot = next((c for c in pairs if path.startswith(c + "/")), None)
        if croot:  # the same paths as Plex shows them, e.g. /media/Plex/Music/...
            out["from_full"] = _rename.to_plex_path(path, croot, pairs[croot])
        if plan["new"]:
            out["to"] = _rel(plan["new"], roots)
            if croot:
                out["to_full"] = _rename.to_plex_path(plan["new"], croot, pairs[croot])
        return out
    return _plex(go)


@app.post("/edit/apply", dependencies=[Depends(auth)])
def edit_apply(b: EditBody):
    """Write the tags, then (unless move is false) move the file to Artist/Album/NN - Title and re-link history."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    res = tags_apply(ApplyBody(changes=[_edit_change(b)], confirm_backup=True))
    out = {"tag_batch": res["batch_id"], "written": res["written"], "errors": res["errors"], "rename_batch": None,
           "moved": 0, "track_id": b.track_id, "settled": True, "to": None}
    if res["errors"] or not b.move:
        return out
    try:
        mv = rename_apply(RenameBody(scope="track", id=b.track_id, confirm_backup=True))
    except HTTPException as e:
        out["errors"].append({"track_id": b.track_id, "error": e.detail})
        return out
    out["errors"] += mv.get("errors", [])
    out["rename_batch"], out["moved"] = mv.get("batch_id"), mv.get("moved", 0)
    if not out["rename_batch"]:
        return out
    # Plex gives a moved file a new id. Wait a little for it so the player can switch over right away.
    import time
    conn = db.connect()
    for _ in range(20):
        time.sleep(3)
        try:
            done, total = _remap_batch(out["rename_batch"], "new")
        except Exception:
            continue
        if done >= total:
            break
    row = conn.execute("SELECT cur_id, new_path, new_plex_path FROM rename_moves WHERE batch_id=? AND kind='track'",
                       (out["rename_batch"],)).fetchone()
    if row:
        plex_path_new = row["new_plex_path"]
        out["track_id"] = row["cur_id"]
        out["settled"] = row["cur_id"] != b.track_id
        out["to"] = _rel(row["new_path"], _roots_with([(plex_path_new, row["new_path"])] if plex_path_new else []))
    return out


# ---- Bulk edit: change several songs, albums or artists at once ----

class BulkItem(BaseModel):
    kind: str  # "artist", "album" or "track"
    id: str


class BulkBody(BaseModel):
    items: list[BulkItem]
    artist: str | None = None
    albumartist: str | None = None
    album: str | None = None
    discnumber: int | None = None
    number_from_title: bool = False      # "4. Name" -> track 4, title "Name"
    strip_artist_from_title: bool = False  # "Name - Artist" -> "Name"
    exclude: list[str] = []               # song ids left out of the edit
    overrides: dict[str, dict] = {}       # per-song title / tracknumber typed in by hand
    move: bool = True
    confirm_backup: bool = False


_LEAD_NUM = _re.compile(r"^\s*(\d{1,3})\s*[.\-):]\s*(.+)$")


def _bulk_tracks(items: list[BulkItem]):
    srv = plex.server()
    out, seen = [], set()
    for it in items:
        if it.kind not in ("artist", "album", "track"):
            raise HTTPException(400, "kind must be artist, album or track")
        obj = srv.fetchItem(int(it.id))
        for t in ([obj] if it.kind == "track" else obj.tracks()):
            if t.ratingKey not in seen:
                seen.add(t.ratingKey)
                out.append(t)
    if len(out) > 500:
        raise HTTPException(400, f"{len(out)} songs selected; at most 500 at a time")
    return out


def _bulk_changes(b: BulkBody, tracks) -> list[TagChange]:
    changes = []
    for t in tracks:
        if str(t.ratingKey) in b.exclude:
            continue
        title, num = None, None
        if b.number_from_title or b.strip_artist_from_title:
            cur = t.title or ""
            if b.number_from_title:
                m = _LEAD_NUM.match(cur)
                if m:
                    num, cur = int(m.group(1)), m.group(2).strip()
            if b.strip_artist_from_title:
                for name in (b.artist, b.albumartist):
                    if name and cur.lower().endswith(" - " + name.lower()):
                        cur = cur[: -(len(name) + 3)].strip()
                        break
            if cur != (t.title or ""):
                title = cur
        ov = b.overrides.get(str(t.ratingKey)) or {}
        if str(ov.get("title") or "").strip():
            title = str(ov["title"]).strip()
        if str(ov.get("tracknumber") or "").strip().isdigit():
            num = int(ov["tracknumber"])
        changes.append(TagChange(track_id=str(t.ratingKey), artist=b.artist, albumartist=b.albumartist, album=b.album,
                                 discnumber=b.discnumber, title=title, tracknumber=num))
    return changes


@app.post("/edit/bulk/preview", dependencies=[Depends(auth)])
def edit_bulk_preview(b: BulkBody):
    """Every selected song: how it is now, how it will be, and where the file would go. Writes nothing."""
    def go():
        tracks = _bulk_tracks(b.items)
        by_id = {c.track_id: c for c in _bulk_changes(b, tracks)}
        out = []
        for t in tracks:
            tid = str(t.ratingKey)
            res = {"track_id": tid, "title": t.title, "excluded": tid in b.exclude, "status": "left alone",
                   "now": {}, "final": {}, "from_full": None, "to_full": None, "move_status": None}
            ch = by_id.get(tid)
            if ch is None:
                out.append(res)
                continue
            row, path = _plan(ch)
            res["status"] = row["status"]
            if path and row["status"] in ("ok", "no change"):
                before = _tags.read_tags(path)
                merged = {**before, **row["after"]}
                keys = ("title", "artist", "albumartist", "album", "tracknumber", "discnumber")
                res["now"] = {k: before.get(k) for k in keys}
                res["final"] = {k: merged.get(k) for k in keys}
                _t, plex_path, _p = _track_file(tid)
                roots = _roots_with([(plex_path, path)])
                plan = _rename.plan_tracks([{"track_id": tid, "title": t.title, "path": path, "tags": merged}],
                                           [c for c, _ in roots], allow_unnumbered=True)[0]
                res["move_status"] = plan["status"]
                pairs = dict(roots)
                croot = next((c for c in pairs if path.startswith(c + "/")), None)
                if croot:
                    res["from_full"] = _rename.to_plex_path(path, croot, pairs[croot])
                    if plan["new"]:
                        res["to_full"] = _rename.to_plex_path(plan["new"], croot, pairs[croot])
            out.append(res)
        return {"count": len(out), "rows": out}
    return _plex(go)


@app.post("/edit/bulk/apply", dependencies=[Depends(auth)])
def edit_bulk_apply(b: BulkBody):
    """Write the tags for every selected song, then (unless move is false) move the files and re-link history."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    tracks = _plex(lambda: _bulk_tracks(b.items))
    ids = [str(t.ratingKey) for t in tracks if str(t.ratingKey) not in b.exclude]
    res = tags_apply(ApplyBody(changes=_plex(lambda: _bulk_changes(b, tracks)), confirm_backup=True))
    out = {"tag_batch": res["batch_id"], "written": res["written"], "errors": res["errors"], "rename_batch": None, "moved": 0}
    if not b.move or not ids:
        return out
    try:
        mv = rename_apply(RenameBody(scope="tracks", id=",".join(ids), confirm_backup=True))
    except HTTPException as e:
        out["errors"].append({"track_id": "", "error": e.detail})
        return out
    out["errors"] += mv.get("errors", [])
    out["rename_batch"], out["moved"] = mv.get("batch_id"), mv.get("moved", 0)
    return out


@app.post("/edit/undo", dependencies=[Depends(auth)])
def edit_undo(tag_batch: str | None = None, rename_batch: str | None = None):
    """Undo an edit: move the file back first, then restore the old tags."""
    out = {}
    if rename_batch:
        out["rename"] = rename_undo(rename_batch)
    if tag_batch:
        out["tags"] = tags_undo(tag_batch)
    return out


@app.post("/rename/apply", dependencies=[Depends(auth)])
def rename_apply(b: RenameBody):
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    if not _rename_lock.acquire(blocking=False):
        raise HTTPException(409, "another rename is running")

    def go():
        rows, name, roots = _rename_plan(b.scope, b.id)  # planned again here, so nothing stale is applied
        todo = [r for r in rows if r["status"] == "ok"]
        if not todo:
            return {"batch_id": None, "moved": 0, "errors": [], "message": "nothing to rename"}
        pairs = dict(roots)
        conn = db.connect()
        batch = _uuid.uuid4().hex[:12]
        conn.execute("INSERT INTO rename_batches(id, scope, name, created_at) VALUES(?,?,?,?)", (batch, b.scope, name, now()))
        conn.commit()
        side = _rename.sidecar_moves(rows)
        moved, errors, old_dirs = 0, [], []
        for r in todo:
            croot = next(c for c, _ in roots if r["old"].startswith(c + "/"))
            proot = pairs[croot]
            cur = conn.execute(
                "INSERT INTO rename_moves(batch_id, kind, track_id, cur_id, title, old_path, new_path, old_plex_path, "
                "new_plex_path, album_title) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (batch, "track", r["track_id"], r["track_id"], r["title"], r["old"], r["new"], r["plex_path"],
                 _rename.to_plex_path(r["new"], croot, proot), r["album_title"]))
            conn.commit()
            try:
                _rename.move_file(r["old"], r["new"])
                moved += 1
                old_dirs.append(os.path.dirname(r["old"]))
            except Exception as e:
                conn.execute("DELETE FROM rename_moves WHERE id=?", (cur.lastrowid,))
                conn.commit()
                errors.append({"track_id": r["track_id"], "error": str(e)})
        for old, new in side:
            cur = conn.execute("INSERT INTO rename_moves(batch_id, kind, title, old_path, new_path) VALUES(?,?,?,?,?)",
                               (batch, "sidecar", os.path.basename(old), old, new))
            conn.commit()
            try:
                _rename.move_file(old, new)
            except Exception as e:
                conn.execute("DELETE FROM rename_moves WHERE id=?", (cur.lastrowid,))
                conn.commit()
                errors.append({"track_id": "", "error": f"{os.path.basename(old)}: {e}"})
        for croot in {c for c, _ in roots}:
            _rename.prune_empty([d for d in old_dirs if d.startswith(croot + "/")], croot)
        rescan = _rescan()
        _threading.Thread(target=_remap_loop, args=(batch, "new"), daemon=True).start()
        return {"batch_id": batch, "moved": moved, "errors": errors, "rescan": rescan}
    try:
        return _plex(go)
    finally:
        _rename_lock.release()


def _drop_old_entry(old_id: str, old_path: str, new_path: str, old_plex_path: str, new_plex_path: str) -> bool:
    """After a move Plex keeps the old song listed as unavailable. Remove that old entry, but only when the old file is
    really gone from disk and the new file is there, so a song that still exists is never touched."""
    try:
        if not old_id or os.path.exists(old_path) or not os.path.exists(new_path) or old_plex_path == new_plex_path:
            return False
        srv = plex.server()
        try:
            it = srv.fetchItem(int(old_id))
        except Exception:
            return True  # already gone from Plex
        if it.media[0].parts[0].file != old_plex_path:
            return False  # that id now belongs to something else
        srv.query(f"/library/metadata/{int(old_id)}", method=srv._session.delete)
        plex._cache.clear()
        return True
    except Exception:
        return False


def _purge_old(batch: str | None = None) -> int:
    """Drop the stale Plex entries left behind by moved files (all batches, or one). Returns how many were removed."""
    conn = db.connect()
    q = "SELECT * FROM rename_moves WHERE kind='track' AND undone_at IS NULL AND track_id != cur_id AND purged_at IS NULL"
    args = ()
    if batch:
        q += " AND batch_id=?"
        args = (batch,)
    n = 0
    for r in conn.execute(q, args).fetchall():
        if _drop_old_entry(r["track_id"], r["old_path"], r["new_path"], r["old_plex_path"], r["new_plex_path"]):
            conn.execute("UPDATE rename_moves SET purged_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            n += 1
    return n


# ---- Leftover folders: folders with no songs in them (what a move leaves behind) ----

class LeftoverBody(BaseModel):
    paths: list[str]
    confirm: bool = False


def _has_audio(d: str) -> bool:
    for _dp, _dn, files in os.walk(d):
        if any(os.path.splitext(f)[1].lower() in _rename.AUDIO for f in files):
            return True
    return False


def _find_leftovers(root: str):
    """Top-most folders under root that hold no song anywhere inside. Hidden folders are skipped."""
    out = []
    for dp, dn, _files in os.walk(root):
        dn[:] = sorted(d for d in dn if not d.startswith("."))
        keep = []
        for d in dn:
            full = os.path.join(dp, d)
            if _has_audio(full):
                keep.append(d)
            else:
                out.append(full)
        dn[:] = keep
    return out


@app.get("/folders/leftovers", dependencies=[Depends(auth)])
def folders_leftovers():
    def go():
        rows = []
        for croot, proot in _library_roots():
            for d in _find_leftovers(croot):
                names = []
                for dp, _dn, files in os.walk(d):
                    names += [os.path.relpath(os.path.join(dp, f), d) for f in files]
                rows.append({"path": d, "plex_path": _rename.to_plex_path(d, croot, proot), "files": names[:20],
                             "file_count": len(names)})
        return rows
    return _plex(go)


@app.post("/folders/leftovers/remove", dependencies=[Depends(auth)])
def folders_leftovers_remove(b: LeftoverBody):
    """Empty folders are removed. A folder with only covers or other non-song files goes to the hidden .pmp-trash folder."""
    if not b.confirm:
        raise HTTPException(400, "confirm first")

    def go():
        roots = [c for c, _ in _library_roots()]
        removed, trashed, errors = 0, 0, []
        for d in b.paths:
            d = os.path.normpath(d)
            if not any(d.startswith(r.rstrip("/") + "/") for r in roots) or "/." in d or not os.path.isdir(d):
                errors.append({"path": d, "error": "not a folder inside the library"})
                continue
            if _has_audio(d):
                errors.append({"path": d, "error": "a song is in there now, left alone"})
                continue
            try:
                if not any(files for _dp, _dn, files in os.walk(d)):
                    _shutil.rmtree(d)
                    removed += 1
                else:
                    trash = os.path.join(_tags.MUSIC_ROOT, ".pmp-trash")
                    os.makedirs(trash, exist_ok=True)
                    _shutil.move(d, os.path.join(trash, f"folder_{_uuid.uuid4().hex[:8]}_{os.path.basename(d)}"))
                    trashed += 1
            except Exception as e:
                errors.append({"path": d, "error": str(e)})
        return {"removed": removed, "trashed": trashed, "errors": errors, "rescan": _rescan()}
    return _plex(go)


@app.post("/rename/purge_old", dependencies=[Depends(auth)])
def rename_purge_old():
    return {"removed": _purge_old()}


def _remap_batch(batch: str, target: str):
    """Point the play history at the songs' current Plex ids (Plex gives moved files new ids). Returns (done, total)."""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM rename_moves WHERE batch_id=? AND kind='track'", (batch,)).fetchall()
    done = 0
    for r in rows:
        want = r["new_plex_path"] if target == "new" else r["old_plex_path"]
        if not want:
            done += 1
            continue
        cur_id, found = r["cur_id"], None
        try:
            it = plex.server().fetchItem(int(cur_id))
            if it.media[0].parts[0].file == want:
                found = cur_id
        except Exception:
            pass
        if found is None:
            try:
                for al in plex.music().searchAlbums(title=r["album_title"] or ""):
                    for t in al.tracks():
                        if t.media[0].parts[0].file == want:
                            found = str(t.ratingKey)
                            break
                    if found:
                        break
            except Exception:
                pass
        if found is None:
            continue
        if found != cur_id:
            for tbl in ("plays", "feedback", "flags", "outro_points", "plex_history", "song_moods", "song_mood_meta"):
                try:
                    conn.execute(f"UPDATE OR REPLACE {tbl} SET track_id=? WHERE track_id=?", (found, cur_id))
                except Exception:
                    pass
            conn.execute("UPDATE rename_moves SET cur_id=? WHERE id=?", (found, r["id"]))
            conn.commit()
        done += 1
    return done, len(rows)


def _remap_loop(batch: str, target: str):
    import time
    for _ in range(40):  # Plex needs a little while to notice the moved files; try for about 20 minutes
        time.sleep(30)
        try:
            done, total = _remap_batch(batch, target)
            if target == "new":
                _purge_old(batch)
            if done >= total:
                return
        except Exception:
            pass


@app.post("/rename/remap/{batch_id}", dependencies=[Depends(auth)])
def rename_remap(batch_id: str):
    conn = db.connect()
    b = conn.execute("SELECT * FROM rename_batches WHERE id=?", (batch_id,)).fetchone()
    if not b:
        raise HTTPException(404, "unknown batch")
    done, total = _plex(lambda: _remap_batch(batch_id, "old" if b["undone_at"] else "new"))
    return {"linked": done, "total": total}


@app.get("/rename/log", dependencies=[Depends(auth)])
def rename_log():
    conn = db.connect()
    out = []
    for b in conn.execute("SELECT * FROM rename_batches ORDER BY created_at DESC LIMIT 50").fetchall():
        rows = conn.execute("SELECT * FROM rename_moves WHERE batch_id=? AND kind='track'", (b["id"],)).fetchall()
        tgt = "old_plex_path" if b["undone_at"] else "new_plex_path"
        out.append({"batch_id": b["id"], "name": b["name"], "scope": b["scope"], "at": b["created_at"], "files": len(rows),
                    "undone": b["undone_at"] is not None})
    return out


@app.post("/rename/undo/{batch_id}", dependencies=[Depends(auth)])
def rename_undo(batch_id: str):
    conn = db.connect()
    b = conn.execute("SELECT * FROM rename_batches WHERE id=? AND undone_at IS NULL", (batch_id,)).fetchone()
    if not b:
        raise HTTPException(404, "nothing to undo")
    rows = conn.execute("SELECT * FROM rename_moves WHERE batch_id=? AND undone_at IS NULL ORDER BY id DESC", (batch_id,)).fetchall()
    restored, errors, new_dirs = 0, [], []
    for r in rows:
        try:
            if not os.path.exists(r["new_path"]):
                raise FileNotFoundError("the renamed file is no longer there")
            _rename.move_file(r["new_path"], r["old_path"])
            new_dirs.append(os.path.dirname(r["new_path"]))
            conn.execute("UPDATE rename_moves SET undone_at=? WHERE id=?", (now(), r["id"]))
            conn.commit()
            restored += 1
        except Exception as e:
            errors.append({"file": os.path.basename(r["new_path"]), "error": str(e)})

    def go():
        pairs = [(r["new_plex_path"], r["new_path"]) for r in rows if r["kind"] == "track" and r["new_plex_path"]]
        for c, _ in _roots_with(pairs):
            _rename.prune_empty([d for d in new_dirs if d.startswith(c + "/")], c)
    try:
        _plex(go)
    except HTTPException:
        pass
    if not errors:
        conn.execute("UPDATE rename_batches SET undone_at=? WHERE id=?", (now(), batch_id))
        conn.commit()
    rescan = _rescan()
    _threading.Thread(target=_remap_loop, args=(batch_id, "old"), daemon=True).start()
    return {"restored": restored, "errors": errors, "rescan": rescan}


# --- web app (served last so it never shadows an API route) ---
from fastapi.staticfiles import StaticFiles as _StaticFiles  # noqa: E402

_WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


# ---- Merge artists: fold "X feat. Y" / "X x Y" / misspelt names into one artist (tags rewritten, files moved) ----

from . import merge as _merge  # noqa: E402

MERGE_BATCH = 25
_merge_state = {}                     # merge id -> {done, total, step}
_hint_state = {"running": False, "done": 0, "total": 0, "error": None}


def _merge_artist_list():
    """Every artist with its song count. Read from Plex at most every 5 minutes."""
    def go():
        out, off = [], 0
        while True:
            page = plex.page_raw("artist", off, 1000)
            out += [{"id": str(a.ratingKey), "name": a.title, "count": plex.field(a, "leafCount", 0) or 0} for a in page]
            if len(page) < 1000:
                return out
            off += 1000
    return _plex(lambda: plex.cached(("merge-artists",), go, 300))


def _merge_lookups(conn):
    keep = {r["name"] for r in conn.execute("SELECT name FROM keep_artists")}
    dismissed = {r["pair"] for r in conn.execute("SELECT pair FROM merge_dismissed")}
    hints = {r["pair"]: {"same": bool(r["same"]), "reason": r["reason"] or ""} for r in conn.execute("SELECT * FROM merge_hints")}
    return keep, dismissed, hints


@app.get("/merge/suggestions", dependencies=[Depends(auth)])
def merge_suggestions():
    """Merge suggestions for Find messy artists: combined names with a library artist in them, and near-matches.
    Unclear near-matches carry the local model's hint once it has been asked (POST /merge/hints)."""
    conn = db.connect()
    keep, dismissed, hints = _merge_lookups(conn)
    sugg = _merge.suggestions(_merge_artist_list(), keep, dismissed, hints)
    unchecked = sum(1 for s in sugg if s["kind"] == "near" and not s["exact"] and not s["hint"])
    return {"suggestions": sugg, "unchecked": unchecked, "hints": dict(_hint_state)}


class MergePair(BaseModel):
    a: str
    b: str
    undo: bool = False


@app.post("/merge/dismiss", dependencies=[Depends(auth)])
def merge_dismiss(p: MergePair):
    """"Not the same": never suggest this pair again (undo brings it back)."""
    conn = db.connect()
    k = _merge.pair_key(p.a, p.b)
    if p.undo:
        conn.execute("DELETE FROM merge_dismissed WHERE pair=?", (k,))
    else:
        conn.execute("INSERT OR REPLACE INTO merge_dismissed(pair, at) VALUES(?,?)", (k, now()))
    conn.commit()
    return {"ok": True}


@app.post("/merge/hints", dependencies=[Depends(auth)])
def merge_hints_start():
    """Ask the local model about the unclear near-matches that have no hint yet, 20 pairs at a time, in the
    background. Only a hint: nothing is merged without the user."""
    from . import llmcfg, staged
    if _hint_state["running"]:
        return dict(_hint_state)
    conn = db.connect()
    base, key, model = llmcfg.effective(conn)
    if not base or not model:
        raise HTTPException(400, "set up the AI model in Settings > AI model first")
    keep, dismissed, hints = _merge_lookups(conn)
    pairs = [(s["main"]["name"], s["folds"][0]["name"]) for s in _merge.suggestions(_merge_artist_list(), keep, dismissed, hints)
             if s["kind"] == "near" and not s["exact"] and not s["hint"]]
    _hint_state.update(running=True, done=0, total=len(pairs), error=None)

    def run():
        try:
            for i in range(0, len(pairs), 20):
                chunk = pairs[i:i + 20]
                msgs = [{"role": "system", "content": _merge.HINT_SYSTEM + (" /no_think" if staged._nothink(model) else "")},
                        {"role": "user", "content": _merge.hint_prompt(chunk)}]
                try:
                    reply = staged._ask(base, key, model, msgs, timeout=300, max_tokens=staged.REPLY_TOKENS)
                except Exception as e:  # noqa: BLE001  (model unreachable: stop, keep what was learned)
                    _hint_state["error"] = f"the model did not answer: {e}"
                    return
                c = db.connect()
                for k, v in _merge.parse_hints(reply, chunk).items():
                    c.execute("INSERT OR REPLACE INTO merge_hints(pair, same, reason, model, checked_at) VALUES(?,?,?,?,?)",
                              (k, int(v["same"]), v["reason"], model, now()))
                c.commit()
                _hint_state["done"] = min(len(pairs), i + len(chunk))
        finally:
            _hint_state["running"] = False
    threading.Thread(target=run, daemon=True).start()
    return dict(_hint_state)


@app.get("/merge/hints", dependencies=[Depends(auth)])
def merge_hints_status():
    return dict(_hint_state)


class MergePreviewBody(BaseModel):
    main_id: str
    artist_ids: list[str]             # every artist in the merge, the main one included


def _copy_info(t, files, kinds, expl):
    f = files.get(t["id"])
    return {"track_id": t["id"], "title": t["title"], "album": t.get("album"), "album_id": t.get("album_id"),
            "number": t.get("number"), "duration_s": t.get("duration_s"), "codec": f["codec"] if f else None,
            "bitrate": f["bitrate"] if f else None, "kind": _checks_kind_name(kinds.get(t["id"])), "explicit": expl.get(t["id"])}


def _checks_kind_name(rank):
    from . import checks
    return checks.KIND_NAMES[rank if rank is not None else checks.ALBUM]


def _merge_plan(main_id: str, artist_ids: list[str], with_paths: bool = True):
    """Every song in the merge with its tags before and after, where its file goes, and any duplicate it would make."""
    from . import checks
    ids = list(dict.fromkeys([main_id] + list(artist_ids)))
    if len(ids) < 2:
        raise HTTPException(400, "pick at least two artists")
    names = {a["id"]: a["name"] for a in _merge_artist_list()}
    for i in ids:
        if i not in names:
            names[i] = _plex(lambda i=i: plex.server().fetchItem(int(i)).title)
    main = names[main_id]
    conn = db.connect()
    trashed = {r["track_id"] for r in conn.execute("SELECT track_id FROM trashed_files WHERE restored_at IS NULL")}
    tracks = [t for t in _plex(mix_job.all_tracks) if t.get("artist_id") in ids and t["id"] not in trashed]
    fold_songs = [t for t in tracks if t["artist_id"] != main_id]
    main_songs = [t for t in tracks if t["artist_id"] == main_id]
    if len(fold_songs) > 500:
        raise HTTPException(400, f"{len(fold_songs)} songs to merge; at most 500 at a time (merge fewer artists at once)")
    files = {r["track_id"]: dict(r) for r in conn.execute("SELECT track_id, bitrate, codec, path FROM check_tracks")}
    expl = {r["track_id"]: r["explicit"] for r in conn.execute("SELECT track_id, explicit FROM explicit_known")}
    kinds = checks.release_kinds([{**t, "track_id": t["id"], "path": (files.get(t["id"]) or {}).get("path", "")} for t in tracks],
                                 releases.get(conn))

    def where(tid, change):
        if not with_paths:
            return {}
        ch = TagChange(track_id=tid, **change)
        row, path = _plan(ch)
        out = {"status": row["status"] if row["status"] != "no change" else "ok", "from_full": None, "to_full": None}
        if not path or row["status"] not in ("ok", "no change"):
            return out
        before = _tags.read_tags(path)
        merged = {**before, **row["after"]}
        _t, plex_path, _p = _track_file(tid)
        roots = _roots_with([(plex_path, path)])
        plan = _rename.plan_tracks([{"track_id": tid, "title": merged.get("title"), "path": path, "tags": merged}],
                                   [c for c, _ in roots], allow_unnumbered=True)[0]
        pairs = dict(roots)
        croot = next((c for c in pairs if path.startswith(c + "/")), None)
        if croot:
            out["from_full"] = _rename.to_plex_path(path, croot, pairs[croot])
            out["to_full"] = _rename.to_plex_path(plan["new"], croot, pairs[croot]) if plan["new"] else out["from_full"]
        if plan["status"] not in ("ok", "no change"):
            out["status"] = plan["status"]
        return out

    songs = []
    for t in sorted(fold_songs, key=lambda t: (names[t["artist_id"]].lower(), (t.get("album") or "").lower(), t.get("number") or 0)):
        fold = names[t["artist_id"]]
        cur = {"title": t["title"], "artist": t.get("track_artist") or t.get("artist"), "album_artist": t.get("artist")}
        change = _merge.plan_song(main, cur, fold)
        new_t = change.get("title", t["title"])
        dup = _merge.find_duplicate(t, new_t, main_songs)
        row = {"track_id": t["id"], "title": t["title"], "new_title": new_t, "artist_before": cur["artist"],
               "album_artist_before": cur["album_artist"], "fold": fold, "album": t.get("album"), "change": change,
               "dup": {"existing": _copy_info(dup, files, kinds, expl), "incoming": _copy_info(t, files, kinds, expl)} if dup else None}
        if change:
            try:
                row.update(_plex(lambda t=t, change=change: where(t["id"], change)))
            except HTTPException as e:      # one unreadable song is marked, it does not stop the preview
                row.update(status=f"cannot check this file: {e.detail}", from_full=None, to_full=None)
        else:
            row["status"] = "ok"
        songs.append(row)
    fixes = []
    for t in main_songs:
        cur = {"title": t["title"], "artist": t.get("track_artist") or main, "album_artist": t.get("artist")}
        if not _merge.needs_tag_fix(main, cur["artist"]):
            continue
        change = _merge.plan_song(main, cur, None)
        if change:
            fixes.append({"track_id": t["id"], "title": t["title"], "new_title": change.get("title", t["title"]),
                          "artist_before": cur["artist"], "album": t.get("album"), "change": change})
    return {"main": {"id": main_id, "name": main},
            "artists": [{"id": i, "name": names[i], "count": sum(1 for t in tracks if t["artist_id"] == i)} for i in ids],
            "songs": songs, "tag_fixes": fixes}


@app.post("/merge/preview", dependencies=[Depends(auth)])
def merge_preview(b: MergePreviewBody):
    """What a merge would do, song by song. Writes nothing."""
    try:
        return _merge_plan(b.main_id, b.artist_ids)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001  (say what went wrong instead of a bare HTTP 500)
        raise HTTPException(500, f"could not build the preview: {type(e).__name__}: {e}")


class MergeApplyBody(BaseModel):
    main_id: str
    artist_ids: list[str]
    song_ids: list[str]               # ticked songs of the folded-in artists
    tag_fix_ids: list[str] = []       # ticked songs already under the main artist
    dup_actions: dict[str, str] = {}  # incoming song id -> old (keep existing) | new (keep incoming) | both | all (trash both)
    confirm_backup: bool = False


@app.post("/merge/apply", dependencies=[Depends(auth)])
def merge_apply(b: MergeApplyBody):
    """Run the merge in the background, in batches of 25: write the tags, move the files, re-link history.
    Duplicate choices are applied first (copies go to the cleanup trash, never erased). Poll GET /merge/{id}."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    plan = _merge_plan(b.main_id, b.artist_ids, with_paths=False)
    conn = db.connect()
    mid = _uuid.uuid4().hex[:12]
    folds = [a for a in plan["artists"] if a["id"] != b.main_id]
    conn.execute("INSERT INTO artist_merges(id, main_id, main_name, folds, created_at, status, songs, tag_fixes, batches, trashed, errors) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (mid, b.main_id, plan["main"]["name"], _json.dumps([{"id": a["id"], "name": a["name"]} for a in folds]), now(),
                  "running", 0, 0, "[]", "[]", "[]"))
    conn.commit()
    pick = set(b.song_ids)
    _merge_state[mid] = {"done": 0, "total": 0, "step": "Starting"}

    def run():
        c = db.connect()
        batches, errors, trashed = [], [], []
        st = _merge_state[mid]

        def save(status="running"):
            c.execute("UPDATE artist_merges SET batches=?, errors=?, trashed=?, status=? WHERE id=?",
                      (_json.dumps(batches), _json.dumps(errors), _json.dumps(trashed), status, mid))
            c.commit()
        try:
            # 1. duplicate choices: copies go to the cleanup trash, and a copy you chose not to keep is not merged
            to_trash, skip = [], set()
            for s in plan["songs"]:
                act = b.dup_actions.get(s["track_id"]) if s["dup"] else None
                if not s["dup"] or s["track_id"] not in pick:
                    continue
                ex = s["dup"]["existing"]["track_id"]
                if act == "old":
                    to_trash.append(s["track_id"]); skip.add(s["track_id"])
                elif act == "new":
                    to_trash.append(ex)
                elif act == "all":
                    to_trash += [s["track_id"], ex]; skip.add(s["track_id"])
                elif act != "both":
                    skip.add(s["track_id"])       # no choice made: left alone, never overwritten
            if to_trash:
                st["step"] = "Moving duplicate copies to the trash"
                r = files_delete(DeleteBody(track_ids=to_trash, confirm=True))
                errors.extend(r.get("errors", []))
                trashed.extend([x for x in to_trash if not any(e["track_id"] == x for e in r.get("errors", []))])
            # 2. the songs, in batches of 25
            todo = [s for s in plan["songs"] if s["track_id"] in pick and s["track_id"] not in skip and s["change"]]
            fixes = [f for f in plan["tag_fixes"] if f["track_id"] in set(b.tag_fix_ids)]
            st["total"] = len(todo) + len(fixes)
            c.execute("UPDATE artist_merges SET songs=?, tag_fixes=? WHERE id=?", (len(todo), len(fixes), mid))
            c.commit()
            work = [("move", s) for s in todo] + [("tags", f) for f in fixes]
            for i in range(0, len(work), MERGE_BATCH):
                chunk = work[i:i + MERGE_BATCH]
                st["step"] = f"Batch {i // MERGE_BATCH + 1} of {(len(work) + MERGE_BATCH - 1) // MERGE_BATCH}"
                res = tags_apply(ApplyBody(changes=[TagChange(track_id=x["track_id"], **x["change"]) for _k, x in chunk],
                                           confirm_backup=True))
                errors.extend(res["errors"])
                bad = {e["track_id"] for e in res["errors"]}
                ren = None
                move_ids = [x["track_id"] for k, x in chunk if k == "move" and x["track_id"] not in bad]
                if move_ids:
                    for _try in range(60):        # another rename may be running; wait for it
                        try:
                            mv = rename_apply(RenameBody(scope="tracks", id=",".join(move_ids), confirm_backup=True))
                            break
                        except HTTPException as e:
                            if e.status_code != 409:
                                raise
                            time.sleep(5)
                    else:
                        raise RuntimeError("another rename kept running")
                    errors.extend(mv.get("errors", []))
                    ren = mv.get("batch_id")
                batches.append({"tag_batch": res["batch_id"], "rename_batch": ren, "songs": len(chunk)})
                st["done"] = min(st["total"], i + len(chunk))
                save()
            # 3. what Prex keeps per artist follows the merge
            fold_ids = [a["id"] for a in folds]
            q = ",".join("?" * len(fold_ids))
            c.execute(f"UPDATE OR IGNORE credit_overrides SET artist_id=? WHERE artist_id IN ({q})", [b.main_id] + fold_ids)
            c.execute(f"UPDATE plays SET artist_id=? WHERE artist_id IN ({q})", [b.main_id] + fold_ids)
            c.execute(f"UPDATE plex_history SET artist_id=? WHERE artist_id IN ({q})", [b.main_id] + fold_ids)
            c.commit()
            plex._cache.clear()
            t = threading.Timer(300, lambda: _start_credits(force=True))   # once Plex has read the moved files
            t.daemon = True
            t.start()
            st["step"] = "Done"
            save("done")
        except Exception as e:  # noqa: BLE001
            errors.append({"track_id": "", "error": str(getattr(e, "detail", e))})
            st["step"] = "Stopped"
            save("failed")
    threading.Thread(target=run, daemon=True).start()
    return {"id": mid}


def _merge_row(r):
    st = _merge_state.get(r["id"], {})
    return {"id": r["id"], "main": r["main_name"], "folds": _json.loads(r["folds"]), "at": r["created_at"],
            "status": r["status"], "songs": r["songs"], "tag_fixes": r["tag_fixes"], "batches": _json.loads(r["batches"]),
            "trashed": len(_json.loads(r["trashed"] or "[]")), "errors": _json.loads(r["errors"] or "[]"),
            "undone": bool(r["undone_at"]), "done": st.get("done"), "total": st.get("total"), "step": st.get("step")}


@app.get("/merge/log", dependencies=[Depends(auth)])
def merge_log():
    return [_merge_row(r) for r in db.connect().execute("SELECT * FROM artist_merges ORDER BY created_at DESC LIMIT 50")]


@app.get("/merge/{merge_id}", dependencies=[Depends(auth)])
def merge_status(merge_id: str):
    r = db.connect().execute("SELECT * FROM artist_merges WHERE id=?", (merge_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such merge")
    return _merge_row(r)


@app.post("/merge/undo/{merge_id}", dependencies=[Depends(auth)])
def merge_undo(merge_id: str, batch: int | None = None):
    """Undo a whole merge (newest batch first) or one batch: files move back, then the old tags are restored.
    Copies sent to the trash by duplicate choices stay there (restore them from Trash)."""
    conn = db.connect()
    r = conn.execute("SELECT * FROM artist_merges WHERE id=?", (merge_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such merge")
    if r["status"] == "running":
        raise HTTPException(409, "this merge is still running")
    batches = _json.loads(r["batches"])
    picks = [batches[batch]] if batch is not None else list(reversed(batches))
    out = []
    for bt in picks:
        if bt.get("undone"):
            continue
        try:
            out.append(edit_undo(tag_batch=bt.get("tag_batch"), rename_batch=bt.get("rename_batch")))
        except HTTPException as e:
            out.append({"error": e.detail})
        bt["undone"] = True
    left = [x for x in batches if not x.get("undone")]
    conn.execute("UPDATE artist_merges SET batches=?, undone_at=? WHERE id=?",
                 (_json.dumps(batches), None if left else now(), merge_id))
    conn.commit()
    return {"undone": len(out), "results": out}


@app.get("/", include_in_schema=False)
def web_root():
    return RedirectResponse("/web/", status_code=307)


class _FreshStatic(_StaticFiles):
    """The web files are re-checked on every load, so a redeploy shows up without a hard refresh."""
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


if os.path.isdir(_WEB_DIR):
    app.mount("/web", _FreshStatic(directory=_WEB_DIR, html=True), name="web")
