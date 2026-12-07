"""AI playlist from a typed prompt, e.g. "mostly Logic and Eminem, plus songs like those".

Artists named in the prompt that exist in the library become the focus ("no X" leaves an artist out). The staged
picking (artists, albums, songs, in small chunks) lives in staged.py and is shared with the Daily Mix. The result is
saved as a Plex playlist. Pure functions are unit tested.
"""
import difflib
import random
import re
import threading
import time

from . import activity, credits, db, mix_job, plex, staged
from .ranking import Tier, TrackHistory, rank

STEPS = 5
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


_OTHERS = re.compile(
    r"\b(similar|vibes?|style|type|inspired|related|plus|others?|include|including|mix in|and more|"
    r"mostly|mainly|heavy|lots of|a lot of|a little|a bit|sprinkle|touch of|"
    r"(?:with|and|add) (?:some|a few)|(?:songs?|stuff|music|something|anything|artists?|sounds?) like|like (?:that|those|them|him|her))\b")


def wants_only(prompt, matched):
    """True when the request names artists and asks for nobody else ("my favorite Logic songs"). Wording such as
    "and similar", "mostly" or "plus some" lets other artists in; "only" and "just" never do."""
    if not matched:
        return False
    p = _norm(parse_exclusions(prompt, matched)[0])
    if re.search(r"\b(only|just|nothing but)\b", p):
        return True
    names = "|".join(re.escape(_norm(a)) for a in matched)
    return not (_OTHERS.search(p) or re.search(rf"\blike (?:{names})\b", p))


def is_by(t, want):
    """True if a wanted artist (names as credits.norm) made the song or is on it: the artist it is filed under, the
    song's artist tag (including combined and "feat." tags), or a guest named in the title."""
    for tag in (t.get("artist"), t.get("track_artist")):
        if not tag:
            continue
        lead = credits._FEAT_TAG.split(tag, maxsplit=1)[0]
        if any(credits.norm(n) in want for n in [tag, lead, *credits._split(lead)]):
            return True
    title = t.get("title") or ""
    guests = credits.feature_names(title, t.get("track_artist") or t.get("artist") or "")
    bare = re.search(r"\s(?:feat\.?|ft\.|featuring)\s+([^\(\)\[\]]+)", title, re.I)
    if bare:
        guests += credits._split(bare.group(1))
    return any(credits.norm(n) in want for n in guests)


def hand_credits(conn, artist_ids):
    """(song ids added to, song ids removed from) these artists by hand on the artist page."""
    add, remove = set(), set()
    if conn is None or not artist_ids:
        return add, remove
    marks = ",".join("?" * len(artist_ids))
    for r in conn.execute(f"SELECT item_id, action FROM credit_overrides WHERE kind='song' AND artist_id IN ({marks})",
                          list(artist_ids)):
        (add if r["action"] == "add" else remove).add(r["item_id"])
    return add, remove


def drop_copies(songs):
    """One copy of each song (a single and its album version), keeping the best-liked one."""
    seen, out = set(), []
    for t in sorted(songs, key=lambda t: staged.ORDER.get(t["tier"], 2)):
        k = (credits.norm(t.get("title")) or t["id"], round((t.get("duration_s") or 0) / 5))
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def focus_share(prompt, matched):
    """How much of the playlist should be the named artists, read from the wording. "Mostly" is most of it,
    "a little" is a sprinkle, and anything else is about half, so "and similar" really brings in other artists."""
    p = _norm(prompt)
    if wants_only(prompt, matched):
        return 1.0
    if re.search(r"\b(mostly|mainly|heavy|lots of|a lot of)\b", p):
        return 0.7
    if re.search(r"\b(a little|a bit of|a few|some|sprinkle|touch of|little bit)\b", p):
        return 0.25
    return 0.45 if matched else 0.0


def _params(variety):
    """variety 0..100 -> how wide the first pass looks and how many songs each chosen artist adds."""
    v = min(max(int(variety), 0), 100)
    return {"sample": 150 + v * 3, "chosen": 15 + v * 3 // 10, "per_artist": 2 + v // 40, "max_per_artist": 3 if v < 50 else 2}


def split_library(tracks, stats, prompt, rng=None, conn=None):
    """Returns (matched_names, focus_tracks, others) where others maps artist -> eligible tracks. Artists the request
    excludes ("no Nas") are left out of everything."""
    rng = rng or random.Random()
    names = [t["artist"] for t in tracks]
    wanted_text, excluded = parse_exclusions(prompt, names)
    ex = {_norm(a) for a in excluded}
    matched = [a for a in named_artists(wanted_text, names) if _norm(a) not in ex]
    want = {credits.norm(a) for a in matched}
    ids = {t.get("artist_id") for t in tracks if credits.norm(t["artist"]) in want} - {None}
    added, removed = hand_credits(conn, ids)
    focus, others = [], {}
    for t in tracks:
        if is_excluded(t, ex) or (t.get("track_artist") and is_excluded(dict(t, artist=t["track_artist"]), ex)):
            continue
        s = stats.get(t["id"], {})
        if s.get("never") or s.get("flag") in ("removal", "broken"):
            continue
        tier = rank(TrackHistory(s.get("grades", []), bool(s.get("like")), False))
        if tier == Tier.AVOID:
            continue
        item = dict(t, tier=tier.value)
        if t["id"] in added or (t["id"] not in removed and is_by(t, want)):
            focus.append(item)
        else:
            others.setdefault(t["artist"], []).append(item)
    return matched, focus, others


def _title(prompt):
    t = " ".join(prompt.split())
    return "Prex: " + (t if len(t) <= 50 else t[:49] + "…")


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
    matched, focus, others = split_library(tracks, mix_job.load_stats(conn), prompt, conn=conn)
    pr = _params(variety)
    share = focus_share(prompt, matched)
    only = wants_only(prompt, matched)
    focus = sorted(random.sample(focus, len(focus)), key=lambda t: staged.ORDER.get(t["tier"], 2))
    if only:
        others = {}
        focus = drop_copies(focus)
        if not focus:
            raise RuntimeError(f"no songs by or featuring {', '.join(matched)} can be played (all flagged or avoided)")
    focus = focus[: length + 12 if only else min(staged.FOCUS_MAX, int(length * max(share, 0.3)) + 12)]
    want_f = min(round(length * share), len(focus))
    lean = max(0.0, 1 - variety / 100) * 0.6          # low variety leans to artists you like; high is closer to random

    def progress(step, text, sub=0.0):
        _stage(step, text, gen, sub)
    final, info = staged.pick_list(base, key, model, prompt, focus, others, length, want_f, sample=pr["sample"], chosen=pr["chosen"],
                                   max_per_artist=pr["max_per_artist"], lean=lean, matched=matched, progress=progress)
    chosen_tracks = [by_id[t["id"]] for t in final]
    title = _title(prompt)
    note = (f"{info['short']} of {info['calls']} model steps gave no usable answer, so best-liked songs filled in there."
            if info["short"] else "")
    if only and len(chosen_tracks) < length:
        note = f"Your library has {len(chosen_tracks)} songs by or featuring {', '.join(matched)}, so that is all of them. {note}".strip()
    out = {"title": title, "playlist_id": None, "saved": False, "matched": matched, "model": model, "tracks": chosen_tracks,
           "artists_considered": len(info["names"]), "artists_chosen": len({t.get("artist") for t in chosen_tracks}),
           "albums_considered": info["albums"], "note": note, "only": only,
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
