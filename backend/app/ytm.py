"""YouTube Music: sign in with pasted browser headers, a Discover feed, new releases from the artists you play,
and downloads (yt-dlp) into a folder inside the music library.

The pure helpers at the top are unit tested. Everything that talks to YouTube is imported lazily and wrapped,
because it needs the real network and the signed-in cookies.
"""
import hashlib
import json
import os
import random
import re
import shlex
import threading
import time
from datetime import datetime, timezone

from . import db

MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/music")
DOWNLOAD_DIR = os.environ.get("YTM_DOWNLOAD_DIR", MUSIC_ROOT)   # straight into the Plex music library: Artist/Album/NN - Title
COOKIE_FILE = os.environ.get("YTM_COOKIE_FILE", "/data/ytm_cookies.txt")
ORIGIN = "https://music.youtube.com"
SETTING = "ytm_headers"
FORMAT = os.environ.get("YTM_FORMAT", "m4a").lower()          # m4a (as downloaded, no re-encode) or mp3 (converted, like the old yt-dlp setup)
ARCHIVE = os.environ.get("YTM_ARCHIVE", "/data/ytm_archive.txt")      # videos Prex has downloaded
IMPORT_ARCHIVE = os.environ.get("YTM_IMPORT_ARCHIVE", "/data/import-archive.txt")  # an archive.txt from an older yt-dlp setup
SLEEP_BETWEEN = (5, 15)   # seconds, as polite as the old setup
CLEAN_RE = re.compile(r"\bclean\b", re.I)


# ---------- pure helpers ----------

def parse_headers(text: str) -> dict:
    """Turn what you copy from the browser (request headers, or 'Copy as cURL') into a lowercase header dict."""
    text = (text or "").strip()
    if not text:
        raise ValueError("nothing pasted")
    h = {}
    if text.lower().startswith("curl"):
        # read the -H / -b options with patterns, not a shell parser: the request body that follows can hold quote marks
        # that confuse one, and then every header is lost
        opt = re.compile(r"""(?:^|\s)(-H|--header|-b|--cookie)\s+\$?(?:'((?:[^']|'\\'')*)'|"((?:[^"\\]|\\.)*)")""", re.S)
        for m in opt.finditer(text.replace("\r", "")):
            flag, val = m.group(1), m.group(2) if m.group(2) is not None else (m.group(3) or "")
            if flag in ("-b", "--cookie"):
                h["cookie"] = val.strip()
            else:
                k, _, v = val.partition(":")
                h[k.strip().lower()] = v.strip()
    else:
        lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
        if any(": " in ln or ln.endswith(":") for ln in lines if not ln.startswith(":")):
            for ln in lines:
                if ln.startswith(":"):          # HTTP/2 pseudo headers such as ":authority: music.youtube.com"
                    continue
                k, sep, v = ln.partition(":")
                if sep:
                    h[k.strip().lower()] = v.strip()
        else:                                    # Chrome sometimes pastes name and value on alternate lines
            for k, v in zip(lines[::2], lines[1::2]):
                h[k.strip().lower().rstrip(":")] = v.strip()
    h = {k: v for k, v in h.items() if k and not k.startswith(":")}
    cookie = h.get("cookie", "")
    if not cookie:
        raise ValueError("no cookie header found. Copy the request headers of a request to music.youtube.com while signed in")
    if "SAPISID" not in cookie:
        raise ValueError("this cookie has no SAPISID, so it is not a signed-in YouTube Music request")
    return h


def cookie_value(cookie: str, name: str):
    for part in cookie.split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return None


def build_auth(h: dict) -> dict:
    """The headers ytmusicapi wants, including the SAPISIDHASH that proves the cookie is ours."""
    sapisid = cookie_value(h["cookie"], "__Secure-3PAPISID") or cookie_value(h["cookie"], "SAPISID")
    ts = str(int(time.time()))
    digest = hashlib.sha1(f"{ts} {sapisid} {ORIGIN}".encode()).hexdigest()
    return {
        "accept": "*/*", "content-type": "application/json",
        "user-agent": h.get("user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"),
        "cookie": h["cookie"], "x-goog-authuser": h.get("x-goog-authuser", "0"), "x-origin": ORIGIN,
        "authorization": f"SAPISIDHASH {ts}_{digest}",
    }


def netscape_cookies(cookie: str) -> str:
    """The cookie header as a Netscape cookies.txt, which is what yt-dlp reads."""
    out = ["# Netscape HTTP Cookie File"]
    exp = int(time.time()) + 365 * 24 * 3600
    for part in cookie.split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k:
            out.append(f".youtube.com\tTRUE\t/\tTRUE\t{exp}\t{k}\t{v}")
    return "\n".join(out) + "\n"


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def safe_name(s, fallback="Unknown") -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s or "").strip(" .")
    return s[:120] or fallback


def best_thumb(thumbs) -> str | None:
    if not thumbs:
        return None
    url = max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0)).get("url")
    if url and "googleusercontent" in url or url and "ggpht" in url:
        url = re.sub(r"=w\d+-h\d+[^&]*$", "=w600-h600", url)
    return url


def artist_names(item) -> str:
    a = item.get("artists") or item.get("artist")
    if isinstance(a, list):
        return ", ".join(x.get("name", "") for x in a if isinstance(x, dict) and x.get("name"))
    if isinstance(a, dict):
        return a.get("name", "")
    return a or ""


def normalize_item(c: dict):
    """One card from the home feed as {kind, title, artist, ...}, or None for things we cannot get (artists, podcasts)."""
    browse = c.get("browseId") or ""
    if c.get("videoId"):
        kind = "song"
    elif browse.startswith("MPRE") or browse.startswith("OLAK"):
        kind = "album"
    elif c.get("playlistId"):
        kind = "playlist"
    elif browse.startswith("UC"):
        kind = "artist"
    else:
        return None
    album = c.get("album")
    return {"kind": kind, "title": c.get("title") or "", "artist": artist_names(c) or c.get("description", "") or "",
            "album": (album or {}).get("name") if isinstance(album, dict) else (album or ""),
            "year": c.get("year"), "video_id": c.get("videoId"), "browse_id": browse or None, "playlist_id": c.get("playlistId"),
            "thumb": best_thumb(c.get("thumbnails")), "explicit": bool(c.get("isExplicit")), "artist_id": first_artist_id(c)}


def first_artist_id(item):
    a = item.get("artists")
    if isinstance(a, list):
        for x in a:
            if isinstance(x, dict) and x.get("id"):
                return x["id"]
    a = item.get("artist")
    if isinstance(a, dict):
        return a.get("id")
    return None


def normalize_home(shelves) -> list:
    out = []
    for sh in shelves or []:
        items = [x for x in (normalize_item(c) for c in sh.get("contents") or [] if isinstance(c, dict)) if x]
        if items:
            out.append({"title": sh.get("title") or "", "items": items})
    return out


def is_recent(year, today=None) -> bool:
    """Counts as new: released this year, or last year while it is still early in the year."""
    if not year:
        return False
    today = today or datetime.now()
    try:
        y = int(year)
    except (TypeError, ValueError):
        return False
    return y >= today.year or (today.month <= 3 and y == today.year - 1)


def in_library(library, artist, title=None, album=None) -> bool:
    """library: set of norm(artist)+'|'+norm(title) and norm(artist)+'||'+norm(album) keys."""
    a = norm(artist.split(",")[0])
    if title and f"{a}|{norm(title)}" in library:
        return True
    return bool(album and f"{a}||{norm(album)}" in library)


def library_keys(tracks) -> set:
    keys = set()
    for t in tracks:
        a = norm(t.get("artist"))
        keys.add(f"{a}|{norm(t.get('title'))}")
        if t.get("album"):
            keys.add(f"{a}||{norm(t['album'])}")
    return keys


def target_path(artist, album, title, number, ext="m4a") -> str:
    """Artist/Album/NN - Title.ext, the same layout the old yt-dlp setup used."""
    folder = os.path.join(DOWNLOAD_DIR, safe_name(artist), safe_name(album, "Singles"))
    prefix = f"{int(number):02d} - " if number else ""
    return os.path.join(folder, f"{prefix}{safe_name(title)}.{ext}")


def is_clean_edit(title) -> bool:
    """The old setup skipped any title with the word 'clean' (you want the explicit versions)."""
    return bool(CLEAN_RE.search(title or ""))


def parse_archive(text) -> set:
    """yt-dlp download-archive lines look like 'youtube dQw4w9WgXcQ'. Returns the video ids."""
    ids = set()
    for ln in (text or "").splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[0].lower() in ("youtube", "youtubemusic"):
            ids.add(parts[1])
    return ids


_have_cache = {"at": 0, "ids": set()}


def known_video_ids(force=False) -> set:
    """Every video you already have: the old archive.txt, our own archive, and any .info.json files next to downloads."""
    if not force and time.time() - _have_cache["at"] < 600:
        return _have_cache["ids"]
    ids = set()
    for path in (IMPORT_ARCHIVE, ARCHIVE):
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                ids |= parse_archive(f.read())
        except OSError:
            pass
    for root, dirs, files in os.walk(DOWNLOAD_DIR):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            if fn.endswith(".info.json"):
                try:
                    with open(os.path.join(root, fn), encoding="utf-8") as f:
                        vid = json.load(f).get("id")
                    if vid:
                        ids.add(vid)
                except Exception:  # noqa: BLE001
                    pass
    _have_cache.update(at=time.time(), ids=ids)
    return ids


def remember(video_id):
    try:
        os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
        with open(ARCHIVE, "a") as f:
            f.write(f"youtube {video_id}\n")
    except OSError:
        pass
    _have_cache["ids"].add(video_id)


# ---------- connection ----------

def connected() -> bool:
    return bool(db.get_setting(db.connect(), SETTING))


def connect(text: str) -> dict:
    h = parse_headers(text)
    conn = db.connect()
    db.set_setting(conn, SETTING, json.dumps(h))
    os.makedirs(os.path.dirname(COOKIE_FILE), exist_ok=True)
    with open(COOKIE_FILE, "w") as f:
        f.write(netscape_cookies(h["cookie"]))
    os.chmod(COOKIE_FILE, 0o600)
    try:
        return status(check=True)
    except Exception as e:  # noqa: BLE001
        disconnect()
        raise ValueError(f"YouTube Music did not accept those headers: {e}")


def disconnect():
    conn = db.connect()
    conn.execute("DELETE FROM settings WHERE key=?", (SETTING,))
    conn.commit()
    try:
        os.remove(COOKIE_FILE)
    except OSError:
        pass


def client():
    from ytmusicapi import YTMusic
    raw = db.get_setting(db.connect(), SETTING)
    if not raw:
        raise RuntimeError("not connected to YouTube Music")
    return YTMusic(auth=json.dumps(build_auth(json.loads(raw))))


def diagnose() -> dict:
    """What YouTube Music thinks of the pasted headers, so a feed that is not yours can be traced."""
    h = json.loads(db.get_setting(db.connect(), SETTING))
    out = {"cookie_names": sorted({p.strip().partition("=")[0] for p in h.get("cookie", "").split(";") if "=" in p}),
           "authuser": h.get("x-goog-authuser", "(none, so 0)"), "origin_header": h.get("origin") or h.get("x-origin") or "(none)"}
    yt = client()
    try:
        ai = yt.get_account_info() or {}
        out["account"] = ai.get("accountName")
        out["handle"] = ai.get("channelHandle")
    except Exception as e:  # noqa: BLE001
        out["account_error"] = str(e)[:160]
    try:
        hist = yt.get_history() or []
        out["history_count"] = len(hist)
        out["history_sample"] = [f"{t.get('title')} - {artist_names(t)}" for t in hist[:3]]
    except Exception as e:  # noqa: BLE001
        out["history_error"] = str(e)[:160]
    try:
        out["home_shelves"] = [sh.get("title") for sh in (yt.get_home(limit=6) or [])]
    except Exception as e:  # noqa: BLE001
        out["home_error"] = str(e)[:160]
    return out


def status(check=False) -> dict:
    if not connected():
        return {"connected": False}
    out = {"connected": True}
    if check:
        yt = client()
        yt.get_home(limit=1)   # raises when the cookie is not accepted
        out["ok"] = True
        # the home feed answers even when signed out, so ask for something only a signed-in account has
        try:
            yt.get_account_info()
            out["signed_in"] = True
        except Exception:  # noqa: BLE001
            try:
                yt.get_history()
                out["signed_in"] = True
            except Exception:  # noqa: BLE001
                out["signed_in"] = False
    return out


# ---------- discover ----------

GENERIC_SHELF = re.compile(r"community|trending|charts?\b|featured", re.I)   # YouTube's one-size-fits-all shelves, not yours
LAST_DISCOVER = {"hidden": [], "account": ""}


def discover(library=frozenset()) -> list:
    yt = client()
    shelves = normalize_home(yt.get_home(limit=8))
    LAST_DISCOVER["hidden"] = [sh["title"] for sh in shelves if GENERIC_SHELF.search(sh["title"])]
    shelves = [sh for sh in shelves if not GENERIC_SHELF.search(sh["title"])]
    try:
        LAST_DISCOVER["account"] = (yt.get_account_info() or {}).get("accountName", "")
    except Exception:  # noqa: BLE001
        LAST_DISCOVER["account"] = ""
    try:   # your own history is always yours, even when the home feed is not personalised
        seen, items = set(), []
        for t in yt.get_history() or []:
            it = normalize_item(t)
            if it and it["video_id"] not in seen:
                seen.add(it["video_id"])
                it["in_library"] = in_library(library, it["artist"], it["title"])
                items.append(it)
            if len(items) >= 20:
                break
        if items:
            shelves.insert(0, {"title": "Listen again (your history)", "items": items})
    except Exception:  # noqa: BLE001
        pass
    for sh in shelves:
        for it in sh["items"]:
            it["in_library"] = in_library(library, it["artist"], it["title"] if it["kind"] == "song" else None,
                                          it["title"] if it["kind"] == "album" else None)
    return shelves


# ---------- new releases from your library artists ----------
#
# Every night Prex reads each watched library artist's albums and singles on YouTube Music.
# - Every release goes in ytm_seen. On an artist's first check they are the baseline and never shown as new;
#   a release that turns up on a later check "newly appeared" and goes in the home page row.
# - Releases from this year that are not in the library also go in ytm_new (the full list on Discover).

NEW = {"running": False, "done": 0, "total": 0, "error": "", "finished_at": None, "artist": "", "found": 0}
NEW_HOUR = 1           # local hour of the nightly check (before the 3 AM Daily Mix)
PAUSE_S = 0.6          # between artists: gentle with YouTube


def top_artists(conn, names, limit=40) -> list:
    """names: artist_id -> name. The artists you played most in the last year."""
    since = datetime.now(timezone.utc).timestamp() - 365 * 86400
    counts = {}
    for r in conn.execute("SELECT artist_id, started_at FROM plays WHERE artist_id IS NOT NULL AND end_reason != 'error'"):
        try:
            t = datetime.fromisoformat(str(r["started_at"]).replace("Z", "+00:00")).timestamp()
        except Exception:  # noqa: BLE001
            continue
        if t >= since and r["artist_id"] in names:
            counts[r["artist_id"]] = counts.get(r["artist_id"], 0) + 1
    ranked = sorted(counts, key=lambda a: -counts[a])
    return [names[a] for a in ranked[:limit]]


def _browse_id(yt, conn, name):
    key = norm(name)
    row = conn.execute("SELECT browse_id, checked_at FROM ytm_artist WHERE name_norm=?", (key,)).fetchone()
    if row and (row["browse_id"] or (time.time() - datetime.fromisoformat(row["checked_at"]).timestamp()) < 30 * 86400):
        return row["browse_id"]
    found = None
    for r in yt.search(name, filter="artists", limit=3):
        if norm(r.get("artist") or r.get("title")) == key and r.get("browseId"):
            found = r["browseId"]
            break
    conn.execute("INSERT OR REPLACE INTO ytm_artist(name_norm, name, browse_id, checked_at) VALUES(?,?,?,?)",
                 (key, name, found, datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return found


def library_artists(tracks) -> dict:
    """norm(name) -> name for every artist in the library."""
    out = {}
    for t in tracks:
        name = t.get("artist")
        if name and norm(name) and norm(name) not in out:
            out[norm(name)] = name
    return out


def watched(conn, artists: dict) -> list:
    """The library artists to check: everyone except the ones turned off. Sorted by name."""
    off = {r["name_norm"] for r in conn.execute("SELECT name_norm FROM ytm_watch_off")}
    return sorted((n for k, n in artists.items() if k not in off), key=str.lower)


def set_watch(conn, name, watch: bool):
    key = norm(name)
    if watch:
        conn.execute("DELETE FROM ytm_watch_off WHERE name_norm=?", (key,))
    else:
        conn.execute("INSERT OR REPLACE INTO ytm_watch_off(name_norm, name, at) VALUES(?,?,?)",
                     (key, name, datetime.now().isoformat(timespec="seconds")))
    conn.commit()


def is_watched(conn, name) -> bool:
    return conn.execute("SELECT 1 FROM ytm_watch_off WHERE name_norm=?", (norm(name),)).fetchone() is None


def watch_off(conn) -> list:
    return [{"name": r["name"], "at": r["at"]} for r in conn.execute("SELECT name, at FROM ytm_watch_off ORDER BY name COLLATE NOCASE")]


def unmatched(conn, artists: dict) -> list:
    """Watched library artists Prex could not find on YouTube Music (so they are not checked)."""
    off = {r["name_norm"] for r in conn.execute("SELECT name_norm FROM ytm_watch_off")}
    return sorted((artists[r["name_norm"]] for r in conn.execute("SELECT name_norm FROM ytm_artist WHERE browse_id IS NULL")
                   if r["name_norm"] in artists and r["name_norm"] not in off), key=str.lower)


def _year(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def could_be_new(year, today=None) -> bool:
    """A release that turns up after the baseline counts as new only if it is from this year or last year (or has no
    year), so an old album YouTube starts listing is not shown as a new release."""
    today = today or datetime.now()
    y = _year(year)
    return y is None or y >= today.year - 1


def artist_releases(page) -> list:
    """Albums and singles/EPs from a get_artist() page as [{browse_id, title, year, kind, type, thumb}]."""
    out = []
    for kind, sect in (("album", "albums"), ("single", "singles")):
        for r in (page.get(sect) or {}).get("results") or []:
            if r.get("browseId"):
                out.append({"browse_id": r["browseId"], "title": r.get("title") or "", "year": _year(r.get("year")), "kind": kind,
                            "type": r.get("type") or None, "thumb": best_thumb(r.get("thumbnails"))})
    return out


def record_releases(conn, name, releases, library, now=None) -> int:
    """Store one artist's releases. Returns how many newly appeared (0 on the artist's first check, the baseline)."""
    now = now or datetime.now()
    stamp = now.isoformat(timespec="seconds")
    key = norm(name)
    first = conn.execute("SELECT 1 FROM ytm_scanned WHERE name_norm=?", (key,)).fetchone() is None
    fresh = 0
    for r in releases:
        if conn.execute("SELECT 1 FROM ytm_seen WHERE browse_id=?", (r["browse_id"],)).fetchone() is None:
            is_new = not first and could_be_new(r["year"], now)
            conn.execute("INSERT INTO ytm_seen(browse_id, artist_norm, artist, title, year, kind, type, thumb, first_seen, baseline) "
                         "VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (r["browse_id"], key, name, r["title"], r["year"], r["kind"], r["type"], r["thumb"], stamp, 0 if is_new else 1))
            fresh += is_new
        if is_recent(r["year"], now) and not (in_library(library, name, album=r["title"]) or in_library(library, name, title=r["title"])):
            conn.execute("INSERT OR IGNORE INTO ytm_new(browse_id, artist, title, year, kind, thumb, found_at, type) VALUES(?,?,?,?,?,?,?,?)",
                         (r["browse_id"], name, r["title"], r["year"] or 0, r["kind"], r["thumb"], stamp, r["type"]))
    conn.execute("INSERT INTO ytm_scanned(name_norm, first_at, last_at) VALUES(?,?,?) "
                 "ON CONFLICT(name_norm) DO UPDATE SET last_at=excluded.last_at", (key, stamp, stamp))
    conn.commit()
    return fresh


def refresh_new(names, library, yt=None, pause=PAUSE_S, now=None):
    """Check these artists on YouTube Music (see record_releases). One artist failing never stops the rest."""
    if NEW["running"]:
        return
    NEW.update(running=True, done=0, total=len(names), error="", artist="", found=0)
    conn = db.connect()
    try:
        yt = yt or client()
        for name in names:
            NEW["artist"] = name
            try:
                bid = _browse_id(yt, conn, name)
                if bid:
                    NEW["found"] += record_releases(conn, name, artist_releases(yt.get_artist(bid)), library, now)
            except Exception as e:  # noqa: BLE001
                NEW["error"] = f"{name}: {e}"
            NEW["done"] += 1
            if pause:
                time.sleep(pause)
        NEW["finished_at"] = datetime.now().isoformat(timespec="seconds")
    except Exception as e:  # noqa: BLE001
        NEW["error"] = str(e)
    finally:
        NEW.update(running=False, artist="")


def _label(r):
    return r["type"] or ("Album" if r["kind"] == "album" else "Single")


def _item(r, year_key="year"):
    return {"kind": "album", "title": r["title"], "artist": r["artist"], "year": r[year_key] or None, "browse_id": r["browse_id"],
            "thumb": r["thumb"], "type": _label(r), "group": "single" if _label(r).lower() == "single" else "album"}


def _in_lib(library, r):
    return in_library(library, r["artist"], album=r["title"]) or in_library(library, r["artist"], title=r["title"])


def new_releases(library=frozenset()) -> list:
    """Discover's full list: this year's releases by watched artists that are not in the library."""
    off = _off_set()
    rows = db.connect().execute("SELECT * FROM ytm_new WHERE dismissed=0 ORDER BY year DESC, found_at DESC LIMIT 1000").fetchall()
    rows = [r for r in rows if norm(r["artist"]) not in off]
    return [_item(r) for r in rows if not _in_lib(library, r)]


def _off_set():
    return {r["name_norm"] for r in db.connect().execute("SELECT name_norm FROM ytm_watch_off")}


def newly_appeared(library=frozenset()) -> list:
    """The home page row: releases that turned up after the baseline, newest first, until downloaded or hidden."""
    off = _off_set()
    rows = db.connect().execute("SELECT * FROM ytm_seen WHERE baseline=0 AND dismissed=0 ORDER BY first_seen DESC, year DESC").fetchall()
    return [dict(_item(r), found=r["first_seen"][:10]) for r in rows if r["artist_norm"] not in off and not _in_lib(library, r)]


def checked_any() -> bool:
    return db.connect().execute("SELECT 1 FROM ytm_scanned LIMIT 1").fetchone() is not None


def dismiss_new(browse_id):
    conn = db.connect()
    conn.execute("UPDATE ytm_new SET dismissed=1 WHERE browse_id=?", (browse_id,))
    conn.execute("UPDATE ytm_seen SET dismissed=1 WHERE browse_id=?", (browse_id,))
    conn.commit()


# ---------- YouTube's own New releases and Albums for you shelves (for the home page) ----------

HOME_SHELVES = (
    ("new_releases", re.compile(r"new releases?", re.I)),
    ("albums_for_you", re.compile(r"albums? for you|recommended albums|albums you might like|albums? (?:we )?think you", re.I)),
)
_home_cache = {"at": 0.0, "data": None, "refreshing": False}
HOME_TTL_S = 15 * 60


def pick_home_shelves(shelves) -> list:
    """From the home feed's shelves, the New releases and Albums for you ones (in that order), each at most once."""
    out = []
    for key, rx in HOME_SHELVES:
        for sh in shelves:
            if rx.search(sh.get("title") or "") and sh.get("items") and not any(o["title"] == sh["title"] for o in out):
                out.append({"key": key, "title": sh["title"], "items": sh["items"]})
                break
    return out


def _fetch_home_shelves():
    shelves = pick_home_shelves(normalize_home(client().get_home(limit=10)))
    _home_cache.update(at=time.time(), data=shelves)
    return shelves


def _refresh_home_shelves():
    try:
        _fetch_home_shelves()
    except Exception:  # noqa: BLE001  (keep answering the last copy; try again next time)
        pass
    finally:
        _home_cache["refreshing"] = False


def warm_home_shelves():
    """Fetch the shelves in the background (at start-up), so the first Home visit does not wait on YouTube."""
    if connected() and _home_cache["data"] is None and not _home_cache["refreshing"]:
        _home_cache["refreshing"] = True
        threading.Thread(target=_refresh_home_shelves, daemon=True).start()


def home_shelves(library=frozenset(), fresh=False) -> list:
    """YouTube's shelves for Home. A saved copy is answered at once; once it is 15 minutes old a fresh one is fetched
    in the background for next time. Only the very first fetch (or fresh=True) waits on YouTube."""
    if fresh or _home_cache["data"] is None:
        shelves = _fetch_home_shelves()
    else:
        shelves = _home_cache["data"]
        if time.time() - _home_cache["at"] >= HOME_TTL_S and not _home_cache["refreshing"]:
            _home_cache["refreshing"] = True
            threading.Thread(target=_refresh_home_shelves, daemon=True).start()
    out = []
    for sh in shelves:
        items = [dict(it, in_library=in_library(library, it["artist"], it["title"] if it["kind"] == "song" else None,
                                                it["title"] if it["kind"] == "album" else None)) for it in sh["items"]]
        out.append(dict(sh, items=items))
    return out


# ---------- downloads ----------

JOBS = []          # newest last; each {id, title, state, done, total, error}
_queue = []
_lock = threading.Lock()
_worker = None
_on_idle = None    # called when the queue empties and something was downloaded (rescan Plex)


def expand(kind, browse_id=None, playlist_id=None, item=None) -> list:
    """The songs behind a card: [{video_id, title, artist, album, number, year, thumb}]."""
    yt = client()
    if kind == "song":
        return [{"video_id": item["video_id"], "title": item["title"], "artist": item.get("artist", ""), "album": item.get("album") or "",
                 "explicit": bool(item.get("explicit")), "number": item.get("number"), "year": item.get("year"), "thumb": item.get("thumb")}]
    if kind == "album":
        a = yt.get_album(browse_id)
        art = artist_names(a) or (item or {}).get("artist", "")
        thumb = best_thumb(a.get("thumbnails"))
        return [{"video_id": t["videoId"], "title": t["title"], "artist": artist_names(t) or art, "album": a.get("title", ""),
                 "number": t.get("trackNumber") or (i + 1), "year": a.get("year"), "album_artist": art, "thumb": thumb, "explicit": bool(t.get("isExplicit"))}
                for i, t in enumerate(a.get("tracks") or []) if t.get("videoId") and t.get("isAvailable", True)]
    if kind == "playlist":
        p = yt.get_playlist(playlist_id or browse_id, limit=100)
        return [{"video_id": t["videoId"], "title": t["title"], "artist": artist_names(t), "album": (t.get("album") or {}).get("name", "") if isinstance(t.get("album"), dict) else "",
                 "number": None, "year": None, "thumb": best_thumb(t.get("thumbnails")), "explicit": bool(t.get("isExplicit"))}
                for t in p.get("tracks") or [] if t.get("videoId")]
    raise ValueError(f"cannot download a {kind}")


_stream_cache: dict = {}
STREAM_TTL = 3600


def stream_info(video_id, fetch=None, now=time.time) -> dict:
    """{url, headers} for listening to a song without saving it. YouTube's link expires, so it is kept for an hour."""
    hit = _stream_cache.get(video_id)
    if hit and now() - hit["at"] < STREAM_TTL:
        return hit
    if fetch is None:
        def fetch(vid):
            import yt_dlp
            opts = {"format": "bestaudio[ext=m4a]/bestaudio", "quiet": True, "noplaylist": True, "skip_download": True,
                    "cookiefile": COOKIE_FILE if os.path.exists(COOKIE_FILE) else None}
            with yt_dlp.YoutubeDL({k: v for k, v in opts.items() if v is not None}) as y:
                i = y.extract_info(f"{ORIGIN}/watch?v={vid}", download=False)
            return {"url": i["url"], "headers": i.get("http_headers") or {}}
    got = fetch(video_id)
    got["at"] = now()
    if len(_stream_cache) > 200:
        _stream_cache.clear()
    _stream_cache[video_id] = got
    return got


# ---------- looking inside an album, playlist, mix or artist ----------

def _track(t, artist="", album="", number=None, thumb=None):
    alb = t.get("album")
    return {"video_id": t.get("videoId"), "title": t.get("title") or "", "artist": artist_names(t) or artist,
            "album": (alb.get("name") if isinstance(alb, dict) else alb) or album, "number": number,
            "explicit": bool(t.get("isExplicit")), "duration": t.get("duration") or "", "artist_id": first_artist_id(t),
            "thumb": best_thumb(t.get("thumbnails")) or thumb}


def _mark(tracks, library):
    for t in tracks:
        t["in_library"] = in_library(library, t["artist"], t["title"])
    return tracks


def detail(kind, browse_id, library=frozenset()) -> dict:
    """What is inside an album, playlist (or mix) or artist: {kind, title, artist, thumb, tracks, sections}."""
    yt = client()
    if kind == "album":
        a = yt.get_album(browse_id)
        art = artist_names(a)
        th = best_thumb(a.get("thumbnails"))
        tr = [_track(t, art, a.get("title", ""), t.get("trackNumber") or i + 1, th)
              for i, t in enumerate(a.get("tracks") or []) if t.get("videoId")]
        return {"kind": "album", "title": a.get("title", ""), "artist": art, "artist_id": first_artist_id(a), "year": a.get("year"), "thumb": th,
                "browse_id": browse_id, "tracks": _mark(tr, library), "sections": []}
    if kind == "playlist":
        try:
            p = yt.get_playlist(browse_id, limit=100)
            tr = [_track(t) for t in p.get("tracks") or [] if t.get("videoId")]
            title, th = p.get("title", ""), best_thumb(p.get("thumbnails"))
        except Exception:  # noqa: BLE001  mixes and radios are not normal playlists
            w = yt.get_watch_playlist(playlistId=browse_id, limit=50)
            tr = [_track(t) for t in w.get("tracks") or [] if t.get("videoId")]
            title, th = "Mix", (tr[0]["thumb"] if tr else None)
        return {"kind": "playlist", "title": title, "artist": "", "thumb": th, "playlist_id": browse_id, "tracks": _mark(tr, library), "sections": []}
    if kind == "artist":
        a = yt.get_artist(browse_id)
        name = a.get("name", "")
        songs = [_track(t, name) for t in ((a.get("songs") or {}).get("results") or []) if t.get("videoId")]
        secs = []
        for key, label in (("albums", "Albums"), ("singles", "Singles and EPs")):
            items = []
            for c in ((a.get(key) or {}).get("results") or []):
                it = normalize_item({**c, "artists": c.get("artists") or [{"name": name, "id": browse_id}]})
                if it:
                    it["in_library"] = in_library(library, name, album=it["title"])
                    items.append(it)
            if items:
                secs.append({"title": label, "items": items})
        return {"kind": "artist", "title": name, "artist": "", "thumb": best_thumb(a.get("thumbnails")), "tracks": _mark(songs, library), "sections": secs}
    raise ValueError(f"cannot open a {kind}")


def plan(tracks, library=frozenset()):
    """Splits tracks into those to download and those skipped, with a reason, so nothing is downloaded twice."""
    have = known_video_ids()
    todo, skipped = [], []
    for t in tracks:
        if t["video_id"] in have:
            skipped.append((t, "already downloaded before"))
        elif in_library(library, t["artist"], title=t["title"]):
            skipped.append((t, "already in your library"))
        elif is_clean_edit(t["title"]):
            skipped.append((t, "clean edit"))
        else:
            todo.append(t)
    return todo, skipped


def enqueue(title, tracks, skipped=0) -> dict:
    global _worker
    job = {"id": int(time.time() * 1000), "title": title, "state": "queued", "done": 0, "total": len(tracks), "error": "", "files": 0, "skipped": skipped}
    with _lock:
        JOBS.append(job)
        del JOBS[:-40]
        _queue.append((job, tracks))
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, daemon=True)
            _worker.start()
    return job


def _tag(path, t):
    from mutagen.mp4 import MP4, MP4Cover
    import requests
    f = MP4(path)
    f["\xa9nam"] = [t["title"]]
    f["\xa9ART"] = [t["artist"]]
    f["aART"] = [t.get("album_artist") or t["artist"]]
    if t.get("album"):
        f["\xa9alb"] = [t["album"]]
    if t.get("number"):
        f["trkn"] = [(int(t["number"]), 0)]
    if t.get("year"):
        f["\xa9day"] = [str(t["year"])]
    if t.get("thumb"):
        try:
            r = requests.get(t["thumb"], timeout=15)
            if r.ok:
                fmt = MP4Cover.FORMAT_PNG if r.content[:4] == b"\x89PNG" else MP4Cover.FORMAT_JPEG
                f["covr"] = [MP4Cover(r.content, imageformat=fmt)]
        except Exception:  # noqa: BLE001  art is optional
            pass
    f.save()


def _tag_mp3(path, t):
    from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TRCK, ID3NoHeaderError
    import requests
    try:
        f = ID3(path)
    except ID3NoHeaderError:
        f = ID3()
    f.add(TIT2(encoding=3, text=t["title"]))
    f.add(TPE1(encoding=3, text=t["artist"]))
    f.add(TPE2(encoding=3, text=t.get("album_artist") or t["artist"]))
    if t.get("album"):
        f.add(TALB(encoding=3, text=t["album"]))
    if t.get("number"):
        f.add(TRCK(encoding=3, text=str(int(t["number"]))))
    if t.get("year"):
        f.add(TDRC(encoding=3, text=str(t["year"])))
    if t.get("thumb"):
        try:
            r = requests.get(t["thumb"], timeout=15)
            if r.ok:
                f.add(APIC(encoding=3, mime="image/png" if r.content[:4] == b"\x89PNG" else "image/jpeg", type=3, desc="Cover", data=r.content))
        except Exception:  # noqa: BLE001
            pass
    f.save(path)


def _download_one(t) -> bool:
    import yt_dlp
    mp3 = FORMAT == "mp3"
    ext = "mp3" if mp3 else "m4a"
    if t.get("dest_dir"):    # replacing a file: download beside it under a temporary name
        base = os.path.join(t["dest_dir"], f".pmp-new-{t['video_id']}.{ext}")
    else:
        base = target_path(t["album_artist"] if t.get("album_artist") else t["artist"], t["album"], t["title"], t.get("number"), ext)
        if os.path.exists(base):
            remember(t["video_id"])
            return False
    os.makedirs(os.path.dirname(base), exist_ok=True)
    opts = {"format": "bestaudio/best" if mp3 else "bestaudio[ext=m4a]/bestaudio", "outtmpl": base[: -len(ext) - 1] + ".%(ext)s",
            "quiet": True, "noprogress": True, "noplaylist": True, "retries": 3, "ratelimit": 2 * 1024 * 1024,
            "cookiefile": COOKIE_FILE if os.path.exists(COOKIE_FILE) else None}
    if mp3:
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"}]
    with yt_dlp.YoutubeDL({k: v for k, v in opts.items() if v is not None}) as y:
        info = y.extract_info(f"{ORIGIN}/watch?v={t['video_id']}", download=True)
    path = base[: -len(ext) - 1] + "." + ("mp3" if mp3 else (info.get("ext") or "m4a"))
    if path.endswith(".mp3"):
        _tag_mp3(path, t)
    elif path.endswith(".m4a"):
        _tag(path, t)
    remember(t["video_id"])
    if t.get("explicit"):
        from . import advisory
        advisory.write(path, True)
    if t.get("after"):
        t["after"](path)
    return True


def record(job, t, status, note=""):
    """One line in the download history (Download history in the sidebar)."""
    try:
        conn = db.connect()
        conn.execute("INSERT INTO ytm_history(at, video_id, title, artist, album, source, status, note) VALUES(?,?,?,?,?,?,?,?)",
                     (datetime.now().isoformat(timespec="seconds"), t.get("video_id"), t.get("title"), t.get("artist"), t.get("album"),
                      job.get("title"), status, note))
        conn.commit()
    except Exception:  # noqa: BLE001  history is a convenience, never a reason to stop downloading
        pass


def _run():
    got = False
    while True:
        with _lock:
            if not _queue:
                break
            job, tracks = _queue.pop(0)
        job["state"] = "downloading"
        for t in tracks:
            try:
                if _download_one(t):
                    job["files"] += 1
                    got = True
                    record(job, t, "downloaded", "replaced the marked copy" if t.get("dest_dir") else ("explicit" if t.get("explicit") else ""))
                    time.sleep(random.uniform(*SLEEP_BETWEEN))   # be a good citizen, as the old setup was
            except Exception as e:  # noqa: BLE001
                job["error"] = f"{t['title']}: {str(e)[:160]}"
                record(job, t, "failed", str(e)[:200])
            job["done"] += 1
        job["state"] = "done" if not job["error"] or job["files"] else "error"
    if got and _on_idle:
        try:
            _on_idle()
        except Exception:  # noqa: BLE001
            pass
