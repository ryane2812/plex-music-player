"""Browsing the library (artists, albums, songs, playlists, search), radio, Forgotten favorites and the features/credits index."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import credits as _credits, db, mix_job, plex
from ..common import _plex, auth, now

router = APIRouter()


class RadioIn(BaseModel):
    kind: str
    id: str
    length: int = 60
    exclude: list[str] = []


@router.post("/radio", dependencies=[Depends(auth)])
def radio_start(body: RadioIn):
    """Songs that sound like a seed song, album or artist. Send `exclude` (what is already queued) to get more."""
    from .. import radio
    try:
        def go():
            credits = _artist_credits(body.id) if body.kind == "artist" else None
            return radio.build(body.kind, body.id, min(max(body.length, 10), 150), body.exclude, credits=credits)
        return _plex(go)
    except RuntimeError as e:
        raise HTTPException(502, str(e))


def _artist_credits(artist_id):
    """Features and shared albums for an artist (hand-made overrides included), plus the whole guest index."""
    try:
        c = credits_for_artist(artist_id)
    except Exception:  # noqa: BLE001  (credits not ready: the radio still plays the artist's own songs)
        c = {"features": [], "shared_albums": []}
    c["index"] = _credits.state["features"]
    return c


@router.get("/library/artists/{artist_id}/shuffle", dependencies=[Depends(auth)])
def artist_shuffle(artist_id: str):
    """Artist Shuffle: all of an artist's songs in random order, including songs they are a guest on and shared albums.
    Purely random, like Shuffle library; only never-play and broken/removal-flagged songs are left out."""
    from .. import radio

    def go():
        by_artist, by_album = {}, {}
        for t in mix_job.all_tracks():
            by_artist.setdefault(t["artist_id"], []).append(t)
            by_album.setdefault(t["album_id"], []).append(t)
        c = _artist_credits(artist_id)
        return radio.artist_songs(artist_id, by_artist, by_album, mix_job.load_stats(db.connect()),
                                  c.get("features", []), c.get("shared_albums", []))
    tracks = _plex(go)
    if not tracks:
        raise HTTPException(404, "no songs found for this artist")
    return {"tracks": tracks}


class ForgottenIn(BaseModel):
    months: int = 6
    length: int = 50


@router.post("/forgotten", dependencies=[Depends(auth)])
def forgotten_favorites(body: ForgottenIn):
    """Songs you loved or played a lot but have not played for `months` months."""
    from .. import forgotten
    return _plex(lambda: forgotten.build(min(max(body.months, 1), 60), min(max(body.length, 10), 150)))


@router.get("/library/artists", dependencies=[Depends(auth)])
def list_artists(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("artist", offset, limit))


@router.get("/library/albums", dependencies=[Depends(auth)])
def list_albums(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("album", offset, limit))


@router.get("/library/tracks", dependencies=[Depends(auth)])
def list_tracks(offset: int = 0, limit: int = 200):
    return _plex(lambda: plex.page("track", offset, limit))


@router.get("/library/random", dependencies=[Depends(auth)])
def random_tracks(limit: int = 300):
    """A random slice of the whole library, for the Shuffle library tile.

    KEEP THIS PURELY RANDOM (the user's rule): no ranking, no skip history, no never-play filter, no "heard today".
    Hearing songs Plex would never pick is the point of this button."""
    limit = max(1, min(limit, 1000))
    def go():
        try:
            tracks = plex.music().searchTracks(sort="random", maxresults=limit)
        except Exception:
            import random as _random
            tracks = plex.music().searchTracks()
            _random.shuffle(tracks)
            tracks = tracks[:limit]
        return [plex.track_dict(t) for t in tracks]
    return _plex(go)


def _credit_artists():
    return [{"id": str(a.ratingKey), "name": a.title} for a in plex.music().searchArtists()]


def _credit_tracks():
    offset, size = 0, 1000
    while True:
        page = plex.music().search(libtype="track", sort="titleSort", container_start=offset,
                                   container_size=size, maxresults=size)
        for t in page:
            d = plex.track_dict(t)
            yield {"id": d["id"], "title": d["title"], "artist": d.get("track_artist") or d["artist"],
                   "album_artist": d["artist"], "artist_id": d["artist_id"], "album_id": d["album_id"],
                   "album": d["album"], "year": plex.field(t, "parentYear"), "album_thumb": plex.field(t, "parentThumb"),
                   "dict": d}
        if len(page) < size:
            return
        offset += size


def _start_credits(force=False):
    _credits.start(_credit_artists, _credit_tracks, force=force)


@router.on_event("startup")
def _warm_startup():
    """Read the whole song list once at start, so the first radio, mix or Forgotten favorites does not wait on Plex."""
    mix_job.warm_library()


@router.on_event("startup")
def _credits_startup():
    try:
        _start_credits()
    except Exception:
        pass


class CreditOverride(BaseModel):
    kind: str          # "song" or "album"
    item_id: str
    artist_id: str
    action: str        # "add", "remove" or "clear" (back to what the automatic index says)


@router.post("/credits/override", dependencies=[Depends(auth)])
def credits_override(b: CreditOverride):
    """Fix the features and shared albums by hand: show a song or album under another artist, or hide it from one."""
    if b.kind not in ("song", "album") or b.action not in ("add", "remove", "clear"):
        raise HTTPException(400, "kind must be song or album; action add, remove or clear")
    conn = db.connect()
    if b.action == "clear":
        conn.execute("DELETE FROM credit_overrides WHERE kind=? AND item_id=? AND artist_id=?", (b.kind, b.item_id, b.artist_id))
    else:
        conn.execute("INSERT INTO credit_overrides(kind,item_id,artist_id,action,created_at) VALUES(?,?,?,?,?) "
                     "ON CONFLICT(kind,item_id,artist_id) DO UPDATE SET action=excluded.action, created_at=excluded.created_at",
                     (b.kind, b.item_id, b.artist_id, b.action, now()))
    conn.commit()
    return {"ok": True}


@router.get("/credits/artist/{artist_id}", dependencies=[Depends(auth)])
def credits_for_artist(artist_id: str):
    """Songs this artist is a guest or collaborator on (filed under someone else), and shared albums.
    The automatic index is adjusted by the hand-made overrides."""
    _start_credits()
    s = _credits.state
    features = list(s["features"].get(artist_id, []))
    shared = list(s["shared"].get(artist_id, []))
    rows = db.connect().execute("SELECT kind, item_id, action FROM credit_overrides WHERE artist_id=?", (artist_id,)).fetchall()
    hide_songs = {r["item_id"] for r in rows if r["kind"] == "song" and r["action"] == "remove"}
    hide_albums = {r["item_id"] for r in rows if r["kind"] == "album" and r["action"] == "remove"}
    features = [t for t in features if t["id"] not in hide_songs]
    shared = [a for a in shared if a["id"] not in hide_albums]
    have_t, have_a = {t["id"] for t in features}, {a["id"] for a in shared}
    for r in rows:
        if r["action"] != "add":
            continue
        try:
            if r["kind"] == "song" and r["item_id"] not in have_t:
                t = plex.track_dict(plex.server().fetchItem(int(r["item_id"])))
                if t["artist_id"] != artist_id:
                    features.append(t)
            elif r["kind"] == "album" and r["item_id"] not in have_a:
                a = plex.album_dict(plex.server().fetchItem(int(r["item_id"])))
                if a["artist_id"] != artist_id:
                    shared.append(a)
        except Exception:  # noqa: BLE001  (the song or album is gone)
            pass
    return {"ready": s["ready"], "building": s["building"], "error": s["error"],
            "features": features, "shared_albums": shared}


@router.post("/credits/rebuild", dependencies=[Depends(auth)])
def credits_rebuild():
    _start_credits(force=True)
    return {"started": True}


@router.get("/library/letters", dependencies=[Depends(auth)])
def library_letters(kind: str = "track"):
    """Where each starting letter begins in the sorted list: [{letter, count, offset}]. Used by the A-Z rail."""
    types = {"artist": 8, "album": 9, "track": 10}
    if kind not in types:
        raise HTTPException(400, "kind must be artist, album or track")
    def go():
        sec = plex.music()
        root = plex.server().query(f"/library/sections/{sec.key}/firstCharacter?type={types[kind]}")
        out, total = [], 0
        for d in root:
            n = int(d.attrib.get("size", 0))
            out.append({"letter": (d.attrib.get("title") or d.attrib.get("key") or "#").upper(), "count": n, "offset": total})
            total += n
        return out
    return _plex(lambda: plex.cached(("letters", kind), go, 3600))


@router.get("/library/artists/{artist_id}/albums", dependencies=[Depends(auth)])
def artist_albums(artist_id: str):
    albums = _plex(lambda: [plex.album_dict(a) for a in plex.server().fetchItem(int(artist_id)).albums()])
    return plex.in_release_order(albums)


@router.get("/library/albums/{album_id}/tracks", dependencies=[Depends(auth)])
def album_tracks(album_id: str):
    return _plex(lambda: [plex.track_dict(t) for t in plex.server().fetchItem(int(album_id)).tracks()])


@router.get("/library/tracks/{track_id}/stream", dependencies=[Depends(auth)])
def track_stream(track_id: str):
    return _plex(lambda: {"url": plex.stream_url(track_id)})


@router.get("/library/playlists", dependencies=[Depends(auth)])
def list_playlists():
    return _plex(plex.playlists)


@router.get("/library/playlists/{playlist_id}/tracks", dependencies=[Depends(auth)])
def playlist_tracks(playlist_id: str):
    return _plex(lambda: plex.playlist_tracks(playlist_id))


@router.get("/library/recent-albums", dependencies=[Depends(auth)])
def recent_albums():
    return _plex(plex.recent_albums)


@router.get("/library/search", dependencies=[Depends(auth)])
def library_search(q: str):
    return _plex(lambda: plex.search(q))
