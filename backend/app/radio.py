"""Radio: start from a song, album or artist and keep playing things that sound like it.

Plex's sonic analysis (Plex Pass) says which songs are close in sound to a given song. We ask it about a few
seed songs, add up how often and how close each candidate is, drop what you never want, and mix the result so
the same artist does not come up back to back. Asking again with the songs already queued gives more.

Artist radio is different: it stays on the artist. About 75% is the artist (their own songs, songs they are a
guest on, and a smaller share by artists they work with) and about 25% is similar artists from Plex's sonic
analysis. The split is kept in every batch, so it holds as the radio keeps extending itself.
"""
import random

from . import db, mix_job, plex
from .ranking import Tier, TrackHistory, rank

NEAR = 40                 # how many neighbours to ask Plex for per seed song
BOOST = {"loved": 0.3, "liked": 0.15, "neutral": 0.0, "skipped": -0.3}
SIMILAR_SHARE = 0.25      # artist radio: songs by other, similar artists
COLLAB_SHARE = 0.10       # artist radio: songs by artists they work with (part of the artist's 75%)
RECENT = 30               # artist radio: when an artist runs out of songs, repeat only ones not queued lately (at most 30,
                          # fewer for an artist with only a few songs)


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
        tier = rank(TrackHistory.from_stats(st))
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
        return order.get(rank(TrackHistory.from_stats(st)).value, 2)
    pool.sort(key=tier)
    return [t["id"] for t in pool[: (4 if kind == "album" else 6)]]


def collaborators(seed_id, features_index, seed_features):
    """Artists this artist works with: whoever hosts a song they are a guest on, and whoever is a guest on theirs.
    features_index: {guest artist id: [songs filed under someone else]}; seed_features: the seed's own entry."""
    ids = {t["artist_id"] for t in seed_features}
    for gid, songs in features_index.items():
        if gid != seed_id and any(t["artist_id"] == seed_id for t in songs):
            ids.add(gid)
    ids.discard(seed_id)
    return ids


def _usable(t, stats, bad):
    st = stats.get(t["id"], {})
    if t["id"] in bad or st.get("never") or st.get("flag") in ("removal", "broken"):
        return None
    tier = rank(TrackHistory.from_stats(st))
    return None if tier == Tier.AVOID else tier


def draw(pool, n, stats, bad, rng):
    """n different songs from the pool: random, with loved songs a little more likely and skipped ones less."""
    scored = []
    for t in pool:
        tier = _usable(t, stats, bad)
        if tier is not None:
            scored.append((rng.random() + BOOST.get(tier.value, 0.0), t))
    scored.sort(key=lambda p: -p[0])
    return [t for _, t in scored[:max(n, 0)]]


def interleave(own, collab, sim, rng=None):
    """Mix the three groups so each keeps its share all the way through (not all of one kind, then the next).
    The first song is always the artist's own."""
    rng = rng or random.Random()
    groups = {"own": list(own), "collab": list(collab), "sim": list(sim)}
    total = {k: len(v) for k, v in groups.items()}
    n = sum(total.values())
    given = dict.fromkeys(groups, 0)
    out = []
    for i in range(1, n + 1):
        live = [k for k in groups if groups[k]]
        k = max(live, key=lambda k: total[k] * i / n - given[k] + (rng.random() * 0.4 if out else 0))
        out.append(groups[k].pop(0))
        given[k] += 1
    return out


def build_artist(seed_id, length, exclude, by_id, by_artist, by_album, stats, features, shared_albums, collab_ids,
                 similar_lists, rng=None):
    """One batch of artist radio, as a list of songs: the artist (own songs and features) ~65%, collaborators ~10%,
    similar artists ~25%. If similar artists are unavailable, the artist's own songs fill that share."""
    rng = rng or random.Random()
    ex = list(exclude)
    bad = set(ex)
    own_pool, seen = [], set()
    for t in list(by_artist.get(seed_id, [])) + list(features) + [x for a in shared_albums for x in by_album.get(a["id"], [])]:
        if t["id"] not in seen:
            seen.add(t["id"])
            own_pool.append(by_id.get(t["id"], t))
    collab_pool = [t for c in collab_ids for t in by_artist.get(c, []) if t["id"] not in seen]
    n_sim = round(length * SIMILAR_SHARE) if similar_lists else 0
    n_collab = round(length * COLLAB_SHARE) if collab_pool else 0
    n_own = length - n_sim - n_collab
    own = draw(own_pool, n_own, stats, bad, rng)
    collab = draw(collab_pool, n_collab, stats, bad | {t["id"] for t in own}, rng)
    sim = []
    if n_sim:
        score = score_candidates(similar_lists)
        sim_bad = bad | seen | {t["id"] for t in collab_pool}      # similar means OTHER artists
        sim = spread(pick(score, by_id, stats, n_sim, sim_bad, rng=rng), rng)
    # an artist with few songs runs dry: top up from their own songs, skipping only what was queued most recently
    short = length - len(own) - len(collab) - len(sim)
    if short > 0:
        window = min(RECENT, len(own_pool) // 2)
        recent = (set(ex[-window:]) if window else set()) | {t["id"] for t in own}
        own += draw(own_pool, short, stats, recent, rng)
    return interleave(own, collab, sim, rng)


def build(kind, seed_id, length=60, exclude=(), rng=None, credits=None):
    """Returns {"title", "tracks", "seeds"}. Raises RuntimeError with a plain message on failure.
    credits (artist radio only): {"features": [songs they are a guest on], "shared_albums": [...], "index": {guest id: songs}}."""
    if kind not in ("track", "album", "artist"):
        raise RuntimeError("radio starts from a track, album or artist")
    if kind == "artist":
        return _artist_radio(seed_id, length, exclude, rng, credits or {})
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


def _artist_radio(seed_id, length, exclude, rng, credits):
    conn = db.connect()
    tracks = mix_job.all_tracks()
    by_id = {t["id"]: t for t in tracks}
    by_artist, by_album = {}, {}
    for t in tracks:
        by_artist.setdefault(t["artist_id"], []).append(t)
        by_album.setdefault(t["album_id"], []).append(t)
    stats = mix_job.load_stats(conn)
    mine = by_artist.get(seed_id, [])
    features = credits.get("features", [])
    if not mine and not features:
        raise RuntimeError("nothing found to start the radio from")
    seeds = seed_tracks("artist", seed_id, by_artist, by_album, stats, rng)
    lists = []
    if seeds:
        try:
            srv = plex.server()
            for s in seeds:
                try:
                    lists.append(_similar_ids(srv, s))
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001  (no Plex Pass sonic analysis: the radio still plays the artist)
            lists = []
    collab = collaborators(seed_id, credits.get("index", {}), features)
    out = build_artist(seed_id, length, exclude, by_id, by_artist, by_album, stats, features,
                       credits.get("shared_albums", []), collab, lists, rng)
    if not out:
        raise RuntimeError("nothing left to play for this artist")
    name = (mine[0]["artist"] if mine else (features[0].get("track_artist") or ""))
    return {"title": f"Radio: {name}", "tracks": out[:length], "seeds": seeds}


def artist_songs(seed_id, by_artist, by_album, stats, features, shared_albums, rng=None):
    """Every song for Artist Shuffle: their own, ones they are a guest on and their shared albums, in random order.
    Only songs marked never-play or flagged for removal/broken are left out; no other ranking applies."""
    rng = rng or random.Random()
    seen, out = set(), []
    for t in list(by_artist.get(seed_id, [])) + list(features) + [x for a in shared_albums for x in by_album.get(a["id"], [])]:
        st = stats.get(t["id"], {})
        if t["id"] in seen or st.get("never") or st.get("flag") in ("removal", "broken"):
            continue
        seen.add(t["id"])
        out.append(t)
    rng.shuffle(out)
    return out
