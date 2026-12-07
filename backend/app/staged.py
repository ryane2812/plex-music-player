"""Staged AI list picking, shared by the AI playlist and the Daily Mix (and any future AI-made list).

A model is never asked to choose from the whole library at once. Candidates are cut into small chunks, and the choice is
made in stages: artists, then albums from those artists, then songs from those albums. Songs that are already the focus
(artists the request names, or songs you already love) skip the first two stages and are chosen straight from their own
chunks. If the model gives a chunk no usable answer the best-liked items fill in, so one bad reply never sinks a list;
only an unreachable model, or every single answer being unusable, is an error.

New AI features should call pick_list() here rather than build their own single big prompt. Pure functions are unit tested.
"""
import random
import time

from . import mix

FOCUS_MAX = 70
ARTIST_CHUNK, ALBUM_CHUNK, SONG_CHUNK = 80, 60, 50   # lines per model call
SONGS_PER_ALBUM = 3
CALL_TIMEOUT = 240       # seconds per model call
REPLY_TOKENS = 2400      # room for a reasoning model to think and still answer (the answer itself is tiny)
THINKERS = ("qwen3", "nemotron")      # models told to skip their thinking phase
ORDER = {"loved": 0, "liked": 1, "neutral": 2, "skipped": 3}
_TIERS = ("loved", "liked", "neutral", "skipped")


def _nothink(model):
    return any(k in (model or "").lower() for k in THINKERS)


def _msgs(system, lines, model):
    if _nothink(model):
        system += " /no_think"
        lines += "\n/no_think"
    return [{"role": "system", "content": system}, {"role": "user", "content": lines}]


_REPLY = 'Use only the numbers shown. Reply with ONLY JSON like {"ids":[12,5,88]} and nothing else.'


def _intro(prompt, matched, focus_text=""):
    """First sentence of every stage prompt. `prompt` says what the list is for; `matched` names artists already
    included; `focus_text` describes the always-included songs when no artists are named (e.g. songs you love)."""
    s = f'A playlist is being built from this request: "{prompt}". '
    if matched:
        s += f"The named artists ({', '.join(matched)}) are already included. "
    elif focus_text:
        s += f"{focus_text} are already included. "
    return s


def build_artist_messages(items, prompt, matched, count, model="", focus_text=""):
    lines = "\n".join(f"{i}|{mix._clip(a['artist'], 30)}" for i, a in enumerate(items, 1))
    system = (
        _intro(prompt, matched, focus_text)
        + f"Each line is: number|artist. Choose {count} artists from the list whose sound best fits the request"
        + (" and the named artists" if matched else "") + f", including less obvious fits. {_REPLY}"
    )
    return _msgs(system, lines, model)


def build_album_messages(items, prompt, matched, count, model="", focus_text=""):
    lines = "\n".join(f"{i}|{mix._clip(a['artist'], 24)} - {mix._clip(a['album'], 36)}" for i, a in enumerate(items, 1))
    system = (
        _intro(prompt, matched, focus_text)
        + f"Each line is: number|artist - album. Choose {count} albums whose songs best fit the request"
        + (" and the sound of the named artists" if matched else "") + f", from as many different artists as you can. {_REPLY}"
    )
    return _msgs(system, lines, model)


def build_song_messages(items, prompt, matched, count, model="", focus=False, focus_text=""):
    lines = "\n".join(f"{i}|{mix._clip(t.get('artist'), 24)} - {mix._clip(t['title'], 36)}" for i, t in enumerate(items, 1))
    if focus:
        who = (f"These songs are by artists the request names ({', '.join(matched)}). " if matched
               else f"These songs are {focus_text or 'ones the listener already likes'}. ")
    else:
        who = "These songs are by other artists. " if matched else "These songs are ones the listener has not heard much. "
    system = (
        f'A playlist is being built from this request: "{prompt}". {who}'
        f"Each line is: number|artist - title. Choose the {count} songs that best fit the request"
        + (", with a good mix of the artists. " if focus else (" and the sound of the named artists. " if matched else ", with a good mix of artists and moods. "))
        + _REPLY
    )
    return _msgs(system, lines, model)


def _best(items):
    """Lowest number = best liked (loved, liked, neutral, skipped)."""
    return min((ORDER.get(t["tier"], 2) for t in items), default=2)


def albums_of(others, artists):
    """One entry per (artist, album) among the chosen artists' eligible songs."""
    by = {}
    for a in artists:
        for t in others.get(a, []):
            by.setdefault((a, t.get("album") or "Unknown album"), []).append(t)
    return [{"artist": a, "album": al, "tracks": ts, "tier": _TIERS[_best(ts)]}
            for (a, al), ts in by.items()]


def cap_albums(picked, albums, need):
    """Keep the model's album picks but at most one per artist (so the playlist spreads over many artists); if that leaves
    fewer than `need`, top up with the best-liked other albums, allowing a second and then any number per artist."""
    out, ids = [], set()
    rest = sorted(albums, key=lambda a: ORDER.get(a["tier"], 2))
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
    left.sort(key=lambda t: ORDER.get(t["tier"], 2))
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


def run_stage(ctx, step, label, items, want, size, build):
    """Cut `items` into chunks, ask the model about each, and return everything picked."""
    chunks = chunked(items, size)
    quotas = split_quota(want, [len(c) for c in chunks])
    out = []
    for n, (c, q) in enumerate(zip(chunks, quotas), 1):
        ctx["progress"](step, f"{label}, part {n} of {len(chunks)}", (n - 1) / len(chunks))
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
    spare.sort(key=lambda t: ORDER.get(t["tier"], 2))
    for cap, strict in ((True, True), (False, True), (False, False)):
        for t in spare:
            if len(out) >= length:
                break
            add(t, cap, strict)
    out = out[:length]
    rng.shuffle(out)
    return spread(out)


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


def sample_artists(others, n, lean=0.0, rng=None):
    """A random slice of up to n artists. `lean` (0..0.6) is the share taken from artists that have liked songs."""
    rng = rng or random.Random()
    names = list(others)
    rng.shuffle(names)
    liked = [a for a in names if any(t["tier"] in ("loved", "liked") for t in others[a])]
    take = liked[: int(n * lean)]
    seen = set(take)
    take += [a for a in names if a not in seen][: n - len(take)]
    return take[:n]


def pick_list(base, key, model, prompt, focus, others, length, want_f, *, sample, chosen, max_per_artist, lean=0.0,
              matched=(), focus_text="", progress=None):
    """Choose `length` songs in stages and return (songs, info).

    focus  - songs that are always candidates (named artists' songs, or songs the listener loves); chosen straight from
             chunks of their own, `want_f` of them.
    others - {artist: [songs]} explored artist -> album -> song to fill the other `length - want_f`.
    Songs are dicts with id, title, artist, album and tier (loved|liked|neutral|skipped).
    sample/chosen - how many artists are looked at and kept; lean - share of the looked-at artists taken from ones with liked songs.
    progress(step, text, sub) reports where it is (steps 2 to 4 of 5). Raises RuntimeError if the model cannot be reached
    or every reply was unusable. info has names (artists looked at), albums, calls, short (calls filled in by the fallback)."""
    progress = progress or (lambda step, text, sub=0.0: None)
    matched = list(matched)
    ctx = {"base": base, "key": key, "model": model, "ok": 0, "errors": 0, "calls": 0, "short": 0, "progress": progress}
    focus = list(focus)
    want_f = min(want_f, len(focus))
    want_o = length - want_f

    names = sample_artists(others, sample, lean)
    art_items = [{"artist": a, "tier": _TIERS[_best(others[a])]} for a in names]
    chosen_artists = [a["artist"] for a in run_stage(
        ctx, 2, f"Choosing artists from {len(names)}", art_items, chosen, ARTIST_CHUNK,
        lambda c, q: build_artist_messages(c, prompt, matched, q, model, focus_text))]

    albums = albums_of(others, chosen_artists)
    need_albums = -(-max(want_o, 0) * 2 // SONGS_PER_ALBUM)
    picked_albums = run_stage(
        ctx, 3, f"Choosing albums from {len(albums)}", albums, need_albums, ALBUM_CHUNK,
        lambda c, q: build_album_messages(c, prompt, matched, q, model, focus_text))
    picked_albums = cap_albums(picked_albums, albums, need_albums)

    pool = [dict(t, bucket="focus") for t in focus]
    for al in picked_albums:
        lst = list(al["tracks"])
        random.shuffle(lst)
        lst.sort(key=lambda t: ORDER.get(t["tier"], 2))
        pool += [dict(t, bucket="other") for t in lst[:SONGS_PER_ALBUM]]
    if len(pool) < (min(10, length) if others else 1):      # "only this artist" may be a short list
        raise RuntimeError("not enough songs to choose from")
    f_items = [t for t in pool if t["bucket"] == "focus"]
    o_items = [t for t in pool if t["bucket"] != "focus"]
    want_o = min(length - want_f, len(o_items))
    want_f = min(length - want_o, len(f_items))
    picked = run_stage(ctx, 4, "Choosing songs you already like" if not matched else "Choosing named-artist songs", f_items, want_f, SONG_CHUNK,
                       lambda c, q: build_song_messages(c, prompt, matched, q, model, True, focus_text))
    picked += run_stage(ctx, 4, "Choosing songs from those albums", o_items, want_o, SONG_CHUNK,
                        lambda c, q: build_song_messages(c, prompt, matched, q, model))
    if ctx["calls"] and not ctx["ok"]:
        raise RuntimeError("the model's replies could not be read (every answer was empty or invalid). It may be spending its whole "
                           "answer on thinking: turn thinking off for it in your model server, or pick another model in Settings > AI model")
    final = finish(picked, pool, length, max_per_artist, want_f)
    return final, {"names": names, "albums": len(albums), "calls": ctx["calls"], "short": ctx["short"]}
