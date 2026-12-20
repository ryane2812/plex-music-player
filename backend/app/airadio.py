"""AI search radio: "Logic and friends", "songs like Bobby Tarantino", "chill late-night", "stuff I loved in 2024".

The model never picks songs here. It only reads the request and writes a short recipe (what kind of search, which
artists, songs or albums it names, moods, a time range). Prex then fills an endless radio from the library with that
recipe: the seed artists, the artists they work with (the Features index), songs that sound alike (Plex sonic
analysis), songs with matching mood tags, and your history. So the model cannot invent songs, and the prompt stays tiny
(it does not go through staged.py, which is for features where the model chooses songs).

Each batch keeps the recipe's shares (seed 70%, collaborators 20%, similar 10%, ...). You can move the shares or pick a
preset while it plays; your skips and hearts nudge them for that radio only. If the model can't be reached or gives no
usable recipe, the caller plays the named artist's normal Artist Radio (or nothing). Pure functions are unit tested.
"""
import difflib
import json
import random
import re
import uuid
from datetime import datetime, timezone

from . import credits as _credits
from . import moods as _moods
from . import radio
from .promptmix import named_artists, parse_exclusions, is_excluded

BUCKETS = ("seed", "collaborators", "similar", "mood", "history")
KINDS = ("artist_friends", "like", "mood", "history", "mixed")
PRESETS = {
    "mostly_sound": {"similar": 70, "seed": 20, "collaborators": 10},
    "sound_only": {"similar": 100},
    "same_circle": {"seed": 70, "collaborators": 30},
}
DEFAULT_PRESET = "mostly_sound"
HISTORY_FILTERS = ("loved", "most_played", "never_skipped", "forgotten", "played")
SKIP_STREAK, SKIP_STEP, HEART_STEP = 3, 10, 5
PARSE_TIMEOUT = 60

# ---------- reading the request without the model ----------

_FRIENDS = re.compile(r"\b(and|&|\+|with)\s+(friends|co|crew|collabs?|collaborators|features|the gang|his friends|her friends|"
                      r"people (?:he|she|they) (?:works?|worked) with)\b|\bfriends\b|\bcollab", re.I)
_LIKE = re.compile(r"\b(songs?|stuff|music|tracks?|something|anything|more)?\s*(?:like|similar to|sounds? like|in the style of)\s+(.+)", re.I)
_HISTORY = re.compile(r"\b(i|my|me)\b.*\b(loved?|liked?|favou?rites?|played|play|listen(?:ed)?|skip(?:ped)?|haven'?t heard)\b|"
                      r"\bforgotten\b|\bmost played\b|\bnever skip", re.I)
_YEAR = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
_WORDS = re.compile(r"\b(friends|like|similar|mostly|mainly|some|vibes?|songs|music|stuff|playlist|radio|mix|loved|"
                    r"favou?rites?|played|forgotten|throwbacks?|sounds?)\b", re.I)


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _bare(title):
    """A song or album title without (feat. ...), [Remastered] and similar."""
    return _norm(re.sub(r"[\(\[].*?[\)\]]", "", title or ""))


def looks_like_request(text, names):
    """True when the search box text reads like a request rather than a plain name. `names`: normalised artist, album and
    song names in the library. A bare name ("Logic", "1-800") is a normal search."""
    t = _norm(text)
    if len(t) < 3 or t in names:
        return False
    if _WORDS.search(text) or _YEAR.search(text) or _moods.words_to_moods(text) or _FRIENDS.search(text):
        return True
    return len(t.split()) >= 4


def rule_kind(text):
    if _LIKE.search(text):
        return "like"
    if _FRIENDS.search(text):
        return "artist_friends"
    if _HISTORY.search(text) or (_YEAR.search(text) and re.search(r"\b(loved?|played|favou?rites?)\b", text, re.I)):
        return "history"
    if _moods.words_to_moods(text):
        return "mood"
    return None


def rule_history(text):
    t = text.lower()
    f = ("forgotten" if re.search(r"forgotten|haven'?t heard|have not heard", t) else "never_skipped" if re.search(r"never skip", t)
         else "most_played" if re.search(r"most played|played (?:the )?most|on repeat", t)
         else "loved" if re.search(r"lov|lik|favou?rite", t) else "played")
    years = [int(y) for y in _YEAR.findall(t)]
    h = {"filter": f}
    if years:
        h["from"], h["to"] = f"{min(years)}-01-01", f"{max(years)}-12-31"
    return h


# ---------- the model's recipe ----------

SYSTEM = (
    "You read a music request for a personal music player and turn it into a recipe. You never list songs. "
    'Reply with ONLY JSON like {"kind": "artist_friends", "artists": ["Logic"], "songs": [], "albums": [], '
    '"moods": [], "energy": null, "history": null, "exclude": [], "lean": "normal"}. '
    "kind is one of: artist_friends (an artist plus the artists they work with), like (songs like a named song, album or "
    "artist), mood (a mood or activity), history (what the listener loved, played or forgot, maybe in a year), mixed. "
    "artists, songs and albums: names exactly as written in the request (songs as \"Title by Artist\" when an artist is given). "
    "moods: only from this list: " + ", ".join(_moods.MOODS) + ". energy: low, mid, high or null. "
    'history: null or {"filter": "loved|most_played|never_skipped|forgotten|played", "from": "YYYY-MM-DD", "to": "YYYY-MM-DD"}. '
    "exclude: artists the request says to leave out. lean: more (\"mostly X\", \"only a few others\"), normal, or less "
    "(\"lots of friends\", \"equal mix\").")


def build_messages(text, model=""):
    from .staged import _msgs
    return _msgs(SYSTEM, f'Request: "{text}"', model)


def parse_reply(reply):
    """The model's JSON, checked. Returns a dict or None when nothing usable came back."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    kind = d.get("kind") if d.get("kind") in KINDS else None

    def names(k):
        v = d.get(k) or []
        return [str(x).strip() for x in v if isinstance(x, (str, int)) and str(x).strip()][:6] if isinstance(v, list) else []
    ms, energy = _moods.clean_tags(d.get("moods") or [], d.get("energy"))
    h = d.get("history")
    hist = None
    if isinstance(h, dict) and h.get("filter") in HISTORY_FILTERS:
        hist = {"filter": h["filter"]}
        for k in ("from", "to"):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(h.get(k) or "")):
                hist[k] = h[k]
    out = {"kind": kind, "artists": names("artists"), "songs": names("songs"), "albums": names("albums"),
           "moods": ms, "energy": energy, "history": hist, "exclude": names("exclude"),
           "lean": d.get("lean") if d.get("lean") in ("more", "normal", "less") else "normal"}
    if not kind and not (out["artists"] or out["songs"] or out["albums"] or ms or hist):
        return None
    return out


# ---------- matching names to the library ----------

def _close(name, choices):
    """Best choice for a name: exact (normalised) first, then a close spelling."""
    n = _norm(name)
    if not n:
        return None
    if n in choices:
        return n
    best = difflib.get_close_matches(n, list(choices), n=1, cutoff=0.86)
    return best[0] if best else None


def resolve(parsed, tracks, text):
    """Library artists, songs and albums the recipe names. Returns (seeds, unmatched names)."""
    artists, songs, albums = {}, {}, {}
    for t in tracks:
        artists.setdefault(_norm(t["artist"]), (t["artist_id"], t["artist"]))
        songs.setdefault(_bare(t["title"]), []).append(t)
        albums.setdefault(_bare(t.get("album")), []).append(t)
    seeds = {"artists": [], "songs": [], "albums": []}
    unmatched = []
    for name in parsed.get("artists", []):
        k = _close(name, artists)
        if k and artists[k][0] not in [a["id"] for a in seeds["artists"]]:
            seeds["artists"].append({"id": artists[k][0], "name": artists[k][1]})
        elif not k:
            unmatched.append(name)
    named = {_norm(a["name"]) for a in seeds["artists"]} | {_norm(a) for a in named_artists(text, [t["artist"] for t in tracks])}

    def pick(cands, who):
        if who:
            c = [t for t in cands if _close(who, {_norm(t["artist"]): 1})]
            if c:
                return c[0]
        c = [t for t in cands if _norm(t["artist"]) in named]
        return (c or cands)[0]
    for name in parsed.get("songs", []):
        title, who = (re.split(r"\s+by\s+", name, maxsplit=1, flags=re.I) + [""])[:2]
        k = _close(_bare(title), songs)
        if k:
            t = pick(songs[k], who)
            seeds["songs"].append({"id": t["id"], "title": t["title"], "artist": t["artist"], "artist_id": t["artist_id"]})
        else:
            # "songs like X" where X is really an album or an artist
            ka = _close(_bare(title), albums)
            if ka:
                parsed.setdefault("albums", []).append(title)
            elif _close(title, artists):
                a = artists[_close(title, artists)]
                if a[0] not in [x["id"] for x in seeds["artists"]]:
                    seeds["artists"].append({"id": a[0], "name": a[1]})
            else:
                unmatched.append(title)
    for name in parsed.get("albums", []):
        title, who = (re.split(r"\s+by\s+", name, maxsplit=1, flags=re.I) + [""])[:2]
        k = _close(_bare(title), albums)
        if k:
            t = pick(albums[k], who)
            if t["album_id"] not in [a["id"] for a in seeds["albums"]]:
                seeds["albums"].append({"id": t["album_id"], "title": t["album"], "artist": t["artist"], "artist_id": t["artist_id"]})
        elif name not in unmatched:
            unmatched.append(name)
    if not any(seeds.values()):
        # nothing named by the model matched: fall back to artist names written in the request
        for a in named_artists(parse_exclusions(text, [t["artist"] for t in tracks])[0], [t["artist"] for t in tracks]):
            k = _norm(a)
            if k in artists:
                seeds["artists"].append({"id": artists[k][0], "name": artists[k][1]})
    return seeds, unmatched


# ---------- shares ----------

def active(rec):
    s = rec["seeds"]
    on = []
    if s["artists"] or s["songs"] or s["albums"]:
        on += ["seed", "collaborators", "similar"]
    if rec.get("moods"):
        on += ["mood"] + ([] if "similar" in on else ["similar"])
    if rec.get("history"):
        on.append("history")
    return on


def normalise(shares, allowed):
    """Whole-number percentages over the allowed buckets that add up to 100."""
    vals = {k: max(0.0, float(shares.get(k, 0) or 0)) for k in allowed}
    total = sum(vals.values())
    if total <= 0:
        return {k: (100 if i == 0 else 0) for i, k in enumerate(allowed)} if allowed else {}
    raw = {k: v * 100 / total for k, v in vals.items()}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: -(raw[k] - int(raw[k])))[:100 - sum(out.values())]:
        out[k] += 1
    return out


def default_shares(rec, text=""):
    kind, lean = rec["kind"], rec.get("lean", "normal")
    t = text.lower()
    if re.search(r"\b(mostly|mainly|heavy on|lots of \w+ and (?:a few|some))\b", t) or re.search(r"\bsome (friends|others)\b", t):
        lean = "more"
    elif re.search(r"\b(lots of|plenty of|equal|half and half)\b.*\b(friends|others|collab)", t):
        lean = "less"
    if kind == "artist_friends":
        s = {"more": {"seed": 80, "collaborators": 15, "similar": 5}, "less": {"seed": 50, "collaborators": 40, "similar": 10}}.get(
            lean, {"seed": 70, "collaborators": 20, "similar": 10})
    elif kind == "like":
        s = dict(PRESETS[rec.get("preset") or DEFAULT_PRESET])
    elif kind == "mood":
        s = {"mood": 80, "similar": 20}
        if rec["seeds"]["artists"]:
            s = {"seed": 40, "mood": 45, "similar": 15}
    elif kind == "history":
        s = {"history": 100}
    else:
        s = {"seed": 50, "collaborators": 10, "similar": 20, "mood": 20, "history": 20}
    return normalise(s, [k for k in BUCKETS if k in active(rec)] or ["seed"])


def make_recipe(text, parsed, tracks):
    """The full recipe kept for a radio: kind, seeds found in the library, shares, moods, history, notes."""
    parsed = dict(parsed)
    seeds, unmatched = resolve(parsed, tracks, text)
    kind = parsed.get("kind") or rule_kind(text) or ("artist_friends" if seeds["artists"] else "mixed")
    if kind == "like" and not any(seeds.values()):
        kind = "mood" if parsed.get("moods") else "mixed"
    if kind == "artist_friends" and not seeds["artists"]:
        kind = "like" if seeds["songs"] or seeds["albums"] else "mixed"
    hist = parsed.get("history") or (rule_history(text) if kind == "history" else None)
    moods = parsed.get("moods") or (_moods.words_to_moods(text) if kind in ("mood", "mixed") else [])
    excl = list(parsed.get("exclude") or []) + parse_exclusions(text, [t["artist"] for t in tracks])[1]
    rec = {"text": text, "label": " ".join(text.split())[:60], "kind": kind, "seeds": seeds, "moods": moods,
           "energy": parsed.get("energy"), "history": hist, "exclude": sorted(set(excl)), "lean": parsed.get("lean", "normal"),
           "preset": DEFAULT_PRESET if kind == "like" else None, "unmatched": unmatched, "notes": [], "streak": {},
           "bucket_of": {}, "basic": False}
    if not active(rec):
        rec["moods"] = rec["moods"] or []
        if not rec["history"] and not rec["moods"]:
            rec["history"] = {"filter": "loved"}       # nothing usable named: start from songs you love
            rec["notes"].append("Nothing in the request matched your library, so this starts from songs you love.")
    rec["shares"] = default_shares(rec, text)
    return rec


def set_preset(rec, preset):
    if preset not in PRESETS:
        raise ValueError("unknown preset")
    rec["preset"] = preset
    rec["shares"] = normalise(PRESETS[preset], [k for k in BUCKETS if k in active(rec)] or ["similar"])
    rec["notes"] = [n for n in rec["notes"] if not n.startswith(("Fewer", "More"))]
    return rec


def set_shares(rec, shares):
    rec["shares"] = normalise(shares, [k for k in BUCKETS if k in active(rec)])
    rec["preset"] = None if rec.get("preset") and rec["shares"] != normalise(PRESETS[rec["preset"]], active(rec)) else rec.get("preset")
    return rec


def _move(rec, bucket, delta):
    """Shift `delta` points into (or out of, if negative) one bucket, taken from or given to the others in proportion."""
    s = dict(rec["shares"])
    if bucket not in s:
        return False
    others = [k for k in s if k != bucket]
    if not others:
        return False
    new = min(100, max(0, s[bucket] + delta))
    change = new - s[bucket]
    if change == 0:
        return False
    rest = sum(s[k] for k in others)
    for k in others:
        s[k] = s[k] - change * (s[k] / rest if rest else 1 / len(others))
    s[bucket] = new
    rec["shares"] = normalise(s, list(rec["shares"]))
    return True


LABELS = {"seed": None, "collaborators": "collaborators", "similar": "similar-sounding songs", "mood": "mood songs",
          "history": "songs from your history"}


def bucket_label(rec, b):
    if b == "seed":
        s = rec["seeds"]
        names = [a["name"] for a in s["artists"]] or [x["artist"] for x in s["songs"] + s["albums"]]
        return ", ".join(dict.fromkeys(names))[:40] or "the seed"
    return LABELS[b]


def feedback(rec, track_id, kind):
    """Live learning for this radio. kind: skip | heart | finish. Returns a note when the shares changed."""
    b = rec.get("bucket_of", {}).get(track_id)
    if not b or b not in rec["shares"]:
        return None
    st = rec.setdefault("streak", {})
    note = None
    if kind == "skip":
        for k in list(st):
            if k != b:
                st[k] = 0
        st[b] = st.get(b, 0) + 1
        if st[b] >= SKIP_STREAK:
            st[b] = 0
            if _move(rec, b, -SKIP_STEP):
                note = f"Fewer {bucket_label(rec, b)}: you skipped {SKIP_STREAK} in a row."
    elif kind == "heart":
        st[b] = 0
        if _move(rec, b, HEART_STEP):
            note = f"More {bucket_label(rec, b)}: you loved one."
    elif kind == "finish":
        st[b] = 0
    if note:
        rec["notes"] = ([n for n in rec["notes"] if not n.startswith(("Fewer", "More"))] + [note])[-3:]
    return note


def card(rec):
    """What the recipe card shows."""
    return {"label": rec["label"], "kind": rec["kind"], "preset": rec.get("preset"), "presets": list(PRESETS),
            "shares": [{"bucket": b, "label": bucket_label(rec, b), "pct": rec["shares"][b]} for b in BUCKETS if b in rec["shares"]],
            "moods": rec.get("moods") or [], "history": rec.get("history"), "unmatched": rec.get("unmatched") or [],
            "excluded": rec.get("exclude") or [], "notes": rec.get("notes") or [], "basic": rec.get("basic", False),
            "seeds": rec["seeds"]}


# ---------- building a batch ----------

def history_ids(hist, history, stats, tracks, now=None, rng=None):
    """Song ids for a history recipe, best first. history: forgotten.load_history() plus per-play dates."""
    from . import forgotten
    from .ranking import Tier, TrackHistory, rank
    rng = rng or random.Random()
    f = hist.get("filter", "loved")
    lo, hi = hist.get("from"), hist.get("to")

    def in_range(d):
        if not (lo or hi):
            return True
        if not d:
            return False
        s = d.date().isoformat()
        return (not lo or s >= lo) and (not hi or s <= hi)
    if f == "forgotten":
        return [t["id"] for t in forgotten.select(tracks, stats, history, 6, 300, now=now, rng=rng)]
    out = []
    for t in tracks:
        h = history.get(t["id"])
        st = stats.get(t["id"], {})
        if not h and not st:
            continue
        h = h or {"finished": 0, "last": None, "dates": []}
        dates = [d for d in h.get("dates", []) if in_range(d)]
        if (lo or hi) and not dates and not in_range(h.get("last")):
            continue
        n = len(dates) if (lo or hi) else h["finished"] + h.get("plex", 0)
        tier = rank(TrackHistory.from_stats(st))
        if f == "loved" and not (st.get("like") or tier == Tier.LOVED or st.get("starred")):
            continue
        if f == "never_skipped" and (tier in (Tier.SKIPPED, Tier.AVOID) or h["finished"] < 2):
            continue
        if f in ("most_played", "played") and n < 1:
            continue
        out.append((n + (5 if st.get("like") else 0) + rng.random(), t["id"]))
    out.sort(key=lambda p: -p[0])
    return [i for _, i in out]


def pools(rec, lib, stats, credits_for, similar_for, mood_hits=None, energy=None, hist_ids=None, rng=None):
    """Candidate songs per bucket: {bucket: [track dicts]} plus {track id: sonic score}.
    lib: {"by_id", "by_artist", "by_album"}. credits_for(artist_id) -> {"features", "shared_albums", "index"};
    similar_for(track_id) -> nearest-first id list (may raise)."""
    rng = rng or random.Random()
    by_id, by_artist, by_album = lib["by_id"], lib["by_artist"], lib["by_album"]
    s = rec["seeds"]
    seed_artists = [a["id"] for a in s["artists"]] + [x["artist_id"] for x in s["songs"] + s["albums"]]
    seed_artists = list(dict.fromkeys(seed_artists))
    seed_pool, seen = [], set()

    def add(t, pool, seen):
        t = by_id.get(t["id"], t)
        if t["id"] not in seen:
            seen.add(t["id"])
            pool.append(t)
    collab_ids = set()
    for aid in seed_artists:
        c = credits_for(aid) or {}
        for t in list(by_artist.get(aid, [])) + list(c.get("features", [])) + \
                [x for a in c.get("shared_albums", []) for x in by_album.get(a["id"], [])]:
            add(t, seed_pool, seen)
        collab_ids |= radio.collaborators(aid, c.get("index", {}), c.get("features", []))
    for x in s["albums"]:
        for t in by_album.get(x["id"], []):
            add(t, seed_pool, seen)
    collab_ids -= set(seed_artists)
    collab_pool = [t for c in collab_ids for t in by_artist.get(c, []) if t["id"] not in seen]
    # sonic seeds: named songs, a few songs of named albums, the named artists' best-liked songs, or top mood songs
    sonic_seeds = [x["id"] for x in s["songs"]]
    for x in s["albums"]:
        sonic_seeds += radio.seed_tracks("album", x["id"], by_artist, by_album, stats, rng)
    if not sonic_seeds:
        for a in s["artists"][:3]:
            sonic_seeds += radio.seed_tracks("artist", a["id"], by_artist, by_album, stats, rng)[:4]
    mood_pool, mood_rank = [], {}
    if rec.get("moods") and mood_hits:
        want_e = rec.get("energy")
        for tid, n in mood_hits.items():
            t = by_id.get(tid)
            if not t:
                continue
            score = n + (0.5 if want_e and (energy or {}).get(tid) == want_e else 0) + rng.random() * 0.8
            mood_rank[tid] = score
            mood_pool.append(t)
        mood_pool.sort(key=lambda t: -mood_rank[t["id"]])
        if not sonic_seeds:
            sonic_seeds = [t["id"] for t in mood_pool[:6]]
    lists = []
    for sid in sonic_seeds[:8]:
        try:
            lists.append(similar_for(sid))
        except Exception:  # noqa: BLE001  (no sonic analysis: the other buckets still play)
            pass
    score = radio.score_candidates(lists)
    preset = rec.get("preset")
    if preset == "sound_only":
        sim_ids = [i for i in sorted(score, key=lambda i: -score[i]) if i not in set(sonic_seeds)]
    else:
        circle = seen | {t["id"] for t in collab_pool}
        sim_ids = [i for i in sorted(score, key=lambda i: -score[i]) if i not in circle]
    sim_pool = [by_id[i] for i in sim_ids if i in by_id]
    hist_pool = [by_id[i] for i in (hist_ids or []) if i in by_id]
    return {"seed": seed_pool, "collaborators": collab_pool, "similar": sim_pool, "mood": mood_pool, "history": hist_pool}, score


ORDERED = ("similar", "mood", "history")      # pools already sorted best-first


def draw_bucket(b, pool, n, stats, bad, rng, score=None, preset=None):
    """n songs from one bucket. Ordered buckets take from the top with some shuffling; the artist buckets are random with
    loved songs more likely (Same circle leans to songs that sound closer)."""
    if n <= 0 or not pool:
        return []
    if b in ORDERED:
        out, per = [], {}
        cap = max(3 if b == "similar" else 4, n // 8)
        window = pool[: max(n * 4, 40)]
        window = sorted(window, key=lambda t: window.index(t) + rng.random() * 10)
        for t in window + pool[len(window):]:
            if radio._usable(t, stats, bad) is None or per.get(t["artist"], 0) >= cap:
                continue
            per[t["artist"]] = per.get(t["artist"], 0) + 1
            out.append(t)
            if len(out) >= n:
                break
        return out
    if preset == "same_circle" and score:
        top = max(score.values()) or 1
        scored = []
        for t in pool:
            tier = radio._usable(t, stats, bad)
            if tier is not None:
                scored.append((rng.random() + radio.BOOST.get(tier.value, 0) + score.get(t["id"], 0) / top, t))
        scored.sort(key=lambda p: -p[0])
        return [t for _, t in scored[:n]]
    return radio.draw(pool, n, stats, bad, rng)


def interleave(groups, rng=None, first=None):
    """Mix the groups so each keeps its share all the way through. `first`: the group that starts (the seed)."""
    rng = rng or random.Random()
    groups = {k: list(v) for k, v in groups.items() if v}
    total = {k: len(v) for k, v in groups.items()}
    n = sum(total.values())
    given = dict.fromkeys(groups, 0)
    out = []
    for i in range(1, n + 1):
        live = [k for k in groups if groups[k]]
        if not out and first in live:
            k = first
        else:
            k = max(live, key=lambda k: total[k] * i / n - given[k] + rng.random() * 0.4)
        out.append((k, groups[k].pop(0)))
        given[k] += 1
    return out


def build_batch(rec, pools_, score, stats, length, exclude=(), rng=None, ex_artists=()):
    """One batch as [(bucket, track)]: each bucket gets its share; a bucket that runs dry passes its share to the others."""
    rng = rng or random.Random()
    ex = list(exclude)
    bad = set(ex)
    ex_norms = {_norm(a) for a in ex_artists}
    if ex_norms:
        pools_ = {b: [t for t in p if not is_excluded(t, ex_norms)] for b, p in pools_.items()}
    shares = {b: p for b, p in rec["shares"].items() if p > 0}
    want = {b: round(length * p / 100) for b, p in shares.items()}
    got, used = {}, set(bad)
    for b in sorted(want, key=lambda b: -shares[b]):
        got[b] = draw_bucket(b, pools_.get(b, []), want[b], stats, used, rng, score, rec.get("preset"))
        used |= {t["id"] for t in got[b]}
    short = length - sum(len(v) for v in got.values())
    for b in sorted(shares, key=lambda b: -shares[b]):        # top up from buckets that still have songs
        if short <= 0:
            break
        more = draw_bucket(b, pools_.get(b, []), short, stats, used, rng, score, rec.get("preset"))
        got[b] = got.get(b, []) + more
        used |= {t["id"] for t in more}
        short -= len(more)
    if short > 0 and "seed" in shares:                         # a small artist: repeat older songs, not the latest ones
        window = min(radio.RECENT, len(pools_.get("seed", [])) // 2)
        recent = (set(ex[-window:]) if window else set()) | {t["id"] for v in got.values() for t in v}
        more = radio.draw(pools_.get("seed", []), short, stats, recent, rng)
        got["seed"] = got.get("seed", []) + more
    first = "seed" if rec["seeds"]["artists"] or rec["seeds"]["songs"] or rec["seeds"]["albums"] else None
    out = interleave({b: v for b, v in got.items()}, rng, first)
    # a song seed plays first of all
    lead = rec["seeds"]["songs"][0]["id"] if rec["seeds"]["songs"] and not ex else None
    if lead:
        out = [p for p in out if p[1]["id"] != lead]
        t = next((t for p in pools_.values() for t in p if t["id"] == lead), None)
        if t and radio._usable(t, stats, set()) is not None:
            out = [("seed", t)] + out
    return out[:length]


def remember(rec, batch):
    bo = rec.setdefault("bucket_of", {})
    for b, t in batch:
        bo[t["id"]] = b
    if len(bo) > 600:
        for k in list(bo)[: len(bo) - 600]:
            bo.pop(k, None)


# ---------- storage ----------

def new_id():
    return uuid.uuid4().hex[:12]


def save(conn, rid, rec):
    conn.execute("INSERT INTO ai_radios(id, text, state, created_at) VALUES(?,?,?,?) "
                 "ON CONFLICT(id) DO UPDATE SET state=excluded.state", (rid, rec["text"], json.dumps(rec),
                                                                         datetime.now(timezone.utc).isoformat()))
    conn.execute("DELETE FROM ai_radios WHERE id NOT IN (SELECT id FROM ai_radios ORDER BY created_at DESC LIMIT 200)")
    conn.commit()


def load(conn, rid):
    r = conn.execute("SELECT state FROM ai_radios WHERE id=?", (rid,)).fetchone()
    return json.loads(r["state"]) if r else None


# ---------- running it (needs Plex and the database) ----------

def library():
    from . import mix_job
    tracks = mix_job.all_tracks()
    lib = {"tracks": tracks, "by_id": {t["id"]: t for t in tracks}, "by_artist": {}, "by_album": {}}
    for t in tracks:
        lib["by_artist"].setdefault(t["artist_id"], []).append(t)
        lib["by_album"].setdefault(t["album_id"], []).append(t)
    return lib


def library_names(tracks):
    names = set()
    for t in tracks:
        names |= {_norm(t["artist"]), _bare(t.get("album")), _bare(t["title"]), _norm(t.get("album")), _norm(t["title"])}
    names.discard("")
    return names


def load_history(conn):
    """forgotten.load_history() plus each play's date, for year ranges."""
    from . import forgotten
    h = forgotten.load_history(conn)
    for r in conn.execute("SELECT track_id, started_at FROM plays WHERE end_reason != 'error'"):
        d = forgotten._when(r["started_at"])
        if d:
            h.setdefault(r["track_id"], {"finished": 0, "last": None}).setdefault("dates", []).append(d)
    for r in conn.execute("SELECT track_id, last_viewed FROM plex_history WHERE last_viewed IS NOT NULL"):
        d = forgotten._when(r["last_viewed"])
        if d:
            h.setdefault(r["track_id"], {"finished": 0, "last": None}).setdefault("dates", []).append(d)
    return h


def ask_model(text, ask=None):
    """(parsed recipe or None, why not). Unreachable, unset, too slow or unusable all come back as None."""
    from . import db, mix, mix_job
    from .staged import _nothink
    base, key, model = mix_job.llm_config(db.connect())
    if not base and ask is None:
        return None, "No AI model is set up (Settings > AI model)."
    ask = ask or (lambda msgs: mix.call_model(base, key, model, msgs, timeout=PARSE_TIMEOUT, max_tokens=1200, no_think=_nothink(model)))
    try:
        reply = ask(build_messages(text, model))
    except Exception:  # noqa: BLE001
        return None, "The AI model is offline."
    parsed = parse_reply(reply)
    return (parsed, None) if parsed else (None, "The AI model gave no usable answer.")


def fill(rec, lib, conn, credits_for, length, exclude=(), rng=None):
    """One batch for a recipe, remembering which bucket each song came from."""
    from . import mix_job, plex
    stats = mix_job.load_stats(conn)
    hits = _moods.songs_with(conn, rec.get("moods") or [])
    energy = _moods.energies(conn) if rec.get("energy") else {}
    hist = history_ids(rec["history"], load_history(conn), stats, lib["tracks"], rng=rng) if rec.get("history") else []
    srv = {}

    def similar_for(tid):
        if "s" not in srv:
            srv["s"] = plex.server()
        return radio._similar_ids(srv["s"], tid)
    p, score = pools(rec, lib, stats, credits_for, similar_for, hits, energy, hist, rng)
    if rec.get("moods") and not hits and "mood" in rec["shares"] and not any(n.startswith("No songs are tagged") for n in rec["notes"]):
        rec["notes"].append("No songs are tagged with these moods yet, so similar-sounding songs fill in. Tagging runs overnight.")
    batch = build_batch(rec, p, score, stats, length, exclude, rng, rec.get("exclude") or [])
    remember(rec, batch)
    return [t for _, t in batch]


def start(text, credits_for, length=60, ask=None, rng=None):
    """Read the request and make the first batch. Returns the response for the app."""
    from . import db
    conn = db.connect()
    lib = library()
    parsed, why = ask_model(text, ask)
    if parsed is None:
        names = [t["artist"] for t in lib["tracks"]]
        found = named_artists(parse_exclusions(text, names)[0], names)
        if found:
            k = _norm(found[0])
            a = next(t for t in lib["tracks"] if _norm(t["artist"]) == k)
            return {"offline": True, "message": f"{why} Playing {a['artist']} Radio instead.",
                    "fallback": {"kind": "artist", "id": a["artist_id"], "name": a["artist"]}}
        return {"offline": True, "message": f"{why} Nothing was played.", "tracks": []}
    rec = make_recipe(text, parsed, lib["tracks"])
    tracks = fill(rec, lib, conn, credits_for, length, rng=rng)
    if not tracks:
        return {"offline": False, "message": "Nothing in your library fits that request.", "tracks": [], "card": card(rec)}
    rid = new_id()
    save(conn, rid, rec)
    return {"id": rid, "title": f"AI: {rec['label']}", "tracks": tracks, "card": card(rec)}


def more(rid, credits_for, length=40, exclude=(), rng=None):
    from . import db
    conn = db.connect()
    rec = load(conn, rid)
    if rec is None:
        raise KeyError(rid)
    tracks = fill(rec, library(), conn, credits_for, length, exclude, rng)
    save(conn, rid, rec)
    return {"tracks": tracks, "card": card(rec)}


def update(rid, preset=None, shares=None, fb=None):
    """Change the preset or shares, or send a skip/heart/finish for live learning."""
    from . import db
    conn = db.connect()
    rec = load(conn, rid)
    if rec is None:
        raise KeyError(rid)
    note = None
    if preset:
        set_preset(rec, preset)
    if shares:
        set_shares(rec, shares)
    if fb:
        note = feedback(rec, fb["track_id"], fb["kind"])
    save(conn, rid, rec)
    return {"card": card(rec), "note": note}
