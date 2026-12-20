"""Mood tags for songs, used by AI search ("chill late-night", "gym").

Tags live only in Prex's database (never in the files or Plex). Each tag says where it came from: `plex` (worked out
from the album's genres), `model` (your model tagged it overnight) or `user` (you corrected it). Once you correct a
song, the model never changes it again.

The model only labels songs here; it never chooses songs, so the staged engine is not involved. Songs go to it a few
dozen at a time, overnight after the Daily Mix (until 5 AM), until every song has tags. Pure helpers are unit tested.
"""
import json
import re
import threading
import time
from datetime import datetime, timezone

from . import db

MOODS = ("chill", "mellow", "late-night", "sad", "introspective", "romantic", "happy", "upbeat", "party", "hype",
         "aggressive", "dark", "confident", "energetic", "workout", "focus", "road-trip", "summer", "nostalgic", "angry")
ENERGY = ("low", "mid", "high")
CHUNK = 25              # songs per model call
NIGHT_MAX = 600         # songs per night at most
MAX_TAGS = 3

# words people type -> mood words
SYNONYMS = {
    "gym": "workout", "lifting": "workout", "running": "workout", "run": "workout", "exercise": "workout", "pump": "hype",
    "study": "focus", "studying": "focus", "work": "focus", "concentrate": "focus", "coding": "focus",
    "relax": "chill", "relaxing": "chill", "calm": "chill", "laid back": "chill", "laid-back": "chill", "lofi": "chill",
    "lo-fi": "chill", "vibes": "chill", "late night": "late-night", "night": "late-night", "midnight": "late-night",
    "night drive": "late-night", "drive": "road-trip", "driving": "road-trip", "road trip": "road-trip", "car": "road-trip",
    "sad": "sad", "depressing": "sad", "heartbreak": "sad", "breakup": "sad", "love": "romantic", "romance": "romantic",
    "feel good": "happy", "feel-good": "happy", "fun": "happy", "dance": "party", "club": "party", "turn up": "hype",
    "hype": "hype", "banger": "hype", "bangers": "hype", "angry": "angry", "rage": "angry", "mad": "angry",
    "throwback": "nostalgic", "throwbacks": "nostalgic", "old school": "nostalgic", "deep": "introspective",
    "thoughtful": "introspective", "reflective": "introspective", "moody": "dark", "gritty": "dark", "hard": "aggressive",
    "aggressive": "aggressive", "summer": "summer", "beach": "summer", "sunny": "summer", "cocky": "confident",
    "swagger": "confident", "upbeat": "upbeat", "energetic": "energetic", "energy": "energetic", "mellow": "mellow",
    "chill": "chill", "happy": "happy", "party": "party", "dark": "dark", "focus": "focus", "workout": "workout",
    "nostalgic": "nostalgic", "romantic": "romantic", "introspective": "introspective", "confident": "confident",
}
# Plex album genres that imply a mood (weak hints, source "plex")
GENRE_MOODS = {
    "lo-fi": ["chill"], "lofi": ["chill"], "chillout": ["chill"], "ambient": ["chill", "focus"], "downtempo": ["chill", "mellow"],
    "trap": ["hype"], "drill": ["aggressive", "dark"], "horrorcore": ["dark"], "gangsta": ["aggressive"],
    "party": ["party"], "dance": ["party", "upbeat"], "edm": ["party", "energetic"], "house": ["party"],
    "soul": ["mellow"], "r&b": ["romantic", "mellow"], "rnb": ["romantic", "mellow"], "neo soul": ["mellow"],
    "emo": ["sad"], "metal": ["aggressive"], "punk": ["energetic"], "classical": ["focus"], "jazz": ["mellow"],
    "acoustic": ["mellow"], "conscious": ["introspective"], "christmas": ["happy"],
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def words_to_moods(text):
    """Mood words named in a request ("chill late night gym stuff" -> ["chill", "late-night", "workout"])."""
    t = " " + re.sub(r"[^a-z&\- ]+", " ", (text or "").lower()) + " "
    t = re.sub(r"\s+", " ", t)
    out = []
    for k in sorted(SYNONYMS, key=len, reverse=True):
        if f" {k} " in t:
            m = SYNONYMS[k]
            if m not in out:
                out.append(m)
            t = t.replace(f" {k} ", " ")
    return out


def genre_moods(genres):
    out = []
    for g in genres or []:
        for m in GENRE_MOODS.get((g or "").lower().strip(), []):
            if m not in out:
                out.append(m)
    return out


def clean_tags(moods, energy=None):
    """Keep only known mood words (synonyms mapped), at most three, and a known energy level."""
    out = []
    for m in moods or []:
        m = (str(m) or "").lower().strip().replace("_", "-")
        m = m if m in MOODS else SYNONYMS.get(m) or SYNONYMS.get(m.replace("-", " "))
        if m and m in MOODS and m not in out:
            out.append(m)
    e = (str(energy or "").lower().strip())
    return out[:MAX_TAGS], (e if e in ENERGY else None)


# ---------- storage ----------

def track_moods(conn, track_id):
    rows = conn.execute("SELECT mood, source FROM song_moods WHERE track_id=? ORDER BY mood", (track_id,)).fetchall()
    meta = conn.execute("SELECT energy, model_at, user_at FROM song_mood_meta WHERE track_id=?", (track_id,)).fetchone()
    return {"track_id": track_id, "moods": [{"mood": r["mood"], "source": r["source"]} for r in rows],
            "energy": meta["energy"] if meta else None, "edited": bool(meta and meta["user_at"]),
            "tagged": bool(meta and (meta["model_at"] or meta["user_at"]))}


def set_user(conn, track_id, moods, energy=None):
    """Your correction: replaces the song's moods and is never overwritten by the model."""
    ms, e = clean_tags(moods, energy)
    conn.execute("DELETE FROM song_moods WHERE track_id=?", (track_id,))
    for m in ms:
        conn.execute("INSERT INTO song_moods(track_id, mood, source, updated_at) VALUES(?,?,?,?)", (track_id, m, "user", _now()))
    conn.execute("INSERT INTO song_mood_meta(track_id, energy, user_at) VALUES(?,?,?) "
                 "ON CONFLICT(track_id) DO UPDATE SET energy=excluded.energy, user_at=excluded.user_at", (track_id, e, _now()))
    conn.commit()
    return track_moods(conn, track_id)


def save_model(conn, track_id, moods, energy):
    """The model's tags for a song, unless you already corrected it."""
    meta = conn.execute("SELECT user_at FROM song_mood_meta WHERE track_id=?", (track_id,)).fetchone()
    if meta and meta["user_at"]:
        return False
    ms, e = clean_tags(moods, energy)
    conn.execute("DELETE FROM song_moods WHERE track_id=? AND source='model'", (track_id,))
    for m in ms:
        conn.execute("INSERT OR IGNORE INTO song_moods(track_id, mood, source, updated_at) VALUES(?,?,?,?)", (track_id, m, "model", _now()))
    conn.execute("INSERT INTO song_mood_meta(track_id, energy, model_at) VALUES(?,?,?) "
                 "ON CONFLICT(track_id) DO UPDATE SET energy=excluded.energy, model_at=excluded.model_at", (track_id, e, _now()))
    return True


def save_plex(conn, track_id, moods):
    """Hints from the album's Plex genres. Added beside the model's, never over yours."""
    meta = conn.execute("SELECT user_at FROM song_mood_meta WHERE track_id=?", (track_id,)).fetchone()
    if meta and meta["user_at"]:
        return
    for m in moods:
        conn.execute("INSERT OR IGNORE INTO song_moods(track_id, mood, source, updated_at) VALUES(?,?,?,?)", (track_id, m, "plex", _now()))


def summary(conn):
    """Every mood with how many songs carry it."""
    rows = conn.execute("SELECT mood, COUNT(*) n FROM song_moods GROUP BY mood").fetchall()
    have = {r["mood"]: r["n"] for r in rows}
    tagged = conn.execute("SELECT COUNT(*) n FROM song_mood_meta WHERE model_at IS NOT NULL OR user_at IS NOT NULL").fetchone()["n"]
    return {"moods": [{"mood": m, "songs": have.get(m, 0)} for m in MOODS], "tagged": tagged}


def songs_with(conn, moods):
    """track id -> number of the asked moods it carries."""
    if not moods:
        return {}
    q = ",".join("?" * len(moods))
    return {r["track_id"]: r["n"] for r in conn.execute(
        f"SELECT track_id, COUNT(*) n FROM song_moods WHERE mood IN ({q}) GROUP BY track_id", list(moods))}


def energies(conn):
    return {r["track_id"]: r["energy"] for r in conn.execute("SELECT track_id, energy FROM song_mood_meta WHERE energy IS NOT NULL")}


# ---------- model tagging ----------

SYSTEM = ("You tag songs with moods for a music player. For each song you get its id, artist, title, album and genres. "
          "Pick up to 3 moods from this list only: " + ", ".join(MOODS) + ". Also give energy: low, mid or high. "
          "Use what you know about the song or artist; if you do not know the song, judge from the artist, album and genres. "
          'Reply with ONLY JSON: {"songs": [{"id": 1, "moods": ["chill"], "energy": "low"}]}. One entry per song.')


def build_messages(songs, model=""):
    """songs: [{n (short number), artist, title, album, genres}]"""
    lines = "\n".join(f'{s["n"]} | {s.get("artist") or ""} | {s.get("title") or ""} | {s.get("album") or ""} | '
                      f'{", ".join(s.get("genres") or [])}' for s in songs)
    from .staged import _msgs
    return _msgs(SYSTEM, "id | artist | title | album | genres\n" + lines, model)


def parse_reply(text, numbers):
    """{short number: (moods, energy)} for the songs the reply covers with valid tags."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    out = {}
    for s in data.get("songs") or []:
        try:
            n = int(s.get("id"))
        except (TypeError, ValueError):
            continue
        if n not in numbers:
            continue
        ms, e = clean_tags(s.get("moods"), s.get("energy"))
        if ms or e:
            out[n] = (ms, e)
    return out


state = {"running": False, "done": 0, "last": None, "error": None, "started": 0.0}
_lock = threading.Lock()


def untagged(conn, tracks, limit):
    done = {r["track_id"] for r in conn.execute("SELECT track_id FROM song_mood_meta WHERE model_at IS NOT NULL OR user_at IS NOT NULL")}
    return [t for t in tracks if t["id"] not in done][:limit]


def tag_songs(conn, songs, base, key, model, genres=None, ask=None, should_stop=lambda: False):
    """Tag these songs with the model, CHUNK at a time. Returns how many got tags. Raises only if the model can't be reached
    on the first chunk (later failures just stop the run)."""
    from . import mix
    from .staged import _nothink
    ask = ask or (lambda msgs: mix.call_model(base, key, model, msgs, timeout=180, max_tokens=2400, no_think=_nothink(model)))
    genres = genres or {}
    done = 0
    for i in range(0, len(songs), CHUNK):
        if should_stop():
            break
        part = songs[i:i + CHUNK]
        rows = [dict(n=j + 1, artist=t.get("track_artist") or t.get("artist"), title=t.get("title"), album=t.get("album"),
                     genres=genres.get(t.get("album_id"), [])) for j, t in enumerate(part)]
        try:
            reply = ask(build_messages(rows, model))
        except Exception:
            if i == 0:
                raise
            break
        got = parse_reply(reply, set(range(1, len(part) + 1)))
        for n, (ms, e) in got.items():
            t = part[n - 1]
            if save_model(conn, t["id"], ms, e):
                done += 1
            save_plex(conn, t["id"], genre_moods(genres.get(t.get("album_id"), [])))
        for j, t in enumerate(part):          # songs the model skipped still get marked, so a bad song is not retried forever
            if j + 1 not in got:
                save_model(conn, t["id"], [], None)
        conn.commit()
        state["done"] = state.get("done", 0) + len(part)
    return done


def run(limit=NIGHT_MAX, until=None):
    """One tagging run (overnight job or the Tag now button). `until`: a function that says when to stop."""
    from . import mix_job, plex
    if not _lock.acquire(blocking=False):
        return False
    state.update(running=True, done=0, error=None, started=time.time())
    try:
        conn = db.connect()
        base, key, model = mix_job.llm_config(conn)
        if not base:
            raise RuntimeError("No model server address is set. Add it in Settings > AI model.")
        songs = untagged(conn, mix_job.all_tracks(), limit)
        try:
            genres = plex.album_genres()
        except Exception:  # noqa: BLE001
            genres = {}
        n = tag_songs(conn, songs, base, key, model, genres, should_stop=until or (lambda: False))
        state["last"] = {"at": _now(), "tagged": n, "looked_at": len(songs)}
        return True
    except Exception as e:  # noqa: BLE001
        state["error"] = str(e)
        state["last"] = {"at": _now(), "error": str(e)}
        return False
    finally:
        state["running"] = False
        _lock.release()


def start_now(limit=100):
    if state["running"]:
        return False
    threading.Thread(target=run, args=(limit,), daemon=True).start()
    return True


async def scheduler():
    """After the Daily Mix exists for today, tag songs until 5 AM. Skips the night if the model is off."""
    import asyncio
    from . import mix_job
    last_night = None
    while True:
        try:
            n = mix_job.now_local()
            day = n.date().isoformat()
            if (mix_job.WINDOW_START_H <= n.hour < mix_job.WINDOW_END_H and last_night != day and not state["running"]
                    and not mix_job.state["generating"] and mix_job.has_mix_today(db.connect())):
                last_night = day
                await asyncio.to_thread(run, NIGHT_MAX, lambda: mix_job.now_local().hour >= mix_job.WINDOW_END_H)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(120)
