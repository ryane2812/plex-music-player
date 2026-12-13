"""Cleanup step 2: find duplicates, songs that won't play and songs with missing tags.

The pure helpers are unit tested. The scan reads the library from Plex into a snapshot table, then decodes each
file with ffmpeg in the background. It only reads; nothing is changed or moved here.
"""
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import db, plex
from . import tags as _tags

UNKNOWN_ALBUM = {"", "unknown album", "[unknown album]", "unknown", "[unknown]"}
UNKNOWN_ARTIST = {"", "unknown artist", "[unknown artist]", "unknown", "[unknown]"}
LOSSLESS = {"flac", "alac", "wav", "aiff", "ape", "wavpack", "wv"}
DUP_SECONDS = 3.0


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def missing_reasons(row) -> list:
    out = []
    if (row.get("album") or "").strip().lower() in UNKNOWN_ALBUM:
        out.append("No album")
    if (row.get("artist") or "").strip().lower() in UNKNOWN_ARTIST:
        out.append("No artist")
    if not row.get("number"):
        out.append("No track number")
    return out


def tag_score(row) -> int:
    return 3 - len(missing_reasons(row))


def quality_key(row, plays: int):
    """Higher is better: lossless, bitrate, completeness of tags, then how much you play it."""
    return (1 if (row.get("codec") or "").lower() in LOSSLESS else 0, row.get("bitrate") or 0, tag_score(row), plays)


ALBUM, EP, SINGLE = 2, 1, 0
KIND_NAMES = {ALBUM: "album", EP: "EP", SINGLE: "single"}


def release_kinds(rows, cut=None):
    """{track_id: ALBUM | EP | SINGLE} from how many songs each album has in the library, using the same cut-offs as
    the artist page (single_max, ep_max). A release named like the song itself counts as a single up to ep_max songs."""
    cut = cut or {"single_max": 3, "ep_max": 6}
    # Plex often splits one album into several (a different album artist on a feature track, say), so its album id
    # can undercount. Songs in the same folder with the same album name are counted too, and the bigger count wins.
    def keys(r):
        folder = os.path.dirname(r.get("path") or "")
        return ("id", r.get("album_id") or norm(r.get("album"))), ("folder", folder, norm(r.get("album"))) if folder else None
    sizes = {}
    for r in rows:
        for k in keys(r):
            if k:
                sizes[k] = sizes.get(k, 0) + 1
    out = {}
    for r in rows:
        n = max(sizes[k] for k in keys(r) if k)
        if n <= cut["single_max"] or (n <= cut["ep_max"] and norm(r.get("album")) == norm(r.get("title"))):
            out[r["track_id"]] = SINGLE
        elif n <= cut["ep_max"]:
            out[r["track_id"]] = EP
        else:
            out[r["track_id"]] = ALBUM
    return out


def clearly_worse(r, best) -> bool:
    """Only a big quality gap beats the album copy: lossless over lossy, or a much higher bitrate."""
    def lossless(x):
        return (x.get("codec") or "").lower() in LOSSLESS
    if lossless(best) and not lossless(r):
        return True
    if lossless(best) != lossless(r):
        return False
    bb, rb = best.get("bitrate") or 0, r.get("bitrate") or 0
    return bb - rb >= BITRATE_MARGIN and bb >= 1.25 * rb


def pick_keep(items, plays: dict, kinds=None):
    """The copy to suggest: the album copy over an EP or single unless it is clearly worse quality, then the better
    quality. None when two copies are equal on both (a coin flip is not a suggestion)."""
    kinds = kinds or {}
    q = lambda r: quality_key(r, plays.get(r["track_id"], 0))
    best_q = max(items, key=q)
    ok = [r for r in items if not clearly_worse(r, best_q)]
    rank = lambda r: (kinds.get(r["track_id"], ALBUM), q(r))
    ok.sort(key=rank, reverse=True)
    if len(ok) > 1 and rank(ok[0]) == rank(ok[1]):
        return None
    return ok[0]


def find_duplicates(rows, plays: dict, kinds=None):
    """Groups of the same song (same artist and title, lengths within 3 seconds). The suggested copy to keep is flagged."""
    by = {}
    for r in rows:
        if norm(r.get("title")) and norm(r.get("artist")):
            by.setdefault((norm(r["artist"]), norm(r["title"])), []).append(r)
    groups = []
    for key, items in by.items():
        if len(items) < 2:
            continue
        items = sorted(items, key=lambda r: r.get("duration_ms") or 0)
        cluster = [items[0]]
        clusters = []
        for r in items[1:]:
            if abs((r.get("duration_ms") or 0) - (cluster[0].get("duration_ms") or 0)) <= DUP_SECONDS * 1000:
                cluster.append(r)
            else:
                clusters.append(cluster)
                cluster = [r]
        clusters.append(cluster)
        for c in clusters:
            ids = {r["track_id"] for r in c}
            if len(ids) < 2:
                continue
            # a tie is not a suggestion: identical copies (often a clean and an explicit version) need you to pick
            best = pick_keep(c, plays, kinds)
            gkey = ",".join(sorted(ids))
            groups.append({"key": gkey, "items": [
                {**r, "plays": plays.get(r["track_id"], 0), "keep": best is not None and r["track_id"] == best["track_id"]} for r in
                sorted(c, key=lambda r: (best is not None and r["track_id"] == best["track_id"], quality_key(r, plays.get(r["track_id"], 0))), reverse=True)]})
    groups.sort(key=lambda g: (g["items"][0].get("artist") or "").lower())
    return groups


SAME_SECONDS = 1.5        # "definitely the same recording": lengths this close
BITRATE_MARGIN = 64       # kbps a lossy copy must beat the others by to be a clear winner


def classify(items, flags=None, liked=frozenset()):
    """Is this duplicate group safe to settle automatically?

    Returns ("safe", reason, keep_id) only when it is certainly the same recording (same artist, album, title, and
    lengths within 1.5 s) and one copy is clearly better and the copies to be removed have no history that would be
    lost (no plays, not marked "really like", not flagged). Everything else is ("review", why, None).
    """
    flags = flags or {}
    ids = [r["track_id"] for r in items]
    if len(items) < 2:
        return "review", "only one copy", None
    albums = {norm(r.get("album")) for r in items}
    if len(albums) != 1 or (items[0].get("album") or "").strip().lower() in UNKNOWN_ALBUM:
        return "review", "different or missing album", None
    durs = [(r.get("duration_ms") or 0) / 1000.0 for r in items]
    if max(durs) - min(durs) > SAME_SECONDS:
        return "review", "lengths differ", None
    if any(flags.get(i) for i in ids):
        return "review", "a copy is flagged", None
    best = max(items, key=lambda r: quality_key(r, r.get("plays", 0)))
    others = [r for r in items if r["track_id"] != best["track_id"]]
    if any(r.get("plays", 0) > 0 or r["track_id"] in liked for r in others):
        return "review", "a copy that would be removed has plays or a like", None

    def lossless(r):
        return (r.get("codec") or "").lower() in LOSSLESS
    if lossless(best) and not any(lossless(r) for r in others):
        return "safe", "lossless copy over lossy", best["track_id"]
    if all(lossless(r) == lossless(best) for r in others) and all((best.get("bitrate") or 0) - (r.get("bitrate") or 0) >= BITRATE_MARGIN
                                                                    and (best.get("bitrate") or 0) >= 1.25 * (r.get("bitrate") or 0) for r in others):
        return "safe", "same format at a clearly higher bitrate", best["track_id"]
    if (best.get("plays", 0) > 0 or best["track_id"] in liked) and all(r.get("plays", 0) == 0 for r in others):
        # the same quality class, and only one copy has ever been played or liked
        if all(lossless(r) == lossless(best) for r in others):
            return "safe", "the copy you play", best["track_id"]
    return "review", "no clear better copy", None


def clean_rule(items, flags=None, liked=frozenset(), clean=frozenset()):
    """No copy is marked explicit, but some are marked clean: suggest the best copy not marked clean (for you to
    confirm, never settled automatically). Returns (reason, keep_id) or None."""
    flags = flags or {}
    cl = [r for r in items if r["track_id"] in clean]
    rest = [r for r in items if r["track_id"] not in clean and not flags.get(r["track_id"])]
    if not cl or not rest:
        return None
    keep = max(rest, key=lambda r: quality_key(r, r.get("plays", 0)))
    return "the other copy is marked clean", keep["track_id"]


def explicit_rule(items, flags=None, liked=frozenset(), explicit=frozenset(), kinds=None):
    """Explicit-only libraries: a group with a copy whose file says explicit, and other copies that are not.

    Returns (reason, keep_id, remove_ids) or None. keep_id is the best explicit copy; remove_ids are every copy that
    is flagged 'needs explicit', or not marked explicit, and not liked. Explicit copies are never removed here.
    """
    flags = flags or {}
    ex = [r for r in items if r["track_id"] in explicit and not flags.get(r["track_id"])]
    rest = [r for r in items if r not in ex]
    if not ex or not rest:
        return None
    if any(r["track_id"] in liked for r in rest):
        return None
    keep = pick_keep(ex, {r["track_id"]: r.get("plays", 0) for r in ex}, kinds) or max(ex, key=lambda r: quality_key(r, r.get("plays", 0)))
    return "an explicit copy exists", keep["track_id"], [r["track_id"] for r in rest]


# ---- the scan ----

STATE = {"running": False, "phase": "", "done": 0, "total": 0, "error": "", "started_at": "", "finished_at": "", "cancel": False}
_lock = threading.Lock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def status():
    with _lock:
        return {k: v for k, v in STATE.items() if k != "cancel"}


def _set(**kw):
    with _lock:
        STATE.update(kw)


def start() -> bool:
    with _lock:
        if STATE["running"]:
            return False
        STATE.update(running=True, phase="Reading the library", done=0, total=0, error="", cancel=False,
                     started_at=now(), finished_at="")
    conn = db.connect()
    db.set_setting(conn, "check_running", "1")
    threading.Thread(target=_run, daemon=True).start()
    return True


def cancel():
    _set(cancel=True)


def _decode_ok(path: str):
    try:
        r = subprocess.run(["nice", "-n", "10", "ffmpeg", "-v", "error", "-xerror", "-i", path, "-vn", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return False, "took too long to decode"
    err = (r.stderr or "").strip()
    if r.returncode == 0 and not err:
        return True, ""
    return False, (err[:300] or f"ffmpeg exit code {r.returncode}")


def _snapshot(conn):
    rows, offset, size = [], 0, 500
    try:
        total = int(plex.music().totalViewSize(libtype="track"))
    except Exception:
        total = 0
    _set(total=total)
    while True:
        page = plex.page_raw("track", offset, size)
        for t in page:
            try:
                m = t.media[0]
                p = m.parts[0]
                d = plex.track_dict(t)
                rows.append((d["id"], d["title"], d["artist"], d["album"], d["number"], int((t.duration or 0)),
                             int(m.bitrate or 0), (m.audioCodec or ""), p.file, int(p.size or 0),
                             d["artist_id"], d["album_id"], d["thumb"]))
            except Exception:
                continue
        _set(done=len(rows))
        if len(page) < size or STATE["cancel"]:
            break
        offset += size
    conn.execute("DELETE FROM check_tracks")
    conn.executemany("INSERT INTO check_tracks(track_id,title,artist,album,number,duration_ms,bitrate,codec,path,size,"
                     "artist_id,album_id,thumb) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    return len(rows)


def _run():
    conn = db.connect()
    try:
        n = _snapshot(conn)
        if STATE["cancel"]:
            return
        _set(phase="Checking that files play", done=0, total=n)
        rows = conn.execute("SELECT track_id, path FROM check_tracks").fetchall()
        prev = {r["track_id"]: r for r in conn.execute("SELECT * FROM check_files").fetchall()}
        counter = {"missing": 0, "seen": 0}

        def one(r):
            if STATE["cancel"]:
                return None
            tid, plex_path = r["track_id"], r["path"]
            path = _tags.resolve_path(plex_path)
            if not path:
                return (tid, None, None, 0, "file not found in the music mount")
            try:
                st = os.stat(path)
            except OSError as e:
                return (tid, None, None, 0, str(e))
            old = prev.get(tid)
            if old and old["ok"] and old["size"] == st.st_size and abs((old["mtime"] or 0) - st.st_mtime) < 1:
                return (tid, st.st_size, st.st_mtime, 1, "")
            if st.st_size == 0:
                return (tid, st.st_size, st.st_mtime, 0, "the file is empty")
            ok, err = _decode_ok(path)
            return (tid, st.st_size, st.st_mtime, 1 if ok else 0, err)

        with ThreadPoolExecutor(max_workers=2) as pool:
            batch = []
            for res in pool.map(one, rows):
                if res is None:
                    break
                counter["seen"] += 1
                if res[4] == "file not found in the music mount":
                    counter["missing"] += 1
                if counter["seen"] == 50 and counter["missing"] >= 48:
                    _set(error="Most files were not found. Check that the music folder is mounted (MUSIC_HOST_PATH).")
                    STATE["cancel"] = True
                    break
                batch.append(res)
                if len(batch) >= 50:
                    _save(conn, batch)
                    batch = []
                _set(done=counter["seen"])
            _save(conn, batch)
        if not STATE["cancel"]:
            _set(phase="Done")
    except Exception as e:
        _set(error=str(e))
    finally:
        _set(running=False, finished_at=now(), cancel=False)
        db.set_setting(conn, "check_running", "0")


def _save(conn, batch):
    if not batch:
        return
    t = now()
    conn.executemany("INSERT OR REPLACE INTO check_files(track_id,size,mtime,ok,error,checked_at) VALUES(?,?,?,?,?,?)",
                     [(a, b, c, d, e, t) for a, b, c, d, e in batch])
    conn.commit()
