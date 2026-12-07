"""AI playlist from a typed prompt, e.g. "mostly Logic and Eminem, plus songs like those".

Artists named in the prompt that exist in the library become the focus. A spread of other artists
(one or two songs each, favouring songs you like) is added so the model can pick "songs like those".
The model picks and orders; the result is saved as a Plex playlist. Pure functions are unit tested.
"""
import difflib
import random
import re
import threading
import time

from . import activity, db, mix, mix_job, plex
from .ranking import Tier, TrackHistory, rank

FOCUS_MAX = 70
STEPS = 5
ARTIST_TIMEOUT = 180     # seconds for the first model call; if it fails we carry on with a random slice
SONG_TIMEOUT = 300
state = {"running": False, "error": None, "result": None, "step": 0, "steps": STEPS, "stage": "", "started": 0.0, "gen": 0}


class Cancelled(Exception):
    pass


def _stage(n, text, gen=None):
    if gen is not None and gen != state["gen"]:
        raise Cancelled()
    state.update(step=n, stage=text)
_lock = threading.Lock()


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def named_artists(prompt, artists):
    """Library artist names that appear in the prompt (longest names first, no overlaps).
    Exact whole words first, then close spellings, so "denzel cury" still finds Denzel Curry."""
    p = f" {_norm(prompt)} "
    names = sorted({a for a in artists if a}, key=len, reverse=True)
    found = []
    for name in names:
        n = _norm(name)
        if len(n) >= 2 and f" {n} " in p:
            found.append(name)
            p = p.replace(f" {n} ", " ")
    words = p.split()
    for name in names:
        n = _norm(name)
        if len(n) < 6 or name in found:
            continue
        k = len(n.split())
        for i in range(len(words) - k + 1):
            cand = " ".join(words[i:i + k])
            if abs(len(cand) - len(n)) > 2:
                continue
            m = difflib.SequenceMatcher(None, cand, n)
            if cand[:1] == n[:1] and m.quick_ratio() >= 0.82 and m.ratio() >= 0.82:
                found.append(name)
                words[i:i + k] = [""] * k
                break
    return found


def focus_share(prompt, matched):
    """How much of the playlist should be the named artists, read from the wording. "Mostly" is most of it,
    "a little" is a sprinkle, and anything else is about half, so "and similar" really brings in other artists."""
    p = _norm(prompt)
    if re.search(r"\b(only|just|nothing but)\b", p):
        return 0.9
    if re.search(r"\b(mostly|mainly|heavy|lots of|a lot of)\b", p):
        return 0.7
    if re.search(r"\b(a little|a bit of|a few|some|sprinkle|touch of|little bit)\b", p):
        return 0.25
    return 0.45 if matched else 0.0


def rebalance(picked, pool, target_focus, max_other):
    """Make the model's picks follow the wanted balance. If it took too many named-artist songs, swap the surplus
    for songs by other artists from the pool, never more than max_other from one of them."""
    chosen = list(picked)
    ids = {t["id"] for t in chosen}
    nf = sum(1 for t in chosen if t["bucket"] == "focus")
    if nf <= target_focus + 2:
        return chosen
    per = {}
    for t in chosen:
        if t["bucket"] != "focus":
            per[t["artist"]] = per.get(t["artist"], 0) + 1
    spare = [t for t in pool if t["bucket"] != "focus" and t["id"] not in ids]
    add = []
    for t in spare:
        if len(add) >= nf - target_focus:
            break
        if per.get(t["artist"], 0) >= max_other:
            continue
        per[t["artist"]] = per.get(t["artist"], 0) + 1
        add.append(t)
    drop = len(add)
    if not drop:
        return chosen
    out, removed = [], 0
    for t in reversed(chosen):                       # the later named-artist picks go first
        if t["bucket"] == "focus" and removed < drop:
            removed += 1
            continue
        out.append(t)
    out.reverse()
    # spread the new songs through the list instead of piling them at the end
    step = max(1, len(out) // (len(add) + 1))
    for k, t in enumerate(add, 1):
        out.insert(min(len(out), k * step + k - 1), t)
    return out


def _params(variety):
    """variety 0..100 -> how wide the first pass looks and how many songs each chosen artist adds."""
    v = min(max(int(variety), 0), 100)
    return {"sample": 150 + v * 3, "chosen": 15 + v * 3 // 10, "per_artist": 2 + v // 40, "max_per_artist": 3 if v < 50 else 2}


def split_library(tracks, stats, prompt, rng=None):
    """Returns (matched_names, focus_tracks, others) where others maps artist -> eligible tracks."""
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
    return matched, focus, others


_ORDER = {"loved": 0, "liked": 1, "neutral": 2, "skipped": 3}


def sample_artists(others, variety, rng=None):
    """A random slice of the other artists for pass one. Low variety leans to artists you like; high is closer to random."""
    rng = rng or random.Random()
    n = _params(variety)["sample"]
    names = list(others)
    rng.shuffle(names)
    lean = max(0.0, 1 - variety / 100) * 0.6          # share of the sample taken from artists with liked songs
    liked = [a for a in names if any(t["tier"] in ("loved", "liked") for t in others[a])]
    take = liked[: int(n * lean)]
    seen = set(take)
    take += [a for a in names if a not in seen][: n - len(take)]
    return take[:n]


def build_artist_messages(names, prompt, matched, count, model=""):
    lines = "\n".join(f"{i}|{mix._clip(a, 30)}" for i, a in enumerate(names, 1))
    named = ", ".join(matched) if matched else "none"
    system = (
        f'A playlist is being built from this request: "{prompt}". The named artists ({named}) are already included. '
        f"Each line is: number|artist. Choose up to {count} artists from the list whose sound best fits the request "
        "and the named artists, including less obvious fits. "
        'Use only the numbers shown. Reply with ONLY JSON like {"ids":[12,5,88]} and nothing else.'
    )
    if "qwen3" in (model or "").lower():
        system += " /no_think"
    return [{"role": "system", "content": system}, {"role": "user", "content": lines + ("\n/no_think" if "qwen3" in (model or "").lower() else "")}]


def build_pool(focus, others, chosen, length, variety, rng=None, prompt=""):
    """Pass two: the focus songs plus a few songs from each chosen artist. Items get bucket 'focus' or 'other'."""
    rng = rng or random.Random()
    pr = _params(variety)
    rng.shuffle(focus)
    share = focus_share(prompt, bool(focus)) if prompt else 0.45
    focus = sorted(focus, key=lambda t: _ORDER.get(t["tier"], 2))[: min(FOCUS_MAX, int(length * max(share, 0.3)) + 12)]
    room = max(mix.POOL_MAX - len(focus), 30)
    picks = []
    for a in chosen:
        lst = list(others.get(a, []))
        rng.shuffle(lst)
        lst.sort(key=lambda t: _ORDER.get(t["tier"], 2))
        picks += lst[: pr["per_artist"]]
    rng.shuffle(picks)
    pool = [dict(t, bucket="focus") for t in focus] + [dict(t, bucket="other") for t in picks[:room]]
    rng.shuffle(pool)
    return pool


def build_messages(pool, length, prompt, matched, model="", variety=50):
    want_f = round(length * focus_share(prompt, bool(matched)))
    lines = "\n".join(
        f'{i}|{mix._clip(t.get("artist"), 24)} - {mix._clip(t["title"], 36)} [{"f" if t["bucket"] == "focus" else "o"}]'
        for i, t in enumerate(pool, 1))
    named = ", ".join(matched) if matched else "none found in the library"
    system = (
        f"You build a playlist from this request: \"{prompt}\". Each line is: number|artist - title [f or o]. "
        f"f = by an artist the request names ({named}). o = another artist. "
        f"Choose exactly {length} tracks: about {want_f} with f and about {length - want_f} with o"
        + (" (all o tracks should be other artists that fit the sound, as many different artists as possible). " if want_f < length else ". ")
        + "Follow the request's balance. "
        "Pick the o tracks that best match the sound and style of the named artists and the request. "
        f"Use at most {_params(variety)['max_per_artist']} songs from any one artist that is not named, so the playlist stays varied. "
        "Order them for a good flow and avoid the same artist back to back. "
        'Use only the numbers shown. Reply with ONLY JSON like {"ids":[12,5,88]} and nothing else.'
    )
    if "qwen3" in (model or "").lower():
        system += " /no_think"
    return [{"role": "system", "content": system}, {"role": "user", "content": lines + ("\n/no_think" if "qwen3" in (model or "").lower() else "")}]


def _title(prompt):
    t = " ".join(prompt.split())
    return "Prex: " + (t if len(t) <= 50 else t[:49] + "…")


def _ask(base, key, model, msgs, timeout, max_tokens, retry=True):
    """Ask the model. Reasoning is switched off and the reply capped so a small model cannot spend minutes thinking."""
    last_ex = None
    for attempt in range(2 if retry else 1):
        try:
            return mix.call_model(base, key, model, msgs, timeout=timeout, max_tokens=max_tokens, no_think="qwen3" in (model or "").lower(), track=True)
        except Exception as e:  # noqa: BLE001
            last_ex = e
            if attempt == 0 and retry:
                time.sleep(5)       # the model may have been loading
    raise RuntimeError(f"the model did not answer ({type(last_ex).__name__}: {last_ex}). Check that the model server (Ollama, LM Studio, ...) is running and the model is loaded.")


def run(prompt, length, variety=50, gen=None, save=True):
    """Make the playlist. Raises on failure. Returns {title, playlist_id, matched, tracks}."""
    base, _key, model = mix_job.llm_config(db.connect())
    activity.start("AI playlist", base, model, " ".join(prompt.split())[:80])
    try:
        out = _run(prompt, length, variety, gen, save)
    except Exception as e:  # noqa: BLE001
        activity.finish(False, e)
        raise
    activity.finish(True, picked=len(out["tracks"]), wanted=length)
    return out


def _run(prompt, length, variety, gen, save):
    conn = db.connect()
    _stage(1, "Reading your library", gen)
    base, key, model = mix_job.llm_config(conn)
    if not base:
        raise RuntimeError("No model server address is set. Add it in Settings > AI model.")
    tracks = mix_job.all_tracks()
    by_id = {t["id"]: t for t in tracks}
    matched, focus, others = split_library(tracks, mix_job.load_stats(conn), prompt)
    pr = _params(variety)
    names = sample_artists(others, variety)
    _stage(2, f"Asking the AI which of {len(names)} artists fit (up to {ARTIST_TIMEOUT}s)", gen)
    chosen = list(names[: pr["chosen"]])          # fallback if the first pass fails: a random slice
    if len(names) > pr["chosen"]:
        try:
            ids = mix.parse_ids(_ask(base, key, model, build_artist_messages(names, prompt, matched, pr["chosen"], model), ARTIST_TIMEOUT, 400, retry=False))
            ok = mix.validate(ids, [{"id": str(i + 1)} for i in range(len(names))], pr["chosen"])
            got = [names[int(i) - 1] for i in (ok or ids) if i.isdigit() and 1 <= int(i) <= len(names)]
            if len(got) >= 5:
                chosen = list(dict.fromkeys(got))[: pr["chosen"]]
        except Exception:  # noqa: BLE001
            pass
    _stage(3, "Gathering songs from those artists", gen)
    pool = build_pool(focus, others, chosen, length, variety, prompt=prompt)
    if len(pool) < 10:
        raise RuntimeError("not enough songs to choose from")
    msgs = build_messages(pool, length, prompt, matched, model, variety)
    _stage(4, f"Asking the AI to pick {length} songs from {len(pool)} (up to {SONG_TIMEOUT}s)", gen)
    reply = _ask(base, key, model, msgs, SONG_TIMEOUT, 700)
    picked = mix.validate(mix.parse_ids(reply), [{"id": str(i + 1)} for i in range(len(pool))], length)
    if picked is None:
        raise RuntimeError("the model returned too few valid songs, try again or reword the request")
    picked_items = [pool[int(i) - 1] for i in picked]
    want_f = round(length * focus_share(prompt, bool(matched)))
    picked_items = rebalance(picked_items, pool, want_f, _params(variety)["max_per_artist"])
    chosen = [by_id[t["id"]] for t in picked_items]
    title = _title(prompt)
    out = {"title": title, "playlist_id": None, "saved": False, "matched": matched, "model": model, "tracks": chosen,
           "artists_considered": len(names), "artists_chosen": len({t.get("artist") for t in chosen})}
    if save:
        _stage(5, "Saving the playlist to Plex", gen)
        out.update(save_playlist(title, chosen))
    return out


def save_playlist(title, tracks):
    """Create (or replace) the Plex playlist. Returns {playlist_id, saved: True}."""
    srv = plex.server()
    items = [srv.fetchItem(int(t["id"])) for t in tracks]
    for old in srv.playlists(playlistType="audio"):      # re-running the same request replaces it
        if old.title == title:
            old.delete()
    pl = srv.createPlaylist(title, items=items)
    return {"playlist_id": str(pl.ratingKey), "saved": True}


def save_last():
    r = state.get("result")
    if not r:
        raise RuntimeError("nothing to save yet")
    r.update(save_playlist(r["title"], r["tracks"]))
    return r


def start(prompt, length, variety=50, save=True):
    if state["running"]:
        return False
    state["gen"] += 1
    gen = state["gen"]

    def go():
        state.update(running=True, error=None, result=None, step=0, stage="Starting", started=time.time())
        try:
            res = run(prompt, length, variety, gen, save)
            if gen == state["gen"]:
                state["result"] = res
        except Cancelled:
            pass
        except Exception as e:  # noqa: BLE001
            if gen == state["gen"]:
                state["error"] = str(e)
        finally:
            if gen == state["gen"]:
                state["running"] = False
    state.update(running=True, error=None, result=None, step=0, stage="Starting", started=time.time())
    threading.Thread(target=go, daemon=True).start()
    return True


def cancel():
    """Stop waiting. A model call already in flight finishes in the background and its answer is thrown away."""
    state["gen"] += 1
    state.update(running=False, error="Cancelled.", stage="")
