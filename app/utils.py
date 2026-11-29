# -*- coding: utf-8 -*-
"""Shared backend utilities: atomic file writes, thread-safe muted ranges store,
common regexes/constants, and reusable HTTP server/handler primitives.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import sys
import tempfile
import threading
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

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
    """Thread-safe store for `media_muted_ranges.json` shared across services.

    Instances targeting the same resolved file path automatically share the exact
    same `threading.Lock` via an internal per-path registry so VOD downloads and
    media deletion/scans never race.
    """

    def __init__(self, path: str | Path = DEFAULT_MUTED_RANGES_FILE) -> None:
        self._path = Path(path)
        self._lock = _get_lock_for_path(self._path)

    @property
    def path(self) -> Path:
        return self._path

    def _read_unlocked(self) -> Dict[str, List[List[float]]]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to load muted ranges from %s: %s", self._path, exc)
            return {}
        if not isinstance(raw, dict):
            logger.warning("Ignoring non-dict muted ranges file %s", self._path)
            return {}
        cleaned: Dict[str, List[List[float]]] = {}
        for k, v in raw.items():
            if isinstance(v, list):
                cleaned[str(k)] = v
        return cleaned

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
                data = self._read_unlocked()
                data[video_key] = ranges
                atomic_write_json(self._path, data, indent=2)
            except Exception as exc:
                logger.warning("Failed to save muted ranges for %s to %s: %s", video_key, self._path, exc)

    def delete_ranges(self, video_key: str) -> bool:
        """Remove `video_key` from the store if present. Returns True if removed."""
        if not video_key:
            return False
        with self._lock:
            if not self._path.exists():
                return False
            try:
                data = self._read_unlocked()
                if video_key not in data:
                    return False
                data.pop(video_key, None)
                atomic_write_json(self._path, data, indent=2)
                return True
            except Exception as exc:
                logger.warning("Failed to delete muted ranges for %s from %s: %s", video_key, self._path, exc)
                return False


muted_ranges_store = MutedRangesStore(DEFAULT_MUTED_RANGES_FILE)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer preserving single-instance bind semantics on Windows."""

    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True


class JsonStaticHandlerMixin:
    """Shared JSON, byte-response, and static file helpers for HTTP request handlers."""

    static_root: Optional[Path] = None
    static_cache_control: str = "no-cache"
    default_json_headers: Dict[str, str] = {"Cache-Control": "no-store"}

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: Optional[Dict[str, str]] = None,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if not head_only and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.close_connection = True

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: Optional[Dict[str, str]] = None,
        head_only: bool = False,
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = dict(self.default_json_headers)
        if extra_headers:
            headers.update(extra_headers)
        self._send_bytes(
            status,
            raw,
            "application/json; charset=utf-8",
            headers,
            head_only=head_only,
        )

    def _read_json(self, max_bytes: int = 2 * 1024 * 1024) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > max_bytes:
            raise ValueError("요청 본문이 너무 큽니다.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON 객체 형식이 필요합니다.")
        return data

    def _serve_static(
        self,
        rel_path: str,
        *,
        static_root: Optional[Path] = None,
        cache_control: Optional[str] = None,
        head_only: bool = False,
    ) -> None:
        base_dir = Path(static_root) if static_root is not None else self.static_root
        if base_dir is None:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Static root not configured"}, head_only=head_only)
            return
        clean = rel_path.lstrip("/") or "index.html"
        root = base_dir.resolve()
        target = (root / clean).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "접근할 수 없는 경로입니다."}, head_only=head_only)
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "파일을 찾을 수 없습니다."}, head_only=head_only)
            return
        ext = target.suffix.lower()
        mime_map = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }
        ctype = mime_map.get(ext) or (mimetypes.guess_type(str(target))[0] or "application/octet-stream")
        cc = cache_control if cache_control is not None else self.static_cache_control
        self._send_bytes(
            HTTPStatus.OK,
            target.read_bytes(),
            ctype,
            {"Cache-Control": cc},
            head_only=head_only,
        )


__all__ = [
    "DEFAULT_MUTED_RANGES_FILE",
    "FILENAME_REC_RE",
    "FILENAME_VOD_RE",
    "JsonStaticHandlerMixin",
    "MutedRangesStore",
    "ReusableThreadingHTTPServer",
    "TWITCH_GQL_URL",
    "TWITCH_PUBLIC_CLIENT_ID",
    "USER_AGENT",
    "WINDOWS_FORBIDDEN_RE",
    "atomic_write_json",
    "atomic_write_text",
    "muted_ranges_store",
]
