# -*- coding: utf-8 -*-
# 역할: SullyGnome VOD 분석·다운로드 큐 스케줄링 및 상태 이벤트 발행
"""SullyGnome-centric Twitch VOD Recovery, CDN Probing, and Download Queue Service."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from .config import (
    DEFAULT_RECORDINGS_DIR,
    ConfigStore,
    find_ffmpeg_exe,
    resolve_streamer_save_dir,
)
from .db import AppStateDB, resolve_db_path
from .events import EventBus
from .utils import USER_AGENT
from .vod_downloader import execute_vod_job, terminate_process
from .vod_probe import (
    QualityVariant,
    _fetch_gql_display_name,
    _fetch_sullygnome_page,
    _fetch_twitchtracker_single,
    _fetch_vodvod_single,
    _probe_cdn_hash,
    parse_sullygnome_links,
)
from .vod_store import (
    ACTIVE_JOB_STATUSES,
    FINISHED_JOB_STATUSES,
    MUTED_RANGES_FILE,
    VOD_QUEUE_STATE_FILE,
    DownloadJob,
    VodCard,
    check_disk_warning,
    load_vod_jobs,
    persist_vod_jobs,
    prune_vod_cards,
)

logger = logging.getLogger("streamrecorderJS.vod")


class VodRecoveryService:
    """Manages SullyGnome link analysis, persistent resume-capable download queue, and muted-range logging."""

    def __init__(
        self,
        config_store: ConfigStore,
        event_bus: EventBus,
        *,
        on_library_changed: Optional[Callable[[], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        queue_state_path: Path = VOD_QUEUE_STATE_FILE,
        muted_ranges_path: Path = MUTED_RANGES_FILE,
        db_path: Optional[Path] = None,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_library_changed = on_library_changed
        self._on_log = on_log
        self._queue_state_path = Path(queue_state_path)
        self._muted_ranges_path = Path(muted_ranges_path)
        self._db = AppStateDB(resolve_db_path(self._queue_state_path, db_path))
        self._db_path = self._db.db_path

        self._lock = threading.Lock()
        self._cards: Dict[str, VodCard] = {}
        self._card_order: List[str] = []

        self._jobs: Dict[str, DownloadJob] = {}
        self._job_order: List[str] = []
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._active_procs: Dict[str, subprocess.Popen] = {}
        self._worker_threads: set[threading.Thread] = set()
        self._stopping_for_shutdown = False

        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._running_count = 0

        self._jobs, self._job_order, self._cancel_flags = load_vod_jobs(
            self._db,
            self._queue_state_path,
            on_log=self._log,
        )

        self._dispatcher = threading.Thread(target=self._dispatch_loop, daemon=True, name="vod-dispatcher")
        self._dispatcher.start()
        if any(j.status == "queued" for j in self._jobs.values()):
            self._wake_event.set()

    def _spawn_tracked_thread(
        self,
        target: Callable[..., Any],
        args: Tuple[Any, ...] = (),
        name: str = "vod-worker",
    ) -> threading.Thread:
        def _runner() -> None:
            cur = threading.current_thread()
            try:
                target(*args)
            finally:
                with self._lock:
                    self._worker_threads.discard(cur)

        t = threading.Thread(target=_runner, daemon=True, name=name)
        with self._lock:
            self._worker_threads.add(t)
        t.start()
        return t

    def _prune_cards_locked(self) -> None:
        self._card_order = prune_vod_cards(self._cards, self._card_order)

    def _persist_jobs_locked(self) -> None:
        self._job_order = persist_vod_jobs(self._db, self._jobs, self._job_order, self._cancel_flags)

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def list_cards(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._cards[k].to_dict() for k in reversed(self._card_order) if k in self._cards]

    def list_jobs(self) -> List[Dict[str, Any]]:
        status_rank = {
            "downloading": 0,
            "muxing": 0,
            "preparing": 1,
            "queued": 2,
            "failed": 3,
            "cancelled": 4,
            "completed": 5,
        }
        with self._lock:
            ordered = [self._jobs[jid] for jid in self._job_order if jid in self._jobs]
            ordered.sort(key=lambda j: (status_rank.get(j.status, 9), j.created_at))
            return [j.to_dict() for j in ordered]

    def get_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def get_active_download_count(self) -> int:
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.status in ACTIVE_JOB_STATUSES)

    def _emit_card(self, card: VodCard) -> None:
        self._bus.emit("vod_card_update", card.to_dict())

    def _emit_job(self, snapshot: Dict[str, Any]) -> None:
        self._bus.emit("vod_job_update", snapshot)

    def remove_card(self, key: str) -> bool:
        with self._lock:
            if key not in self._cards:
                return False
            self._cards.pop(key, None)
            if key in self._card_order:
                self._card_order.remove(key)
        self._bus.emit("vod_card_removed", {"key": key})
        return True

    def clear_cards(self) -> None:
        with self._lock:
            self._cards.clear()
            self._card_order.clear()
        self._bus.emit("vod_cards_cleared", {})

    def analyze_links_async(self, raw_text: str, *, auto_enqueue: bool = True) -> Dict[str, Any]:
        entries, invalid_lines = parse_sullygnome_links(raw_text)
        if not entries:
            raise ValueError(
                "유효한 SullyGnome 방송 링크를 찾지 못했습니다. "
                "예: https://sullygnome.com/channel/스트리머ID/stream/방송ID"
            )

        created_cards: List[Dict[str, Any]] = []
        now = time.time()
        for entry in entries:
            card = VodCard(
                key=entry["key"],
                streamer_login=entry["login"],
                streamer_display_name=entry["login"],
                stream_id=entry["stream_id"],
                source_url=entry["url"],
                status="analyzing",
                reason="방송 정보 및 트위치 CDN 복구 가능 여부 분석 중...",
                created_at=now,
            )
            with self._lock:
                self._cards[card.key] = card
                if card.key in self._card_order:
                    self._card_order.remove(card.key)
                self._card_order.append(card.key)
                self._prune_cards_locked()
            self._emit_card(card)
            created_cards.append(card.to_dict())

        if not self._stopping_for_shutdown:
            self._spawn_tracked_thread(
                self._run_analyze_batch,
                args=(entries, auto_enqueue),
                name="vod-analyze",
            )

        return {
            "accepted": len(entries),
            "invalid_lines": invalid_lines,
            "cards": created_cards,
        }

    def _run_analyze_batch(self, entries: List[Dict[str, str]], auto_enqueue: bool) -> None:
        asyncio.run(self._analyze_batch_coro(entries, auto_enqueue))

    async def _analyze_batch_coro(self, entries: List[Dict[str, str]], auto_enqueue: bool) -> None:
        sem = asyncio.Semaphore(3)
        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9,ko;q=0.8"},
        ) as client:

            async def _process_one(entry: Dict[str, str]) -> None:
                async with sem:
                    if self._stopping_for_shutdown:
                        return
                    await self._analyze_single(client, entry, auto_enqueue)

            await asyncio.gather(*(_process_one(e) for e in entries))

    async def _analyze_single(
        self, client: httpx.AsyncClient, entry: Dict[str, str], auto_enqueue: bool
    ) -> None:
        key = entry["key"]
        login = entry["login"]
        stream_id = entry["stream_id"]
        url = entry["url"]

        display_name, tt_meta, vv_meta = await asyncio.gather(
            _fetch_gql_display_name(client, login),
            _fetch_twitchtracker_single(client, login, stream_id),
            _fetch_vodvod_single(client, login, stream_id),
        )

        started_at = None
        precision = "second"
        title = ""
        duration_sec = None

        for src in (vv_meta, tt_meta):
            if not src:
                continue
            if not started_at and src.get("started_at"):
                started_at = src["started_at"]
                precision = src.get("precision", "second")
            if not title and src.get("title"):
                title = src["title"]
            if not duration_sec and src.get("duration_seconds"):
                duration_sec = src["duration_seconds"]

        if not started_at:
            sg_meta = await _fetch_sullygnome_page(client, url)
            if sg_meta:
                if sg_meta.get("started_at"):
                    started_at = sg_meta["started_at"]
                    precision = sg_meta.get("precision", "second")
                if not title and sg_meta.get("title"):
                    title = sg_meta["title"]

        if not title:
            title = f"{display_name} 과거 방송 (#{stream_id})"

        if not started_at:
            card_snap = None
            with self._lock:
                card = self._cards.get(key)
                if card:
                    card.streamer_display_name = display_name
                    card.title = title
                    card.status = "expired"
                    card.reason = "방송 시작 시각 메타데이터를 가져오지 못해 CDN 복구 조회를 완료하지 못했습니다."
                    self._prune_cards_locked()
                    card_snap = card.to_dict()
            if card_snap:
                self._bus.emit("vod_card_update", card_snap)
            return

        probe = await _probe_cdn_hash(client, login, stream_id, started_at, precision)
        final_dur = probe.get("duration_seconds") or duration_sec
        final_started = probe.get("started_at") or started_at
        qualities: List[QualityVariant] = probe.get("qualities") or []
        default_q = probe.get("default_quality") or (qualities[0].id if qualities else None)

        save_dir = Path(self._resolve_target_dir(login))
        est_gb, disk_warn = check_disk_warning(save_dir, final_dur, default_q or "chunked")

        snapshot_card: Optional[VodCard] = None
        with self._lock:
            card = self._cards.get(key)
            if not card:
                return
            card.streamer_display_name = display_name
            card.title = title
            card.started_at = final_started
            card.duration_seconds = final_dur
            card.status = probe["status"]
            card.reason = probe["reason"]
            card.qualities = qualities
            card.default_quality = default_q
            card.total_segments = int(probe.get("total_segments") or 0)
            card.muted_segments = int(probe.get("muted_segments") or 0)
            card.muted_seconds_est = int(probe.get("muted_seconds_est") or 0)
            card.unmute_available = bool(probe.get("unmute_available", False))
            card.estimated_size_gb = est_gb
            card.disk_warning = disk_warn
            snapshot_card = card

        if auto_enqueue and snapshot_card.status in {"alive", "muted"} and snapshot_card.qualities:
            already_active = self._has_active_job_for_card(key)
            if not already_active:
                try:
                    best_q = snapshot_card.qualities[0]
                    job = self.enqueue_download(
                        {
                            "card_key": snapshot_card.key,
                            "streamer_login": snapshot_card.streamer_login,
                            "streamer_display_name": snapshot_card.streamer_display_name,
                            "title": snapshot_card.title,
                            "started_at": snapshot_card.started_at,
                            "duration_seconds": snapshot_card.duration_seconds,
                            "quality_id": best_q.id,
                            "quality_label": best_q.label,
                            "m3u8_url": best_q.m3u8_url,
                            "unmuted_m3u8_url": best_q.unmuted_m3u8_url,
                            "is_muted_source": snapshot_card.status == "muted",
                        }
                    )
                    with self._lock:
                        if key in self._cards:
                            self._cards[key].auto_enqueued_job_id = job.id
                except Exception as exc:
                    self._log(f"[VOD 자동 등록 실패] {snapshot_card.title}: {exc}")

        card_snap = None
        with self._lock:
            self._prune_cards_locked()
            card = self._cards.get(key)
            if card:
                card_snap = card.to_dict()
        if card_snap:
            self._bus.emit("vod_card_update", card_snap)

    def _has_active_job_for_card(self, card_key: str) -> bool:
        with self._lock:
            for j in self._jobs.values():
                if j.card_key == card_key and j.status in ACTIVE_JOB_STATUSES:
                    return True
        return False

    def _resolve_target_dir(self, streamer_login: str) -> str:
        cfg = self._config.get_all()
        return resolve_streamer_save_dir(
            str(cfg.get("output_dir") or str(DEFAULT_RECORDINGS_DIR)),
            streamer_login,
            use_subfolder=bool(cfg.get("use_streamer_subfolder", True)),
        )

    def enqueue_download(self, payload: Dict[str, Any]) -> DownloadJob:
        ffmpeg_exe = find_ffmpeg_exe()
        if not ffmpeg_exe:
            raise RuntimeError("FFmpeg 실행 파일을 찾을 수 없어 MP4 다운로드·병합을 시작할 수 없습니다.")

        m3u8_url = str(payload.get("m3u8_url") or "").strip()
        if not m3u8_url:
            raise ValueError("다운로드할 스트림 URL(m3u8)이 비어 있습니다.")

        streamer_login = str(payload.get("streamer_login") or "twitch").strip().lower()
        duration_seconds = payload.get("duration_seconds")
        quality_id = str(payload.get("quality_id") or "chunked")
        target_dir = Path(self._resolve_target_dir(streamer_login))
        _, disk_warn = check_disk_warning(target_dir, duration_seconds, quality_id)

        auto_unmute = payload.get("auto_unmute")
        if auto_unmute is None:
            auto_unmute = bool(self._config.get("vod_auto_unmute", True))

        now = time.time()
        job_id = uuid.uuid4().hex[:10]
        job = DownloadJob(
            id=job_id,
            card_key=str(payload.get("card_key") or job_id),
            streamer_login=streamer_login,
            streamer_display_name=str(payload.get("streamer_display_name") or streamer_login),
            title=str(payload.get("title") or "트위치 지난 방송"),
            started_at=payload.get("started_at"),
            duration_seconds=int(duration_seconds) if duration_seconds else None,
            quality_id=quality_id,
            quality_label=str(payload.get("quality_label") or quality_id),
            m3u8_url=m3u8_url,
            unmuted_m3u8_url=payload.get("unmuted_m3u8_url"),
            auto_unmute=bool(auto_unmute),
            is_muted_source=bool(payload.get("is_muted_source")),
            status="queued",
            phase_message="대기 중 (순차 대기열)",
            disk_warning=disk_warn,
            created_at=now,
            updated_at=now,
        )

        with self._lock:
            self._jobs[job_id] = job
            self._job_order.append(job_id)
            self._cancel_flags[job_id] = threading.Event()
            self._persist_jobs_locked()
            snap = job.to_dict()

        self._log(f"[VOD 대기열 등록] @{streamer_login} · {job.title} ({job.quality_label})")
        self._emit_job(snap)
        self._wake_event.set()
        return job

    def cancel_job(self, job_id: str) -> Optional[DownloadJob]:
        proc_to_terminate: Optional[subprocess.Popen] = None
        cleanup_streamer: Optional[str] = None
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.status in FINISHED_JOB_STATUSES:
                return job
            flag = self._cancel_flags.get(job_id)
            if flag:
                flag.set()
            proc_to_terminate = self._active_procs.get(job_id)
            if job.status == "queued":
                job.status = "cancelled"
                job.phase_message = "취소됨"
                cleanup_streamer = job.streamer_login
            else:
                job.phase_message = "취소 및 임시 파일 정리 중..."
            job.updated_at = time.time()
            self._persist_jobs_locked()
            snap = job.to_dict()

        if proc_to_terminate:
            terminate_process(proc_to_terminate)
        if cleanup_streamer:
            target_dir = Path(self._resolve_target_dir(cleanup_streamer))
            shutil.rmtree(target_dir / f".tmp_vod_{job_id}", ignore_errors=True)
        self._emit_job(snap)
        return job

    def retry_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.status not in {"failed", "cancelled"}:
                return job
            streamer_login = job.streamer_login
            duration_seconds = job.duration_seconds
            quality_id = job.quality_id

        target_dir = Path(self._resolve_target_dir(streamer_login))
        _, disk_warn = check_disk_warning(target_dir, duration_seconds, quality_id)

        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status not in {"failed", "cancelled"}:
                return job
            job.status = "queued"
            job.phase_message = "재시도 대기 중..."
            job.progress = 0.0
            job.downloaded_segments = 0
            job.total_segments = 0
            job.downloaded_bytes = 0
            job.speed_bps = 0.0
            job.unmuted_segments_recovered = 0
            job.muted_segments_kept = 0
            job.error = None
            job.output_path = None
            job.output_filename = None
            job.file_size_bytes = 0
            job.disk_warning = disk_warn
            job.updated_at = time.time()
            self._cancel_flags[job_id] = threading.Event()
            self._persist_jobs_locked()
            snap = job.to_dict()
        self._emit_job(snap)
        self._wake_event.set()
        return job

    def remove_job(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status in {"preparing", "downloading", "muxing"}:
                return False
            self._jobs.pop(job_id, None)
            if job_id in self._job_order:
                self._job_order.remove(job_id)
            self._cancel_flags.pop(job_id, None)
            self._persist_jobs_locked()
        self._bus.emit("vod_job_removed", {"id": job_id})
        return True

    def clear_finished_jobs(self) -> int:
        removed_ids: List[str] = []
        with self._lock:
            for jid in list(self._job_order):
                job = self._jobs.get(jid)
                if job and job.status in FINISHED_JOB_STATUSES:
                    removed_ids.append(jid)
                    self._jobs.pop(jid, None)
                    self._cancel_flags.pop(jid, None)
            if removed_ids:
                removed_set = set(removed_ids)
                self._job_order = [jid for jid in self._job_order if jid not in removed_set]
                self._persist_jobs_locked()
        for jid in removed_ids:
            self._bus.emit("vod_job_removed", {"id": jid})
        return len(removed_ids)

    def notify_settings_changed(self) -> None:
        self._wake_event.set()

    def _update_job(self, job_id: str, **changes: Any) -> Optional[Dict[str, Any]]:
        persist = "status" in changes
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            for k, v in changes.items():
                setattr(job, k, v)
            job.updated_at = time.time()
            if persist:
                self._persist_jobs_locked()
            snap = job.to_dict()
        self._emit_job(snap)
        return snap

    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=1.0)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break

            while not self._stop_event.is_set():
                max_conc = max(1, min(2, int(self._config.get("vod_max_concurrent", 1) or 1)))
                next_job_id: Optional[str] = None
                snap: Dict[str, Any] = {}
                with self._lock:
                    if self._running_count >= max_conc:
                        break
                    for jid in self._job_order:
                        job = self._jobs.get(jid)
                        if job and job.status == "queued":
                            job.status = "preparing"
                            job.phase_message = "플레이리스트 분석 중..."
                            job.updated_at = time.time()
                            self._running_count += 1
                            next_job_id = jid
                            snap = job.to_dict()
                            break
                if not next_job_id:
                    break
                self._emit_job(snap)
                self._spawn_tracked_thread(
                    self._run_job_thread,
                    args=(next_job_id,),
                    name=f"vod-dl-{next_job_id}",
                )

    def _run_job_thread(self, job_id: str) -> None:
        try:
            job = self.get_job(job_id)
            if not job:
                return
            cancel_flag = self._cancel_flags.get(job_id) or threading.Event()
            target_dir = Path(self._resolve_target_dir(job.streamer_login))

            def _register_proc(proc: subprocess.Popen) -> None:
                with self._lock:
                    self._active_procs[job_id] = proc

            asyncio.run(
                execute_vod_job(
                    job,
                    target_dir=target_dir,
                    root_output_dir=self._config.get_output_dir(),
                    muted_ranges_path=self._muted_ranges_path,
                    db_path=self._db_path,
                    cancel_flag=cancel_flag,
                    is_stopping=lambda: self._stopping_for_shutdown,
                    update_job=self._update_job,
                    register_process=_register_proc,
                    on_log=self._log,
                    on_library_changed=self._on_library_changed,
                )
            )
        except Exception as exc:
            self._update_job(
                job_id,
                status="failed",
                phase_message="다운로드 실패",
                error=str(exc) or "알 수 없는 오류가 발생했습니다.",
                speed_bps=0.0,
            )
            self._log(f"[VOD 실패] job={job_id}: {exc}")
        finally:
            with self._lock:
                self._running_count = max(0, self._running_count - 1)
                self._active_procs.pop(job_id, None)
            self._wake_event.set()

    def shutdown(self) -> None:
        """Pause active downloads cleanly on shutdown while preserving .tmp_vod_* for automatic resume."""
        self._stopping_for_shutdown = True
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            procs = list(self._active_procs.values())
            for j in self._jobs.values():
                if j.status in ACTIVE_JOB_STATUSES:
                    j.status = "queued"
                    j.speed_bps = 0.0
                    j.phase_message = "일시정지됨 (재시작 시 이어받기)"
            self._persist_jobs_locked()

        for proc in procs:
            terminate_process(proc)

        with self._lock:
            threads = list(self._worker_threads)
        if self._dispatcher.is_alive():
            threads.append(self._dispatcher)

        deadline = time.monotonic() + 5.0
        cur_thread = threading.current_thread()
        for t in threads:
            if t is cur_thread or not t.is_alive():
                continue
            remaining = max(0.05, deadline - time.monotonic())
            t.join(timeout=min(2.0, remaining))

        with self._lock:
            self._persist_jobs_locked()
