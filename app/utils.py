# -*- coding: utf-8 -*-
"""Shared backend utilities: atomic file writes, thread-safe muted ranges store,
common regexes/constants, and reusable HTTP server/handler primitives.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .db import AppStateDB, resolve_db_path

logger = logging.getLogger("streamrecorderJS.utils")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MUTED_RANGES_FILE = PROJECT_ROOT / "media_muted_ranges.json"

# Shared filename parsing & sanitization regexes
FILENAME_REC_RE = re.compile(
    r"^(?P<prefix>.+?)_(?P<date>\d{8})_(?P<time>\d{6})(?:_part(?P<part>\d+))?(?:_\d+)?$",
    re.IGNORECASE,
)
FILENAME_VOD_RE = re.compile(
    r"^\[(?P<date>\d{4}-\d{2}-\d{2})\]\s*(?P<prefix>[a-zA-Z0-9_\-]+)\s*-\s*(?P<title>.+)$",
    re.IGNORECASE,
)
WINDOWS_FORBIDDEN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Shared HTTP/Twitch constants
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)
TWITCH_GQL_URL = "https://gql.twitch.tv/gql"
TWITCH_PUBLIC_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"


def atomic_write_text(path: str | Path, content: str, encoding: str = "utf-8") -> None:
    """Atomically write text to `path` via a same-directory temp file + os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(
    path: str | Path,
    data: Any,
    indent: int = 2,
    ensure_ascii: bool = False,
) -> None:
    """Atomically serialize `data` as JSON and replace `path`."""
    serialized = json.dumps(data, ensure_ascii=ensure_ascii, indent=indent)
    atomic_write_text(path, serialized, encoding="utf-8")


_MUTED_LOCKS_GUARD = threading.Lock()
_MUTED_LOCKS_BY_PATH: Dict[Path, threading.Lock] = {}


def _get_lock_for_path(path: Path) -> threading.Lock:
    resolved = path.resolve()
    with _MUTED_LOCKS_GUARD:
        lock = _MUTED_LOCKS_BY_PATH.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _MUTED_LOCKS_BY_PATH[resolved] = lock
        return lock


class MutedRangesStore:
    """Thread-safe SQLite-backed store for muted timestamp intervals shared across services.

    Instances targeting the same resolved legacy path / DB path share the exact
    same `threading.RLock` and SQLite WAL database so VOD downloads and media
    deletion/scans stay strongly consistent without stale in-memory caches.
    """

    def __init__(self, path: str | Path = DEFAULT_MUTED_RANGES_FILE, *, db_path: Optional[Path] = None) -> None:
        self._path = Path(path)
        self._db_path_override = Path(db_path).resolve() if db_path is not None else None
        self._lock = _get_lock_for_path(self._path)

    @property
    def path(self) -> Path:
        return self._path

    def _get_db(self) -> AppStateDB:
        db = AppStateDB(resolve_db_path(self._path, self._db_path_override))

        def _importer(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            now = time.time()
            for k, v in parsed.items():
                if isinstance(v, list):
                    conn.execute(
                        "INSERT OR REPLACE INTO media_muted_ranges(video_key, ranges_json, updated_at) VALUES (?, ?, ?)",
                        (str(k), json.dumps(v, ensure_ascii=False), now),
                    )

        def _verifier(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            expected = sum(1 for v in parsed.values() if isinstance(v, list))
            row = conn.execute("SELECT COUNT(*) AS cnt FROM media_muted_ranges").fetchone()
            if row is None or int(row["cnt"]) < expected:
                raise RuntimeError("MutedRangesStore SQLite migration integrity check failed")

        db.migrate_json_if_needed("muted_ranges", self._path, _importer, _verifier)
        return db

    def _read_unlocked(self) -> Dict[str, List[List[float]]]:
        try:
            db = self._get_db()
            with db.read() as conn:
                rows = conn.execute("SELECT video_key, ranges_json FROM media_muted_ranges").fetchall()
            cleaned: Dict[str, List[List[float]]] = {}
            for row in rows:
                try:
                    parsed = json.loads(row["ranges_json"])
                    if isinstance(parsed, list):
                        cleaned[str(row["video_key"])] = parsed
                except Exception:
                    pass
            return cleaned
        except Exception as exc:
            logger.warning("Failed to load muted ranges from SQLite (%s): %s", self._path, exc)
            return {}

    def load_all(self) -> Dict[str, List[List[float]]]:
        """Return a mapping of relative video keys to `[[start, end], ...]` intervals."""
        with self._lock:
            return self._read_unlocked()

    def save_ranges(self, video_key: str, ranges: List[List[float]]) -> None:
        """Persist `ranges` for `video_key` atomically. Logs errors instead of silencing."""
        if not video_key or not ranges:
            return
        with self._lock:
            try:
                db = self._get_db()
                now = time.time()
                with db.transaction() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO media_muted_ranges(video_key, ranges_json, updated_at) VALUES (?, ?, ?)",
                        (str(video_key), json.dumps(ranges, ensure_ascii=False), now),
                    )
            except Exception as exc:
                logger.warning("Failed to save muted ranges for %s: %s", video_key, exc)

    def delete_ranges(self, video_key: str) -> bool:
        """Remove `video_key` from the store if present. Returns True if removed."""
        if not video_key:
            return False
        with self._lock:
            try:
                db = self._get_db()
                with db.transaction() as conn:
                    cur = conn.execute(
                        "DELETE FROM media_muted_ranges WHERE video_key = ?",
                        (str(video_key),),
                    )
                    return cur.rowcount > 0
            except Exception as exc:
                logger.warning("Failed to delete muted ranges for %s: %s", video_key, exc)
                return False


muted_ranges_store = MutedRangesStore(DEFAULT_MUTED_RANGES_FILE)


__all__ = [
    "DEFAULT_MUTED_RANGES_FILE",
    "FILENAME_REC_RE",
    "FILENAME_VOD_RE",
    "MutedRangesStore",
    "TWITCH_GQL_URL",
    "TWITCH_PUBLIC_CLIENT_ID",
    "USER_AGENT",
    "WINDOWS_FORBIDDEN_RE",
    "atomic_write_json",
    "atomic_write_text",
    "muted_ranges_store",
]
