"""Library cleanup detection: messy artists (with AI suggestions) and the Checks scan (duplicates, unplayable files, missing tags)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import checks as _checks, cleanup, db, plex, tags as _tags
from ..common import _plex, _track_file, auth, auth_or_query, now

router = APIRouter()


@router.get("/cleanup/suspicious-artists", dependencies=[Depends(auth_or_query)])
def suspicious_artists():
    """Artists that look like messy tags, with a guess at the right artist and album.

    Artists the user marked as real (see /cleanup/keep) are left out.
    """
    kept = {r["name"] for r in db.connect().execute("SELECT name FROM keep_artists")}

    def go():
        found, offset = [], 0
        while True:
            page = plex.page_raw("artist", offset, 200)
            for a in page:
                if a.title.strip().lower() in kept:
                    continue
                count = plex.field(a, "leafCount", 0)
                if not cleanup.name_reasons(a.title) and count != 1:
                    continue
                tracks = a.tracks()
                titles = [t.title for t in tracks]
                reasons = cleanup.is_suspicious(a.title, len(tracks), titles)
                if not reasons:
                    continue
                items = []
                for t in tracks[:20]:
                    path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
                    g_artist, g_album = cleanup.guess_from_path(path) if path else (None, None)
                    items.append({"track_id": str(t.ratingKey), "title": t.title, "file": path,
                                  "suggested_artist": g_artist, "suggested_album": g_album})
                found.append({"artist_id": str(a.ratingKey), "name": a.title, "reasons": reasons,
                              "tracks": items})
            if len(page) < 200:
                break
            offset += 200
        strong = [f for f in found if f["reasons"] != ["only one track"]]
        return {"suspicious": len(found), "strong": len(strong), "artists": found}
    return _plex(go)


class KeepArtist(BaseModel):
    name: str


@router.post("/cleanup/keep", dependencies=[Depends(auth)])
def keep_artist(k: KeepArtist):
    """This artist is real (for example '65' or '50 Cent'). Stop flagging it."""
    conn = db.connect()
    conn.execute("INSERT OR IGNORE INTO keep_artists(name, kept_at) VALUES(?,?)",
                 (k.name.strip().lower(), now()))
    conn.commit()
    return {"kept": k.name}


@router.get("/cleanup/keep", dependencies=[Depends(auth_or_query)])
def list_kept():
    return [r["name"] for r in db.connect().execute("SELECT name FROM keep_artists ORDER BY name")]


@router.delete("/cleanup/keep/{name}", dependencies=[Depends(auth)])
def unkeep_artist(name: str):
    conn = db.connect()
    conn.execute("DELETE FROM keep_artists WHERE name=?", (name.strip().lower(),))
    conn.commit()
    return {"removed": name}


@router.get("/cleanup/artist/{artist_id}/suggest", dependencies=[Depends(auth)])
def artist_suggest(artist_id: str):
    """Every track of this artist with its current file tags and a suggested fix."""
    def go():
        rows = []
        for t in plex.server().fetchItem(int(artist_id)).tracks():
            plex_path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
            path = _tags.resolve_path(plex_path)
            cur = _tags.read_tags(path) if path else {}
            rows.append({"track_id": str(t.ratingKey), "plex_title": t.title, "path": plex_path,
                         "found": bool(path), "writable": bool(path) and _tags.check_writable(path) is None,
                         "current": cur, "suggested": _tags.suggest(plex_path, cur) if path else {}})
        return rows
    return _plex(go)


@router.post("/cleanup/artist/{artist_id}/ai", dependencies=[Depends(auth)])
def artist_ai_start(artist_id: str):
    from .. import tagai, staged, llmcfg
    base, key, model = llmcfg.effective(db.connect())
    if not base or not model:
        raise HTTPException(400, "set up the AI model in Settings > AI model first")

    def go():
        songs = []
        for t in plex.server().fetchItem(int(artist_id)).tracks()[:200]:
            plex_path = t.media[0].parts[0].file if t.media and t.media[0].parts else ""
            path = _tags.resolve_path(plex_path)
            cur = _tags.read_tags(path) if path else {}
            g_artist, g_album = cleanup.guess_from_path(plex_path) if plex_path else (None, None)
            g_title, g_num = _tags.parse_filename(plex_path) if plex_path else (None, None)
            songs.append({"id": str(t.ratingKey), "path": plex_path, "current": cur,
                          "guess": {k: v for k, v in {"artist": g_artist, "album": g_album, "title": g_title, "track": g_num}.items() if v}})
        return songs
    songs = _plex(go)
    msgs = lambda text: [{"role": "system", "content": tagai.SYSTEM + (" /no_think" if staged._nothink(model) else "")},
                         {"role": "user", "content": text}]
    ask = lambda text: staged._ask(base, key, model, msgs(text), timeout=600, max_tokens=staged.REPLY_TOKENS)
    return {"started": tagai.start("artist:" + artist_id, songs, ask), "total": len(songs)}


@router.get("/cleanup/artist/{artist_id}/ai", dependencies=[Depends(auth)])
def artist_ai_status(artist_id: str):
    from .. import tagai
    return tagai.status("artist:" + artist_id)


@router.on_event("startup")
def _resume_checks():
    """If the container restarted in the middle of a scan, carry on (finished files are skipped)."""
    try:
        if db.get_setting(db.connect(), "check_running") == "1":
            _checks.start()
    except Exception:
        pass


def _trashed_ids() -> set:
    return {r["track_id"] for r in db.connect().execute("SELECT track_id FROM trashed_files WHERE restored_at IS NULL")}


def _ignored(kind: str) -> set:
    return {r["key"] for r in db.connect().execute("SELECT key FROM check_ignore WHERE kind=?", (kind,)).fetchall()}


def _item(r, **extra):
    return {"id": r["track_id"], "title": r["title"] or "", "artist": r["artist"], "artist_id": r["artist_id"],
            "album": r["album"], "album_id": r["album_id"], "number": r["number"],
            "duration_s": (r["duration_ms"] or 0) / 1000.0, "thumb": r["thumb"],
            "codec": r["codec"], "bitrate": r["bitrate"], "size": r["size"], **extra}


@router.get("/checks/progress", dependencies=[Depends(auth)])
def checks_progress():
    """Just the scan's progress. No database work, so it answers at once even while a scan is busy."""
    return _checks.status()


@router.get("/checks/status", dependencies=[Depends(auth)])
def checks_status():
    conn = db.connect()
    s = _checks.status()
    have = conn.execute("SELECT COUNT(*) AS n FROM check_tracks").fetchone()["n"]
    s["have_results"] = have > 0
    if have:
        ign_bad = _ignored("unplayable")
        bad = [r["track_id"] for r in conn.execute("SELECT track_id FROM check_files WHERE ok=0").fetchall()]
        s["unplayable"] = len([b for b in bad if b not in ign_bad])
        ign_m = _ignored("missing")
        rows = [dict(r) for r in conn.execute("SELECT * FROM check_tracks").fetchall()]
        s["missing_tags"] = len([r for r in rows if _checks.missing_reasons(r) and r["track_id"] not in ign_m])
        plays = {r["track_id"]: r["n"] for r in conn.execute("SELECT track_id, COUNT(*) AS n FROM plays GROUP BY track_id").fetchall()}
        ign_d = _ignored("duplicate")
        s["duplicates"] = len([g for g in _checks.find_duplicates(rows, plays) if g["key"] not in ign_d])
    return s


@router.post("/checks/start", dependencies=[Depends(auth)])
def checks_start():
    return {"started": _checks.start()}


@router.post("/checks/cancel", dependencies=[Depends(auth)])
def checks_cancel():
    _checks.cancel()
    return {"ok": True}


@router.get("/checks/unplayable", dependencies=[Depends(auth)])
def checks_unplayable():
    ign = _ignored("unplayable") | _trashed_ids()
    rows = db.connect().execute(
        "SELECT t.*, f.error AS err FROM check_files f JOIN check_tracks t ON t.track_id=f.track_id "
        "WHERE f.ok=0 ORDER BY t.artist, t.album, t.number").fetchall()
    return [_item(r, detail=r["err"]) for r in rows if r["track_id"] not in ign]


@router.get("/checks/missing-tags", dependencies=[Depends(auth)])
def checks_missing():
    ign = _ignored("missing") | _trashed_ids()
    rows = [dict(r) for r in db.connect().execute("SELECT * FROM check_tracks ORDER BY artist, album, number").fetchall()]
    return [_item(r, detail=", ".join(_checks.missing_reasons(r))) for r in rows
            if _checks.missing_reasons(r) and r["track_id"] not in ign][:1000]


def _dup_groups():
    conn = db.connect()
    # songs already trashed (or trashed and erased) before this fix are still in the scan snapshot: leave them out
    gone = _trashed_ids()
    rows = [dict(r) for r in conn.execute("SELECT * FROM check_tracks").fetchall() if r["track_id"] not in gone]
    plays = {r["track_id"]: r["n"] for r in conn.execute("SELECT track_id, COUNT(*) AS n FROM plays GROUP BY track_id").fetchall()}
    flags = {r["track_id"]: r["flag"] for r in conn.execute("SELECT track_id, flag FROM flags")}
    liked = {r["track_id"] for r in conn.execute("SELECT track_id FROM feedback WHERE really_like=1")}
    explicit = {r["track_id"] for r in conn.execute("SELECT track_id FROM explicit_known WHERE explicit=1")}
    clean = {r["track_id"] for r in conn.execute("SELECT track_id FROM explicit_known WHERE explicit=0")}
    guesses = {r["group_key"]: dict(r) for r in conn.execute("SELECT * FROM clean_guess")}
    ai = {r["group_key"]: dict(r) for r in conn.execute("SELECT * FROM dup_ai")}
    ign = _ignored("duplicate")
    out = []
    from .. import releases as _releases
    kinds = _checks.release_kinds(rows, _releases.get(conn))
    for g in _checks.find_duplicates(rows, plays, kinds):
        if g["key"] in ign:
            continue
        its = [{**r, "plays": r["plays"]} for r in g["items"]]
        tie = False
        ex = _checks.explicit_rule(its, flags, liked, explicit, kinds)
        if ex:
            bucket, reason, keep, remove = "safe", ex[0], ex[1], ex[2]
        else:
            bucket, reason, keep = _checks.classify(its, flags, liked)
            remove = [r["track_id"] for r in its if r["track_id"] != keep] if keep else []
            if not keep and any(r["keep"] for r in its):
                k = next(r for r in its if r["keep"])
                if any(kinds.get(r["track_id"]) != kinds.get(k["track_id"]) for r in its):
                    reason = f"the {_checks.KIND_NAMES[kinds[k['track_id']]]} copy (quality is close)"
            cr = _checks.clean_rule(its, flags, liked, clean)
            if cr:
                bucket, reason, keep, remove = "review", cr[0], cr[1], []
            elif not keep and not any(r["keep"] for r in its):
                tie = True
                reason = "same quality: listen and mark the explicit copy"
                gs = guesses.get(g["key"])
                if gs and not gs["explicit_id"]:
                    reason = "Prex listened: " + (gs["how"] or "could not tell")
            gs = guesses.get(g["key"])
            if gs and gs["explicit_id"] and not cr:
                # Prex heard which copy is clean: the explicit one wins over album or quality. Only a suggestion.
                keep, reason, remove, bucket = gs["explicit_id"], "sounds explicit: " + (gs["how"] or ""), [], "review"
        gs = guesses.get(g["key"]) or {}
        durs = [r.get("duration_ms") or 0 for r in its]
        # pairs of about the same length could be a clean and an explicit version: worth a listen
        listenable = bool(not ex and len(its) == 2 and max(durs) - min(durs) <= 1500
                          and not any(r["track_id"] in clean for r in its))
        if listenable and not gs and bucket == "safe":
            # never settle a pair in bulk before Prex has checked it isn't a clean and an explicit version
            bucket, reason = "review", "waiting for Prex to listen for a clean version"
        out.append({"key": g["key"], "bucket": bucket, "reason": reason, "safe_keep": keep, "safe_remove": remove,
                    "tie": tie, "listened": bool(gs), "listenable": listenable,
                    "ai": ({"verdict": ai[g["key"]]["verdict"], "keep": ai[g["key"]]["keep_id"], "sure": ai[g["key"]]["sure"],
                            "reason": ai[g["key"]]["reason"]} if g["key"] in ai else None),
                    "items": [_item(r, plays=r["plays"], keep=(r["track_id"] == keep) if keep else r["keep"], path=r.get("path"), flag=flags.get(r["track_id"]),
                                    explicit=r["track_id"] in explicit, clean=r["track_id"] in clean, release=_checks.KIND_NAMES.get(kinds.get(r["track_id"])),
                                    guess="explicit" if gs.get("explicit_id") == r["track_id"] else "clean" if gs.get("clean_id") == r["track_id"] else None)
                              for r in its]})
    return out


def _clean_detect_start(groups, redo=False):
    """Listen to the same-length two-copy groups Prex has not compared yet, in the background."""
    from .. import cleandetect
    pairs = [(g["key"], g["items"][0]["id"], g["items"][1]["id"]) for g in groups
             if g.get("listenable") and (redo or not g.get("listened"))]
    if not pairs:
        return False

    def resolve(tid):
        try:
            return _track_file(tid)[2]
        except Exception:  # noqa: BLE001
            return None

    def save(key, ex, cl, how):
        c = db.connect()
        c.execute("INSERT OR REPLACE INTO clean_guess(group_key, explicit_id, clean_id, how, checked_at) VALUES(?,?,?,?,?)",
                  (key, ex, cl, how, now()))
        c.commit()
    return cleandetect.run(pairs, resolve, save)


@router.post("/checks/duplicates/ai", dependencies=[Depends(auth)])
def dup_ai_start():
    """Ask the model about every 'needs a look' group it hasn't answered yet, a few groups at a time (background)."""
    from .. import dupai, staged, llmcfg
    base, key, model = llmcfg.effective(db.connect())
    if not base or not model:
        raise HTTPException(400, "set up the AI model in Settings > AI model first")
    groups = [g for g in _dup_groups() if g["bucket"] == "review" and not g.get("ai")]
    msgs = lambda text: [{"role": "system", "content": dupai.SYSTEM + (" /no_think" if staged._nothink(model) else "")},
                         {"role": "user", "content": text}]
    ask = lambda text: staged._ask(base, key, model, msgs(text), timeout=600, max_tokens=staged.REPLY_TOKENS)

    def save(gkey, a):
        c = db.connect()
        c.execute("INSERT OR REPLACE INTO dup_ai(group_key, verdict, keep_id, sure, reason, checked_at) VALUES(?,?,?,?,?,?)",
                  (gkey, a["verdict"], a["keep"], a["sure"], a["reason"], now()))
        c.commit()
    return {"started": dupai.start(groups, ask, save) if groups else False, "total": len(groups)}


@router.get("/checks/duplicates/ai", dependencies=[Depends(auth)])
def dup_ai_status():
    from .. import dupai
    return dupai.status()


@router.post("/checks/duplicates/ai/stop", dependencies=[Depends(auth)])
def dup_ai_stop():
    from .. import dupai
    dupai.stop()
    return {"ok": True}


@router.get("/checks/clean-detect", dependencies=[Depends(auth)])
def clean_detect_status():
    from .. import cleandetect
    return cleandetect.status()


@router.post("/checks/clean-detect", dependencies=[Depends(auth)])
def clean_detect_redo():
    """Listen again to the tied groups Prex could not decide (for example after Whisper became available)."""
    conn = db.connect()
    conn.execute("DELETE FROM clean_guess WHERE explicit_id IS NULL")
    conn.commit()
    return {"started": _clean_detect_start(_dup_groups())}


@router.get("/checks/duplicates", dependencies=[Depends(auth)])
def checks_duplicates(bucket: str = "all"):
    groups = _dup_groups()
    _clean_detect_start(groups)      # identical-looking pairs: listen for which one is clean (background)
    counts = {"safe": sum(1 for g in groups if g["bucket"] == "safe"), "review": sum(1 for g in groups if g["bucket"] == "review")}
    shown = [g for g in groups if bucket == "all" or g["bucket"] == bucket]
    from .. import cleandetect
    from .. import dupai
    return {"counts": counts, "groups": shown[:300], "listening": cleandetect.status(), "ai": dupai.status(),
            "ai_answered": sum(1 for g in groups if g.get("ai")), "ai_left": sum(1 for g in groups if g["bucket"] == "review" and not g.get("ai"))}


@router.get("/checks/duplicates/safe", dependencies=[Depends(auth)])
def checks_duplicates_safe():
    """The files to remove if every safe group is settled: everything but the clearly better copy."""
    groups = [g for g in _dup_groups() if g["bucket"] == "safe"]
    remove = [i for g in groups for i in g["safe_remove"]]
    return {"groups": len(groups), "remove": remove, "sample": [
        {"keep": next(i for i in g["items"] if i["id"] == g["safe_keep"]), "reason": g["reason"],
         "remove": [i for i in g["items"] if i["id"] in g["safe_remove"]]} for g in groups[:5]]}


class IgnoreBody(BaseModel):
    kind: str
    key: str


@router.post("/checks/ignore", dependencies=[Depends(auth)])
def checks_ignore(b: IgnoreBody):
    if b.kind not in ("unplayable", "missing", "duplicate"):
        raise HTTPException(400, "unknown kind")
    conn = db.connect()
    conn.execute("INSERT OR IGNORE INTO check_ignore(kind, key) VALUES(?,?)", (b.kind, b.key))
    conn.commit()
    return {"ok": True}
