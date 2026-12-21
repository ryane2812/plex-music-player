"""SQLite storage for play events, feedback, flags, outro points and settings."""
import json
import os
import sqlite3

DB_PATH = os.environ.get("DB_PATH", "/data/player.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT UNIQUE,            -- lets the app retry a sync without duplicates
    track_id TEXT NOT NULL,
    album_id TEXT,
    artist_id TEXT,
    started_at TEXT NOT NULL,
    listened_s REAL NOT NULL,
    length_s REAL NOT NULL,
    end_reason TEXT NOT NULL,         -- finished | skipped | error | interrupted
    context TEXT NOT NULL,            -- user_collection | generated_mix
    source TEXT NOT NULL,             -- phone | car
    grade TEXT                        -- finished | neutral | mild_negative | strong_negative
);
CREATE INDEX IF NOT EXISTS plays_track ON plays(track_id, started_at);
CREATE INDEX IF NOT EXISTS plays_album ON plays(album_id);
CREATE INDEX IF NOT EXISTS plays_artist ON plays(artist_id);
CREATE TABLE IF NOT EXISTS feedback (
    track_id TEXT PRIMARY KEY,
    really_like INTEGER NOT NULL DEFAULT 0,
    never_play INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seek_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    from_s REAL NOT NULL,
    to_s REAL NOT NULL,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS seek_track ON seek_events(track_id);
CREATE TABLE IF NOT EXISTS ytm_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    video_id TEXT,
    title TEXT, artist TEXT, album TEXT,
    source TEXT,                      -- the job it came from
    status TEXT NOT NULL,             -- downloaded | failed
    note TEXT
);
CREATE TABLE IF NOT EXISTS dup_ai (
    group_key TEXT PRIMARY KEY,       -- the duplicate group (its sorted track ids)
    verdict TEXT NOT NULL,            -- same | different
    keep_id TEXT,                     -- the copy the model suggests keeping (same recording only)
    sure TEXT, reason TEXT, checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clean_guess (
    group_key TEXT PRIMARY KEY,       -- the duplicate group (its sorted track ids)
    explicit_id TEXT,                 -- the copy that sounds explicit, NULL if Prex could not tell
    clean_id TEXT,
    how TEXT,                         -- what Prex heard, or why it could not tell
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS explicit_known (
    track_id TEXT PRIMARY KEY,
    explicit INTEGER,                 -- 1 explicit, 0 clean, NULL no mark in the file
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS flags (
    track_id TEXT PRIMARY KEY,
    flag TEXT NOT NULL,               -- removal | explicit | broken | attention
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outro_points (
    track_id TEXT PRIMARY KEY,
    outro_s REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS keep_artists (
    name TEXT PRIMARY KEY,            -- lowercase artist name the user says is real
    kept_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tag_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    track_id TEXT NOT NULL,
    path TEXT NOT NULL,
    before TEXT NOT NULL,             -- JSON of the original tags (for undo)
    after TEXT NOT NULL,              -- JSON of the tags that were written
    applied_at TEXT NOT NULL,
    undone_at TEXT
);
CREATE INDEX IF NOT EXISTS tag_changes_batch ON tag_changes(batch_id);
CREATE TABLE IF NOT EXISTS trashed_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    title TEXT,
    original_path TEXT NOT NULL,
    trash_path TEXT NOT NULL,
    deleted_at TEXT NOT NULL,
    restored_at TEXT,
    purged_at TEXT
);
CREATE TABLE IF NOT EXISTS mixes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    day TEXT NOT NULL,                -- local date the mix is for
    style TEXT NOT NULL,
    length INTEGER NOT NULL,
    source TEXT NOT NULL,             -- llm | fallback
    model TEXT,                       -- endpoint and model that made it
    note TEXT,
    tracks TEXT NOT NULL              -- JSON list of track dicts
);
CREATE TABLE IF NOT EXISTS day_playlists (
    title TEXT PRIMARY KEY, day TEXT NOT NULL, tracks TEXT NOT NULL   -- "saved for the day"; tracks is JSON
);
CREATE TABLE IF NOT EXISTS rename_batches (
    id TEXT PRIMARY KEY, scope TEXT, name TEXT, created_at TEXT NOT NULL, undone_at TEXT
);
CREATE TABLE IF NOT EXISTS rename_moves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    kind TEXT NOT NULL,               -- track or sidecar
    track_id TEXT,                    -- the Plex id before the rename
    cur_id TEXT,                      -- the Plex id the play history is attached to now
    title TEXT,
    old_path TEXT NOT NULL, new_path TEXT NOT NULL,
    old_plex_path TEXT, new_plex_path TEXT,
    album_title TEXT,
    undone_at TEXT,
    purged_at TEXT                    -- when the stale Plex entry for the old file was removed
);
CREATE TABLE IF NOT EXISTS credit_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,               -- 'song' or 'album'
    item_id TEXT NOT NULL,
    artist_id TEXT NOT NULL,          -- the artist it should (add) or should not (remove) appear under
    action TEXT NOT NULL,             -- 'add' or 'remove'
    created_at TEXT,
    UNIQUE(kind, item_id, artist_id)
);
CREATE TABLE IF NOT EXISTS check_tracks (
    track_id TEXT PRIMARY KEY, title TEXT, artist TEXT, album TEXT, number INTEGER, duration_ms INTEGER,
    bitrate INTEGER, codec TEXT, path TEXT, size INTEGER, artist_id TEXT, album_id TEXT, thumb TEXT
);
CREATE TABLE IF NOT EXISTS check_files (
    track_id TEXT PRIMARY KEY, size INTEGER, mtime REAL, ok INTEGER, error TEXT, checked_at TEXT
);
CREATE TABLE IF NOT EXISTS check_ignore (
    kind TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (kind, key)
);
CREATE TABLE IF NOT EXISTS art_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    track_id TEXT NOT NULL,
    title TEXT,
    path TEXT NOT NULL,
    backup TEXT,                      -- file holding the previous cover, NULL if there was none
    mime TEXT,
    album_id TEXT,
    prev_poster TEXT,                 -- Plex poster that was selected before
    applied_at TEXT NOT NULL,
    undone_at TEXT
);
CREATE TABLE IF NOT EXISTS audio_splits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT,
    title TEXT,
    path TEXT,            -- where the original was
    trash_path TEXT,      -- where the untouched original waits
    new_files TEXT,       -- JSON list of the files made from it
    created_at TEXT,
    undone_at TEXT
);
CREATE TABLE IF NOT EXISTS audio_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    title TEXT,
    path TEXT NOT NULL,
    trash_path TEXT NOT NULL,         -- the untouched original
    keep TEXT NOT NULL,               -- JSON list of [start, end] kept
    old_duration REAL,
    new_duration REAL,
    created_at TEXT NOT NULL,
    undone_at TEXT
);
CREATE TABLE IF NOT EXISTS plex_history (
    track_id TEXT PRIMARY KEY,        -- imported from Plex, kept apart from Prex's own plays
    album_id TEXT,
    artist_id TEXT,
    plays INTEGER NOT NULL,
    rating REAL,                      -- Plex stars on a 0-10 scale
    last_viewed TEXT,
    imported_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS plex_history_album ON plex_history(album_id);
CREATE INDEX IF NOT EXISTS plex_history_artist ON plex_history(artist_id);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ytm_artist (
    name_norm TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    browse_id TEXT,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ytm_compare (
    artist_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    browse_id TEXT,
    checked_at TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS merge_dismissed (
    pair TEXT PRIMARY KEY,            -- two artist names (normalised, sorted) the user said are not the same
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS merge_hints (
    pair TEXT PRIMARY KEY,            -- the local model's view on two similar artist names (a suggestion only)
    same INTEGER NOT NULL,
    reason TEXT,
    model TEXT,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artist_merges (
    id TEXT PRIMARY KEY,
    main_id TEXT, main_name TEXT NOT NULL,
    folds TEXT NOT NULL,              -- JSON [{id, name}] of the artists folded in
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,             -- running | done | failed
    songs INTEGER, tag_fixes INTEGER,
    batches TEXT NOT NULL,            -- JSON [{tag_batch, rename_batch, songs}] in the order they ran
    trashed TEXT,                     -- JSON track ids sent to the cleanup trash by duplicate choices
    errors TEXT,                      -- JSON [{track_id, error}]
    undone_at TEXT
);
CREATE TABLE IF NOT EXISTS ytm_new (
    browse_id TEXT PRIMARY KEY,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    year INTEGER,
    kind TEXT NOT NULL,
    thumb TEXT,
    found_at TEXT NOT NULL,
    dismissed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ytm_seen (
    browse_id TEXT PRIMARY KEY,       -- every release Prex has seen on a library artist's YouTube Music page
    artist_norm TEXT NOT NULL,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    year INTEGER,
    kind TEXT NOT NULL,               -- album | single (YouTube's two sections)
    type TEXT,                        -- YouTube's own label when it gives one: Album, EP, Single
    thumb TEXT,
    first_seen TEXT NOT NULL,
    baseline INTEGER NOT NULL,        -- 1 = already there on the artist's first check (never shown as new)
    dismissed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ytm_seen_new ON ytm_seen(baseline, dismissed);
CREATE TABLE IF NOT EXISTS ytm_scanned (
    name_norm TEXT PRIMARY KEY,       -- library artists whose releases have been checked at least once
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ytm_watch_off (
    name_norm TEXT PRIMARY KEY,       -- artists the user does not want checked for new releases
    name TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS song_moods (
    track_id TEXT NOT NULL,
    mood TEXT NOT NULL,
    source TEXT NOT NULL,             -- plex | model | user
    updated_at TEXT NOT NULL,
    PRIMARY KEY (track_id, mood)
);
CREATE INDEX IF NOT EXISTS song_moods_mood ON song_moods(mood);
CREATE TABLE IF NOT EXISTS song_mood_meta (
    track_id TEXT PRIMARY KEY,        -- one row per song the model (or you) has tagged
    energy TEXT,                      -- low | mid | high
    model_at TEXT,
    user_at TEXT                      -- set once you correct it; the model never touches it again
);
CREATE TABLE IF NOT EXISTS ai_radios (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    state TEXT NOT NULL,              -- JSON: recipe, shares, buckets, notes
    created_at TEXT NOT NULL
);
"""


_ready = set()   # database files whose tables were already checked by this process


def connect() -> sqlite3.Connection:
    """Open the database. The tables are checked once per file, not on every request (that ran ~40 statements
    and a write each time, which slowed every page and blocked behind background jobs)."""
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    fresh = DB_PATH == ":memory:" or DB_PATH not in _ready or not os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    if fresh:
        conn.executescript(SCHEMA)
        for sql in ("ALTER TABLE rename_moves ADD COLUMN purged_at TEXT",
                    "ALTER TABLE ytm_new ADD COLUMN type TEXT"):
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass  # already there
        _ready.add(DB_PATH)
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )
    conn.commit()


def delete_setting(conn, key):
    conn.execute("DELETE FROM settings WHERE key=?", (key,))
    conn.commit()
