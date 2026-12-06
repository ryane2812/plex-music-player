"""Radio: start from a song, album or artist and keep playing things that sound like it.

Plex's sonic analysis (Plex Pass) says which songs are close in sound to a given song. We ask it about a few
seed songs, add up how often and how close each candidate is, drop what you never want, and mix the result so
the same artist does not come up back to back. Asking again with the songs already queued gives more.
"""
import random

from . import db, mix_job, plex
from .ranking import Tier, TrackHistory, rank

NEAR = 40                 # how many neighbours to ask Plex for per seed song
BOOST = {"loved": 0.3, "liked": 0.15, "neutral": 0.0, "skipped": -0.3}


def _similar_ids(srv, track_id, limit=NEAR):
    """Plex ids of songs that sound like this one, nearest first."""
    item = srv.fetchItem(int(track_id))
    try:
        found = item.sonicallySimilar(limit=limit, maxDistance=0.7)
    except AttributeError:
        found = srv.fetchItems(f"/library/metadata/{int(track_id)}/nearest?limit={limit}&maxDistance=0.7")
    return [str(t.ratingKey) for t in found]


def score_candidates(lists):
    """lists: one nearest-first id list per seed. A song close to many seeds scores highest."""
    score = {}
    for ids in lists:
        n = max(len(ids), 1)
        for pos, i in enumerate(ids):
            score[i] = score.get(i, 0.0) + (1.0 - pos / n)
    return score


def spread(tracks, rng=None):
    """Reorder so the same artist is not back to back where it can be avoided."""
    rng = rng or random.Random()
    left = list(tracks)
    out = []
    while left:
        pick = next((t for t in left if not out or t["artist"] != out[-1]["artist"]), left[0])
        left.remove(pick)
        out.append(pick)
    return out


def pick(score, by_id, stats, length, exclude=(), seed_artist=None, seed_ids=(), rng=None):
    """Choose `length` songs from the scored candidates. Returns track dicts."""
    rng = rng or random.Random()
    bad = set(exclude) | set(seed_ids)
    adj = []
    for i, s in score.items():
        t = by_id.get(i)
        if not t or i in bad:
            continue
        st = stats.get(i, {})
        if st.get("never") or st.get("flag") in ("removal", "broken"):
            continue
        tier = rank(TrackHistory(st.get("grades", []), bool(st.get("like")), False))
        if tier == Tier.AVOID:
            continue
        adj.append((s + BOOST.get(tier.value, 0.0) + rng.random() * 0.25, t))
    adj.sort(key=lambda p: -p[0])
    per, out = {}, []
    for _, t in adj:
        cap = 4 if t["artist"] == seed_artist else 3
        if per.get(t["artist"], 0) >= cap:
            continue
        per[t["artist"]] = per.get(t["artist"], 0) + 1
        out.append(t)
        if len(out) >= length:
            break
    return out


def seed_tracks(kind, seed_id, by_artist, by_album, stats, rng=None):
    """Which songs to use as the seeds: the song itself, a few from the album, or the artist's best-liked."""
    rng = rng or random.Random()
    if kind == "track":
        return [seed_id]
    pool = list(by_album.get(seed_id, [])) if kind == "album" else list(by_artist.get(seed_id, []))
    rng.shuffle(pool)
    order = {"loved": 0, "liked": 1, "neutral": 2, "skipped": 3}

    def tier(t):
        st = stats.get(t["id"], {})
        return order.get(rank(TrackHistory(st.get("grades", []), bool(st.get("like")), False)).value, 2)
    pool.sort(key=tier)
    return [t["id"] for t in pool[: (4 if kind == "album" else 6)]]


def build(kind, seed_id, length=60, exclude=(), rng=None):
    """Returns {"title", "tracks", "seeds"}. Raises RuntimeError with a plain message on failure."""
    if kind not in ("track", "album", "artist"):
        raise RuntimeError("radio starts from a track, album or artist")
    conn = db.connect()
    tracks = mix_job.all_tracks()
    by_id = {t["id"]: t for t in tracks}
    by_artist, by_album = {}, {}
    for t in tracks:
        by_artist.setdefault(t["artist_id"], []).append(t)
        by_album.setdefault(t["album_id"], []).append(t)
    stats = mix_job.load_stats(conn)
    seeds = seed_tracks(kind, seed_id, by_artist, by_album, stats, rng)
    if not seeds:
        raise RuntimeError("nothing found to start the radio from")
    srv = plex.server()
    lists = []
    for s in seeds:
        try:
            lists.append(_similar_ids(srv, s))
        except Exception as e:  # noqa: BLE001
            last = e
    if not lists:
        raise RuntimeError(f"Plex could not find similar songs ({last}). Radio needs Plex Pass sonic analysis on the music library.")
    score = score_candidates(lists)
    first = by_id.get(seeds[0])
    seed_artist = (first or {}).get("artist") if kind != "album" else None
    chosen = pick(score, by_id, stats, length, exclude, seed_artist, seeds if kind == "track" else (), rng)
    # a song seed plays first; an artist or album seed starts with one of its own songs
    lead = [by_id[seeds[0]]] if first and seeds[0] not in set(exclude) else []
    out = lead + spread([t for t in chosen if t["id"] != (seeds[0] if lead else None)], rng)
    name = {"track": (first or {}).get("title"), "album": (first or {}).get("album"), "artist": (first or {}).get("artist")}[kind]
    return {"title": f"Radio: {name}", "tracks": out[:length], "seeds": seeds}
