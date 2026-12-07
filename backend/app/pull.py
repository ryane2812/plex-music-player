"""Everything an artist has on YouTube Music that you do not have yet.

Looks through all their albums and singles, drops what you already own (library, old archive, clean edits), keeps one copy
of each song (the explicit one when there are two) and shows the result before anything downloads.
"""
import threading
import time

from . import db, explicitfix, ytm

PULL = {"running": False, "artist": "", "done": 0, "total": 0, "error": "", "albums": [], "skipped": {}, "tracks": 0}
_plan_tracks: list = []        # the tracks behind PULL["albums"], kept here so the page need not send them back
_lock = threading.Lock()


def releases(yt, browse_id) -> list:
    """All albums, singles and EPs: [{title, year, browse_id, kind, explicit}] with albums first."""
    a = yt.get_artist(browse_id)
    out = []
    for key in ("albums", "singles"):
        sec = a.get(key) or {}
        items = sec.get("results") or []
        if sec.get("browseId") and sec.get("params"):
            try:
                items = yt.get_artist_albums(sec["browseId"], sec["params"]) or items
            except Exception:  # noqa: BLE001
                pass
        for c in items:
            if c.get("browseId"):
                out.append({"title": c.get("title", ""), "year": c.get("year"), "browse_id": c["browseId"], "kind": key, "explicit": bool(c.get("isExplicit"))})
    return out


def choose(candidates):
    """One copy of each song. candidates: tracks in release order. Explicit beats clean; otherwise the first (albums come before singles)."""
    best = {}
    for t in candidates:
        k = explicitfix.base_title(t["title"])
        if not k:
            continue
        cur = best.get(k)
        if cur is None or (t.get("explicit") and not cur.get("explicit")):
            best[k] = t
    return list(best.values())


def prepare(name, browse_id, library):
    with _lock:
        if PULL["running"]:
            return False
        PULL.update(running=True, artist=name, done=0, total=0, error="", albums=[], skipped={}, tracks=0)
        _plan_tracks.clear()

    def go():
        try:
            yt = ytm.client()
            bid = browse_id or ytm._browse_id(yt, db.connect(), name)
            if not bid:
                raise RuntimeError(f"could not find {name} on YouTube Music")
            rel = releases(yt, bid)
            PULL["total"] = len(rel)
            cands = []
            for r in rel:
                try:
                    for t in ytm.expand("album", r["browse_id"], None, {"artist": name}):
                        t["release"] = r["title"]
                        cands.append(t)
                except Exception:  # noqa: BLE001  one bad album should not stop the rest
                    pass
                PULL["done"] += 1
                time.sleep(0.3)
            todo, skipped = ytm.plan(choose(cands), library)
            why = {}
            for _t, w in skipped:
                why[w] = why.get(w, 0) + 1
            by = {}
            for t in todo:
                by.setdefault(t["album"] or "Singles", []).append(t)
            _plan_tracks.extend(todo)
            PULL["albums"] = [{"album": a, "year": ts[0].get("year"), "tracks": [{"title": t["title"], "explicit": bool(t.get("explicit"))} for t in ts]} for a, ts in by.items()]
            PULL["skipped"] = why
            PULL["tracks"] = len(todo)
        except Exception as e:  # noqa: BLE001
            PULL["error"] = str(e)[:200]
        PULL["running"] = False
    threading.Thread(target=go, daemon=True).start()
    return True


def selected(albums):
    """The prepared tracks, limited to these album names (all if None)."""
    keep = set(albums) if albums is not None else None
    return [t for t in _plan_tracks if keep is None or (t["album"] or "Singles") in keep]
