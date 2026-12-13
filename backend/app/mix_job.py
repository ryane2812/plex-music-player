"""Runs the Daily Mix: nightly schedule, manual run, fallback. Uses mix.py for the logic."""
import asyncio
import json
import os
import threading
import time
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from . import activity, db, llmcfg, mix, plex, plexhistory, staged
from .ranking import Grade

TZ = ZoneInfo(os.environ.get("TZ", "America/Chicago"))
WINDOW_START_H, WINDOW_END_H = 3, 5
RETRY_EVERY_S = 15 * 60

_lock = threading.Lock()
state = {"generating": False, "last_error": None, "stage": "", "sub": 0.0}


def now_local():
    return datetime.now(TZ)


def settings(conn):
    return {
        "style": db.get_setting(conn, "mix_style", mix.DEFAULT_STYLE),
        "length": int(db.get_setting(conn, "mix_length", str(mix.DEFAULT_LENGTH))),
        "model": llmcfg.effective(conn)[2],
    }


def llm_config(conn):
    """(address, key, model): values saved in Settings win over the Dockge .env defaults."""
    return llmcfg.effective(conn)


def library_loaded():
    """True once the whole-library song list is in the cache (so all_tracks() answers at once)."""
    return ("page", "track", 0, 500) in plex._cache


_warming = threading.Lock()


def warm_library():
    """Load the whole-library song list in the background, so the first radio, mix or list that needs it is quick."""
    if _warming.locked():
        return
    threading.Thread(target=_quiet_load, daemon=True).start()


def _quiet_load():
    if not _warming.acquire(blocking=False):
        return
    try:
        all_tracks()
    except Exception:  # noqa: BLE001  (Plex not reachable yet; the next caller loads it)
        pass
    finally:
        _warming.release()


def all_tracks():
    out, offset = [], 0
    while True:
        page = plex.page("track", offset, 500)
        out += page
        if len(page) < 500:
            return out
        offset += 500


def load_stats(conn):
    stats = {}
    for r in conn.execute("SELECT track_id, grade FROM plays WHERE grade IS NOT NULL"):
        stats.setdefault(r["track_id"], {"grades": []})["grades"].append(Grade(r["grade"]))
    for r in conn.execute("SELECT * FROM feedback"):
        s = stats.setdefault(r["track_id"], {"grades": []})
        s["like"], s["never"] = bool(r["really_like"]), bool(r["never_play"])
    for r in conn.execute("SELECT track_id, flag FROM flags"):
        stats.setdefault(r["track_id"], {"grades": []})["flag"] = r["flag"]
    return plexhistory.add_to_stats(conn, stats)


def save_mix(conn, day, cfg, source, model, note, tracks):
    conn.execute(
        "INSERT INTO mixes(created_at, day, style, length, source, model, note, tracks) VALUES(?,?,?,?,?,?,?,?)",
        (now_local().isoformat(timespec="seconds"), day, cfg["style"], cfg["length"], source, model, note,
         json.dumps(tracks)))
    conn.commit()


def latest(conn):
    r = conn.execute("SELECT * FROM mixes ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    return {"id": r["id"], "created_at": r["created_at"], "day": r["day"], "style": r["style"], "length": r["length"],
            "source": r["source"], "model": r["model"], "note": r["note"], "tracks": json.loads(r["tracks"])}


def heard_today(conn):
    """Track ids played (not an error) since local midnight."""
    from datetime import datetime, timedelta
    start = now_local().replace(hour=0, minute=0, second=0, microsecond=0)
    since = (start - timedelta(hours=14)).astimezone(timezone.utc).isoformat()   # generous; filtered exactly below
    out = set()
    for r in conn.execute("SELECT track_id, started_at FROM plays WHERE end_reason != 'error' AND started_at >= ?", (since[:10],)):
        try:
            t = datetime.fromisoformat(r["started_at"].replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            if t.astimezone(TZ) >= start:
                out.add(r["track_id"])
        except Exception:  # noqa: BLE001
            continue
    return out


def unheard_first(mix_row, heard):
    """Put the songs not yet played today first, in the mix's own order; heard ones follow. Returns (mix, heard_count)."""
    if not mix_row:
        return mix_row, 0
    tracks = [dict(t, heard=t["id"] in heard) for t in mix_row["tracks"]]
    fresh = [t for t in tracks if not t["heard"]]
    done = [t for t in tracks if t["heard"]]
    if not fresh:      # everything was heard: start over in the original order
        return dict(mix_row, tracks=tracks), len(done)
    return dict(mix_row, tracks=fresh + done), len(done)


def fallback_tracks(conn, length):
    """Yesterday's mix without the songs that were played to the end yesterday."""
    r = conn.execute("SELECT tracks FROM mixes ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    since = (now_local() - timedelta(days=1)).replace(hour=0, minute=0, second=0).isoformat()
    done = {x["track_id"] for x in conn.execute(
        "SELECT track_id FROM plays WHERE end_reason='finished' AND started_at>=?", (since,))}
    left = [t for t in json.loads(r["tracks"]) if t["id"] not in done]
    return left[:length] or None


def generate(note_prefix="", allow_fallback=True):
    """Make today's mix. Returns the saved mix. Raises if there is neither a model result nor a fallback."""
    if not _lock.acquire(blocking=False):
        raise RuntimeError("a mix is already being generated")
    state["generating"], state["last_error"] = True, None
    conn = db.connect()
    try:
        cfg = settings(conn)
        base, key, model = llm_config(conn)
        day = now_local().date().isoformat()
        tracks = all_tracks()
        by_id = {t["id"]: t for t in tracks}
        focus, others, want_f = mix.daily_candidates(tracks, load_stats(conn), cfg["style"], cfg["length"])
        n_cand = len(focus) + sum(len(v) for v in others.values())
        if not n_cand:
            raise RuntimeError("no candidate tracks found")
        run = {"at": now_local().isoformat(timespec="seconds"), "pool": n_cand, "model": model}
        t0 = time.time()
        try:
            if not base:
                raise RuntimeError("No model server address is set. Add it in Settings > AI model.")
            activity.start("Daily Mix", base, model, f"{cfg['style']} style, {cfg['length']} songs from {n_cand} candidates")

            def progress(step, text, sub=0.0):
                state.update(stage=text, sub=sub)
            prompt = (f"a daily music mix in the {cfg['style']} style: about {want_f} of {cfg['length']} songs are favourites the "
                      "listener already loves and the rest are songs they rarely play. Vary the artists and moods for good listening flow")
            final, info = staged.pick_list(base, key, model, prompt, focus, others, cfg["length"], want_f, sample=300, chosen=40,
                                           max_per_artist=2, focus_text="Songs the listener already loves", progress=progress)
            run["valid"] = len(final)
            run["reply"] = (f"{info['short']} of {info['calls']} steps used a fill-in" if info["short"] else "")
            chosen = [by_id[t["id"]] for t in final]
            note = note_prefix + (f"{info['short']} of {info['calls']} model steps gave no usable answer; best-liked songs filled in."
                                  if info["short"] else "")
            save_mix(conn, day, cfg, "llm", f"{base} {model}", note, chosen)
            run["ok"], run["error"] = True, None
            activity.finish(True, picked=len(final), wanted=cfg["length"], pool=n_cand, reply=run["reply"])
        except Exception as e:
            activity.finish(False, str(e), picked=run.get("valid"), wanted=cfg["length"], pool=n_cand, reply=run.get("reply"))
            if not allow_fallback:
                run.update(ok=False, error=str(e))
                raise  # the nightly job retries first and only reuses yesterday's mix on its last try
            fb = fallback_tracks(conn, cfg["length"])
            if fb is None:
                # First ever mix and the model failed: use the pool's best songs so there is something to play.
                best = sorted(focus + [t for v in others.values() for t in v], key=lambda t: staged.ORDER.get(t["tier"], 2))
                fb = [by_id[p["id"]] for p in best[: cfg["length"]]]
                save_mix(conn, day, cfg, "fallback", None, f"model failed, ranked picks used: {e}", fb)
            else:
                save_mix(conn, day, cfg, "fallback", None, f"model failed: {e}", fb)
            state["last_error"] = str(e)
            run.update(ok=False, error=str(e))
        run["seconds"] = round(time.time() - t0)
        db.set_setting(conn, "mix_last_run", run)
        return latest(conn)
    except Exception as e:
        state["last_error"] = str(e)
        try:
            db.set_setting(conn, "mix_last_run", {"at": now_local().isoformat(timespec="seconds"), "ok": False, "error": str(e)})
        except Exception:
            pass
        raise
    finally:
        state.update(generating=False, stage="", sub=0.0)
        _lock.release()


def start_background():
    """Run generate() in a thread (used by the Generate now button)."""
    if state["generating"]:
        return False
    threading.Thread(target=lambda: _quiet(generate, "manual"), daemon=True).start()
    return True


def _quiet(fn, *a):
    try:
        fn(*a)
    except Exception:
        pass


def has_mix_today(conn):
    return conn.execute("SELECT 1 FROM mixes WHERE day=? LIMIT 1", (now_local().date().isoformat(),)).fetchone() is not None


async def scheduler():
    """Between 3 and 5 AM local time, make today's mix if it does not exist yet, retrying every 15 minutes."""
    while True:
        try:
            n = now_local()
            if WINDOW_START_H <= n.hour < WINDOW_END_H and not state["generating"] \
                    and not has_mix_today(db.connect()):
                last_try = n.hour == WINDOW_END_H - 1 and n.minute >= 60 - RETRY_EVERY_S // 60
                await asyncio.to_thread(_quiet, generate, "nightly", last_try)
                await asyncio.sleep(RETRY_EVERY_S)
                continue
        except Exception:
            pass
        await asyncio.sleep(60)
