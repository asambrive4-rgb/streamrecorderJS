# -*- coding: utf-8 -*-
# 역할: Patreon·YouTube 다운로드 큐 오케스트레이션, 브라우저 인증 및 SSE 이벤트 발행
"""Patreon & YouTube Video Downloader Service (One-Click Browser Login + yt-dlp Queue)."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from .config import PROJECT_ROOT, ConfigStore, find_yt_dlp_exe, get_disk_space_info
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
from .patreon_parser import (
    FINISHED_STATUSES,
    PatreonJob,
    classify_yt_dlp_error,
    parse_patreon_urls,
    sanitize_folder_name,
    validate_http_url,
)
from .patreon_runner import (
    ALREADY_ARCHIVE_RE,
    ALREADY_DOWNLOADED_RE,
    DEST_RE,
    ITEM_PROGRESS_RE,
    MERGER_RE,
    PCT_PROGRESS_RE,
    SAVED_MARKER_PREFIX,
    build_yt_dlp_command,
    execute_yt_dlp_command,
    kill_process_tree,
)
from .patreon_store import load_patreon_state, prune_finished_jobs, save_patreon_state

logger = logging.getLogger("streamrecorderJS.patreon")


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

        self._auth_lock = threading.Lock()
        self._login_proc: Optional[subprocess.Popen] = None
        self._login_cancel_flag = False
        self._login_stop_event = threading.Event()
        self._auth_state: Dict[str, Any] = {
            "status": "unauthenticated",
            "authenticated": False,
            "user_name": "",
            "email": "",
            "verified_at": None,
            "message": DEFAULT_AUTH_MESSAGE,
            "browser_available": bool(find_chromium_browser_exe()),
            "yt_dlp_ready": bool(find_yt_dlp_exe()),
        }

        self._load_auth_meta()
        self._jobs, self._recent_creators = load_patreon_state(self._db, self._state_path)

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
        self._jobs, removed_ids = prune_finished_jobs(self._jobs, self._cancelled_ids)
        return removed_ids

    def _save_state_locked(self) -> None:
        save_patreon_state(self._db, self._jobs, self._recent_creators)

    # ------------------------------------------------------------------
    # Authentication (One-Click Browser Login + Verify + Manual Fallback)
    # ------------------------------------------------------------------
    def _validate_patreon_cookies(self, cookie_dict: Dict[str, str]) -> Tuple[bool, str, str, str]:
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
        kill_process_tree(proc)
        with self._auth_lock:
            if self._auth_state.get("status") == "logging_in":
                has_prev = self._cookies_path.is_file() and bool(self._auth_state.get("user_name"))
                self._auth_state["status"] = "authenticated" if has_prev else "unauthenticated"
                self._auth_state["authenticated"] = has_prev
                self._auth_state["message"] = "로그인이 취소되었습니다."
        self._emit_auth()
        return self.get_auth_status()

    def start_browser_login(self) -> Dict[str, Any]:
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
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        deadline = time.time() + 300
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
                                kill_process_tree(proc)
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

    def _emit_job_snapshot(self, snapshot: Dict[str, Any]) -> None:
        self._bus.emit("patreon_job_update", snapshot)

    def _emit_removed_ids(self, removed_ids: List[str]) -> None:
        for jid in removed_ids:
            self._bus.emit("patreon_job_removed", {"id": jid})

    def _emit_creators(self) -> None:
        self._bus.emit("patreon_creators_update", {"creators": self.list_recent_creators()})

    def _check_disk_warning(self) -> Optional[str]:
        out_dir = self._config.get_patreon_output_dir()
        disk = get_disk_space_info(out_dir)
        if disk.get("free_gb", 0) < 10:
            return f"저장 드라이브({disk.get('drive') or ''}) 여유 공간이 {disk.get('free_gb', 0):.1f} GB로 부족합니다."
        return None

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
        disk_warn = self._check_disk_warning()
        now = time.time()
        created_jobs: List[PatreonJob] = []

        with self._lock:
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
                    creator_folder=sanitize_folder_name(entry["creator_hint"]) if entry["creator_hint"] else "",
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
        clean_url = validate_http_url(url, field_name="영상 스트림 URL")
        raw_ref = (referer or "").strip()
        clean_referer = (
            validate_http_url(raw_ref, field_name="Referer URL")
            if raw_ref
            else "https://www.patreon.com/"
        )

        clean_page_url = ""
        raw_page = (page_url or "").strip()
        if raw_page:
            try:
                clean_page_url = validate_http_url(raw_page, field_name="페이지 URL")
            except ValueError:
                clean_page_url = ""

        clean_creator = (creator_name or "").strip() or "Patreaction"
        creator_folder = sanitize_folder_name(clean_creator) or "Patreaction"

        clean_title = (title or "").strip()
        if not clean_title:
            parsed = urllib.parse.urlparse(clean_url)
            host_label = (parsed.hostname or "stream").split(".")[-2] if "." in (parsed.hostname or "") else "stream"
            tail = Path(parsed.path or "").stem
            clean_title = f"{host_label.capitalize()} Video ({tail[:32]})" if tail else f"{host_label.capitalize()} Video"

        use_skip = bool(
            self._config.get("patreon_skip_duplicates", True) if skip_duplicates is None else skip_duplicates
        )
        disk_warn = self._check_disk_warning()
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
            kill_process_tree(proc_to_kill)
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

    def _build_yt_dlp_command(self, job: PatreonJob, base_dir: Path, tmp_dir: Path) -> List[str]:
        try:
            conc_frags = max(1, min(16, int(self._config.get("patreon_concurrent_fragments", 8))))
        except (TypeError, ValueError):
            conc_frags = 8
        return build_yt_dlp_command(
            job,
            base_dir,
            tmp_dir,
            concurrent_fragments=conc_frags,
            cookies_path=self._cookies_path,
            archive_path=self._archive_path,
        )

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

    def _fail_job_preflight(self, job: PatreonJob, phase_message: str, error_code: str, error: str) -> None:
        with self._lock:
            job.status = "failed"
            job.phase_message = phase_message
            job.error_code = error_code
            job.error = error
            job.updated_at = time.time()
            pruned_ids = self._prune_finished_jobs_locked()
            self._save_state_locked()
            job_snap = job.to_dict()
        self._emit_removed_ids(pruned_ids)
        self._emit_job_snapshot(job_snap)

    def _handle_runner_line(self, job: PatreonJob, line: str, now: float, last_emit_ref: List[float]) -> None:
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
                if now - last_emit_ref[0] >= 0.35:
                    emit_snap = job.to_dict()
        elif MERGER_RE.search(line):
            with self._lock:
                job.status = "muxing"
                job.phase_message = "MP4 영상/오디오 병합 중..."
                job.updated_at = now
                emit_snap = job.to_dict()

        if emit_snap is not None:
            last_emit_ref[0] = now
            self._emit_job_snapshot(emit_snap)

    def _run_job(self, job: PatreonJob) -> None:
        base_dir = self._config.get_patreon_output_dir()
        base_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = base_dir / f".tmp_patreon_{job.id}"

        if job.source == "patreon" and not self._cookies_path.is_file():
            self._fail_job_preflight(
                job,
                "인증 필요",
                "auth_required",
                "Patreon 인증이 필요합니다. 좌측 상단의 'Patreon 로그인' 버튼으로 로그인해 주세요.",
            )
            return

        disk = get_disk_space_info(base_dir)
        if disk.get("free_gb", 0) < 1.0 and disk.get("total_gb", 0) > 0:
            self._fail_job_preflight(
                job,
                "저장 공간 부족",
                "disk_full",
                f"디스크 여유 공간이 {disk.get('free_gb', 0):.2f} GB로 부족하여 시작할 수 없습니다.",
            )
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
        last_emit_ref = [0.0]

        def _register_proc(proc: subprocess.Popen) -> bool:
            with self._lock:
                self._active_proc = proc
                return (
                    job.id in self._cancelled_ids
                    or cancel_event.is_set()
                    or self._stop_event.is_set()
                )

        try:
            rc, full_log = execute_yt_dlp_command(
                cmd,
                cancel_event=cancel_event,
                stop_event=self._stop_event,
                register_process=_register_proc,
                on_line=lambda line, now: self._handle_runner_line(job, line, now, last_emit_ref),
            )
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
            kill_process_tree(proc)
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=4.0)
        try:
            base_dir = self._config.get_patreon_output_dir()
            if base_dir.exists():
                for child in base_dir.iterdir():
                    if child.is_dir() and child.name.startswith(".tmp_patreon_"):
                        shutil.rmtree(child, ignore_errors=True)
        except Exception:
            pass
