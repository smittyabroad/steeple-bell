from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import Config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS passkeys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credential_id TEXT NOT NULL UNIQUE,
    public_key BLOB NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL DEFAULT 'Passkey',
    transports TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webauthn_challenges (
    id TEXT PRIMARY KEY,
    challenge TEXT NOT NULL,
    user_id INTEGER,
    kind TEXT NOT NULL CHECK (kind IN ('register', 'authenticate')),
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('audio', 'midi', 'soundfont')),
    category TEXT NOT NULL DEFAULT 'Other',
    duration_sec REAL NOT NULL DEFAULT 0.0,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    play_mode TEXT NOT NULL DEFAULT 'sequential' CHECK (play_mode IN ('sequential', 'rotate_one', 'shuffle_one', 'shuffle_all')),
    play_count INTEGER NOT NULL DEFAULT 1,
    lead_in_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
    lead_in_gap_sec REAL NOT NULL DEFAULT 2.0,
    rotation_index INTEGER NOT NULL DEFAULT 0,
    last_played_media_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    media_id INTEGER NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    gap_sec REAL NOT NULL DEFAULT 1.0
);

CREATE TABLE IF NOT EXISTS liturgical_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_silent INTEGER NOT NULL DEFAULT 0,
    default_volume INTEGER NOT NULL DEFAULT 80
);

CREATE TABLE IF NOT EXISTS clock_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 1,
    active_start TEXT NOT NULL DEFAULT '08:00',
    active_end TEXT NOT NULL DEFAULT '20:00',
    quarter_enabled INTEGER NOT NULL DEFAULT 1,
    q1_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
    q2_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
    q3_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
    q4_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
    hourly_enabled INTEGER NOT NULL DEFAULT 1,
    strike_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
    strike_interval_sec REAL NOT NULL DEFAULT 2.5,
    clock_volume INTEGER NOT NULL DEFAULT 80
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    days_of_week TEXT NOT NULL DEFAULT '0,1,2,3,4,5,6',
    time_hhmm TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('media', 'playlist')),
    target_id INTEGER NOT NULL,
    profile_slug TEXT NOT NULL DEFAULT 'all',
    volume INTEGER NOT NULL DEFAULT 80,
    priority INTEGER NOT NULL DEFAULT 60,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedule_season_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    profile_slug TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('media', 'playlist')),
    target_id INTEGER NOT NULL,
    volume INTEGER,
    UNIQUE(schedule_id, profile_slug)
);

CREATE TABLE IF NOT EXISTS calendar_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    date_mmdd_or_iso TEXT NOT NULL,
    is_annual INTEGER NOT NULL DEFAULT 0,
    override_type TEXT NOT NULL CHECK (override_type IN ('profile', 'event', 'mute')),
    profile_slug TEXT,
    time_hhmm TEXT,
    target_type TEXT CHECK (target_type IN ('media', 'playlist') OR target_type IS NULL),
    target_id INTEGER,
    volume INTEGER NOT NULL DEFAULT 80,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mute_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_recurring INTEGER NOT NULL DEFAULT 1,
    days_of_week TEXT NOT NULL DEFAULT '0,1,2,3,4,5,6',
    start_time TEXT,
    end_time TEXT,
    start_datetime TEXT,
    end_datetime TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quick_rings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'bell',
    target_type TEXT NOT NULL CHECK (target_type IN ('media', 'playlist', 'toll')),
    target_id INTEGER NOT NULL,
    toll_count INTEGER NOT NULL DEFAULT 1,
    toll_interval_sec REAL NOT NULL DEFAULT 3.0,
    volume INTEGER NOT NULL DEFAULT 85,
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
"""

DEFAULT_PROFILES = [
    ("ordinary", "Season after Pentecost (Ordinary)", "Standard chimes and hymns during Ordinary Time", 0, 80),
    ("advent", "Advent", "Contemplative Advent / Nativity Fast seasonal profile", 0, 75),
    ("christmas", "Christmas", "Festive Christmas / Nativity season", 0, 90),
    ("epiphany", "Epiphany", "Season of Epiphany / Theophany", 0, 80),
    ("lent", "Lent", "Subdued Lenten / Great Lent bell profile", 0, 70),
    ("good_friday", "Good Friday (Silent)", "Tower bells silenced for Good / Great Friday", 1, 0),
    ("easter", "Easter", "Joyful Eastertide / Pascha peals and hymns", 0, 90),
    ("pentecost", "Pentecost", "Whitsunday / Day of Pentecost festival profile", 0, 90),
]

DEFAULT_SETTINGS = {
    "master_volume": "80",
    "master_mute": "false",
    "mute_until": "",
    "audio_device": "auto",
    "fiio_vid": "2972",
    "preroll_ms": "750",
    "tail_ms": "500",
    "keepalive_enabled": "false",
    "default_soundfont_id": "",
    "timezone": "local",
    "liturgical_tradition": "episcopal",
    "midi_bell_remap": "true",
}


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(config: Config) -> Database:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.media_dir.mkdir(parents=True, exist_ok=True)
    config.builtin_dir.mkdir(parents=True, exist_ok=True)

    db = Database(config.db_path)
    with db.session() as conn:
        conn.executescript(SCHEMA_SQL)

        # Idempotent migrations for existing databases
        pl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()}
        if "play_mode" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN play_mode TEXT NOT NULL DEFAULT 'sequential'")
        if "play_count" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN play_count INTEGER NOT NULL DEFAULT 1")
        if "lead_in_media_id" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN lead_in_media_id INTEGER")
        if "lead_in_gap_sec" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN lead_in_gap_sec REAL NOT NULL DEFAULT 2.0")
        if "rotation_index" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN rotation_index INTEGER NOT NULL DEFAULT 0")
        if "last_played_media_id" not in pl_cols:
            conn.execute("ALTER TABLE playlists ADD COLUMN last_played_media_id INTEGER")

        for slug, name, desc, is_silent, default_vol in DEFAULT_PROFILES:
            conn.execute(
                """
                INSERT OR IGNORE INTO liturgical_profiles (slug, name, description, is_silent, default_volume)
                VALUES (?, ?, ?, ?, ?)
                """,
                (slug, name, desc, is_silent, default_vol),
            )

        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('fiio_vid', ?)",
            (config.fiio_vid,),
        )

        conn.execute("INSERT OR IGNORE INTO clock_config (id) VALUES (1)")
    return db


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_all_settings(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {row["key"]: row["value"] for row in rows}
