"""Merge artists: fold "X feat. Y", "X x Y" and misspelt names into one artist (tags rewritten, files moved), with undo."""
import json as _json
import threading
import time
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import db, merge as _merge, mix_job, plex, releases, rename as _rename, tags as _tags
from ..common import _plex, _track_file, auth, now
from .edit import edit_undo
from .files import DeleteBody, files_delete
from .library import _start_credits
from .rename import RenameBody, _roots_with, rename_apply
from .tags import ApplyBody, TagChange, _plan, tags_apply

router = APIRouter()


MERGE_BATCH = 25


_merge_state = {}                     # merge id -> {done, total, step}


_hint_state = {"running": False, "done": 0, "total": 0, "error": None}


def _merge_artist_list():
    """Every artist with its song count. Read from Plex at most every 5 minutes."""
    def go():
        out, off = [], 0
        while True:
            page = plex.page_raw("artist", off, 1000)
            out += [{"id": str(a.ratingKey), "name": a.title, "count": plex.field(a, "leafCount", 0) or 0} for a in page]
            if len(page) < 1000:
                return out
            off += 1000
    return _plex(lambda: plex.cached(("merge-artists",), go, 300))


def _merge_lookups(conn):
    keep = {r["name"] for r in conn.execute("SELECT name FROM keep_artists")}
    dismissed = {r["pair"] for r in conn.execute("SELECT pair FROM merge_dismissed")}
    hints = {r["pair"]: {"same": bool(r["same"]), "reason": r["reason"] or ""} for r in conn.execute("SELECT * FROM merge_hints")}
    return keep, dismissed, hints


@router.get("/merge/suggestions", dependencies=[Depends(auth)])
def merge_suggestions():
    """Merge suggestions for Find messy artists: combined names with a library artist in them, and near-matches.
    Unclear near-matches carry the local model's hint once it has been asked (POST /merge/hints)."""
    conn = db.connect()
    keep, dismissed, hints = _merge_lookups(conn)
    sugg = _merge.suggestions(_merge_artist_list(), keep, dismissed, hints)
    unchecked = sum(1 for s in sugg if s["kind"] == "near" and not s["exact"] and not s["hint"])
    return {"suggestions": sugg, "unchecked": unchecked, "hints": dict(_hint_state)}


class MergePair(BaseModel):
    a: str
    b: str
    undo: bool = False


@router.post("/merge/dismiss", dependencies=[Depends(auth)])
def merge_dismiss(p: MergePair):
    """"Not the same": never suggest this pair again (undo brings it back)."""
    conn = db.connect()
    k = _merge.pair_key(p.a, p.b)
    if p.undo:
        conn.execute("DELETE FROM merge_dismissed WHERE pair=?", (k,))
    else:
        conn.execute("INSERT OR REPLACE INTO merge_dismissed(pair, at) VALUES(?,?)", (k, now()))
    conn.commit()
    return {"ok": True}


@router.post("/merge/hints", dependencies=[Depends(auth)])
def merge_hints_start():
    """Ask the local model about the unclear near-matches that have no hint yet, 20 pairs at a time, in the
    background. Only a hint: nothing is merged without the user."""
    from .. import llmcfg, staged
    if _hint_state["running"]:
        return dict(_hint_state)
    conn = db.connect()
    base, key, model = llmcfg.effective(conn)
    if not base or not model:
        raise HTTPException(400, "set up the AI model in Settings > AI model first")
    keep, dismissed, hints = _merge_lookups(conn)
    pairs = [(s["main"]["name"], s["folds"][0]["name"]) for s in _merge.suggestions(_merge_artist_list(), keep, dismissed, hints)
             if s["kind"] == "near" and not s["exact"] and not s["hint"]]
    _hint_state.update(running=True, done=0, total=len(pairs), error=None)

    def run():
        try:
            for i in range(0, len(pairs), 20):
                chunk = pairs[i:i + 20]
                msgs = [{"role": "system", "content": _merge.HINT_SYSTEM + (" /no_think" if staged._nothink(model) else "")},
                        {"role": "user", "content": _merge.hint_prompt(chunk)}]
                try:
                    reply = staged._ask(base, key, model, msgs, timeout=300, max_tokens=staged.REPLY_TOKENS)
                except Exception as e:  # noqa: BLE001  (model unreachable: stop, keep what was learned)
                    _hint_state["error"] = f"the model did not answer: {e}"
                    return
                c = db.connect()
                for k, v in _merge.parse_hints(reply, chunk).items():
                    c.execute("INSERT OR REPLACE INTO merge_hints(pair, same, reason, model, checked_at) VALUES(?,?,?,?,?)",
                              (k, int(v["same"]), v["reason"], model, now()))
                c.commit()
                _hint_state["done"] = min(len(pairs), i + len(chunk))
        finally:
            _hint_state["running"] = False
    threading.Thread(target=run, daemon=True).start()
    return dict(_hint_state)


@router.get("/merge/hints", dependencies=[Depends(auth)])
def merge_hints_status():
    return dict(_hint_state)


class MergePreviewBody(BaseModel):
    main_id: str
    artist_ids: list[str]             # every artist in the merge, the main one included


def _copy_info(t, files, kinds, expl):
    f = files.get(t["id"])
    return {"track_id": t["id"], "title": t["title"], "album": t.get("album"), "album_id": t.get("album_id"),
            "number": t.get("number"), "duration_s": t.get("duration_s"), "codec": f["codec"] if f else None,
            "bitrate": f["bitrate"] if f else None, "kind": _checks_kind_name(kinds.get(t["id"])), "explicit": expl.get(t["id"])}


def _checks_kind_name(rank):
    from .. import checks
    return checks.KIND_NAMES[rank if rank is not None else checks.ALBUM]


def _merge_plan(main_id: str, artist_ids: list[str], with_paths: bool = True):
    """Every song in the merge with its tags before and after, where its file goes, and any duplicate it would make."""
    from .. import checks
    ids = list(dict.fromkeys([main_id] + list(artist_ids)))
    if len(ids) < 2:
        raise HTTPException(400, "pick at least two artists")
    names = {a["id"]: a["name"] for a in _merge_artist_list()}
    for i in ids:
        if i not in names:
            names[i] = _plex(lambda i=i: plex.server().fetchItem(int(i)).title)
    main = names[main_id]
    conn = db.connect()
    trashed = {r["track_id"] for r in conn.execute("SELECT track_id FROM trashed_files WHERE restored_at IS NULL")}
    tracks = [t for t in _plex(mix_job.all_tracks) if t.get("artist_id") in ids and t["id"] not in trashed]
    fold_songs = [t for t in tracks if t["artist_id"] != main_id]
    main_songs = [t for t in tracks if t["artist_id"] == main_id]
    if len(fold_songs) > 500:
        raise HTTPException(400, f"{len(fold_songs)} songs to merge; at most 500 at a time (merge fewer artists at once)")
    files = {r["track_id"]: dict(r) for r in conn.execute("SELECT track_id, bitrate, codec, path FROM check_tracks")}
    expl = {r["track_id"]: r["explicit"] for r in conn.execute("SELECT track_id, explicit FROM explicit_known")}
    kinds = checks.release_kinds([{**t, "track_id": t["id"], "path": (files.get(t["id"]) or {}).get("path", "")} for t in tracks],
                                 releases.get(conn))

    def where(tid, change):
        if not with_paths:
            return {}
        ch = TagChange(track_id=tid, **change)
        row, path = _plan(ch)
        out = {"status": row["status"] if row["status"] != "no change" else "ok", "from_full": None, "to_full": None}
        if not path or row["status"] not in ("ok", "no change"):
            return out
        before = _tags.read_tags(path)
        merged = {**before, **row["after"]}
        _t, plex_path, _p = _track_file(tid)
        roots = _roots_with([(plex_path, path)])
        plan = _rename.plan_tracks([{"track_id": tid, "title": merged.get("title"), "path": path, "tags": merged}],
                                   [c for c, _ in roots], allow_unnumbered=True)[0]
        pairs = dict(roots)
        croot = next((c for c in pairs if path.startswith(c + "/")), None)
        if croot:
            out["from_full"] = _rename.to_plex_path(path, croot, pairs[croot])
            out["to_full"] = _rename.to_plex_path(plan["new"], croot, pairs[croot]) if plan["new"] else out["from_full"]
        if plan["status"] not in ("ok", "no change"):
            out["status"] = plan["status"]
        return out

    songs = []
    for t in sorted(fold_songs, key=lambda t: (names[t["artist_id"]].lower(), (t.get("album") or "").lower(), t.get("number") or 0)):
        fold = names[t["artist_id"]]
        cur = {"title": t["title"], "artist": t.get("track_artist") or t.get("artist"), "album_artist": t.get("artist")}
        change = _merge.plan_song(main, cur, fold)
        new_t = change.get("title", t["title"])
        dup = _merge.find_duplicate(t, new_t, main_songs)
        row = {"track_id": t["id"], "title": t["title"], "new_title": new_t, "artist_before": cur["artist"],
               "album_artist_before": cur["album_artist"], "fold": fold, "album": t.get("album"), "change": change,
               "dup": {"existing": _copy_info(dup, files, kinds, expl), "incoming": _copy_info(t, files, kinds, expl)} if dup else None}
        if change:
            try:
                row.update(_plex(lambda t=t, change=change: where(t["id"], change)))
            except HTTPException as e:      # one unreadable song is marked, it does not stop the preview
                row.update(status=f"cannot check this file: {e.detail}", from_full=None, to_full=None)
        else:
            row["status"] = "ok"
        songs.append(row)
    fixes = []
    for t in main_songs:
        cur = {"title": t["title"], "artist": t.get("track_artist") or main, "album_artist": t.get("artist")}
        if not _merge.needs_tag_fix(main, cur["artist"]):
            continue
        change = _merge.plan_song(main, cur, None)
        if change:
            fixes.append({"track_id": t["id"], "title": t["title"], "new_title": change.get("title", t["title"]),
                          "artist_before": cur["artist"], "album": t.get("album"), "change": change})
    return {"main": {"id": main_id, "name": main},
            "artists": [{"id": i, "name": names[i], "count": sum(1 for t in tracks if t["artist_id"] == i)} for i in ids],
            "songs": songs, "tag_fixes": fixes}


@router.post("/merge/preview", dependencies=[Depends(auth)])
def merge_preview(b: MergePreviewBody):
    """What a merge would do, song by song. Writes nothing."""
    try:
        return _merge_plan(b.main_id, b.artist_ids)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001  (say what went wrong instead of a bare HTTP 500)
        raise HTTPException(500, f"could not build the preview: {type(e).__name__}: {e}")


class MergeApplyBody(BaseModel):
    main_id: str
    artist_ids: list[str]
    song_ids: list[str]               # ticked songs of the folded-in artists
    tag_fix_ids: list[str] = []       # ticked songs already under the main artist
    dup_actions: dict[str, str] = {}  # incoming song id -> old (keep existing) | new (keep incoming) | both | all (trash both)
    confirm_backup: bool = False


@router.post("/merge/apply", dependencies=[Depends(auth)])
def merge_apply(b: MergeApplyBody):
    """Run the merge in the background, in batches of 25: write the tags, move the files, re-link history.
    Duplicate choices are applied first (copies go to the cleanup trash, never erased). Poll GET /merge/{id}."""
    if not b.confirm_backup:
        raise HTTPException(400, "confirm that the music folder is backed up first")
    plan = _merge_plan(b.main_id, b.artist_ids, with_paths=False)
    conn = db.connect()
    mid = _uuid.uuid4().hex[:12]
    folds = [a for a in plan["artists"] if a["id"] != b.main_id]
    conn.execute("INSERT INTO artist_merges(id, main_id, main_name, folds, created_at, status, songs, tag_fixes, batches, trashed, errors) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (mid, b.main_id, plan["main"]["name"], _json.dumps([{"id": a["id"], "name": a["name"]} for a in folds]), now(),
                  "running", 0, 0, "[]", "[]", "[]"))
    conn.commit()
    pick = set(b.song_ids)
    _merge_state[mid] = {"done": 0, "total": 0, "step": "Starting"}

    def run():
        c = db.connect()
        batches, errors, trashed = [], [], []
        st = _merge_state[mid]

        def save(status="running"):
            c.execute("UPDATE artist_merges SET batches=?, errors=?, trashed=?, status=? WHERE id=?",
                      (_json.dumps(batches), _json.dumps(errors), _json.dumps(trashed), status, mid))
            c.commit()
        try:
            # 1. duplicate choices: copies go to the cleanup trash, and a copy you chose not to keep is not merged
            to_trash, skip = [], set()
            for s in plan["songs"]:
                act = b.dup_actions.get(s["track_id"]) if s["dup"] else None
                if not s["dup"] or s["track_id"] not in pick:
                    continue
                ex = s["dup"]["existing"]["track_id"]
                if act == "old":
                    to_trash.append(s["track_id"]); skip.add(s["track_id"])
                elif act == "new":
                    to_trash.append(ex)
                elif act == "all":
                    to_trash += [s["track_id"], ex]; skip.add(s["track_id"])
                elif act != "both":
                    skip.add(s["track_id"])       # no choice made: left alone, never overwritten
            if to_trash:
                st["step"] = "Moving duplicate copies to the trash"
                r = files_delete(DeleteBody(track_ids=to_trash, confirm=True))
                errors.extend(r.get("errors", []))
                trashed.extend([x for x in to_trash if not any(e["track_id"] == x for e in r.get("errors", []))])
            # 2. the songs, in batches of 25
            todo = [s for s in plan["songs"] if s["track_id"] in pick and s["track_id"] not in skip and s["change"]]
            fixes = [f for f in plan["tag_fixes"] if f["track_id"] in set(b.tag_fix_ids)]
            st["total"] = len(todo) + len(fixes)
            c.execute("UPDATE artist_merges SET songs=?, tag_fixes=? WHERE id=?", (len(todo), len(fixes), mid))
            c.commit()
            work = [("move", s) for s in todo] + [("tags", f) for f in fixes]
            for i in range(0, len(work), MERGE_BATCH):
                chunk = work[i:i + MERGE_BATCH]
                st["step"] = f"Batch {i // MERGE_BATCH + 1} of {(len(work) + MERGE_BATCH - 1) // MERGE_BATCH}"
                res = tags_apply(ApplyBody(changes=[TagChange(track_id=x["track_id"], **x["change"]) for _k, x in chunk],
                                           confirm_backup=True))
                errors.extend(res["errors"])
                bad = {e["track_id"] for e in res["errors"]}
                ren = None
                move_ids = [x["track_id"] for k, x in chunk if k == "move" and x["track_id"] not in bad]
                if move_ids:
                    for _try in range(60):        # another rename may be running; wait for it
                        try:
                            mv = rename_apply(RenameBody(scope="tracks", id=",".join(move_ids), confirm_backup=True))
                            break
                        except HTTPException as e:
                            if e.status_code != 409:
                                raise
                            time.sleep(5)
                    else:
                        raise RuntimeError("another rename kept running")
                    errors.extend(mv.get("errors", []))
                    ren = mv.get("batch_id")
                batches.append({"tag_batch": res["batch_id"], "rename_batch": ren, "songs": len(chunk)})
                st["done"] = min(st["total"], i + len(chunk))
                save()
            # 3. what Prex keeps per artist follows the merge
            fold_ids = [a["id"] for a in folds]
            q = ",".join("?" * len(fold_ids))
            c.execute(f"UPDATE OR IGNORE credit_overrides SET artist_id=? WHERE artist_id IN ({q})", [b.main_id] + fold_ids)
            c.execute(f"UPDATE plays SET artist_id=? WHERE artist_id IN ({q})", [b.main_id] + fold_ids)
            c.execute(f"UPDATE plex_history SET artist_id=? WHERE artist_id IN ({q})", [b.main_id] + fold_ids)
            c.commit()
            plex._cache.clear()
            t = threading.Timer(300, lambda: _start_credits(force=True))   # once Plex has read the moved files
            t.daemon = True
            t.start()
            st["step"] = "Done"
            save("done")
        except Exception as e:  # noqa: BLE001
            errors.append({"track_id": "", "error": str(getattr(e, "detail", e))})
            st["step"] = "Stopped"
            save("failed")
    threading.Thread(target=run, daemon=True).start()
    return {"id": mid}


def _merge_row(r):
    st = _merge_state.get(r["id"], {})
    return {"id": r["id"], "main": r["main_name"], "folds": _json.loads(r["folds"]), "at": r["created_at"],
            "status": r["status"], "songs": r["songs"], "tag_fixes": r["tag_fixes"], "batches": _json.loads(r["batches"]),
            "trashed": len(_json.loads(r["trashed"] or "[]")), "errors": _json.loads(r["errors"] or "[]"),
            "undone": bool(r["undone_at"]), "done": st.get("done"), "total": st.get("total"), "step": st.get("step")}


@router.get("/merge/log", dependencies=[Depends(auth)])
def merge_log():
    return [_merge_row(r) for r in db.connect().execute("SELECT * FROM artist_merges ORDER BY created_at DESC LIMIT 50")]


@router.get("/merge/{merge_id}", dependencies=[Depends(auth)])
def merge_status(merge_id: str):
    r = db.connect().execute("SELECT * FROM artist_merges WHERE id=?", (merge_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such merge")
    return _merge_row(r)


@router.post("/merge/undo/{merge_id}", dependencies=[Depends(auth)])
def merge_undo(merge_id: str, batch: int | None = None):
    """Undo a whole merge (newest batch first) or one batch: files move back, then the old tags are restored.
    Copies sent to the trash by duplicate choices stay there (restore them from Trash)."""
    conn = db.connect()
    r = conn.execute("SELECT * FROM artist_merges WHERE id=?", (merge_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such merge")
    if r["status"] == "running":
        raise HTTPException(409, "this merge is still running")
    batches = _json.loads(r["batches"])
    picks = [batches[batch]] if batch is not None else list(reversed(batches))
    out = []
    for bt in picks:
        if bt.get("undone"):
            continue
        try:
            out.append(edit_undo(tag_batch=bt.get("tag_batch"), rename_batch=bt.get("rename_batch")))
        except HTTPException as e:
            out.append({"error": e.detail})
        bt["undone"] = True
    left = [x for x in batches if not x.get("undone")]
    conn.execute("UPDATE artist_merges SET batches=?, undone_at=? WHERE id=?",
                 (_json.dumps(batches), None if left else now(), merge_id))
    conn.commit()
    return {"undone": len(out), "results": out}
