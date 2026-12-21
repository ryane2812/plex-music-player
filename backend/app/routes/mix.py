"""Daily Mix, playlists saved for the day, the AI playlist, AI search radio and moods."""
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, mix_job
from ..common import _plex, auth, auth_or_query
from .library import _artist_credits

router = APIRouter()


@router.on_event("startup")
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


@router.get("/mix/settings", dependencies=[Depends(auth)])
def mix_settings():
    from .. import llmcfg
    conn = db.connect()
    base, key, model = mix_job.llm_config(conn)
    out = mix_job.settings(conn)
    models = llmcfg.list_models(base, key) if base else None
    out.update(llmcfg.describe(conn))      # never contains the key itself
    out.update({"endpoint": base, "endpoint_reachable": models is not None, "models": models or []})
    return out


@router.put("/mix/settings", dependencies=[Depends(auth)])
def put_mix_settings(s: MixSettings):
    from .. import llmcfg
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


@router.post("/mix/settings/test", dependencies=[Depends(auth)])
def test_mix_model(t: LlmTest):
    """Test connection with the values typed on the Settings page (before they are saved)."""
    from .. import llmcfg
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


@router.post("/mix/settings/models", dependencies=[Depends(auth)])
def mix_settings_models(t: LlmTest):
    """Get models: ask the server typed on the Settings page which models it has. Works with a wrong or empty model name."""
    from .. import llmcfg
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


@router.get("/mix/activity", dependencies=[Depends(auth)])
def mix_activity():
    """Live tokens and tokens per second while the model works, plus the last finished run."""
    from .. import activity
    return activity.snapshot()


@router.get("/mix/latest", dependencies=[Depends(auth_or_query)])
def mix_latest():
    conn = db.connect()
    m, heard = mix_job.unheard_first(mix_job.latest(conn), mix_job.heard_today(conn))
    return {"generating": mix_job.state["generating"], "stage": mix_job.state.get("stage", ""), "error": mix_job.state["last_error"], "mix": m, "heard_today": heard,
            "last_run": db.get_setting(conn, "mix_last_run")}


@router.post("/mix/generate", dependencies=[Depends(auth)])
def mix_generate():
    """Make a mix now (the nightly job does this by itself). Runs in the background."""
    return {"started": mix_job.start_background()}


class DayBody(BaseModel):
    title: str
    tracks: list[dict]


@router.get("/playlists/day", dependencies=[Depends(auth)])
def day_playlists():
    """Today's "saved for the day" playlists. The day ends at midnight, server time."""
    from .. import daylist
    return daylist.today(db.connect(), mix_job.now_local().date().isoformat())


@router.post("/playlists/day", dependencies=[Depends(auth)])
def day_playlist_save(b: DayBody):
    from .. import daylist
    if not b.title.strip() or not b.tracks or any(not t.get("id") or not t.get("title") for t in b.tracks):
        raise HTTPException(400, "a playlist needs a title and songs")
    daylist.add(db.connect(), mix_job.now_local().date().isoformat(), b.title.strip(), b.tracks)
    return {"ok": True}


class PromptBody(BaseModel):
    prompt: str
    length: int = 40
    variety: int = 50     # 0 stay closer to artists you like .. 100 widest mix
    save: bool = True     # False: just play it, do not create a Plex playlist


@router.post("/playlists/ai", dependencies=[Depends(auth)])
def ai_playlist_start(b: PromptBody):
    """Start building a playlist from a typed request. Poll /playlists/ai/status."""
    from .. import promptmix
    if len(b.prompt.strip()) < 3:
        raise HTTPException(400, "say what you want, like: mostly Logic and Eminem plus similar songs")
    return {"started": promptmix.start(b.prompt.strip(), min(max(b.length, 10), 100), min(max(b.variety, 0), 100), b.save)}


@router.post("/playlists/ai/save", dependencies=[Depends(auth)])
def ai_playlist_save():
    """Save the last AI playlist that was only played, as a Plex playlist."""
    from .. import promptmix
    try:
        return _plex(promptmix.save_last)
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@router.post("/playlists/ai/cancel", dependencies=[Depends(auth)])
def ai_playlist_cancel():
    from .. import promptmix
    promptmix.cancel()
    return {"ok": True}


@router.get("/playlists/ai/status", dependencies=[Depends(auth)])
def ai_playlist_status():
    from .. import promptmix
    st = promptmix.state
    return {"running": st["running"], "error": st["error"], "result": st["result"], "step": st["step"], "steps": st["steps"], "sub": st.get("sub", 0.0),
            "stage": st["stage"], "elapsed_s": int(time.time() - st["started"]) if st["running"] else 0}


_hint_cache = {"n": -1, "names": set()}


def _library_names():
    from .. import airadio
    tracks = mix_job.all_tracks()
    if _hint_cache["n"] != len(tracks) or not _hint_cache["names"]:
        _hint_cache.update(n=len(tracks), names=airadio.library_names(tracks))
    return _hint_cache["names"]


@router.get("/ai/search/hint", dependencies=[Depends(auth)])
def ai_search_hint(q: str):
    """Should the search box offer "Play as AI search"? Only when the text reads like a request, not a plain name."""
    from .. import airadio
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


@router.post("/ai/radio", dependencies=[Depends(auth)])
def ai_radio_start(b: AiRadioIn):
    """Start an AI search radio. If the model is offline, says so and (when an artist is named) plays that artist's radio."""
    from .. import airadio, radio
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


@router.post("/ai/radio/{rid}/next", dependencies=[Depends(auth)])
def ai_radio_next(rid: str, b: AiMoreIn):
    from .. import airadio
    if airadio.load(db.connect(), rid) is None:
        raise HTTPException(404, "this AI radio has ended; start the search again")
    return _plex(lambda: airadio.more(rid, _artist_credits, min(max(b.length, 10), 150), b.exclude))


@router.patch("/ai/radio/{rid}", dependencies=[Depends(auth)])
def ai_radio_update(rid: str, b: AiUpdateIn):
    """Move the shares, pick a preset, or tell it about a skip/heart (live learning for this radio only)."""
    from .. import airadio
    fb = {"track_id": b.track_id, "kind": b.kind} if b.track_id and b.kind in ("skip", "heart", "finish") else None
    try:
        return airadio.update(rid, b.preset, b.shares, fb)
    except KeyError:
        raise HTTPException(404, "this AI radio has ended")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/ai/radio/{rid}", dependencies=[Depends(auth)])
def ai_radio_get(rid: str):
    from .. import airadio
    rec = airadio.load(db.connect(), rid)
    if rec is None:
        raise HTTPException(404, "this AI radio has ended")
    return {"card": airadio.card(rec), "title": f"AI: {rec['label']}"}


@router.post("/ai/radio/{rid}/save", dependencies=[Depends(auth)])
def ai_radio_save(rid: str, b: AiSaveIn):
    """Save what played plus what is queued as a Plex playlist named after the search."""
    from .. import airadio, promptmix
    rec = airadio.load(db.connect(), rid)
    if rec is None:
        raise HTTPException(404, "this AI radio has ended")
    if not b.track_ids:
        raise HTTPException(400, "nothing to save yet")
    title = (b.title or "").strip() or promptmix._title(rec["text"])
    ids = list(dict.fromkeys(b.track_ids))[:500]
    out = _plex(lambda: promptmix.save_playlist(title, [{"id": i} for i in ids]))
    return dict(out, title=title, songs=len(ids))


class MoodsIn(BaseModel):
    moods: list[str]
    energy: str | None = None


@router.get("/moods", dependencies=[Depends(auth)])
def moods_list():
    from .. import moods
    out = moods.summary(db.connect())
    out.update(all=list(moods.MOODS), energy=list(moods.ENERGY), job={k: moods.state[k] for k in ("running", "done", "last", "error")},
               library=len(mix_job.all_tracks()) if mix_job.library_loaded() else None)
    return out


@router.get("/moods/{mood}/songs", dependencies=[Depends(auth)])
def mood_songs(mood: str):
    from .. import moods
    conn = db.connect()
    src = {r["track_id"]: r["source"] for r in conn.execute("SELECT track_id, source FROM song_moods WHERE mood=?", (mood,))}
    by_id = {t["id"]: t for t in _plex(mix_job.all_tracks)}
    return {"mood": mood, "tracks": [dict(by_id[i], mood_source=s) for i, s in src.items() if i in by_id]}


@router.get("/moods/track/{track_id}", dependencies=[Depends(auth)])
def mood_track(track_id: str):
    from .. import moods
    return moods.track_moods(db.connect(), track_id)


@router.put("/moods/track/{track_id}", dependencies=[Depends(auth)])
def mood_track_set(track_id: str, b: MoodsIn):
    from .. import moods
    return moods.set_user(db.connect(), track_id, b.moods, b.energy)


@router.post("/moods/tag-now", dependencies=[Depends(auth)])
def moods_tag_now(limit: int = 100):
    from .. import moods
    return {"started": moods.start_now(min(max(limit, 10), 1000))}


@router.on_event("startup")
async def _start_mood_scheduler():
    import asyncio
    from .. import moods
    asyncio.create_task(moods.scheduler())
