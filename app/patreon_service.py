# -*- coding: utf-8 -*-
"""Patreon Video-Only Downloader Service (One-Click Browser Login + yt-dlp Queue)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from .config import (
    CREATE_NO_WINDOW,
    PROJECT_ROOT,
    ConfigStore,
    find_ffmpeg_exe,
    find_yt_dlp_exe,
    get_disk_space_info,
)
from .db import AppStateDB, resolve_db_path
from .events import EventBus
from .patreon_auth import (
    BROWSER_CANDIDATES as BROWSER_CANDIDATES,
    DEFAULT_AUTH_MESSAGE,
    _find_free_local_port,
    build_browser_login_command,
    cdp_fetch_cookies,
    clear_chromium_cache as clear_chromium_cache,
    discover_cdp_ws_url,
    extract_manual_session_id,
    find_chromium_browser_exe,
    load_auth_meta,
    parse_netscape_cookies_to_dict,
    save_auth_meta,
    validate_patreon_cookies,
    write_netscape_cookies,
    write_raw_netscape_cookies_text,
)
from .utils import WINDOWS_FORBIDDEN_RE

logger = logging.getLogger("streamrecorderJS.patreon")

MAX_FINISHED_JOBS = 100
FINISHED_STATUSES = frozenset(("completed", "failed", "cancelled"))

PATREON_SYSTEM_SEGMENTS = {
    "",
    "login",
    "signup",
    "logout",
    "home",
    "settings",
    "pricing",
    "checkout",
    "notifications",
    "messages",
    "search",
    "explore",
    "about",
    "policy",
    "legal",
    "oauth2",
    "api",
}

ITEM_PROGRESS_RE = re.compile(r"\[download\]\s+Downloading\s+item\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)
PCT_PROGRESS_RE = re.compile(
    r"\[download\]\s+(\d+(?:\.\d+)?)%\s+of\s+~?\s*([0-9.]+[A-Za-z]+)(?:\s+at\s+([0-9.]+[A-Za-z]+/s))?",
    re.IGNORECASE,
)
DEST_RE = re.compile(r"\[download\]\s+Destination:\s+(.+)$")
ALREADY_ARCHIVE_RE = re.compile(r"has already been recorded in the archive", re.IGNORECASE)
ALREADY_DOWNLOADED_RE = re.compile(r"has already been downloaded", re.IGNORECASE)
MERGER_RE = re.compile(r'\[Merger\]\s+Merging formats into\s+"(.+)"', re.IGNORECASE)
SAVED_MARKER_PREFIX = "PATREON_SAVED_FILE::"


def _sanitize_path_component(raw: str, max_len: int, default: str = "") -> str:
    """Sanitize a single folder or file stem component for Windows paths."""
    cleaned = WINDOWS_FORBIDDEN_RE.sub("_", (raw or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:max_len] or default


def _sanitize_folder_name(name: str) -> str:
    return _sanitize_path_component(name, 80, default="patreon")


def _sanitize_filename_stem(raw: str, max_len: int = 100) -> str:
    return _sanitize_path_component(raw, max_len, default="")


def _escape_ytdlp_template(text: str) -> str:
    """Escape literal '%' so yt-dlp output templates do not interpret user text."""
    return (text or "").replace("%", "%%")


def _validate_http_url(raw: str, *, field_name: str) -> str:
    """Validate that a string is a clean HTTP(S) URL without control characters."""
    val = (raw or "").strip()
    if not val:
        raise ValueError(f"{field_name}을(를) 입력해 주세요.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in val):
        raise ValueError(f"유효하지 않은 {field_name}입니다.")
    try:
        parsed = urllib.parse.urlparse(val)
    except Exception as exc:
        raise ValueError(f"유효하지 않은 {field_name}입니다.") from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"{field_name}은(는) http 또는 https 주소여야 합니다.")
    return val


def _kill_process_tree(proc: Optional[subprocess.Popen]) -> None:
    if not proc:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


YOUTUBE_HOSTS = frozenset(
    ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be")
)
_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,}$")


def _parse_youtube_url(parsed: urllib.parse.ParseResult, host: str) -> Optional[Dict[str, str]]:
    segments = [urllib.parse.unquote(seg) for seg in parsed.path.split("/") if seg]
    qs = urllib.parse.parse_qs(parsed.query)

    def video(vid: str) -> Optional[Dict[str, str]]:
        vid = (vid or "").strip()
        if not _YT_ID_RE.match(vid):
            return None
        return {
            "url": f"https://www.youtube.com/watch?v={vid}",
            "kind": "video",
            "creator_hint": "",
            "display_label": f"YouTube ({vid})",
            "source": "youtube",
        }

    if host.endswith("youtu.be"):
        return video(segments[0]) if segments else None
    if not segments:
        return None
    first = segments[0].lower()
    if first == "watch":
        return video((qs.get("v") or [""])[0])
    if first in ("shorts", "live", "embed") and len(segments) >= 2:
        return video(segments[1])
    if first == "playlist":
        lid = (qs.get("list") or [""])[0].strip()
        if not lid:
            return None
        return {
            "url": f"https://www.youtube.com/playlist?list={lid}",
            "kind": "playlist",
            "creator_hint": "",
            "display_label": f"재생목록 ({lid})",
            "source": "youtube",
        }
    name = ""
    if first.startswith("@"):
        name = segments[0]
    elif first in ("channel", "c", "user") and len(segments) >= 2:
        name = segments[1]
    if not name:
        return None
    return {
        "url": f"https://www.youtube.com{parsed.path}",
        "kind": "channel",
        "creator_hint": name,
        "display_label": name,
        "source": "youtube",
    }


def parse_patreon_urls(raw_text: str) -> Tuple[List[Dict[str, str]], List[str]]:
    """Parse single or multiline Patreon post / creator URLs.

    Returns (valid_entries, invalid_lines). Invalid lines never block valid entries.
    """
    valid: List[Dict[str, str]] = []
    invalid: List[str] = []
    seen: set[str] = set()

    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Support pasting raw URL without scheme
        candidate = line
        if re.match(r"^(?:(?:www|m|music)\.)?(?:patreon\.com|youtube\.com)/|^youtu\.be/", candidate, re.IGNORECASE):
            candidate = "https://" + candidate

        try:
            parsed = urllib.parse.urlparse(candidate)
        except Exception:
            invalid.append(line)
            continue

        host = (parsed.hostname or "").lower()
        if parsed.scheme in ("http", "https") and host in YOUTUBE_HOSTS:
            yt = _parse_youtube_url(parsed, host)
            if yt is None:
                invalid.append(line)
                continue
            key = yt["url"].rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            valid.append(yt)
            continue
        if parsed.scheme not in ("http", "https") or host not in ("patreon.com", "www.patreon.com", "m.patreon.com"):
            invalid.append(line)
            continue

        segments = [seg for seg in parsed.path.split("/") if seg]
        if not segments:
            invalid.append(line)
            continue

        first = segments[0].lower()
        if first in PATREON_SYSTEM_SEGMENTS:
            invalid.append(line)
            continue

        kind = "creator"
        creator_hint = ""
        display_label = ""

        if first == "posts" and len(segments) >= 2:
            kind = "post"
            slug = urllib.parse.unquote(segments[1])
            display_label = slug
            creator_hint = ""
        elif first in ("c", "cw") and len(segments) >= 2:
            kind = "creator"
            creator_hint = urllib.parse.unquote(segments[1])
            display_label = creator_hint
        elif first == "user":
            qs = urllib.parse.parse_qs(parsed.query)
            uid = (qs.get("u") or [""])[0].strip()
            if not uid:
                invalid.append(line)
                continue
            kind = "creator"
            creator_hint = f"user_{uid}"
            display_label = f"크리에이터 (u={uid})"
        elif first == "collection" and len(segments) >= 2:
            kind = "creator"
            creator_hint = f"collection_{segments[1]}"
            display_label = f"컬렉션 #{segments[1]}"
        else:
            kind = "creator"
            creator_hint = urllib.parse.unquote(segments[0])
            display_label = creator_hint

        norm_url = f"https://www.patreon.com{parsed.path}"
        if parsed.query:
            norm_url += f"?{parsed.query}"
        norm_key = norm_url.rstrip("/").lower()
        if norm_key in seen:
            continue
        seen.add(norm_key)

        valid.append(
            {
                "url": norm_url,
                "kind": kind,
                "creator_hint": creator_hint,
                "display_label": display_label or norm_url,
                "source": "patreon",
            }
        )

    return valid, invalid


def classify_yt_dlp_error(log_text: str, source: str = "patreon") -> Tuple[str, str]:
    """Classify yt-dlp error output into (error_code, user_friendly_korean_message)."""
    low = (log_text or "").lower()

    if any(
        k in low
        for k in (
            "http error 401",
            "unauthorized",
            "sign in",
            "log in",
            "login required",
            "session_id",
            "not logged in",
            "cookies are needed",
            "authentication",
        )
    ):
        if source == "youtube":
            return ("auth_required", "YouTube 인증이 필요하거나 연령/멤버십 제한 영상입니다.")
        if source == "patreaction":
            return ("auth_required", "스트림 인증에 실패했습니다. Patreaction 페이지에서 영상을 다시 로드한 뒤 시도해 주세요.")
        return (
            "auth_required",
            "인증이 필요하거나 세션이 만료되었습니다. 상단의 'Patreon 로그인' 버튼으로 다시 인증해 주세요.",
        )

    if any(
        k in low
        for k in (
            "http error 403",
            "for patrons only",
            "only available to",
            "higher tier",
            "unlock this post",
            "pledge",
            "forbidden",
            "access denied",
            "this post is locked",
            "patron-only",
        )
    ):
        if source == "patreaction":
            return (
                "access_denied",
                "스트림 접근이 거부되었습니다 (403). Referer 또는 만료된 영상 토큰을 확인해 주세요.",
            )
        return (
            "access_denied",
            "접근 권한 없음 (구독 티어가 부족하거나 비공개/잠금 게시물입니다).",
        )

    if any(k in low for k in ("http error 404", "not found", "does not exist")):
        if source == "youtube":
            return ("not_found", "영상을 찾을 수 없습니다 (404).")
        if source == "patreaction":
            return ("not_found", "영상 스트림을 찾을 수 없습니다 (404). 임시 스트림 주소가 만료되었을 수 있습니다.")
        return (
            "not_found",
            "게시물 또는 크리에이터 페이지를 찾을 수 없습니다 (404).",
        )

    if any(
        k in low
        for k in (
            "no video formats found",
            "unsupported url",
            "no media",
            "did not match filter",
        )
    ):
        return (
            "no_video",
            "이 링크에 다운로드 가능한 영상이 없거나 외부 임베드 옵션이 꺼져 있습니다.",
        )

    if any(k in low for k in ("no space left", "errno 28")):
        return ("disk_full", "디스크 저장 공간이 부족하여 다운로드가 중단되었습니다.")

    # Extract last ERROR: line if present
    for line in reversed((log_text or "").splitlines()):
        s = line.strip()
        if s.startswith("ERROR:"):
            return ("download_failed", s[:220])

    return ("download_failed", "다운로드 중 오류가 발생했습니다. 인증 상태와 링크를 확인해 주세요.")


@dataclass
class PatreonJob:
    id: str
    url: str
    kind: str  # "post" | "creator" | "video" | "playlist" | "channel" | "stream" | "invalid"
    title: str
    creator_name: str = ""
    creator_folder: str = ""
    status: str = "queued"  # "queued" | "preparing" | "downloading" | "muxing" | "completed" | "failed" | "cancelled"
    phase_message: str = "대기 중 (순차 대기열)"
    progress: float = 0.0
    current_item_index: int = 0
    total_items: int = 0
    current_item_title: str = ""
    downloaded_count: int = 0
    skipped_count: int = 0
    speed_text: str = ""
    size_text: str = ""
    skip_duplicates: bool = True
    include_embeds: bool = True
    output_path: Optional[str] = None
    output_dir: Optional[str] = None
    disk_warning: Optional[str] = None
    error_code: Optional[str] = None
    error: Optional[str] = None
    created_at: float = 0.0
    updated_at: float = 0.0
    source: str = "patreon"  # "patreon" | "youtube" | "patreaction"
    referer: str = ""
    page_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class PatreonDownloadService:
    """Independent Patreon video-only downloader with 1-click browser login & yt-dlp queue."""

    def __init__(
        self,
        config_store: ConfigStore,
        event_bus: EventBus,
        *,
        on_library_changed: Optional[Callable[[], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        state_base_dir: Optional[Path] = None,
        start_worker: bool = True,
        db_path: Optional[Path] = None,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_library_changed = on_library_changed
        self._on_log = on_log

        base = Path(state_base_dir) if state_base_dir else PROJECT_ROOT
        self._state_path = base / "patreon_queue_state.json"
        self._db = AppStateDB(resolve_db_path(self._state_path, db_path))
        self._archive_path = base / ".patreon_archive.txt"
        self._cookies_path = base / ".patreon_cookies.txt"
        self._auth_meta_path = base / ".patreon_auth_meta.json"
        self._browser_profile_dir = base / ".patreon_browser_profile"

        self._lock = threading.Lock()
        self._jobs: List[PatreonJob] = []
        self._recent_creators: Dict[str, Dict[str, Any]] = {}
        self._active_proc: Optional[subprocess.Popen] = None
        self._active_job_id: Optional[str] = None
        self._active_cancel_event: Optional[threading.Event] = None
        self._cancelled_ids: set[str] = set()
        self._shutdown_flag = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        # Auth state
        self._auth_lock = threading.Lock()
        self._login_proc: Optional[subprocess.Popen] = None
        self._login_cancel_flag = False
        self._login_stop_event = threading.Event()
        self._auth_state: Dict[str, Any] = {
            "status": "unauthenticated",  # "authenticated" | "unauthenticated" | "expired" | "logging_in"
            "authenticated": False,
            "user_name": "",
            "email": "",
            "verified_at": None,
            "message": DEFAULT_AUTH_MESSAGE,
            "browser_available": bool(find_chromium_browser_exe()),
            "yt_dlp_ready": bool(find_yt_dlp_exe()),
        }

        self._load_auth_meta()
        self._load_state()

        self._worker_thread: Optional[threading.Thread] = None
        if start_worker:
            self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True, name="patreon-worker")
            self._worker_thread.start()

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    # ------------------------------------------------------------------
    # State Persistence
    # ------------------------------------------------------------------
    def _load_auth_meta(self) -> None:
        updates = load_auth_meta(self._cookies_path, self._auth_meta_path)
        if updates:
            self._auth_state.update(updates)

    def _save_auth_meta_locked(self) -> None:
        save_auth_meta(self._auth_meta_path, self._auth_state)

    def _emit_auth(self) -> None:
        self._bus.emit("patreon_auth_update", self.get_auth_status())

    def get_auth_status(self) -> Dict[str, Any]:
        with self._auth_lock:
            snap = dict(self._auth_state)
        snap["browser_available"] = bool(find_chromium_browser_exe())
        snap["yt_dlp_ready"] = bool(find_yt_dlp_exe())
        return snap

    def _prune_finished_jobs_locked(self) -> List[str]:
        """Cap finished jobs in memory while never pruning queued/active jobs."""
        finished_entries = [
            (j.updated_at or j.created_at or 0.0, idx, j.id)
            for idx, j in enumerate(self._jobs)
            if j.status in FINISHED_STATUSES
        ]
        if len(finished_entries) <= MAX_FINISHED_JOBS:
            return []
        finished_entries.sort(key=lambda item: (item[0], item[1]))
        to_remove = finished_entries[:-MAX_FINISHED_JOBS]
        remove_indices = {item[1] for item in to_remove}
        removed_ids = [item[2] for item in to_remove]
        self._jobs = [j for idx, j in enumerate(self._jobs) if idx not in remove_indices]
        for jid in removed_ids:
            self._cancelled_ids.discard(jid)
        return removed_ids

    def _migrate_legacy_json(self) -> None:
        def _importer(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            conn.execute("DELETE FROM patreon_jobs")
            idx = 0
            for item in parsed.get("jobs") or []:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                conn.execute(
                    "INSERT INTO patreon_jobs(id, sort_idx, status, payload_json, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        str(item["id"]),
                        idx,
                        str(item.get("status") or "queued"),
                        json.dumps(item, ensure_ascii=False),
                        float(item.get("updated_at") or item.get("created_at") or time.time()),
                    ),
                )
                idx += 1
            creators = parsed.get("recent_creators")
            if isinstance(creators, dict):
                conn.execute("DELETE FROM patreon_creators")
                for ck, cv in creators.items():
                    if not isinstance(cv, dict):
                        continue
                    conn.execute(
                        "INSERT INTO patreon_creators(key, name, folder, video_count, last_title, last_downloaded_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            str(cv.get("key") or ck),
                            str(cv.get("name") or ck),
                            str(cv.get("folder") or ""),
                            int(cv.get("video_count") or 0),
                            str(cv.get("last_title") or ""),
                            float(cv.get("last_downloaded_at") or 0.0),
                        ),
                    )

        def _verifier(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            expected_j = sum(1 for it in (parsed.get("jobs") or []) if isinstance(it, dict) and it.get("id"))
            row_j = conn.execute("SELECT COUNT(*) AS cnt FROM patreon_jobs").fetchone()
            if row_j is None or int(row_j["cnt"]) < expected_j:
                raise RuntimeError("PatreonDownloadService jobs SQLite migration failed")
            creators = parsed.get("recent_creators")
            if isinstance(creators, dict):
                expected_c = sum(1 for cv in creators.values() if isinstance(cv, dict))
                row_c = conn.execute("SELECT COUNT(*) AS cnt FROM patreon_creators").fetchone()
                if row_c is None or int(row_c["cnt"]) < expected_c:
                    raise RuntimeError("PatreonDownloadService creators SQLite migration failed")

        self._db.migrate_json_if_needed("patreon_queue", self._state_path, _importer, _verifier)

    def _load_state(self) -> None:
        self._migrate_legacy_json()
        try:
            with self._db.read() as conn:
                job_rows = conn.execute(
                    "SELECT payload_json FROM patreon_jobs ORDER BY sort_idx ASC"
                ).fetchall()
                creator_rows = conn.execute(
                    "SELECT key, name, folder, video_count, last_title, last_downloaded_at FROM patreon_creators"
                ).fetchall()

            valid_fields = {f for f in PatreonJob.__dataclass_fields__}
            for row in job_rows:
                try:
                    item = json.loads(row["payload_json"])
                except Exception:
                    continue
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                st = str(item.get("status") or "queued")
                # Cleanly convert interrupted in-flight jobs to failed/cancelled on restart
                if st in ("preparing", "downloading", "muxing"):
                    st = "cancelled"
                    item["phase_message"] = "이전 실행 종료로 중단됨 (재시도 가능)"
                filtered = {k: v for k, v in item.items() if k in valid_fields}
                filtered["status"] = st
                self._jobs.append(PatreonJob(**filtered))
            self._prune_finished_jobs_locked()

            for cr in creator_rows:
                k = str(cr["key"])
                self._recent_creators[k] = {
                    "key": k,
                    "name": str(cr["name"]),
                    "folder": str(cr["folder"]),
                    "video_count": int(cr["video_count"]),
                    "last_title": str(cr["last_title"]),
                    "last_downloaded_at": float(cr["last_downloaded_at"]),
                }
        except Exception as exc:
            logger.warning("Failed to load Patreon queue state from SQLite: %s", exc)

    def _save_state_locked(self) -> None:
        try:
            job_rows = [
                (
                    j.id,
                    idx,
                    j.status,
                    json.dumps(j.to_dict(), ensure_ascii=False),
                    float(j.updated_at or j.created_at or time.time()),
                )
                for idx, j in enumerate(self._jobs)
            ]
            creator_rows = [
                (
                    str(cv.get("key") or ck),
                    str(cv.get("name") or ck),
                    str(cv.get("folder") or ""),
                    int(cv.get("video_count") or 0),
                    str(cv.get("last_title") or ""),
                    float(cv.get("last_downloaded_at") or 0.0),
                )
                for ck, cv in self._recent_creators.items()
                if isinstance(cv, dict)
            ]
            with self._db.transaction() as conn:
                conn.execute("DELETE FROM patreon_jobs")
                if job_rows:
                    conn.executemany(
                        "INSERT INTO patreon_jobs(id, sort_idx, status, payload_json, updated_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        job_rows,
                    )
                conn.execute("DELETE FROM patreon_creators")
                if creator_rows:
                    conn.executemany(
                        "INSERT INTO patreon_creators(key, name, folder, video_count, last_title, last_downloaded_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        creator_rows,
                    )
        except Exception as exc:
            logger.warning("Failed to save Patreon queue state to SQLite: %s", exc)

    # ------------------------------------------------------------------
    # Authentication (One-Click Browser Login + Verify + Manual Fallback)
    # ------------------------------------------------------------------
    def _validate_patreon_cookies(self, cookie_dict: Dict[str, str]) -> Tuple[bool, str, str, str]:
        """Validate patreon cookies against Patreon current_user API.

        Returns (ok, user_name, email, status_message).
        """
        return validate_patreon_cookies(cookie_dict, http_get=requests.get)

    def verify_auth(self) -> Dict[str, Any]:
        if not self._cookies_path.is_file():
            with self._auth_lock:
                self._auth_state.update(
                    {
                        "status": "unauthenticated",
                        "authenticated": False,
                        "user_name": "",
                        "email": "",
                        "message": "저장된 인증 정보가 없습니다. 'Patreon 로그인' 버튼을 눌러 인증해 주세요.",
                    }
                )
                self._save_auth_meta_locked()
            self._emit_auth()
            return self.get_auth_status()

        jar = parse_netscape_cookies_to_dict(self._cookies_path)
        ok, name, email, msg = self._validate_patreon_cookies(jar)
        with self._auth_lock:
            if ok:
                self._auth_state.update(
                    {
                        "status": "authenticated",
                        "authenticated": True,
                        "user_name": name,
                        "email": email,
                        "verified_at": datetime.now().isoformat(timespec="seconds"),
                        "message": msg,
                    }
                )
            else:
                self._auth_state.update(
                    {
                        "status": "expired",
                        "authenticated": False,
                        "message": msg,
                    }
                )
            self._save_auth_meta_locked()
        self._emit_auth()
        return self.get_auth_status()

    def set_manual_cookie(self, raw_input: str) -> Dict[str, Any]:
        """Fallback: accept either a raw `session_id` value or full Netscape cookies.txt."""
        text = (raw_input or "").strip()
        if not text:
            raise ValueError("session_id 값 또는 cookies.txt 내용을 입력해 주세요.")

        if "\t" in text and "patreon.com" in text.lower():
            write_raw_netscape_cookies_text(text, self._cookies_path)
        else:
            val = extract_manual_session_id(text)
            write_netscape_cookies(
                [
                    {
                        "domain": ".patreon.com",
                        "name": "session_id",
                        "value": val,
                        "path": "/",
                        "secure": True,
                        "expires": int(time.time()) + 86400 * 180,
                    }
                ],
                self._cookies_path,
            )

        res = self.verify_auth()
        if not res.get("authenticated"):
            raise ValueError(res.get("message") or "입력한 쿠키로 Patreon 인증에 실패했습니다.")
        self._log(f"[Patreon] 수동 쿠키 인증 완료 ({res.get('user_name')})")
        return res

    def logout(self) -> Dict[str, Any]:
        self.cancel_browser_login()
        for p in (self._cookies_path, self._auth_meta_path):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        with self._auth_lock:
            self._auth_state.update(
                {
                    "status": "unauthenticated",
                    "authenticated": False,
                    "user_name": "",
                    "email": "",
                    "verified_at": None,
                    "message": "로그아웃되었습니다. 다시 사용하려면 'Patreon 로그인'을 눌러 주세요.",
                }
            )
        self._emit_auth()
        self._log("[Patreon] 로그아웃 완료")
        return self.get_auth_status()

    def cancel_browser_login(self) -> Dict[str, Any]:
        with self._auth_lock:
            self._login_cancel_flag = True
            self._login_stop_event.set()
            proc = self._login_proc
            self._login_proc = None
        _kill_process_tree(proc)
        with self._auth_lock:
            if self._auth_state.get("status") == "logging_in":
                has_prev = self._cookies_path.is_file() and bool(self._auth_state.get("user_name"))
                self._auth_state["status"] = "authenticated" if has_prev else "unauthenticated"
                self._auth_state["authenticated"] = has_prev
                self._auth_state["message"] = "로그인이 취소되었습니다."
        self._emit_auth()
        return self.get_auth_status()

    def start_browser_login(self) -> Dict[str, Any]:
        """One-click Patreon login: opens dedicated Chrome/Edge popup & captures cookies via CDP."""
        browser_exe = find_chromium_browser_exe()
        if not browser_exe:
            raise RuntimeError(
                "Chrome 또는 Edge 브라우저를 찾을 수 없습니다. 설정의 '수동 쿠키 입력'을 이용해 주세요."
            )

        with self._auth_lock:
            if self._login_proc and self._login_proc.poll() is None:
                return dict(self._auth_state)
            self._login_cancel_flag = False
            self._login_stop_event.clear()
            self._auth_state.update(
                {
                    "status": "logging_in",
                    "message": "열린 브라우저 창에서 Patreon에 로그인해 주세요. 완료되면 자동으로 창이 닫힙니다.",
                }
            )

        port = _find_free_local_port()
        self._browser_profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = build_browser_login_command(browser_exe, self._browser_profile_dir, port)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            with self._auth_lock:
                self._auth_state["status"] = "unauthenticated"
                self._auth_state["message"] = f"로그인 창 실행 실패: {exc}"
            self._emit_auth()
            raise RuntimeError(f"로그인 브라우저 실행 실패: {exc}")

        with self._auth_lock:
            self._login_proc = proc

        self._emit_auth()
        self._log("[Patreon] 원클릭 로그인 창 열림 — 로그인 완료 대기 중")
        threading.Thread(
            target=self._watch_cdp_login,
            args=(proc, port),
            daemon=True,
            name="patreon-cdp-login",
        ).start()
        return self.get_auth_status()

    @staticmethod
    async def _cdp_fetch_cookies(ws_url: str) -> List[Dict[str, Any]]:
        return await cdp_fetch_cookies(ws_url)

    def _watch_cdp_login(self, proc: subprocess.Popen, port: int) -> None:
        deadline = time.time() + 300  # 5 min login window
        last_seen_session = ""
        loop = asyncio.new_event_loop()
        try:
            while time.time() < deadline:
                if self._login_stop_event.is_set() or self._stop_event.is_set():
                    return
                if proc.poll() is not None:
                    break

                try:
                    ws_url = discover_cdp_ws_url(port, http_get=requests.get)
                    if ws_url:
                        cookies = loop.run_until_complete(cdp_fetch_cookies(ws_url))
                        patreon_jar = {
                            str(c.get("name")): str(c.get("value") or "")
                            for c in cookies
                            if "patreon.com" in str(c.get("domain") or "").lower()
                        }
                        sid = patreon_jar.get("session_id", "")
                        if sid and sid != last_seen_session:
                            ok, name, email, msg = self._validate_patreon_cookies(patreon_jar)
                            if ok:
                                write_netscape_cookies(cookies, self._cookies_path)
                                with self._auth_lock:
                                    self._auth_state.update(
                                        {
                                            "status": "authenticated",
                                            "authenticated": True,
                                            "user_name": name,
                                            "email": email,
                                            "verified_at": datetime.now().isoformat(timespec="seconds"),
                                            "message": msg,
                                        }
                                    )
                                    self._save_auth_meta_locked()
                                    self._login_proc = None
                                _kill_process_tree(proc)
                                self._emit_auth()
                                self._log(f"[Patreon] 원클릭 로그인 성공 ({name})")
                                return
                            last_seen_session = sid
                except Exception:
                    pass

                if self._login_stop_event.wait(1.5):
                    return
        finally:
            try:
                loop.close()
            except Exception:
                pass
            with self._auth_lock:
                if self._login_proc is proc:
                    self._login_proc = None
                if self._auth_state.get("status") == "logging_in":
                    has_prev = self._cookies_path.is_file() and bool(self._auth_state.get("user_name"))
                    self._auth_state["status"] = "authenticated" if has_prev else "unauthenticated"
                    self._auth_state["authenticated"] = has_prev
                    self._auth_state["message"] = (
                        "로그인 창이 닫혔습니다. 로그인을 완료하려면 다시 시도해 주세요."
                    )
            self._emit_auth()

    # ------------------------------------------------------------------
    # Queue & History Queries
    # ------------------------------------------------------------------
    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [j.to_dict() for j in self._jobs]

    def list_recent_creators(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._recent_creators.values())
        items.sort(key=lambda x: -float(x.get("last_downloaded_at") or 0))
        return items[:20]

    def get_job(self, job_id: str) -> Optional[PatreonJob]:
        with self._lock:
            for j in self._jobs:
                if j.id == job_id:
                    return j
        return None

    def get_active_download_count(self) -> int:
        with self._lock:
            return sum(1 for j in self._jobs if j.status in ("queued", "preparing", "downloading", "muxing"))

    def _emit_job(self, job: PatreonJob) -> None:
        self._bus.emit("patreon_job_update", job.to_dict())

    def _emit_job_snapshot(self, snapshot: Dict[str, Any]) -> None:
        self._bus.emit("patreon_job_update", snapshot)

    def _emit_removed_ids(self, removed_ids: List[str]) -> None:
        for jid in removed_ids:
            self._bus.emit("patreon_job_removed", {"id": jid})

    def _emit_creators(self) -> None:
        self._bus.emit("patreon_creators_update", {"creators": self.list_recent_creators()})

    # ------------------------------------------------------------------
    # Enqueue / Cancel / Retry / Remove / Clear
    # ------------------------------------------------------------------
    def enqueue_urls(
        self,
        raw_text: str,
        *,
        skip_duplicates: Optional[bool] = None,
        include_embeds: Optional[bool] = None,
    ) -> Dict[str, Any]:
        valid, invalid = parse_patreon_urls(raw_text)
        if not valid and not invalid:
            raise ValueError("Patreon 또는 YouTube URL을 입력해 주세요.")

        use_skip = bool(
            self._config.get("patreon_skip_duplicates", True) if skip_duplicates is None else skip_duplicates
        )
        use_embeds = bool(
            self._config.get("patreon_include_embeds", True) if include_embeds is None else include_embeds
        )

        out_dir = self._config.get_patreon_output_dir()
        disk = get_disk_space_info(out_dir)
        disk_warn: Optional[str] = None
        if disk.get("free_gb", 0) < 10:
            disk_warn = f"저장 드라이브({disk.get('drive') or ''}) 여유 공간이 {disk.get('free_gb', 0):.1f} GB로 부족합니다."

        now = time.time()
        created_jobs: List[PatreonJob] = []

        with self._lock:
            # Register invalid lines as individual failed jobs so valid items continue unaffected
            for bad_line in invalid:
                bad_job = PatreonJob(
                    id=uuid.uuid4().hex[:10],
                    url=bad_line,
                    kind="invalid",
                    title=bad_line[:90],
                    status="failed",
                    phase_message="잘못된 링크",
                    error_code="invalid_url",
                    error="잘못된 링크입니다. Patreon 또는 YouTube URL 형식이 아닙니다.",
                    skip_duplicates=use_skip,
                    include_embeds=use_embeds,
                    created_at=now,
                    updated_at=now,
                )
                self._jobs.append(bad_job)
                created_jobs.append(bad_job)

            for entry in valid:
                job = PatreonJob(
                    id=uuid.uuid4().hex[:10],
                    url=entry["url"],
                    kind=entry["kind"],
                    title=entry["display_label"],
                    creator_name=entry["creator_hint"],
                    creator_folder=_sanitize_folder_name(entry["creator_hint"]) if entry["creator_hint"] else "",
                    status="queued",
                    phase_message="대기 중 (순차 대기열)",
                    skip_duplicates=use_skip,
                    include_embeds=use_embeds,
                    disk_warning=disk_warn,
                    source=entry.get("source", "patreon"),
                    created_at=now,
                    updated_at=now,
                )
                self._jobs.append(job)
                created_jobs.append(job)

            pruned_ids = self._prune_finished_jobs_locked()
            self._save_state_locked()
            created_snaps = [j.to_dict() for j in created_jobs]

        self._emit_removed_ids(pruned_ids)
        pruned_set = set(pruned_ids)
        for snap in created_snaps:
            if snap["id"] not in pruned_set:
                self._emit_job_snapshot(snap)

        if valid:
            self._wake_event.set()

        return {
            "added": len(valid),
            "invalid": len(invalid),
            "disk_warning": disk_warn,
            "jobs": created_snaps,
        }

    def enqueue_direct_stream(
        self,
        url: str,
        *,
        referer: str = "https://www.patreon.com/",
        title: str = "",
        creator_name: str = "",
        page_url: str = "",
        skip_duplicates: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Enqueue a direct video stream (e.g., Mux/Vimeo/Streamable from Patreaction)."""
        clean_url = _validate_http_url(url, field_name="영상 스트림 URL")
        raw_ref = (referer or "").strip()
        clean_referer = (
            _validate_http_url(raw_ref, field_name="Referer URL")
            if raw_ref
            else "https://www.patreon.com/"
        )

        clean_page_url = ""
        raw_page = (page_url or "").strip()
        if raw_page:
            try:
                clean_page_url = _validate_http_url(raw_page, field_name="페이지 URL")
            except ValueError:
                clean_page_url = ""

        clean_creator = (creator_name or "").strip() or "Patreaction"
        creator_folder = _sanitize_folder_name(clean_creator) or "Patreaction"

        clean_title = (title or "").strip()
        if not clean_title:
            parsed = urllib.parse.urlparse(clean_url)
            host_label = (parsed.hostname or "stream").split(".")[-2] if "." in (parsed.hostname or "") else "stream"
            tail = Path(parsed.path or "").stem
            clean_title = f"{host_label.capitalize()} Video ({tail[:32]})" if tail else f"{host_label.capitalize()} Video"

        use_skip = bool(
            self._config.get("patreon_skip_duplicates", True) if skip_duplicates is None else skip_duplicates
        )
        out_dir = self._config.get_patreon_output_dir()
        disk = get_disk_space_info(out_dir)
        disk_warn: Optional[str] = None
        if disk.get("free_gb", 0) < 10:
            disk_warn = f"저장 드라이브({disk.get('drive') or ''}) 여유 공간이 {disk.get('free_gb', 0):.1f} GB로 부족합니다."

        now = time.time()
        with self._lock:
            job = PatreonJob(
                id=uuid.uuid4().hex[:10],
                url=clean_url,
                kind="stream",
                title=clean_title,
                creator_name=clean_creator,
                creator_folder=creator_folder,
                status="queued",
                phase_message="대기 중 (순차 대기열)",
                skip_duplicates=use_skip,
                include_embeds=True,
                disk_warning=disk_warn,
                source="patreaction",
                referer=clean_referer,
                page_url=clean_page_url,
                created_at=now,
                updated_at=now,
            )
            self._jobs.append(job)
            pruned_ids = self._prune_finished_jobs_locked()
            self._save_state_locked()
            job_snap = job.to_dict()

        self._emit_removed_ids(pruned_ids)
        if job_snap["id"] not in set(pruned_ids):
            self._emit_job_snapshot(job_snap)
        self._wake_event.set()

        return {
            "added": 1,
            "disk_warning": disk_warn,
            "job": job_snap,
        }

    def cancel_job(self, job_id: str) -> Optional[PatreonJob]:
        proc_to_kill: Optional[subprocess.Popen] = None
        target: Optional[PatreonJob] = None
        target_snap: Optional[Dict[str, Any]] = None
        pruned_ids: List[str] = []
        with self._lock:
            for j in self._jobs:
                if j.id == job_id:
                    target = j
                    break
            if not target:
                return None
            if target.status == "queued":
                target.status = "cancelled"
                target.phase_message = "사용자가 취소함"
                target.updated_at = time.time()
                pruned_ids = self._prune_finished_jobs_locked()
                self._save_state_locked()
                target_snap = target.to_dict()
            elif target.status in ("preparing", "downloading", "muxing"):
                self._cancelled_ids.add(job_id)
                target.phase_message = "취소 정리 중..."
                target.updated_at = time.time()
                if self._active_job_id == job_id:
                    if self._active_cancel_event is not None:
                        self._active_cancel_event.set()
                    proc_to_kill = self._active_proc
                target_snap = target.to_dict()
            else:
                target_snap = target.to_dict()
        if proc_to_kill:
            _kill_process_tree(proc_to_kill)
        self._emit_removed_ids(pruned_ids)
        if target_snap is not None:
            self._emit_job_snapshot(target_snap)
        return target

    def retry_job(self, job_id: str) -> Optional[PatreonJob]:
        target: Optional[PatreonJob] = None
        target_snap: Optional[Dict[str, Any]] = None
        with self._lock:
            for j in self._jobs:
                if j.id == job_id:
                    target = j
                    break
            if not target:
                return None
            if target.kind == "invalid":
                raise ValueError("잘못된 URL 항목은 재시도할 수 없습니다.")
            if target.status in ("queued", "preparing", "downloading", "muxing"):
                return target
            self._cancelled_ids.discard(job_id)
            target.status = "queued"
            target.phase_message = "대기 중 (재시도)"
            target.progress = 0.0
            target.error = None
            target.error_code = None
            target.speed_text = ""
            target.updated_at = time.time()
            self._save_state_locked()
            target_snap = target.to_dict()
        self._emit_job_snapshot(target_snap)
        self._wake_event.set()
        return target

    def remove_job(self, job_id: str) -> bool:
        removed = False
        with self._lock:
            for idx, j in enumerate(self._jobs):
                if j.id == job_id:
                    if j.status in ("preparing", "downloading", "muxing"):
                        return False
                    self._jobs.pop(idx)
                    self._cancelled_ids.discard(job_id)
                    self._save_state_locked()
                    removed = True
                    break
        if removed:
            self._bus.emit("patreon_job_removed", {"id": job_id})
        return removed

    def clear_finished_jobs(self) -> int:
        removed_ids: List[str] = []
        with self._lock:
            kept: List[PatreonJob] = []
            for j in self._jobs:
                if j.status in FINISHED_STATUSES:
                    removed_ids.append(j.id)
                    self._cancelled_ids.discard(j.id)
                else:
                    kept.append(j)
            self._jobs = kept
            if removed_ids:
                self._save_state_locked()
        self._emit_removed_ids(removed_ids)
        return len(removed_ids)

    # ------------------------------------------------------------------
    # Worker Loop & yt-dlp Video-Only Execution
    # ------------------------------------------------------------------
    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            next_job: Optional[PatreonJob] = None
            with self._lock:
                for j in self._jobs:
                    if j.status == "queued":
                        next_job = j
                        break
            if not next_job:
                self._wake_event.wait(timeout=1.0)
                self._wake_event.clear()
                continue

            self._run_job(next_job)

    def _build_yt_dlp_command(
        self,
        job: PatreonJob,
        base_dir: Path,
        tmp_dir: Path,
    ) -> List[str]:
        yt_dlp_exe = find_yt_dlp_exe()
        if yt_dlp_exe:
            cmd = [yt_dlp_exe]
        else:
            cmd = [sys.executable, "-m", "yt_dlp"]

        ffmpeg_exe = find_ffmpeg_exe()
        if ffmpeg_exe:
            cmd += ["--ffmpeg-location", str(Path(ffmpeg_exe).parent)]

        is_youtube = job.source == "youtube"
        is_patreaction = job.source == "patreaction"
        fb = "youtube" if is_youtube else ("patreaction" if is_patreaction else "patreon")

        if is_patreaction:
            folder_expr = _escape_ytdlp_template(job.creator_folder or "Patreaction")
            safe_title = _sanitize_filename_stem(job.title, max_len=100)
            today = datetime.now().strftime("%Y-%m-%d")
            title_tpl = _escape_ytdlp_template(safe_title) if safe_title else "%(title).100B"
            out_template = str(
                base_dir
                / folder_expr
                / f"[{today}] {title_tpl} [%(id).24s].%(ext)s"
            )
            creator_marker = _escape_ytdlp_template(job.creator_name or "Patreaction")
            title_marker = _escape_ytdlp_template(safe_title) if safe_title else "%(title)s"
            print_marker = f"after_move:{SAVED_MARKER_PREFIX}%(filepath)s::{creator_marker}::{title_marker}"
        else:
            # Output path inside shared recordings/<creator>/ folder
            folder_expr = job.creator_folder if job.creator_folder else f"%(channel,uploader,creator|{fb})s"
            out_template = str(
                base_dir
                / folder_expr
                / f"[%(upload_date>%Y-%m-%d|NA)s] %(channel,uploader,creator|{fb})s - %(title).100B [%(id)s].%(ext)s"
            )
            print_marker = f"after_move:{SAVED_MARKER_PREFIX}%(filepath)s::%(channel,uploader,creator|{fb})s::%(title)s"

        try:
            conc_frags = max(1, min(16, int(self._config.get("patreon_concurrent_fragments", 8))))
        except (TypeError, ValueError):
            conc_frags = 8

        cmd += [
            "--newline",
            "--progress",
            "--windows-filenames",
            "--concurrent-fragments",
            str(conc_frags),
            "--retries",
            "10",
            "--fragment-retries",
            "10",
            "--no-write-info-json",
            "--no-write-thumbnail",
            "--no-write-description",
            "--no-write-comments",
            "--no-write-subs",
            "-f",
            "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
            "--merge-output-format",
            "mp4",
            "-P",
            f"temp:{tmp_dir}",
            "-o",
            out_template,
            "--print",
            print_marker,
        ]

        if is_patreaction:
            cmd += ["--referer", job.referer or "https://www.patreon.com/", "--no-playlist"]
            if job.skip_duplicates:
                cmd += ["--no-overwrites"]
        else:
            if not is_youtube and self._cookies_path.is_file():
                cmd += ["--cookies", str(self._cookies_path)]

            if job.skip_duplicates:
                cmd += ["--download-archive", str(self._archive_path), "--no-overwrites"]

            if not is_youtube and not job.include_embeds:
                cmd += ["--match-filter", "extractor_key ~= '(?i)^patreon'"]

            if is_youtube and job.kind == "video":
                cmd += ["--no-playlist"]

            if job.kind in ("creator", "playlist", "channel"):
                cmd += ["--ignore-errors"]

        cmd.append(job.url)
        return cmd

    def _record_saved_video(self, filepath_str: str, creator_name: str, video_title: str) -> None:
        fp = Path(filepath_str)
        folder = str(fp.parent) if fp.parent else ""
        cname = (creator_name or fp.parent.name or "patreon").strip()
        key = cname.lower()
        now = time.time()
        with self._lock:
            entry = self._recent_creators.get(key) or {
                "key": key,
                "name": cname,
                "folder": folder,
                "video_count": 0,
                "last_title": "",
                "last_downloaded_at": 0.0,
            }
            entry["name"] = cname
            if folder:
                entry["folder"] = folder
            entry["video_count"] = int(entry.get("video_count") or 0) + 1
            entry["last_title"] = video_title or fp.name
            entry["last_downloaded_at"] = now
            self._recent_creators[key] = entry
            self._save_state_locked()
        self._emit_creators()
        if self._on_library_changed:
            try:
                self._on_library_changed()
            except Exception:
                pass

    def _run_job(self, job: PatreonJob) -> None:
        base_dir = self._config.get_patreon_output_dir()
        base_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = base_dir / f".tmp_patreon_{job.id}"

        # Fast-fail if unauthenticated / no cookies (Patreon source only)
        if job.source == "patreon" and not self._cookies_path.is_file():
            with self._lock:
                job.status = "failed"
                job.phase_message = "인증 필요"
                job.error_code = "auth_required"
                job.error = "Patreon 인증이 필요합니다. 좌측 상단의 'Patreon 로그인' 버튼으로 로그인해 주세요."
                job.updated_at = time.time()
                pruned_ids = self._prune_finished_jobs_locked()
                self._save_state_locked()
                job_snap = job.to_dict()
            self._emit_removed_ids(pruned_ids)
            self._emit_job_snapshot(job_snap)
            return

        # Pre-flight disk check
        disk = get_disk_space_info(base_dir)
        if disk.get("free_gb", 0) < 1.0 and disk.get("total_gb", 0) > 0:
            with self._lock:
                job.status = "failed"
                job.phase_message = "저장 공간 부족"
                job.error_code = "disk_full"
                job.error = f"디스크 여유 공간이 {disk.get('free_gb', 0):.2f} GB로 부족하여 시작할 수 없습니다."
                job.updated_at = time.time()
                pruned_ids = self._prune_finished_jobs_locked()
                self._save_state_locked()
                job_snap = job.to_dict()
            self._emit_removed_ids(pruned_ids)
            self._emit_job_snapshot(job_snap)
            return

        cancel_event = threading.Event()
        cancelled_early = False
        pruned_ids: List[str] = []
        with self._lock:
            if job.id in self._cancelled_ids or self._shutdown_flag or self._stop_event.is_set():
                self._cancelled_ids.discard(job.id)
                job.status = "cancelled"
                job.phase_message = "사용자가 취소함"
                job.updated_at = time.time()
                pruned_ids = self._prune_finished_jobs_locked()
                self._save_state_locked()
                job_snap = job.to_dict()
                cancelled_early = True
            else:
                job.status = "preparing"
                if job.source == "youtube":
                    job.phase_message = "YouTube 영상 정보 분석 중..."
                elif job.source == "patreaction":
                    job.phase_message = "Patreaction 영상 스트림 분석 중..."
                else:
                    job.phase_message = "Patreon 게시물 및 영상 정보 분석 중..."
                job.progress = 0.0
                job.error = None
                job.error_code = None
                job.updated_at = time.time()
                self._active_job_id = job.id
                self._active_cancel_event = cancel_event
                self._save_state_locked()
                job_snap = job.to_dict()

        if cancelled_early:
            self._emit_removed_ids(pruned_ids)
            self._emit_job_snapshot(job_snap)
            return
        self._emit_job_snapshot(job_snap)

        tmp_dir.mkdir(parents=True, exist_ok=True)
        cmd = self._build_yt_dlp_command(job, base_dir, tmp_dir)
        captured_lines: List[str] = []
        last_emit = 0.0
        proc: Optional[subprocess.Popen] = None

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
            with self._lock:
                self._active_proc = proc
                spawn_cancelled = (
                    job.id in self._cancelled_ids
                    or cancel_event.is_set()
                    or self._stop_event.is_set()
                )

            if spawn_cancelled:
                cancel_event.set()
                _kill_process_tree(proc)
            else:
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    line = raw_line.strip()
                    if not line:
                        continue
                    captured_lines.append(line)
                    if len(captured_lines) > 200:
                        captured_lines = captured_lines[-200:]

                    # Lock-free cancellation check on every output line
                    if cancel_event.is_set() or self._stop_event.is_set():
                        _kill_process_tree(proc)
                        break

                    now = time.time()
                    emit_snap: Optional[Dict[str, Any]] = None

                    if line.startswith(SAVED_MARKER_PREFIX):
                        payload = line[len(SAVED_MARKER_PREFIX):]
                        parts = payload.split("::", 2)
                        saved_path = parts[0].strip() if len(parts) >= 1 else ""
                        cname = parts[1].strip() if len(parts) >= 2 else ""
                        vtitle = parts[2].strip() if len(parts) >= 3 else ""
                        if saved_path:
                            with self._lock:
                                job.output_path = saved_path
                                job.output_dir = str(Path(saved_path).parent)
                                job.downloaded_count += 1
                                if cname and cname.lower() not in ("patreon", "youtube", "patreaction", "na"):
                                    job.creator_name = cname
                                    job.creator_folder = Path(saved_path).parent.name
                                if vtitle:
                                    job.current_item_title = vtitle
                                    if job.kind in ("post", "video") or (job.source == "patreaction" and not job.title):
                                        job.title = vtitle
                                job.updated_at = now
                                emit_snap = job.to_dict()
                            self._record_saved_video(saved_path, cname, vtitle)
                            source_label = (
                                "Patreaction"
                                if job.source == "patreaction"
                                else ("YouTube" if job.source == "youtube" else "Patreon")
                            )
                            self._log(f"[{source_label} 완료] {cname or job.source} - {vtitle or Path(saved_path).name}")
                    elif ALREADY_ARCHIVE_RE.search(line) or ALREADY_DOWNLOADED_RE.search(line):
                        with self._lock:
                            job.skipped_count += 1
                            job.phase_message = f"이미 받은 영상 건너뜀 ({job.skipped_count}건)"
                            job.updated_at = now
                            emit_snap = job.to_dict()
                    elif (m_item := ITEM_PROGRESS_RE.search(line)):
                        with self._lock:
                            job.current_item_index = int(m_item.group(1))
                            job.total_items = int(m_item.group(2))
                            job.status = "downloading"
                            job.phase_message = f"영상 다운로드 중 ({job.current_item_index} / {job.total_items})"
                            job.updated_at = now
                            emit_snap = job.to_dict()
                    elif (m_dest := DEST_RE.search(line)):
                        dest_name = Path(m_dest.group(1).strip()).name
                        with self._lock:
                            job.status = "downloading"
                            job.current_item_title = dest_name
                            if not job.total_items:
                                job.phase_message = "영상 다운로드 중..."
                            job.updated_at = now
                            emit_snap = job.to_dict()
                    elif (m_pct := PCT_PROGRESS_RE.search(line)):
                        pct = float(m_pct.group(1))
                        sz = m_pct.group(2) or ""
                        spd = m_pct.group(3) or ""
                        with self._lock:
                            job.status = "downloading"
                            if job.total_items > 1 and job.current_item_index > 0:
                                overall = ((job.current_item_index - 1) + (pct / 100.0)) / job.total_items * 100.0
                                job.progress = round(min(99.5, overall), 1)
                            else:
                                job.progress = round(min(99.5, pct), 1)
                            job.size_text = sz
                            job.speed_text = spd
                            job.updated_at = now
                            if now - last_emit >= 0.35:
                                emit_snap = job.to_dict()
                    elif MERGER_RE.search(line):
                        with self._lock:
                            job.status = "muxing"
                            job.phase_message = "MP4 영상/오디오 병합 중..."
                            job.updated_at = now
                            emit_snap = job.to_dict()

                    if emit_snap is not None:
                        last_emit = now
                        self._emit_job_snapshot(emit_snap)

            try:
                rc = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_process_tree(proc)
                try:
                    rc = proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    rc = -1

            full_log = "\n".join(captured_lines)
            auth_expired_msg: Optional[str] = None

            with self._lock:
                was_cancelled = (
                    job.id in self._cancelled_ids
                    or cancel_event.is_set()
                    or self._shutdown_flag
                    or self._stop_event.is_set()
                )
                self._cancelled_ids.discard(job.id)
                self._active_proc = None
                self._active_job_id = None
                self._active_cancel_event = None

                if was_cancelled:
                    job.status = "cancelled"
                    job.phase_message = "사용자가 취소함 (임시 파일 정리 완료)"
                    job.speed_text = ""
                elif rc == 0 or job.downloaded_count > 0 or job.skipped_count > 0:
                    job.status = "completed"
                    job.progress = 100.0
                    job.speed_text = ""
                    if job.downloaded_count > 0 and job.skipped_count > 0:
                        job.phase_message = f"완료 (신규 {job.downloaded_count}건 · 중복 건너뜀 {job.skipped_count}건)"
                    elif job.downloaded_count > 0:
                        job.phase_message = f"다운로드 완료 ({job.downloaded_count}건)"
                    elif job.skipped_count > 0:
                        job.phase_message = f"이미 다운로드됨 ({job.skipped_count}건 건너뜀)"
                    else:
                        job.phase_message = "완료 (새로 받을 영상 없음)"
                else:
                    code, msg = classify_yt_dlp_error(full_log, source=job.source)
                    job.status = "failed"
                    job.error_code = code
                    job.error = msg
                    job.phase_message = "인증 만료" if code == "auth_required" else "실패"
                    job.speed_text = ""
                    if code == "auth_required" and job.source == "patreon":
                        auth_expired_msg = msg
                job.updated_at = time.time()
                pruned_ids = self._prune_finished_jobs_locked()
                self._save_state_locked()
                job_snap = job.to_dict()

            if auth_expired_msg is not None:
                with self._auth_lock:
                    self._auth_state["status"] = "expired"
                    self._auth_state["authenticated"] = False
                    self._auth_state["message"] = auth_expired_msg
                    self._save_auth_meta_locked()
                self._emit_auth()

            self._emit_removed_ids(pruned_ids)
            self._emit_job_snapshot(job_snap)

        except Exception as exc:
            with self._lock:
                self._cancelled_ids.discard(job.id)
                self._active_proc = None
                self._active_job_id = None
                self._active_cancel_event = None
                job.status = "failed"
                job.error_code = "exception"
                job.error = f"다운로드 실행 오류: {exc}"
                job.phase_message = "실행 오류"
                job.speed_text = ""
                job.updated_at = time.time()
                pruned_ids = self._prune_finished_jobs_locked()
                self._save_state_locked()
                job_snap = job.to_dict()
            self._emit_removed_ids(pruned_ids)
            self._emit_job_snapshot(job_snap)
        finally:
            if proc is not None:
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
                if proc.poll() is None:
                    _kill_process_tree(proc)
            # Always clean up isolated temporary directory so no partial files remain
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Graceful Shutdown
    # ------------------------------------------------------------------
    def shutdown(self) -> None:
        self._shutdown_flag = True
        self._stop_event.set()
        self._wake_event.set()
        self.cancel_browser_login()
        with self._lock:
            proc = self._active_proc
            active_id = self._active_job_id
            if active_id:
                self._cancelled_ids.add(active_id)
            if self._active_cancel_event is not None:
                self._active_cancel_event.set()
        if proc:
            _kill_process_tree(proc)
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=4.0)
        # Sweep any leftover .tmp_patreon_* directories
        try:
            base_dir = self._config.get_patreon_output_dir()
            if base_dir.exists():
                for child in base_dir.iterdir():
                    if child.is_dir() and child.name.startswith(".tmp_patreon_"):
                        shutil.rmtree(child, ignore_errors=True)
        except Exception:
            pass
