"""Tiny SQLite layer. One local database file in data/golden_era.db."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from . import config, readonly

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_conn_path: str | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, filename TEXT NOT NULL,
    width INTEGER, height INTEGER, source TEXT, license TEXT,
    permission INTEGER DEFAULT 0, prompt TEXT, label TEXT,
    created_at TEXT NOT NULL, meta TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS posts (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT, category TEXT,
    topic_id TEXT, news_id TEXT, group_id TEXT,
    composition TEXT NOT NULL, caption TEXT DEFAULT '', hashtags TEXT DEFAULT '',
    status TEXT DEFAULT 'draft', planned_date TEXT, posted_date TEXT,
    review TEXT DEFAULT '{}', source TEXT DEFAULT '{}',
    export_file TEXT, thumb_file TEXT, metrics TEXT DEFAULT '{}', note TEXT DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, version INTEGER DEFAULT 1,
    deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS news_items (
    id TEXT PRIMARY KEY, url TEXT NOT NULL, title TEXT NOT NULL, publisher TEXT,
    adapter TEXT, published_at TEXT, date_known INTEGER DEFAULT 1,
    retrieved_at TEXT NOT NULL, summary TEXT DEFAULT '', category TEXT,
    relevance REAL DEFAULT 0, last_suggested TEXT, used_count INTEGER DEFAULT 0,
    manual INTEGER DEFAULT 0, dismissed INTEGER DEFAULT 0, meta TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS news_refresh (
    id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, finished_at TEXT,
    ok INTEGER, details TEXT
);
CREATE TABLE IF NOT EXISTS topic_usage (
    topic_id TEXT PRIMARY KEY, last_suggested TEXT, suggested_count INTEGER DEFAULT 0,
    last_saved TEXT, saved_count INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, created_at TEXT, status TEXT,
    prompt_hash TEXT
);
CREATE TABLE IF NOT EXISTS replies (
    id TEXT PRIMARY KEY, title TEXT, body TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS testimonials (
    id TEXT PRIMARY KEY, quote TEXT NOT NULL, name TEXT DEFAULT '', context TEXT DEFAULT '',
    source TEXT DEFAULT 'in_person', rating REAL, consent INTEGER DEFAULT 0, consent_date TEXT,
    created_at TEXT, last_used TEXT, deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS team (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT DEFAULT '', languages TEXT DEFAULT '',
    brn TEXT DEFAULT '', photo_id TEXT, consent INTEGER DEFAULT 0, consent_date TEXT,
    created_at TEXT, last_used TEXT, deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS deals (
    id TEXT PRIMARY KEY, area TEXT NOT NULL, property_type TEXT DEFAULT '', month TEXT DEFAULT '',
    kind TEXT DEFAULT 'sold', consent INTEGER DEFAULT 0, consent_date TEXT,
    created_at TEXT, last_used TEXT, deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS enquiries (
    id TEXT PRIMARY KEY, created_at TEXT, post_id TEXT, channel TEXT, who TEXT, code TEXT DEFAULT '',
    note TEXT DEFAULT '', deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS listings (
    id TEXT PRIMARY KEY, purpose TEXT NOT NULL, area TEXT NOT NULL, property_type TEXT DEFAULT '',
    bedrooms TEXT DEFAULT '', size_sqft TEXT DEFAULT '', price TEXT DEFAULT '', permit TEXT DEFAULT '',
    permit_qr_id TEXT, photo_ids TEXT DEFAULT '[]', features TEXT DEFAULT '', status TEXT DEFAULT 'available',
    created_at TEXT, updated_at TEXT, deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS permits (
    id TEXT PRIMARY KEY, number TEXT NOT NULL, project TEXT NOT NULL, developer TEXT NOT NULL,
    starts TEXT NOT NULL, ends TEXT NOT NULL, promotion INTEGER DEFAULT 0, off_plan INTEGER DEFAULT 0,
    location TEXT DEFAULT '', project_no TEXT DEFAULT '', escrow_no TEXT DEFAULT '',
    qr_asset TEXT NOT NULL, doc_asset TEXT NOT NULL, files TEXT NOT NULL, payload_sha256 TEXT NOT NULL, site TEXT DEFAULT '',
    side INTEGER NOT NULL, modules INTEGER, sample INTEGER DEFAULT 0, covers TEXT DEFAULT '[]', answers TEXT DEFAULT '{}',
    created_at TEXT NOT NULL, withdrawn_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, created_at TEXT, label TEXT
);
"""

JSON_COLS = {"composition", "review", "source", "metrics", "meta", "details", "photo_ids", "covers", "files", "answers"}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _connect() -> sqlite3.Connection:
    global _conn, _conn_path
    path = str(config.DATA_DIR / "golden_era.db")
    if _conn is None or _conn_path != path:
        config.ensure_dirs()
        _conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=" + ("DELETE" if config.PHONE_MODE else "WAL"))
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.executescript(SCHEMA)
        if not any(r[1] == "answers" for r in _conn.execute("PRAGMA table_info(permits)")):      # a database (or backup) from before 23 Dec 2026
            _conn.execute("ALTER TABLE permits ADD COLUMN answers TEXT DEFAULT '{}'")
        _conn_path = path
    return _conn


def reset_connection() -> None:
    """Used by tests and restore to reopen against a new data dir."""
    global _conn, _conn_path
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        _conn_path = None


@contextmanager
def looking() -> Iterator[None]:
    """Command window only: inside, every query reads the existing database exactly as it is. Nothing is created, updated to a
    newer layout or written. FileNotFoundError when there is no database here."""
    global _conn, _conn_path
    path = config.DATA_DIR / "golden_era.db"
    with _lock, readonly.opened(path) as c:
        before = _conn, _conn_path
        _conn, _conn_path = c, str(path)
        try:
            yield
        finally:
            _conn, _conn_path = before


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    with _lock:
        c = _connect()
        c.execute("BEGIN")
        try:
            yield c
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise


def _decode(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_COLS & d.keys():
        v = d[k]
        if isinstance(v, str):
            if v == "":
                d[k] = {}
            elif v[:1] in "{[":
                try:
                    d[k] = json.loads(v)
                except json.JSONDecodeError:
                    pass  # keep the raw text rather than losing it
    return d


def query(sql: str, params: tuple | list = ()) -> list[dict]:
    with _lock:
        return [_decode(r) for r in _connect().execute(sql, params).fetchall()]


def one(sql: str, params: tuple | list = ()) -> dict | None:
    with _lock:
        return _decode(_connect().execute(sql, params).fetchone())


def execute(sql: str, params: tuple | list = ()) -> int:
    with _lock:
        cur = _connect().execute(sql, params)
        return cur.rowcount


def enc(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False)


def insert(table: str, row: dict) -> None:
    cols = list(row)
    vals = [enc(row[c]) if c in JSON_COLS and not isinstance(row[c], str) else row[c] for c in cols]
    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    execute(sql, vals)


def update(table: str, key: str, key_val: Any, fields: dict) -> None:
    if not fields:
        return
    cols = list(fields)
    vals = [enc(fields[c]) if c in JSON_COLS and not isinstance(fields[c], str) else fields[c] for c in cols]
    sql = f"UPDATE {table} SET {','.join(c + '=?' for c in cols)} WHERE {key}=?"
    execute(sql, vals + [key_val])


# ---- settings -------------------------------------------------------------

def get_settings() -> dict:
    out = dict(config.DEFAULT_SETTINGS)
    for r in query("SELECT key, value FROM settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except json.JSONDecodeError:
            pass
    return out


def set_settings(values: dict) -> dict:
    with tx() as c:
        for k, v in values.items():
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (k, enc(v)))
    return get_settings()
