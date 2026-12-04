"""AI playlist from a typed prompt, e.g. "mostly Logic and Eminem, plus songs like those".

Artists named in the prompt that exist in the library become the focus. A spread of other artists
(one or two songs each, favouring songs you like) is added so the model can pick "songs like those".
The model picks and orders; the result is saved as a Plex playlist. Pure functions are unit tested.
"""
import random
import re
import threading
import time

from . import db, mix, mix_job, plex
from .ranking import Tier, TrackHistory, rank

FOCUS_MAX = 70
OTHER_PER_ARTIST = 2
state = {"running": False, "error": None, "result": None}
_lock = threading.Lock()


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def named_artists(prompt, artists):
    """Library artist names that appear in the prompt as whole words (longest names first, no overlaps)."""
    p = f" {_norm(prompt)} "
    found = []
    for name in sorted({a for a in artists if a}, key=len, reverse=True):
        n = _norm(name)
        if len(n) >= 2 and f" {n} " in p:
            found.append(name)
            p = p.replace(f" {n} ", " ")
    return found


def build_pool(tracks, stats, prompt, length, rng=None):
    """Returns (pool, matched_artist_names). Each pool item has bucket 'focus' or 'other'."""
    rng = rng or random.Random()
    matched = named_artists(prompt, [t["artist"] for t in tracks])
    want = {_norm(a) for a in matched}
    focus, others = [], {}
    for t in tracks:
        s = stats.get(t["id"], {})
        if s.get("never") or s.get("flag") in ("removal", "broken"):
            continue
        tier = rank(TrackHistory(s.get("grades", []), bool(s.get("like")), False))
        if tier == Tier.AVOID:
            continue
        item = dict(t, tier=tier.value)
        if _norm(t["artist"]) in want:
            focus.append(item)
        else:
            others.setdefault(t["artist"], []).append(item)
    order = {"loved": 0, "liked": 1, "neutral": 2, "skipped": 3}
    rng.shuffle(focus)
    focus.sort(key=lambda t: order.get(t["tier"], 2))
    focus = focus[: min(FOCUS_MAX, max(length * 2, length))]
    room = max(mix.POOL_MAX - len(focus), 30)
    picks = []
    for lst in others.values():
        rng.shuffle(lst)
        lst.sort(key=lambda t: order.get(t["tier"], 2))
        picks += lst[:OTHER_PER_ARTIST]
    rng.shuffle(picks)
    picks.sort(key=lambda t: order.get(t["tier"], 2) > 1)   # liked and loved first, still random within
    pool = [dict(t, bucket="focus") for t in focus] + [dict(t, bucket="other") for t in picks[:room]]
    rng.shuffle(pool)
    return pool, matched


def build_messages(pool, length, prompt, matched, model=""):
    lines = "\n".join(
        f'{i}|{mix._clip(t.get("artist"), 24)} - {mix._clip(t["title"], 36)} [{"f" if t["bucket"] == "focus" else "o"}]'
        for i, t in enumerate(pool, 1))
    named = ", ".join(matched) if matched else "none found in the library"
    system = (
        f"You build a playlist from this request: \"{prompt}\". Each line is: number|artist - title [f or o]. "
        f"f = by an artist the request names ({named}). o = another artist. "
        f"Choose exactly {length} tracks. Follow the request's balance (for example 'mostly' means about 70% f). "
        "Pick the o tracks that best match the sound and style of the named artists and the request. "
        "Order them for a good flow and avoid the same artist back to back. "
        'Use only the numbers shown. Reply with ONLY JSON like {"ids":[12,5,88]} and nothing else.'
    )
    if "qwen3" in (model or "").lower():
        system += " /no_think"
    return [{"role": "system", "content": system}, {"role": "user", "content": lines}]


def _title(prompt):
    t = " ".join(prompt.split())
    return "Prex: " + (t if len(t) <= 50 else t[:49] + "…")


def run(prompt, length):
    """Make the playlist. Raises on failure. Returns {title, playlist_id, matched, tracks}."""
    conn = db.connect()
    base, key, model = mix_job.llm_config(conn)
    if not base:
        raise RuntimeError("LLM_BASE_URL is not set")
    tracks = mix_job.all_tracks()
    by_id = {t["id"]: t for t in tracks}
    pool, matched = build_pool(tracks, mix_job.load_stats(conn), prompt, length)
    if len(pool) < 10:
        raise RuntimeError("not enough songs to choose from")
    msgs = build_messages(pool, length, prompt, matched, model)
    try:
        reply = mix.call_model(base, key, model, msgs)
    except Exception:
        time.sleep(15)
        reply = mix.call_model(base, key, model, msgs)
    picked = mix.validate(mix.parse_ids(reply), [{"id": str(i + 1)} for i in range(len(pool))], length)
    if picked is None:
        raise RuntimeError("the model returned too few valid songs, try again or reword the request")
    chosen = [by_id[pool[int(i) - 1]["id"]] for i in picked]
    srv = plex.server()
    items = [srv.fetchItem(int(t["id"])) for t in chosen]
    title = _title(prompt)
    for old in srv.playlists(playlistType="audio"):      # re-running the same request replaces it
        if old.title == title:
            old.delete()
    pl = srv.createPlaylist(title, items=items)
    return {"title": title, "playlist_id": str(pl.ratingKey), "matched": matched, "model": model, "tracks": chosen}


def start(prompt, length):
    if not _lock.acquire(blocking=False):
        return False

    def go():
        state.update(running=True, error=None, result=None)
        try:
            state["result"] = run(prompt, length)
        except Exception as e:  # noqa: BLE001
            state["error"] = str(e)
        finally:
            state["running"] = False
            _lock.release()
    threading.Thread(target=go, daemon=True).start()
    return True
