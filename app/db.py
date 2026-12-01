# -*- coding: utf-8 -*-
"""Unified SQLite (WAL) persistence engine and legacy JSON auto-migration."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional

logger = logging.getLogger("streamrecorderJS.db")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "app_state.db"
LEGACY_BACKUP_DIR_NAME = ".legacy_json_backup"

_DB_LOCKS_GUARD = threading.Lock()
_DB_LOCKS_BY_PATH: Dict[Path, threading.RLock] = {}
_SCHEMA_INIT_DONE: set[Path] = set()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_config (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist_items (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    platform TEXT NOT NULL,
    channel TEXT NOT NULL,
    folder_id TEXT NOT NULL,
    memo TEXT NOT NULL,
    thumbnail TEXT NOT NULL,
    is_local INTEGER NOT NULL,
    is_playlist INTEGER NOT NULL,
    sort_order INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist_folders (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT NOT NULL,
    sort_idx INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist_streamers (
    name TEXT PRIMARY KEY,
    sort_idx INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS watchlist_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_progress (
    video_id TEXT PRIMARY KEY,
    position REAL NOT NULL,
    duration REAL,
    updated_at REAL NOT NULL,
    extra_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS media_prefs (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_muted_ranges (
    video_key TEXT PRIMARY KEY,
    ranges_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vod_jobs (
    id TEXT PRIMARY KEY,
    sort_idx INTEGER NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS patreon_jobs (
    id TEXT PRIMARY KEY,
    sort_idx INTEGER NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS patreon_creators (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    folder TEXT NOT NULL,
    video_count INTEGER NOT NULL,
    last_title TEXT NOT NULL,
    last_downloaded_at REAL NOT NULL
);
"""


def get_db_lock(db_path: Path) -> threading.RLock:
    """Return the shared re-entrant lock for a resolved SQLite database path."""
    resolved = Path(db_path).resolve()
    with _DB_LOCKS_GUARD:
        lock = _DB_LOCKS_BY_PATH.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _DB_LOCKS_BY_PATH[resolved] = lock
        return lock


def resolve_db_path(legacy_path: str | Path, db_path: Optional[str | Path] = None) -> Path:
    """Resolve the SQLite DB path from an explicit `db_path` or a legacy JSON path's parent."""
    if db_path is not None:
        return Path(db_path).resolve()
    return Path(legacy_path).resolve().parent / "app_state.db"


class AppStateDB:
    """Thread-safe SQLite (WAL) store using short-lived per-operation connections.

    Short-lived connections avoid holding open Windows file handles on standalone
    stores in tests while preserving full ACID WAL durability and cross-instance
    visibility.
    """

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self._path = Path(db_path).resolve()
        self._lock = get_db_lock(self._path)
        self._ensure_schema()

    @property
    def db_path(self) -> Path:
        return self._path

    def _open_conn(self, *, wal: bool = True) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._path), timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _ensure_schema(self) -> None:
        with self._lock:
            if self._path in _SCHEMA_INIT_DONE and self._path.exists():
                return
            conn = self._open_conn(wal=True)
            try:
                conn.executescript(SCHEMA_SQL)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_meta(key, value) VALUES ('schema_version', '1')"
                )
                conn.commit()
                _SCHEMA_INIT_DONE.add(self._path)
            finally:
                conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Acquire the path lock and yield an open connection inside a transaction."""
        with self._lock:
            self._ensure_schema()
            conn = self._open_conn(wal=False)
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """Acquire the path lock and yield a read-only connection snapshot."""
        with self._lock:
            self._ensure_schema()
            conn = self._open_conn(wal=False)
            try:
                yield conn
            finally:
                conn.close()

    def migrate_json_if_needed(
        self,
        domain: str,
        json_path: str | Path,
        importer_fn: Callable[[sqlite3.Connection, Any], None],
        verifier_fn: Optional[Callable[[sqlite3.Connection, Any], None]] = None,
    ) -> bool:
        """Migrate a legacy JSON file once into SQLite, verify, and move it to `.legacy_json_backup/`.

        Returns True if migration ran during this call, False otherwise.
        """
        src = Path(json_path)
        meta_key = f"migrated_{domain}"
        with self._lock:
            if not src.is_file():
                return False
            self._ensure_schema()

            conn = self._open_conn(wal=False)
            try:
                row = conn.execute(
                    "SELECT value FROM schema_meta WHERE key = ?",
                    (meta_key,),
                ).fetchone()
                if row is not None:
                    return False
            finally:
                conn.close()

            try:
                raw_text = src.read_text(encoding="utf-8")
                parsed = json.loads(raw_text)
            except Exception as exc:
                logger.warning("Failed to parse legacy JSON %s for %s migration: %s", src, domain, exc)
                return False

            with self.transaction() as tx_conn:
                importer_fn(tx_conn, parsed)
                if verifier_fn is not None:
                    verifier_fn(tx_conn, parsed)
                ts_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                tx_conn.execute(
                    "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)",
                    (meta_key, ts_iso),
                )

            backup_dir = src.parent / LEGACY_BACKUP_DIR_NAME
            backup_dir.mkdir(parents=True, exist_ok=True)
            dest = backup_dir / src.name
            if dest.exists():
                stem = src.stem
                suffix = src.suffix
                dest = backup_dir / f"{stem}_{int(time.time())}{suffix}"
            try:
                shutil.move(str(src), str(dest))
            except Exception as exc:
                logger.warning("Migrated %s to SQLite but could not move %s to backup: %s", domain, src, exc)
            return True
