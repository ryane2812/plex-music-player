"""AI help for messy tags: your model reads each song's file name, folder and current tags, plus a few MusicBrainz
matches, and suggests the artist, album, title and track number with a one-line reason.

Only suggestions: the Fix tags screen fills them in for you to check, and nothing is written until you press Save.
Songs go to the model a few at a time (the chunked approach used by every AI feature in Prex).
The pure helpers (build_prompt, parse_reply) are unit tested.
"""
import json
import re
import threading
import time
import urllib.parse
import urllib.request

CHUNK = 8
MB_URL = "https://musicbrainz.org/ws/2/recording"
MB_AGENT = "Prex/1.6 ( self-hosted music player )"
_mb_last = [0.0]
_mb_lock = threading.Lock()

SYSTEM = (
    "You fix messy music file tags. For each song you get its file path, its current tags, a guess from the folder "
    "and file name, and possible MusicBrainz matches. Work out the real artist, album, title and track number. "
    "File and folder names are often junk such as '04Starwars' or a social media caption; use them as clues only. "
    "Prefer a MusicBrainz match when it clearly fits, keep explicit spellings, put featured artists in the title as "
    "'(feat. Name)', and never invent an album: if unsure, keep the folder name. "
    'Reply with only JSON: {"songs": [{"id": "...", "artist": "...", "album": "...", "title": "...", "track": 1, '
    '"sure": "high" or "low", "reason": "one short sentence"}]}. One entry per song id, in the same order.')


def _mb_search(artist, title, limit=4):
    """A few MusicBrainz recordings for this artist and title: [{artist, title, album, track, year}]. [] on any error."""
    if not title:
        return []
    q = f'recording:"{title}"' + (f' AND artist:"{artist}"' if artist else "")
    url = MB_URL + "?" + urllib.parse.urlencode({"query": q, "fmt": "json", "limit": limit})
    with _mb_lock:                      # MusicBrainz allows about one request a second
        wait = 1.1 - (time.time() - _mb_last[0])
        if wait > 0:
            time.sleep(wait)
        _mb_last[0] = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": MB_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for rec in data.get("recordings") or []:
        who = "".join(c.get("name", "") + c.get("joinphrase", "") for c in rec.get("artist-credit") or [])
        for rel in (rec.get("releases") or [])[:2]:
            media = (rel.get("media") or [{}])[0]
            tr = (media.get("track") or [{}])[0]
            out.append({"artist": who, "title": rec.get("title", ""), "album": rel.get("title", ""),
                        "track": tr.get("number"), "year": (rel.get("date") or "")[:4],
                        "type": ((rel.get("release-group") or {}).get("primary-type") or "")})
    return out[:limit * 2]


def build_prompt(songs):
    """songs: [{id, path, current: {...}, guess: {...}, matches: [...]}] -> the user message text."""
    parts = []
    for s in songs:
        cur = {k: v for k, v in (s.get("current") or {}).items() if k in ("artist", "albumartist", "album", "title", "tracknumber") and v}
        lines = [f"id: {s['id']}", f"file: {s.get('path', '')}", f"current tags: {json.dumps(cur, ensure_ascii=False)}",
                 f"folder/file guess: {json.dumps(s.get('guess') or {}, ensure_ascii=False)}"]
        if s.get("matches"):
            lines.append("MusicBrainz matches:")
            lines += [f"  - {m['artist']} - {m['title']} | {m['album']} ({m.get('type') or 'release'} {m.get('year') or ''}) track {m.get('track') or '?'}"
                      for m in s["matches"]]
        else:
            lines.append("MusicBrainz matches: none found")
        parts.append("\n".join(lines))
    return "Songs:\n\n" + "\n\n".join(parts)


def _json_block(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        # a trailing comma or a cut-off reply: try up to the last complete song
        cut = m.group(0)
        i = cut.rfind("}")
        while i > 0:
            try:
                return json.loads(cut[:i + 1] + "]}")
            except ValueError:
                i = cut.rfind("}", 0, i)
        return None


def parse_reply(text, ids):
    """{id: {artist, album, title, tracknumber, sure, reason}} for the ids asked about. Anything else is ignored."""
    data = _json_block(text)
    songs = data.get("songs") if isinstance(data, dict) else data if isinstance(data, list) else None
    out = {}
    for s in songs or []:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id", "")).strip()
        if sid not in ids:
            continue
        clean = lambda v: re.sub(r"\s+", " ", str(v)).strip() if v not in (None, "") else None
        try:
            tn = int(str(s.get("track")).split("/")[0]) if s.get("track") not in (None, "", 0, "0") else None
        except ValueError:
            tn = None
        out[sid] = {"artist": clean(s.get("artist")), "album": clean(s.get("album")), "title": clean(s.get("title")),
                    "tracknumber": tn if tn and 0 < tn < 1000 else None,
                    "sure": "high" if str(s.get("sure", "")).lower() == "high" else "low",
                    "reason": (clean(s.get("reason")) or "")[:200]}
    return out


# ---- background job, one per artist ----

JOBS = {}
_jobs_lock = threading.Lock()


def status(key):
    return JOBS.get(key) or {"running": False, "done": 0, "total": 0, "results": {}, "error": ""}


def start(key, songs, ask):
    """songs as in build_prompt (without matches); ask(messages_text) -> model reply text."""
    with _jobs_lock:
        if JOBS.get(key, {}).get("running"):
            return False
        JOBS[key] = {"running": True, "done": 0, "total": len(songs), "results": {}, "error": "", "phase": "MusicBrainz"}

    def go():
        job = JOBS[key]
        try:
            for s in songs:
                g = s.get("guess") or {}
                cur = s.get("current") or {}
                s["matches"] = _mb_search(g.get("artist") or cur.get("artist"), g.get("title") or cur.get("title"))
            job["phase"] = "model"
            for i in range(0, len(songs), CHUNK):
                part = songs[i:i + CHUNK]
                ids = {str(s["id"]) for s in part}
                try:
                    got = parse_reply(ask(build_prompt(part)), ids)
                    if not got:     # one more try: small models sometimes wander off the format
                        got = parse_reply(ask(build_prompt(part) + "\n\nReply with the JSON only."), ids)
                    job["results"].update(got)
                except Exception as e:  # noqa: BLE001
                    job["error"] = str(e)[:300]
                    break
                job["done"] = min(len(songs), i + CHUNK)
        finally:
            job["running"] = False

    threading.Thread(target=go, daemon=True).start()
    return True
