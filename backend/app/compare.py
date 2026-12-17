"""Compare to YouTube Music: every release an artist has on YouTube Music next to what is in the library.

Two halves:
- check(): reads YouTube Music (albums, EPs, singles and the songs the artist is a guest on) and stores it per artist
  in ytm_compare. This is the slow part (one request per release), so it runs in the background, from the button
  or from the weekly/nightly pre-check of the most-played artists.
- view(): lines the stored releases up with the library as it is right now, so a finished download shows as owned
  after the next Plex scan without checking YouTube again.

Mixes, DJ mixes, remix compilations and playlists are left out. Clean editions are dropped whenever an explicit
edition of the same album exists. The pure helpers at the top are unit tested.
"""
import json
import re
import threading
import time
from datetime import datetime, timedelta

from . import db, explicitfix, ytm

# releases you never want offered: dance mixes, DJ mixes, remix albums, karaoke and the like
MIX_RE = re.compile(r"\b(dance\s*mix|dj\s*mix|mega\s*mix|mixed\s+by|continuous\s+mix|remix(es|ed)?|the\s+remixes|karaoke|"
                    r"instrumentals?|acapellas?|a\s*cappella|8[\s-]*bit|lullab(y|ies)|tribute|sped\s*up|slowed|nightcore|playlist)\b", re.I)
# words that only say which edition of an album it is
_EDITION = re.compile(r"\s*[\(\[][^\)\]]*\b(deluxe|expanded|anniversary|remaster(ed)?|edition|version|bonus|explicit|clean|"
                      r"super|complete|special|extended|reissue|\d{4})\b[^\)\]]*[\)\]]", re.I)
_EDITION_TAIL = re.compile(r"\s+[-–]\s+(deluxe|expanded|remaster(ed)?|.*edition|.*version)\b.*$", re.I)
_FEAT = re.compile(r"\s*[\(\[]\s*(feat\.?|ft\.?|featuring|with)\s+[^\)\]]*[\)\]]|\s+[-–]\s*(feat\.?|ft\.?|featuring)\s+.*$", re.I)

STATE: dict = {}          # artist_id -> {running, done, total, step, error}
_lock = threading.Lock()
PRECHECK = {"running": False, "done": 0, "total": 0, "last_run": None, "error": ""}
SETTING_ON, SETTING_FREQ, SETTING_LAST = "compare_precheck", "compare_freq", "compare_precheck_last"
SETTING_NOT_DUPES = "dupes_not_same"   # lists of track ids you said are different songs
PRECHECK_ARTISTS = 50
MAX_FEATURE_ALBUMS = 80
PAUSE = 0.3               # seconds between YouTube Music requests


# ---------- pure helpers ----------

def is_mix(title) -> bool:
    return bool(MIX_RE.search(title or ""))


def edition_key(title) -> str:
    """The album title without edition words, so 'Everybody (Deluxe)' and 'Everybody' are one album."""
    t = _EDITION.sub("", title or "")
    t = _EDITION_TAIL.sub("", t)
    return ytm.norm(t) or ytm.norm(title)


def song_key(title) -> str:
    """A song title without (Explicit), (feat. X) and the like, for matching library and YouTube Music songs."""
    return explicitfix.base_title(_FEAT.sub("", title or ""))


def group_editions(releases) -> list:
    """releases: [{browse_id, title, year, explicit, kind, tracks:[...]}] -> one group per album, editions inside.
    A clean edition is dropped when the same album has an explicit edition (you only want explicit versions)."""
    groups, order = {}, []
    for r in releases:
        k = edition_key(r["title"])
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(r)
    out = []
    for k in order:
        eds = groups[k]
        if any(e.get("explicit") for e in eds):
            eds = [e for e in eds if e.get("explicit")]
        eds = sorted(eds, key=lambda e: (not e.get("explicit"), -len(e.get("tracks") or []), e.get("year") or 9999))
        out.append({"key": k, "editions": eds})
    return out


def is_feature(track, artist_bid, artist_name) -> bool:
    """A song the artist is on but not the first-credited artist of (their own songs on compilations stay out)."""
    arts = [a for a in track.get("artists") or [] if isinstance(a, dict)]
    if not arts:
        return False
    first = arts[0]
    if first.get("id") == artist_bid or ytm.norm(first.get("name")) == ytm.norm(artist_name):
        return False
    return any(a.get("id") == artist_bid or ytm.norm(a.get("name")) == ytm.norm(artist_name) for a in arts[1:])


def library_side(artist_id, all_tracks, own_albums, feature_tracks, shared_albums):
    """What the library has for this artist: song keys, and albums with their song keys."""
    mine = [t for t in all_tracks if t.get("artist_id") == artist_id]
    shared_ids = {a["id"] for a in shared_albums}
    mine += [t for t in all_tracks if t.get("album_id") in shared_ids]
    songs = {song_key(t["title"]) for t in mine} | {song_key(t["title"]) for t in feature_tracks}
    by_album = {}
    for t in mine:
        by_album.setdefault(t.get("album_id"), set()).add(song_key(t["title"]))
    albums = [{**a, "keys": by_album.get(a["id"], set())} for a in list(own_albums) + list(shared_albums)]
    return songs, albums


def _status(have, total):
    if total and have >= total:
        return "owned"
    return "partial" if have else "missing"


def build_view(data, songs, albums, known_ids=frozenset()) -> list:
    """data: what check() stored. songs, albums: from library_side(). Returns one entry per release group plus one
    per library album that YouTube Music does not have ('lib')."""
    out, used = [], set()
    for g in data.get("groups", []):
        eds = []
        for e in g["editions"]:
            tracks = [{**t, "owned": song_key(t["title"]) in songs or t.get("video_id") in known_ids} for t in e["tracks"]]
            eds.append({**{k: v for k, v in e.items() if k != "tracks"}, "tracks": tracks,
                        "have": sum(t["owned"] for t in tracks), "total": len(tracks)})
        if not eds:
            continue
        keys = {song_key(t["title"]) for e in eds for t in e["tracks"]}
        match = None
        for a in albums:
            if a["id"] in used:
                continue
            if edition_key(a["title"]) == g["key"] or (a["keys"] and len(a["keys"] & keys) >= max(1, 0.6 * len(a["keys"]))):
                match = a
                break
        if match:
            used.add(match["id"])
        first = eds[0]
        out.append({"key": g["key"], "section": g.get("section", "own"), "title": first["title"], "year": first.get("year"),
                    "thumb": first.get("thumb"), "editions": eds, "have": first["have"], "total": first["total"],
                    "status": _status(first["have"], first["total"]),
                    "library_album": {"id": match["id"], "thumb": match.get("thumb")} if match else None})
    for a in albums:
        if a["id"] not in used:
            out.append({"key": "lib-" + a["id"], "section": "own", "title": a["title"], "year": a.get("year"), "thumb": None,
                        "editions": [], "have": a.get("tracks") or len(a["keys"]), "total": a.get("tracks") or len(a["keys"]),
                        "status": "lib", "library_album": {"id": a["id"], "thumb": a.get("thumb")}})
    return out


# ---------- reading YouTube Music ----------

def _album_tracks(yt, browse_id, only=None):
    """One release as {title, year, thumb, explicit, type, tracks}. only: keep just these video ids (features)."""
    a = yt.get_album(browse_id)
    art = ytm.artist_names(a)
    first_artist = (a.get("artists") or [{}])[0].get("name") if isinstance(a.get("artists"), list) and a.get("artists") else art
    thumb = ytm.best_thumb(a.get("thumbnails"))
    album_artist_id = ytm.first_artist_id(a)
    tracks = []
    for i, t in enumerate(a.get("tracks") or []):
        if not t.get("videoId") or not t.get("isAvailable", True):
            continue
        if only is not None and t["videoId"] not in only:
            continue
        tracks.append({"video_id": t["videoId"], "title": t.get("title") or "", "artist": ytm.artist_names(t) or art,
                       "album": a.get("title", ""), "album_artist": first_artist or art, "number": t.get("trackNumber") or i + 1,
                       "year": a.get("year"), "thumb": thumb, "explicit": bool(t.get("isExplicit")),
                       "artist_id": ytm.first_artist_id(t) or album_artist_id})
    return {"browse_id": browse_id, "title": a.get("title", ""), "year": a.get("year"), "thumb": thumb,
            "explicit": any(t["explicit"] for t in tracks) or bool(a.get("isExplicit")), "type": a.get("type") or "",
            "album_count": a.get("trackCount") or len(a.get("tracks") or []), "album_artist": first_artist or art,
            "artist_id": album_artist_id, "tracks": tracks}


def _artist_releases(yt, bid):
    """Albums, EPs and singles from the artist page, following its 'more' links."""
    page = yt.get_artist(bid)
    out = []
    for key in ("albums", "singles"):
        sec = page.get(key) or {}
        items = sec.get("results") or []
        if sec.get("browseId") and sec.get("params"):
            try:
                items = yt.get_artist_albums(sec["browseId"], sec["params"]) or items
            except Exception:  # noqa: BLE001
                pass
        for c in items:
            if c.get("browseId") and not is_mix(c.get("title")):
                out.append(c["browseId"])
    return page, list(dict.fromkeys(out))


def check(artist_id, name, browse_id=None):
    """Reads YouTube Music for one artist and stores it. Runs in a background thread; progress is in STATE."""
    with _lock:
        st = STATE.get(artist_id)
        if st and st.get("running"):
            return False
        st = STATE[artist_id] = {"running": True, "done": 0, "total": 0, "step": "Finding the artist", "error": ""}
    try:
        _check(artist_id, name, browse_id, st)
    except Exception as e:  # noqa: BLE001
        st["error"] = str(e)[:200]
    finally:
        st["running"] = False
    return True


def _check(artist_id, name, browse_id, st):
    yt = ytm.client()
    conn = db.connect()
    bid = browse_id or ytm._browse_id(yt, conn, name)
    if not bid:
        raise RuntimeError(f"could not find {name} on YouTube Music")
    if browse_id:   # picked by hand: remember it for next time
        conn.execute("INSERT OR REPLACE INTO ytm_artist(name_norm, name, browse_id, checked_at) VALUES(?,?,?,?)",
                     (ytm.norm(name), name, browse_id, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    page, ids = _artist_releases(yt, bid)
    # the artist's songs list includes the songs they are a guest on
    feat_by_album, feat_titles = {}, {}
    songs_id = (page.get("songs") or {}).get("browseId")
    if songs_id:
        st["step"] = "Reading their songs"
        try:
            pl = yt.get_playlist(songs_id, limit=None)
            for t in pl.get("tracks") or []:
                alb = t.get("album") if isinstance(t.get("album"), dict) else None
                if t.get("videoId") and alb and alb.get("id") and alb["id"] not in ids and is_feature(t, bid, name):
                    if is_mix(alb.get("name")) or ytm.norm(ytm.artist_names({"artists": (t.get("artists") or [])[:1]})) == "variousartists":
                        continue
                    feat_by_album.setdefault(alb["id"], set()).add(t["videoId"])
                    feat_titles[alb["id"]] = alb.get("name") or ""
        except Exception:  # noqa: BLE001  features are a bonus; the releases still count
            pass
    feat_ids = list(feat_by_album)[:MAX_FEATURE_ALBUMS]
    st["total"] = len(ids) + len(feat_ids)
    st["step"] = "Reading their releases"
    releases, features, failed = [], [], 0
    for b in ids:
        try:
            r = _album_tracks(yt, b)
            if r["tracks"] and not is_mix(r["title"]):
                releases.append(r)
        except Exception:  # noqa: BLE001  one bad release must not stop the rest
            failed += 1
        st["done"] += 1
        time.sleep(PAUSE)
    st["step"] = "Reading the songs they are featured on"
    for b in feat_ids:
        try:
            r = _album_tracks(yt, b, only=feat_by_album[b])
            if r["tracks"] and not is_mix(r["title"]):
                features.append(r)
        except Exception:  # noqa: BLE001
            failed += 1
        st["done"] += 1
        time.sleep(PAUSE)
    groups = [{**g, "section": "own"} for g in group_editions(releases)]
    groups += [{"key": "feat-" + f["browse_id"], "section": "features", "editions": [f]} for f in features]
    data = {"browse_id": bid, "groups": groups, "failed": failed}
    conn.execute("INSERT OR REPLACE INTO ytm_compare(artist_id, name, browse_id, checked_at, data) VALUES(?,?,?,?,?)",
                 (artist_id, name, bid, datetime.now().isoformat(timespec="seconds"), json.dumps(data)))
    conn.commit()


def stored(artist_id):
    row = db.connect().execute("SELECT * FROM ytm_compare WHERE artist_id=?", (artist_id,)).fetchone()
    if not row:
        return None
    return {"name": row["name"], "browse_id": row["browse_id"], "checked_at": row["checked_at"], "data": json.loads(row["data"])}


def search_artists(q) -> list:
    yt = ytm.client()
    out = []
    for r in yt.search(q, filter="artists", limit=8) or []:
        if r.get("browseId"):
            out.append({"name": r.get("artist") or r.get("title") or "", "browse_id": r["browseId"], "thumb": ytm.best_thumb(r.get("thumbnails"))})
    return out


def download_tracks(artist_id, key, browse_id, video_ids) -> list:
    """The stored tracks you ticked, ready for ytm.enqueue."""
    s = stored(artist_id)
    if not s:
        return []
    want = set(video_ids)
    for g in s["data"]["groups"]:
        if g["key"] != key:
            continue
        for e in g["editions"]:
            if e["browse_id"] == browse_id:
                return [dict(t) for t in e["tracks"] if t["video_id"] in want]
    return []


# ---------- the nightly / weekly pre-check ----------

def precheck_settings(conn) -> dict:
    return {"on": db.get_setting(conn, SETTING_ON, True) is not False, "freq": db.get_setting(conn, SETTING_FREQ, "weekly"),
            "last_run": db.get_setting(conn, SETTING_LAST)}


def precheck_due(cfg, now) -> bool:
    """Runs from 4 AM. Nightly: once a day. Weekly: once every seven days."""
    if not cfg["on"] or now.hour < 4 or now.hour >= 6:
        return False
    if not cfg["last_run"]:
        return True
    try:
        last = datetime.fromisoformat(cfg["last_run"])
    except ValueError:
        return True
    if last.tzinfo is None and now.tzinfo is not None:
        last = last.replace(tzinfo=now.tzinfo)
    gap = timedelta(hours=20) if cfg["freq"] == "nightly" else timedelta(days=6, hours=20)
    return now - last >= gap


def top_artist_ids(conn, names, limit=PRECHECK_ARTISTS) -> list:
    """names: artist_id -> name. The artists you played most in the last year, as (id, name)."""
    since = (datetime.now() - timedelta(days=365)).isoformat()
    counts = {}
    for r in conn.execute("SELECT artist_id, COUNT(*) n FROM plays WHERE artist_id IS NOT NULL AND end_reason != 'error' "
                          "AND started_at >= ? GROUP BY artist_id", (since,)):
        if r["artist_id"] in names:
            counts[r["artist_id"]] = r["n"]
    return [(a, names[a]) for a in sorted(counts, key=lambda a: -counts[a])[:limit]]


def run_precheck(artists, now_iso):
    if PRECHECK["running"]:
        return
    PRECHECK.update(running=True, done=0, total=len(artists), error="", last_run=now_iso)
    db.set_setting(db.connect(), SETTING_LAST, now_iso)   # noted first, so a failure is not retried every few minutes
    try:
        for aid, name in artists:
            check(aid, name)
            if STATE.get(aid, {}).get("error"):
                PRECHECK["error"] = f"{name}: {STATE[aid]['error']}"
            PRECHECK["done"] += 1
    finally:
        PRECHECK["running"] = False



# ---------- duplicates on one artist, checked against the YouTube Music tracklists ----------

DIFFERENT_LENGTH = 10.0   # seconds; copies further apart than this may be different versions (live, extended, edit)


def _match_group(album, groups, used):
    """The stored release group for one library album: same title without edition words, or most of its songs."""
    keys = {song_key(t["title"]) for t in album["tracks"]}
    best, best_n = None, 0
    for g in groups:
        if g.get("section") != "own" or g["key"] in used:
            continue
        if g["key"] == edition_key(album["title"]):
            return g
        gk = {song_key(t["title"]) for e in g["editions"] for t in e["tracks"]}
        n = len(keys & gk)
        if n > best_n and n >= max(1, 0.6 * len(keys)):
            best, best_n = g, n
    return best


def _pick_edition(g, keys, wanted=None):
    """The edition to compare with: the one you picked, else the one sharing the most songs with your copy
    (editions are already sorted explicit and biggest first, so a tie keeps that order)."""
    if wanted:
        for e in g["editions"]:
            if e["browse_id"] == wanted:
                return e
    return max(g["editions"], key=lambda e: len(keys & {song_key(t["title"]) for t in e["tracks"]}))


def split_by_length(copies):
    """Copies with the same title, split where their lengths jump by more than DIFFERENT_LENGTH seconds.
    A copy with no known length stays with the first group."""
    known = sorted((c for c in copies if c.get("duration_s")), key=lambda c: c["duration_s"])
    unknown = [c for c in copies if not c.get("duration_s")]
    parts = []
    for c in known:
        if parts and c["duration_s"] - parts[-1][-1]["duration_s"] <= DIFFERENT_LENGTH:
            parts[-1].append(c)
        else:
            parts.append([c])
    if not parts:
        return [unknown] if unknown else []
    parts[0] = unknown + parts[0]
    return parts


def suggest_keep(copies):
    """Which copy to suggest keeping (you decide): an explicit copy over one that is not, then the album copy over
    an EP or single, then clearly better quality. None when nothing sets one apart."""
    from . import checks
    pool = [c for c in copies if c.get("explicit") == 1] or copies
    if len(pool) == 1:
        return pool[0]["track_id"]
    kinds = {c["track_id"]: c.get("kind_rank", checks.ALBUM) for c in pool}
    k = checks.pick_keep(pool, {}, kinds)
    return k["track_id"] if k else None


def find_dupes(data, rows, picks=None, ignored=None):
    """rows: this artist's library songs as {track_id, title, album, album_id, number, duration_s, bitrate, codec,
    explicit (1, 0 or None), kind (album, EP or single), kind_rank}. picks: album_id -> edition browse_id.
    ignored: lists of track ids you marked "not duplicates"; a group made only of those songs is not shown.
    Returns {albums: [...], dupes: [...]}: each album checked against its YouTube Music tracklist (too many songs,
    songs not on the tracklist, track numbers that differ) and every song you have more than one copy of."""
    picks = picks or {}
    groups = (data or {}).get("groups", [])
    by_album = {}
    for r in rows:
        by_album.setdefault(r["album_id"], {"album_id": r["album_id"], "title": r.get("album") or "", "tracks": []})["tracks"].append(r)
    # albums whose title matches a release take it first; the rest are matched by their songs, and a single matched
    # that way (its one song is also on the album) must not take the album's release from the album itself
    own_keys = {g["key"] for g in groups if g.get("section") == "own"}
    used = {edition_key(a["title"]) for a in by_album.values() if edition_key(a["title"]) in own_keys}
    albums = []
    for a in sorted(by_album.values(), key=lambda x: (x["tracks"][0].get("year") or 9999, x["title"].lower())):
        keys = [song_key(t["title"]) for t in a["tracks"]]
        out = {"album_id": a["album_id"], "title": a["title"], "year": a["tracks"][0].get("year"), "thumb": a["tracks"][0].get("thumb"),
               "kind": a["tracks"][0].get("kind"), "count": len(a["tracks"]), "yt": None, "too_many": False, "extra": [], "renumber": [],
               "missing": 0, "repeats": sum(1 for i, k in enumerate(keys) if k in keys[:i])}
        g = next((x for x in groups if x.get("section") == "own" and x["key"] == edition_key(a["title"])), None) or _match_group(a, groups, used)
        if g:
            e = _pick_edition(g, set(keys), picks.get(a["album_id"]))
            yt = {song_key(t["title"]): t for t in e["tracks"]}
            out["yt"] = {"browse_id": e["browse_id"], "title": e["title"], "total": len(e["tracks"]),
                         "editions": [{"browse_id": x["browse_id"], "title": x["title"], "total": len(x["tracks"]), "explicit": x.get("explicit")} for x in g["editions"]]}
            out["too_many"] = len(a["tracks"]) > len(e["tracks"])
            out["missing"] = len(set(yt) - set(keys))
            for t, k in zip(a["tracks"], keys):
                if k not in yt:
                    out["extra"].append(t)
                elif keys.count(k) == 1 and t.get("number") and yt[k].get("number") and int(t["number"]) != int(yt[k]["number"]):
                    out["renumber"].append({"track_id": t["track_id"], "title": t["title"], "from": int(t["number"]), "to": int(yt[k]["number"])})
            out["renumber"].sort(key=lambda x: x["to"])
        out["ok"] = not (out["too_many"] or out["extra"] or out["renumber"] or out["repeats"])
        albums.append(out)
    copies = {}
    for r in rows:
        copies.setdefault(song_key(r["title"]), []).append(r)
    ignored = [set(x) for x in (ignored or [])]
    dupes = []
    for k, cs in copies.items():
        # same title but clearly different lengths (two different "Interlude"s) are different songs, not copies
        for n, part in enumerate(split_by_length(cs)):
            ids = {c["track_id"] for c in part}
            if len(part) < 2 or any(ids <= ig for ig in ignored):
                continue
            lens = [c.get("duration_s") or 0 for c in part]
            dupes.append({"key": f"{k}#{n}", "title": part[0]["title"], "copies": part, "keep": suggest_keep(part),
                          "same_album": len({c["album_id"] for c in part}) < len(part),
                          "lengths_differ": bool(lens) and max(lens) - min(lens) > DIFFERENT_LENGTH})
    dupes.sort(key=lambda d: d["title"].lower())
    return {"albums": albums, "dupes": dupes}
