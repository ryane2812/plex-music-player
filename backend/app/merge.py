"""Merge artists: fold "Action Bronson Feat. Chance the Rapper" and "Action Bronson x Party Supplies" into
"Action Bronson", moving the other names into the song titles as "(feat. X)" or "(with X)".

This module holds the pure parts (unit tested): reading a combined artist name, finding merge suggestions
(rules and near-matches), and planning what each song's tags become. main.py does the Plex reads and the writes,
through the same tag-and-move code (with its backup tick and undo log) as Edit and Bulk edit.
"""
import re

from .credits import norm

FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+", re.I)
# collab separators: " x ", " & ", " and ", " with ", ", ", " + ", " / "
SEP = re.compile(r"\s*(?:,|&|\+|/|\s+x\s+|\s+and\s+|\s+with\s+|\s+vs\.?\s+)\s*", re.I)
_IN_TITLE = re.compile(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+([^\)\]]+)[\)\]]", re.I)


def parse_credit(name: str):
    """(leads, guests) in an artist name. "A x B feat. C & D" -> (["A", "B"], ["C", "D"])."""
    parts = FEAT.split((name or "").strip(), maxsplit=1)
    leads = [p.strip() for p in SEP.split(parts[0]) if p.strip()]
    guests = [p.strip() for p in SEP.split(parts[1]) if p.strip()] if len(parts) == 2 else []
    return leads, guests


def is_combined(name: str) -> bool:
    leads, guests = parse_credit(name)
    return len(leads) + len(guests) > 1


def lev(a: str, b: str, limit: int = 2) -> int:
    """Edit distance, stopping early once it is past `limit` (returns limit + 1)."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def allowed_distance(n: int) -> int:
    """How many letters may differ for names this long (after norm): none under 3, one up to 7, two from 8."""
    return 0 if n < 3 else 1 if n < 8 else 2


def same_name(a: str, b: str) -> bool:
    """True when two names are the same artist by spelling: equal after norm, or a letter or two apart."""
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    return x == y or lev(x, y, allowed_distance(min(len(x), len(y)))) <= allowed_distance(min(len(x), len(y)))


def others_for(main: str, name: str):
    """Who else is credited when `name` is folded into `main`: [(other, "feat"|"with")].
    None when `name` is not a combined name containing `main` (a typo or spelling merge: nothing moves to the title)."""
    leads, guests = parse_credit(name)
    if len(leads) + len(guests) < 2:
        return None
    if not any(same_name(main, p) for p in leads + guests):
        return None
    out = []
    main_is_guest = not any(same_name(main, p) for p in leads)
    for p in leads:
        if not same_name(main, p):
            out.append((p, "with"))
    for p in guests:
        if not same_name(main, p):
            # the main artist was only a guest: the leads stay "with", the other guests stay "feat."
            out.append((p, "feat"))
    if main_is_guest and not out:
        return None
    return out


def credits_in_title(title: str):
    """Names already credited in a title's "(feat. X)" or "(with X)"."""
    out = []
    for m in _IN_TITLE.finditer(title or ""):
        out += [p.strip() for p in SEP.split(m.group(1)) if p.strip()]
    return out


def base_title(title: str) -> str:
    """The title without its "(feat. X)" / "(with X)" part, for spotting the same song twice."""
    return norm(_IN_TITLE.sub("", title or ""))


def new_title(title: str, others) -> str:
    """Add the other credits to a title: "(feat. B & C)" for guests, "(with B & C)" for collaborators.
    Names already in the title are not added again."""
    title = (title or "").strip()
    have = {norm(n) for n in credits_in_title(title)}
    feats = [n for n, k in others if k == "feat" and norm(n) not in have]
    withs = [n for n, k in others if k == "with" and norm(n) not in have]
    if withs:
        title += " (with " + " & ".join(withs) + ")"
    if feats:
        title += " (feat. " + " & ".join(feats) + ")"
    return title


def plan_song(main: str, song: dict, fold_name: str | None):
    """What one song's tags become. song: {title, artist (track artist tag), album_artist}.
    fold_name is the artist being folded in (None for a song already under the main artist).
    Returns {artist, albumartist, title} with only what changes, or {} when nothing does."""
    others = []
    seen = set()
    for name in ([fold_name] if fold_name else []) + [song.get("artist") or ""]:
        for o in (others_for(main, name) or []):
            k = norm(o[0])
            if k not in seen and not same_name(o[0], main):
                seen.add(k)
                others.append(o)
    change = {}
    if (song.get("artist") or "") != main:
        change["artist"] = main
    if fold_name and (song.get("album_artist") or "") != main:
        change["albumartist"] = main
    t = new_title(song.get("title") or "", others)
    if t != (song.get("title") or ""):
        change["title"] = t
    if not fold_name and "title" not in change:
        # a song already under the main artist is only touched when its artist tag credits someone else
        return {}
    return change


def needs_tag_fix(main: str, track_artist: str) -> bool:
    """A song already under the main artist whose own artist tag still credits others ("Main feat. X")."""
    return bool(track_artist) and track_artist != main and bool(others_for(main, track_artist))


# ---- suggestions ----

def rule_groups(artists, keep=frozenset()):
    """Combined names ("X feat. Y", "X x Y", "X & Y", "X, Y") where a part is another artist in the library.
    artists: [{id, name, count}]. Returns {main_id: [fold artist dicts]}; the main is the first part found in the library."""
    by_norm = {}
    for a in artists:
        by_norm.setdefault(norm(a["name"]), a)
    groups = {}
    for a in artists:
        if a["name"].strip().lower() in keep or not is_combined(a["name"]):
            continue
        leads, guests = parse_credit(a["name"])
        for p in leads + guests:
            m = by_norm.get(norm(p))
            if m and m["id"] != a["id"] and not is_combined(m["name"]):
                groups.setdefault(m["id"], []).append({**a, "reason": "rule", "how": _rule_why(a["name"])})
                break
    return groups


def _rule_why(name):
    leads, guests = parse_credit(name)
    if guests:
        word = FEAT.search(name).group(0).strip()
        return f'"{word}" with an artist in your library'
    m = SEP.search(FEAT.split(name, maxsplit=1)[0])
    word = m.group(0).strip() if m else "&"
    return f'"{word}" with an artist in your library'


def _deletes(s, n):
    out = {s}
    frontier = {s}
    for _ in range(n):
        nxt = set()
        for w in frontier:
            for i in range(len(w)):
                nxt.add(w[:i] + w[i + 1:])
        out |= nxt
        frontier = nxt
    return out


def near_pairs(artists, keep=frozenset()):
    """Pairs of artists whose names are the same apart from capitals, punctuation, accents, a leading "The" or
    spacing ("exact": no model needed), or a letter or two apart ("close": the model is asked).
    Combined names are left to the rules. Returns [(a, b, kind, why)] with a the one with more songs."""
    names = [a for a in artists if a["name"].strip().lower() not in keep and not is_combined(a["name"]) and norm(a["name"])]
    out, seen = [], set()
    by_norm = {}
    for a in names:
        by_norm.setdefault(norm(a["name"]), []).append(a)
    for key, group in by_norm.items():
        group = sorted(group, key=lambda a: -a.get("count", 0))
        for b in group[1:]:
            pair = frozenset((group[0]["id"], b["id"]))
            seen.add(pair)
            out.append((group[0], b, "exact", _exact_why(group[0]["name"], b["name"])))
    # a letter or two apart: symmetric-delete index, then a real distance check
    index = {}
    keys = list(by_norm)
    for k in keys:
        for d in _deletes(k, allowed_distance(len(k))):
            index.setdefault(d, set()).add(k)
    done = set()
    for k in keys:
        lim = allowed_distance(len(k))
        if not lim:
            continue
        cands = set()
        for d in _deletes(k, lim):
            cands |= index.get(d, set())
        for c in cands:
            if c == k or (c, k) in done:
                continue
            done.add((k, c))
            dist = lev(k, c, allowed_distance(min(len(k), len(c))))
            if dist > allowed_distance(min(len(k), len(c))):
                continue
            a = max(by_norm[k], key=lambda x: x.get("count", 0))
            b = max(by_norm[c], key=lambda x: x.get("count", 0))
            if a.get("count", 0) < b.get("count", 0):
                a, b = b, a
            pair = frozenset((a["id"], b["id"]))
            if pair in seen:
                continue
            seen.add(pair)
            out.append((a, b, "close", "One letter apart" if dist == 1 else "Two letters apart"))
    return out


def _exact_why(a, b):
    if a.lower() == b.lower():
        return "Same apart from capitals"
    strip_the = lambda s: re.sub(r"^the\s+", "", s.strip(), flags=re.I)
    if strip_the(a).lower() == strip_the(b).lower():
        return 'Same apart from a leading "The"'
    if a.replace(" ", "").lower() == b.replace(" ", "").lower():
        return "Same apart from spacing"
    return "Same apart from punctuation"


def pair_key(a: str, b: str) -> str:
    return "|".join(sorted((norm(a), norm(b))))


def suggestions(artists, keep=frozenset(), dismissed=frozenset(), hints=None):
    """Every merge suggestion, most songs first.
    Each: {main: {id,name,count}, folds: [{id,name,count}], kind: "rule"|"near", why, songs, exact, hint}."""
    hints = hints or {}
    by_id = {a["id"]: a for a in artists}
    out = []
    for main_id, folds in rule_groups(artists, keep).items():
        folds = [f for f in folds if pair_key(by_id[main_id]["name"], f["name"]) not in dismissed]
        if folds:
            out.append({"main": _slim(by_id[main_id]), "folds": [_slim(f) for f in folds], "kind": "rule",
                        "why": folds[0]["how"] if len(folds) == 1 else "Combined names with an artist in your library",
                        "songs": sum(f.get("count", 0) for f in folds), "exact": True, "hint": None})
    for a, b, kind, why in near_pairs(artists, keep):
        k = pair_key(a["name"], b["name"])
        if k in dismissed:
            continue
        out.append({"main": _slim(a), "folds": [_slim(b)], "kind": "near", "why": why, "songs": b.get("count", 0),
                    "exact": kind == "exact", "hint": hints.get(k), "pair": k})
    out.sort(key=lambda s: (-s["songs"], s["main"]["name"].lower()))
    return out


def _slim(a):
    return {"id": a["id"], "name": a["name"], "count": a.get("count", 0)}


# ---- the model's hint on unclear pairs ----

HINT_SYSTEM = ("You check a music library for artist names that are spelled differently but are the same artist. "
               "For each numbered pair, say whether both names are the same artist. Answer with JSON only: "
               '[{"n": 1, "same": true, "reason": "short reason"}]. Keep each reason under 15 words. '
               "If two names belong to different real artists, say false.")


def hint_prompt(pairs):
    return "\n".join(f"{i}. \"{a}\" and \"{b}\"" for i, (a, b) in enumerate(pairs, 1))


def parse_hints(text, pairs):
    """{pair_key: {"same": bool, "reason": str}} from the model's reply. Lines it did not answer are left out."""
    import json
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return {}
    try:
        rows = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for r in rows if isinstance(rows, list) else []:
        try:
            i = int(r.get("n")) - 1
        except Exception:  # noqa: BLE001
            continue
        if 0 <= i < len(pairs) and isinstance(r.get("same"), bool):
            a, b = pairs[i]
            out[pair_key(a, b)] = {"same": r["same"], "reason": str(r.get("reason") or "")[:160]}
    return out


def find_duplicate(song: dict, new_title_: str, main_songs):
    """A song already under the main artist that this one would duplicate: same album and the same title
    (ignoring "(feat. X)"). main_songs: track dicts {id, title, album}."""
    want_t, want_a = base_title(new_title_), norm(song.get("album") or "")
    for m in main_songs:
        if m["id"] != song["id"] and base_title(m.get("title")) == want_t and norm(m.get("album") or "") == want_a:
            return m
    return None
