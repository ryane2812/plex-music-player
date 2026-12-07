"""AI playlist from a typed prompt, e.g. "mostly Logic and Eminem, plus songs like those".

Artists named in the prompt that exist in the library become the focus. The rest is built in stages so every model
call is small: pick artists, then pick albums from those artists, then pick songs from those albums. Each stage is cut
into chunks of a few dozen lines, and if the model gives a chunk no usable answer the best-liked items fill in, so one
bad reply does not sink the playlist. The result is saved as a Plex playlist. Pure functions are unit tested.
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
ARTIST_CHUNK, ALBUM_CHUNK, SONG_CHUNK = 80, 60, 50   # lines per model call
SONGS_PER_ALBUM = 3
CALL_TIMEOUT = 240       # seconds per model call
REPLY_TOKENS = 2400      # room for a reasoning model to think and still answer (the answer itself is tiny)
THINKERS = ("qwen3", "nemotron")      # models told to skip their thinking phase
state = {"running": False, "error": None, "result": None, "step": 0, "steps": STEPS, "sub": 0.0, "stage": "", "started": 0.0, "gen": 0}


class Cancelled(Exception):
    pass


def _stage(n, text, gen=None, sub=0.0):
    if gen is not None and gen != state["gen"]:
        raise Cancelled()
    state.update(step=n, stage=text, sub=sub)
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


_NOT = (r"(?:but\s+not|nothing\s+by|none\s+of|do\s+not\s+include|don'?t\s+include|no|not|without|except|excluding|exclude|"
        r"skip|avoid|minus|never)")
_STOP = r"(?=[.;\n]|\b(?:plus|but|with|and\s+(?:some|more|lots|a\s+little|similar|songs?)|mostly|mainly|only)\b|$)"


def parse_exclusions(prompt, artists):
    """Split the request into (wanted_text, excluded_artists). "logic and similar, no Nas" or "without Nas or Eminem"
    excludes those library artists entirely; the rest of the text is what names the focus artists."""
    text = prompt or ""
    excluded, keep, pos = [], [], 0
    for m in re.finditer(rf"\b{_NOT}\b\s+(.+?){_STOP}", text, flags=re.I):
        seg = m.group(1)
        found = named_artists(seg, artists)
        if found:
            excluded += [a for a in found if a not in excluded]
            keep.append(text[pos:m.start()])
            pos = m.end()
    keep.append(text[pos:])
    return " ".join(keep), excluded


def is_excluded(t, ex_norms):
    """True if the song is by an excluded artist: the artist tag, any one name in a combined tag ("A, B", "A feat. B"),
    or a guest named in the title ("(feat. B)"). Whole names only, so excluding Nas does not drop Lil Nas X."""
    if not ex_norms:
        return False
    parts = re.split(r",|&|;|\bfeat\.?|\bft\.?|\bwith\b|\band\b|\bx\b", (t.get("artist") or "").lower())
    if any(_norm(p) in ex_norms for p in parts):
        return True
    title = f" {_norm(t.get('title'))} "
    return bool(re.search(r"\b(feat|ft|with)\b", title)) and any(f" {n} " in title for n in ex_norms)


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


def _params(variety):
    """variety 0..100 -> how wide the first pass looks and how many songs each chosen artist adds."""
    v = min(max(int(variety), 0), 100)
    return {"sample": 150 + v * 3, "chosen": 15 + v * 3 // 10, "per_artist": 2 + v // 40, "max_per_artist": 3 if v < 50 else 2}


def split_library(tracks, stats, prompt, rng=None):
    """Returns (matched_names, focus_tracks, others) where others maps artist -> eligible tracks. Artists the request
    excludes ("no Nas") are left out of everything."""
    rng = rng or random.Random()
    names = [t["artist"] for t in tracks]
    wanted_text, excluded = parse_exclusions(prompt, names)
    ex = {_norm(a) for a in excluded}
    matched = [a for a in named_artists(wanted_text, names) if _norm(a) not in ex]
    want = {_norm(a) for a in matched}
    focus, others = [], {}
    for t in tracks:
        if is_excluded(t, ex):
            continue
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


def _nothink(model):
    return any(k in (model or "").lower() for k in THINKERS)


def _msgs(system, lines, model):
    if _nothink(model):
        system += " /no_think"
        lines += "\n/no_think"
    return [{"role": "system", "content": system}, {"role": "user", "content": lines}]


_REPLY = 'Use only the numbers shown. Reply with ONLY JSON like {"ids":[12,5,88]} and nothing else.'


def build_artist_messages(items, prompt, matched, count, model=""):
    lines = "\n".join(f"{i}|{mix._clip(a['artist'], 30)}" for i, a in enumerate(items, 1))
    named = ", ".join(matched) if matched else "none"
    system = (
        f'A playlist is being built from this request: "{prompt}". The named artists ({named}) are already included. '
        f"Each line is: number|artist. Choose {count} artists from the list whose sound best fits the request "
        f"and the named artists, including less obvious fits. {_REPLY}"
    )
    return _msgs(system, lines, model)


def build_album_messages(items, prompt, matched, count, model=""):
    lines = "\n".join(f"{i}|{mix._clip(a['artist'], 24)} - {mix._clip(a['album'], 36)}" for i, a in enumerate(items, 1))
    named = ", ".join(matched) if matched else "none"
    system = (
        f'A playlist is being built from this request: "{prompt}". The named artists ({named}) are already included. '
        f"Each line is: number|artist - album. Choose {count} albums whose songs best fit the request and the sound of the "
        f"named artists, from as many different artists as you can. {_REPLY}"
    )
    return _msgs(system, lines, model)


def build_song_messages(items, prompt, matched, count, model="", focus=False):
    lines = "\n".join(f"{i}|{mix._clip(t.get('artist'), 24)} - {mix._clip(t['title'], 36)}" for i, t in enumerate(items, 1))
    named = ", ".join(matched) if matched else "none"
    who = f"These songs are by artists the request names ({named}). " if focus else "These songs are by other artists. "
    system = (
        f'A playlist is being built from this request: "{prompt}". {who}'
        f"Each line is: number|artist - title. Choose the {count} songs that best fit the request"
        + (", with a good mix of the artists. " if focus else " and the sound of the named artists. ")
        + _REPLY
    )
    return _msgs(system, lines, model)


def _best(items):
    """Lowest number = best liked (loved, liked, neutral, skipped)."""
    return min((_ORDER.get(t["tier"], 2) for t in items), default=2)


def albums_of(others, artists):
    """One entry per (artist, album) among the chosen artists' eligible songs."""
    by = {}
    for a in artists:
        for t in others.get(a, []):
            by.setdefault((a, t.get("album") or "Unknown album"), []).append(t)
    return [{"artist": a, "album": al, "tracks": ts, "tier": ("loved", "liked", "neutral", "skipped")[_best(ts)]}
            for (a, al), ts in by.items()]


def cap_albums(picked, albums, need):
    """Keep the model's album picks but at most one per artist (so the playlist spreads over many artists); if that leaves
    fewer than `need`, top up with the best-liked other albums, allowing a second and then any number per artist."""
    out, ids = [], set()
    rest = sorted(albums, key=lambda a: _ORDER.get(a["tier"], 2))
    for cap in (1, 2, 99):
        per = {}
        for a in out:
            per[a["artist"]] = per.get(a["artist"], 0) + 1
        for a in list(picked) + rest:
            if len(out) >= need:
                return out
            if id(a) in ids or per.get(a["artist"], 0) >= cap:
                continue
            ids.add(id(a))
            per[a["artist"]] = per.get(a["artist"], 0) + 1
            out.append(a)
    return out


def chunked(items, size):
    """Even-sized pieces of at most `size`."""
    if not items:
        return []
    n = -(-len(items) // size)
    per = -(-len(items) // n)
    return [items[i:i + per] for i in range(0, len(items), per)]


def split_quota(total, sizes):
    """Share `total` picks across chunks in proportion to their size (largest remainder), never more than a chunk holds."""
    s = sum(sizes)
    if not s:
        return [0] * len(sizes)
    total = min(total, s)
    raw = [total * x / s for x in sizes]
    q = [int(r) for r in raw]
    rest = total - sum(q)
    for i in sorted(range(len(sizes)), key=lambda i: raw[i] - q[i], reverse=True):
        if rest <= 0:
            break
        if q[i] < sizes[i]:
            q[i] += 1
            rest -= 1
    return q


def _fill(got, items, quota, rng=None):
    """Top `got` up to `quota` with the best-liked items not yet taken."""
    rng = rng or random.Random()
    taken = {id(g) for g in got}
    left = [t for t in items if id(t) not in taken]
    rng.shuffle(left)
    left.sort(key=lambda t: _ORDER.get(t["tier"], 2))
    return list(got) + left[: max(0, quota - len(got))]


def pick_chunk(ctx, items, quota, msgs):
    """Ask the model to choose `quota` of `items`. Valid picks are kept; anything missing is filled from the best-liked
    leftovers. Only raises when the model cannot be reached at all."""
    if quota <= 0 or not items:
        return []
    got = []
    try:
        reply = _ask(ctx["base"], ctx["key"], ctx["model"], msgs, CALL_TIMEOUT, REPLY_TOKENS, retry=False)
        ids = [i for i in mix.parse_ids(reply) if i.isdigit() and 1 <= int(i) <= len(items)]
        got = [items[int(i) - 1] for i in dict.fromkeys(ids)][:quota]
    except RuntimeError as e:
        ctx["errors"] += 1
        if ctx["ok"] == 0 and ctx["errors"] >= 2:
            raise e
    ctx["calls"] += 1
    if got:
        ctx["ok"] += 1
    if len(got) < quota:
        ctx["short"] += 1
        got = _fill(got, items, quota)
    return got


def run_stage(ctx, step, label, items, want, size, build, gen):
    """Cut `items` into chunks, ask the model about each, and return everything picked."""
    chunks = chunked(items, size)
    quotas = split_quota(want, [len(c) for c in chunks])
    out = []
    for n, (c, q) in enumerate(zip(chunks, quotas), 1):
        _stage(step, f"{label}, part {n} of {len(chunks)}", gen, sub=(n - 1) / len(chunks))
        out += pick_chunk(ctx, c, q, build(c, q))
    return out


def spread(items):
    """Reorder so the same artist is not back to back (always the artist with most songs left that is not the last one,
    so it only repeats when one artist is more than half the list). Keeps each artist's songs in their given order."""
    groups = {}
    for t in items:
        groups.setdefault(t["artist"], []).append(t)
    out, last = [], None
    while groups:
        opts = [a for a in groups if a != last] or list(groups)
        a = max(opts, key=lambda k: len(groups[k]))
        out.append(groups[a].pop(0))
        if not groups[a]:
            del groups[a]
        last = a
    return out


def finish(picked, pool, length, max_other, want_f=None, rng=None):
    """Final list: no repeats, at most `max_other` songs from any artist the request did not name, topped up from the
    pool if short (without pushing named artists past `want_f` unless nothing else is left), then shuffled so named and
    other artists mix, with no artist back to back."""
    rng = rng or random.Random()
    per, out, ids = {}, [], set()
    nf = [0]

    def add(t, cap, strict=False):
        if t["id"] in ids:
            return
        if t["bucket"] == "focus":
            if strict and want_f is not None and nf[0] >= want_f:
                return
            nf[0] += 1
        else:
            if cap and per.get(t["artist"], 0) >= max_other:
                return
            per[t["artist"]] = per.get(t["artist"], 0) + 1
        ids.add(t["id"])
        out.append(t)

    for t in picked:
        add(t, True)
    spare = [t for t in pool if t["id"] not in ids]
    rng.shuffle(spare)
    spare.sort(key=lambda t: _ORDER.get(t["tier"], 2))
    for cap, strict in ((True, True), (False, True), (False, False)):
        for t in spare:
            if len(out) >= length:
                break
            add(t, cap, strict)
    out = out[:length]
    rng.shuffle(out)
    return spread(out)


def _title(prompt):
    t = " ".join(prompt.split())
    return "Prex: " + (t if len(t) <= 50 else t[:49] + "…")


def _ask(base, key, model, msgs, timeout, max_tokens, retry=True):
    """Ask the model once (twice if retry). Reasoning is switched off where the model supports it."""
    last_ex = None
    for attempt in range(2 if retry else 1):
        try:
            return mix.call_model(base, key, model, msgs, timeout=timeout, max_tokens=max_tokens, no_think=_nothink(model), track=True)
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
    ctx = {"base": base, "key": key, "model": model, "ok": 0, "errors": 0, "calls": 0, "short": 0}
    share = focus_share(prompt, bool(matched))
    focus = sorted(random.sample(focus, len(focus)), key=lambda t: _ORDER.get(t["tier"], 2))[: min(FOCUS_MAX, int(length * max(share, 0.3)) + 12)]
    want_f = min(round(length * share), len(focus))
    want_o = length - want_f

    # 1. artists
    names = sample_artists(others, variety)
    art_items = [{"artist": a, "tier": ("loved", "liked", "neutral", "skipped")[_best(others[a])]} for a in names]
    chosen = [a["artist"] for a in run_stage(ctx, 2, f"Choosing artists from {len(names)}", art_items, pr["chosen"], ARTIST_CHUNK,
                                             lambda c, q: build_artist_messages(c, prompt, matched, q, model), gen)]
    # 2. albums
    albums = albums_of(others, chosen)
    need_albums = -(-want_o * 2 // SONGS_PER_ALBUM)
    picked_albums = run_stage(ctx, 3, f"Choosing albums from {len(albums)}", albums, need_albums, ALBUM_CHUNK,
                              lambda c, q: build_album_messages(c, prompt, matched, q, model), gen)
    picked_albums = cap_albums(picked_albums, albums, need_albums)
    # 3. songs: named artists' songs, and a few songs from each chosen album
    pool = [dict(t, bucket="focus") for t in focus]
    for al in picked_albums:
        lst = list(al["tracks"])
        random.shuffle(lst)
        lst.sort(key=lambda t: _ORDER.get(t["tier"], 2))
        pool += [dict(t, bucket="other") for t in lst[:SONGS_PER_ALBUM]]
    if len(pool) < 10:
        raise RuntimeError("not enough songs to choose from")
    f_items = [t for t in pool if t["bucket"] == "focus"]
    o_items = [t for t in pool if t["bucket"] != "focus"]
    want_o = min(length - want_f, len(o_items))
    want_f = min(length - want_o, len(f_items))
    picked = run_stage(ctx, 4, "Choosing named-artist songs", f_items, want_f, SONG_CHUNK,
                       lambda c, q: build_song_messages(c, prompt, matched, q, model, focus=True), gen)
    picked += run_stage(ctx, 4, "Choosing songs from those albums", o_items, want_o, SONG_CHUNK,
                        lambda c, q: build_song_messages(c, prompt, matched, q, model), gen)
    if ctx["calls"] and not ctx["ok"]:
        raise RuntimeError("the model's replies could not be read (every answer was empty or invalid). It may be spending its whole "
                           "answer on thinking: turn thinking off for it in your model server, or pick another model in Settings > AI model")
    final = finish(picked, pool, length, pr["max_per_artist"], want_f)
    chosen_tracks = [by_id[t["id"]] for t in final]
    title = _title(prompt)
    note = (f"{ctx['short']} of {ctx['calls']} model steps gave no usable answer, so best-liked songs filled in there."
            if ctx["short"] else "")
    out = {"title": title, "playlist_id": None, "saved": False, "matched": matched, "model": model, "tracks": chosen_tracks,
           "artists_considered": len(names), "artists_chosen": len({t.get("artist") for t in chosen_tracks}),
           "albums_considered": len(albums), "note": note,
           "excluded": parse_exclusions(prompt, [t["artist"] for t in tracks])[1]}
    if save:
        _stage(5, "Saving the playlist to Plex", gen)
        out.update(save_playlist(title, chosen_tracks))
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
