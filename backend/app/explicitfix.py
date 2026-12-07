"""Songs you marked 'needs explicit version': find a copy you already have, or an explicit one on YouTube Music.

For each marked song:
  1. another copy in your library (same artist and title, about the same length, not marked itself): trash the marked one
  2. otherwise an explicit version on YouTube Music: download it next to the marked one, then trash the marked one
  3. otherwise nothing: it stays marked and is listed as having no explicit version
"""
import re
import threading
import time

from . import ytm

LEN_TOLERANCE = 3.0       # seconds, for "the same song" inside the library
YT_TOLERANCE = 6.0        # seconds, for the YouTube Music match
_TAGS = re.compile(r"[\(\[\-]\s*(explicit|clean|dirty|censored|radio edit)\s*[\)\]]?", re.I)

PLAN = {"running": False, "done": 0, "total": 0, "items": [], "error": "", "finished_at": None}
_lock = threading.Lock()


def base_title(title) -> str:
    """The title without '(Explicit)'-style tags, ready to compare."""
    return ytm.norm(_TAGS.sub("", title or ""))


def looks_clean(title) -> bool:
    return bool(re.search(r"\b(clean|censored|radio edit)\b", title or "", re.I))


def find_copy(flagged, library, flagged_ids):
    """Another file in the library that is the same song and is not itself marked. library: Plex track dicts."""
    a, t = ytm.norm(flagged.get("artist")), base_title(flagged.get("title"))
    for c in library:
        if c["id"] == flagged["id"] or c["id"] in flagged_ids:
            continue
        if ytm.norm(c.get("artist")) != a or base_title(c.get("title")) != t or looks_clean(c.get("title")):
            continue
        if abs((c.get("duration_s") or 0) - (flagged.get("duration_s") or 0)) <= LEN_TOLERANCE:
            return c
    return None


def pick_explicit(results, artist, title, album=None, duration_s=None):
    """The best explicit match among YouTube Music search results, or None. Prefers the same album."""
    a, t, alb = ytm.norm(artist), base_title(title), ytm.norm(album)
    best, best_score = None, -1
    for r in results or []:
        if not r.get("videoId") or not r.get("isExplicit"):
            continue
        if base_title(r.get("title")) != t:
            continue
        names = ytm.norm(ytm.artist_names(r))
        if a and a not in names and names not in a:
            continue
        d = r.get("duration_seconds")
        if duration_s and d and abs(d - duration_s) > YT_TOLERANCE:
            continue
        ra = r.get("album")
        score = 1 + (2 if alb and ytm.norm(ra.get("name") if isinstance(ra, dict) else ra) == alb else 0)
        if score > best_score:
            best, best_score = r, score
    return best


def plan_one(flagged, library, flagged_ids, search=None):
    """-> {action: trash|replace|none, ...}"""
    base = {"track_id": flagged["id"], "title": flagged["title"], "artist": flagged["artist"], "album": flagged.get("album"),
            "album_id": flagged.get("album_id")}
    c = find_copy(flagged, library, flagged_ids)
    if c:
        return {**base, "action": "trash", "reason": "you already have another copy", "keeper": {"id": c["id"], "album": c.get("album"), "title": c.get("title")}}
    try:
        res = (search or _search)(flagged["artist"], flagged["title"])
    except Exception as e:  # noqa: BLE001
        return {**base, "action": "error", "reason": f"YouTube Music lookup failed: {str(e)[:120]}"}
    pick = pick_explicit(res, flagged["artist"], flagged["title"], flagged.get("album"), flagged.get("duration_s"))
    if pick:
        ra = pick.get("album")
        return {**base, "action": "replace", "reason": "explicit version found on YouTube Music",
                "ytm": {"video_id": pick["videoId"], "title": pick.get("title"), "artist": ytm.artist_names(pick), "album": ra.get("name") if isinstance(ra, dict) else ra,
                        "thumb": ytm.best_thumb(pick.get("thumbnails"))}}
    return {**base, "action": "none", "reason": "no explicit version found on YouTube Music"}


def _search(artist, title):
    return ytm.client().search(f"{artist} {title}", filter="songs", limit=10)


def start(flagged_list, library, flagged_ids) -> bool:
    """Plans every marked song in the background (one YouTube lookup each). Returns False if already running."""
    with _lock:
        if PLAN["running"]:
            return False
        PLAN.update(running=True, done=0, total=len(flagged_list), items=[], error="", finished_at=None)

    def go():
        try:
            for f in flagged_list:
                PLAN["items"].append(plan_one(f, library, flagged_ids))
                PLAN["done"] += 1
                time.sleep(0.4)
        except Exception as e:  # noqa: BLE001
            PLAN["error"] = str(e)[:200]
        PLAN["running"] = False
        PLAN["finished_at"] = time.time()
    threading.Thread(target=go, daemon=True).start()
    return True
