"""Forgotten favorites: songs you loved or played a lot, but have not played in a long while."""
import math
import random
from datetime import datetime, timedelta, timezone

from . import db, mix_job
from .ranking import Tier, TrackHistory, rank

MIN_FINISHED = 3   # full plays before a song counts as a favorite (a "really like" or 4+ stars counts at once)
PLEX_STRICT = 21   # imported Plex plays needed, as long as enough songs pass...
PLEX_ANY = 1       # ...otherwise any imported play will do
ENOUGH = 150


def _when(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def load_history(conn):
    """track id -> {finished, last (datetime or None), plex (imported play count)}"""
    h = {}
    for r in conn.execute("SELECT track_id, grade, started_at, end_reason FROM plays WHERE end_reason != 'error'"):
        e = h.setdefault(r["track_id"], {"finished": 0, "last": None})
        if r["grade"] in ("finished", "neutral"):
            e["finished"] += 1
        t = _when(r["started_at"])
        if t and (e["last"] is None or t > e["last"]):
            e["last"] = t
    for r in conn.execute("SELECT track_id, plays, last_viewed FROM plex_history"):
        e = h.setdefault(r["track_id"], {"finished": 0, "last": None})
        e["plex"] = r["plays"]
        t = _when(r["last_viewed"]) if r["last_viewed"] else None
        if t and (e["last"] is None or t > e["last"]):
            e["last"] = t
    return h


def select(tracks, stats, history, months=6, length=50, now=None, rng=None):
    """Pick forgotten favorites from `tracks` (dicts with id, artist). Returns a list of track dicts."""
    rng = rng or random.Random()
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=30 * months)
    cands = []
    for t in tracks:
        st = stats.get(t["id"], {})
        if st.get("never") or st.get("flag") in ("removal", "broken"):
            continue
        h = history.get(t["id"], {"finished": 0, "last": None})
        liked, starred = bool(st.get("like")), bool(st.get("starred"))
        sure = liked or starred or h["finished"] >= MIN_FINISHED
        plex_plays = h.get("plex", 0)
        if not sure and plex_plays < PLEX_ANY:
            continue
        if h["last"] and h["last"] > cutoff:
            continue
        if rank(TrackHistory.from_stats(st)) in (Tier.AVOID, Tier.SKIPPED):
            continue
        years = ((now - h["last"]).days / 365.0) if h["last"] else 1.0
        weight = h["finished"] + st.get("imported", 0) + (5 if liked else 3 if starred else 0)
        score = math.log1p(weight) + min(years, 3.0) * 0.3 + rng.random() * 0.6
        cands.append((score, t, sure or plex_plays >= PLEX_STRICT))
    strict = [c for c in cands if c[2]]
    if len(strict) >= ENOUGH:
        cands = strict
    cands = [(score, t) for score, t, _ in cands]
    cands.sort(key=lambda p: -p[0])
    per, out = {}, []
    for _, t in cands:
        if per.get(t["artist"], 0) >= 3:
            continue
        per[t["artist"]] = per.get(t["artist"], 0) + 1
        out.append(t)
        if len(out) >= length:
            break
    # mix so the same artist is not back to back, but keep the better-scored songs first
    from .radio import spread
    return spread(out, rng)


def build(months=6, length=50, rng=None):
    conn = db.connect()
    tracks = mix_job.all_tracks()
    out = select(tracks, mix_job.load_stats(conn), load_history(conn), months, length, rng=rng)
    return {"title": "Forgotten favorites", "tracks": out, "months": months}
