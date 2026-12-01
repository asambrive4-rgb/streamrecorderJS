# -*- coding: utf-8 -*-
"""SullyGnome-centric Twitch VOD Recovery, CDN Probing, and Large-File Safe Downloader."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from .config import (
    CREATE_NO_WINDOW,
    DEFAULT_RECORDINGS_DIR,
    PROJECT_ROOT,
    ConfigStore,
    find_ffmpeg_exe,
    get_disk_space_info,
    resolve_streamer_save_dir,
)
from .db import AppStateDB, resolve_db_path
from .events import EventBus
from .utils import (
    DEFAULT_MUTED_RANGES_FILE,
    TWITCH_GQL_URL,
    TWITCH_PUBLIC_CLIENT_ID,
    USER_AGENT,
    WINDOWS_FORBIDDEN_RE,
    MutedRangesStore,
    muted_ranges_store,
)
from .vod_probe import (
    CLOUDFRONT_DOMAINS,
    QUALITY_CANDIDATES,
    SULLYGNOME_STREAM_RE,
    TWITCH_CLIENT_ID,
    WINDOWS_RESERVED_NAMES,
    QualityVariant,
    _extract_twitchtracker_title,
    _fetch_gql_display_name,
    _fetch_sullygnome_page,
    _fetch_twitchtracker_single,
    _fetch_vodvod_single,
    _probe_cdn_hash,
    analyze_media_playlist,
    build_output_path,
    compute_cdn_key,
    compute_merged_muted_ranges,
    derive_muted_fallbacks,
    derive_unmute_candidates,
    parse_hls_for_download,
    parse_sullygnome_links,
    sanitize_filename,
)

logger = logging.getLogger("streamrecorderJS.vod")

VOD_QUEUE_STATE_FILE = PROJECT_ROOT / "vod_queue_state.json"
MUTED_RANGES_FILE = DEFAULT_MUTED_RANGES_FILE

ACTIVE_JOB_STATUSES = frozenset({"queued", "preparing", "downloading", "muxing"})
FINISHED_JOB_STATUSES = frozenset({"completed", "failed", "cancelled"})
MAX_FINISHED_CARDS = 100
MAX_FINISHED_JOBS = 100


@dataclass
class VodCard:
    key: str
    streamer_login: str
    streamer_display_name: str
    stream_id: str
    source_url: str
    title: str = "방송 정보 분석 중..."
    started_at: Optional[str] = None
    duration_seconds: Optional[int] = None
    status: str = "analyzing"  # "analyzing" | "alive" | "muted" | "blocked_403" | "expired"
    reason: str = "SullyGnome 링크 및 트위치 CDN 복구 가능 여부 확인 중..."
    qualities: List[QualityVariant] = field(default_factory=list)
    default_quality: Optional[str] = None
    total_segments: int = 0
    muted_segments: int = 0
    muted_seconds_est: int = 0
    unmute_available: bool = False
    estimated_size_gb: Optional[float] = None
    disk_warning: Optional[str] = None
    auto_enqueued_job_id: Optional[str] = None
    created_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["qualities"] = [q.to_dict() for q in self.qualities]
        return d


@dataclass
class DownloadJob:
    id: str
    card_key: str
    streamer_login: str
    streamer_display_name: str
    title: str
    started_at: Optional[str]
    duration_seconds: Optional[int]
    quality_id: str
    quality_label: str
    m3u8_url: str
    unmuted_m3u8_url: Optional[str]
    auto_unmute: bool
    is_muted_source: bool
    status: str = "queued"  # "queued" | "preparing" | "downloading" | "muxing" | "completed" | "failed" | "cancelled"
    phase_message: str = "대기 중 (순차 대기열)"
    progress: float = 0.0
    downloaded_segments: int = 0
    total_segments: int = 0
    downloaded_bytes: int = 0
    speed_bps: float = 0.0
    unmuted_segments_recovered: int = 0
    muted_segments_kept: int = 0
    output_path: Optional[str] = None
    output_filename: Optional[str] = None
    file_size_bytes: int = 0
    disk_warning: Optional[str] = None
    error: Optional[str] = None
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def save_video_muted_ranges(
    root_dir: Path,
    video_path: Path,
    muted_ranges: List[List[float]],
    store_path: Path = MUTED_RANGES_FILE,
    *,
    db_path: Optional[Path] = None,
) -> None:
    """Persist copyright-muted [start, end] intervals for a downloaded VOD MP4."""
    if not muted_ranges:
        return
    try:
        rel_key = video_path.resolve().relative_to(root_dir.resolve()).as_posix()
    except ValueError:
        rel_key = video_path.name
    target_path = Path(store_path)
    store = (
        muted_ranges_store
        if db_path is None and target_path.resolve() == DEFAULT_MUTED_RANGES_FILE.resolve()
        else MutedRangesStore(target_path, db_path=db_path)
    )
    store.save_ranges(rel_key, muted_ranges)


def estimate_disk_requirement_gb(duration_seconds: Optional[int], quality_id: str = "chunked") -> Tuple[float, float]:
    """Return (estimated_mp4_gb, recommended_free_gb_for_temp_and_mux)."""
    dur = duration_seconds if (duration_seconds and duration_seconds > 0) else 3600
    hours = dur / 3600.0
    qid = (quality_id or "chunked").lower()
    if qid == "audio_only":
        gb_per_hour = 0.08
    elif "480" in qid or "360" in qid or "160" in qid:
        gb_per_hour = 0.8
    elif "720" in qid:
        gb_per_hour = 1.6
    else:
        # Source / 1080p60 (~6-8 Mbps -> ~2.7-3.2 GB/hr)
        gb_per_hour = 2.9
    est_mp4 = round(max(0.1, hours * gb_per_hour), 2)
    # Temp segments + final MP4 exist simultaneously during FFmpeg muxing
    needed = round(max(0.5, est_mp4 * 2.15), 2)
    return est_mp4, needed


def check_disk_warning(target_dir: Path, duration_seconds: Optional[int], quality_id: str = "chunked") -> Tuple[float, Optional[str]]:
    est_mp4, needed_gb = estimate_disk_requirement_gb(duration_seconds, quality_id)
    info = get_disk_space_info(target_dir)
    free_gb = float(info.get("free_gb") or 0.0)
    if free_gb > 0 and free_gb < needed_gb:
        drive = info.get("drive") or "저장 드라이브"
        return (
            est_mp4,
            f"디스크 공간 부족 위험: {drive} 여유 {free_gb:.1f} GB (예상 파일 {est_mp4:.1f} GB · 임시+병합 권장 {needed_gb:.1f} GB 이상)",
        )
    return est_mp4, None


def _terminate_process(proc: Optional[subprocess.Popen]) -> None:
    """Terminate a subprocess gracefully, falling back to kill() if it does not exit in time."""
    if not proc or proc.poll() is not None:
        return
    try:
        proc.terminate()
    except Exception:
        return
    try:
        proc.wait(timeout=3.0)
        return
    except subprocess.TimeoutExpired:
        pass
    except Exception:
        return
    try:
        proc.kill()
        proc.wait(timeout=2.0)
    except Exception:
        pass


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

        self._load_persisted_jobs()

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
        finished_keys = [
            k for k in self._card_order
            if k in self._cards and self._cards[k].status != "analyzing"
        ]
        excess = len(finished_keys) - MAX_FINISHED_CARDS
        if excess <= 0:
            return
        to_remove = set(finished_keys[:excess])
        for k in to_remove:
            self._cards.pop(k, None)
        self._card_order = [k for k in self._card_order if k not in to_remove]

    def _prune_jobs_locked(self) -> None:
        finished_ids = [
            jid for jid in self._job_order
            if jid in self._jobs and self._jobs[jid].status in FINISHED_JOB_STATUSES
        ]
        excess = len(finished_ids) - MAX_FINISHED_JOBS
        if excess <= 0:
            return
        finished_ids.sort(
            key=lambda jid: (
                self._jobs[jid].updated_at or self._jobs[jid].created_at,
                self._jobs[jid].created_at,
            )
        )
        to_remove = set(finished_ids[:excess])
        for jid in to_remove:
            self._jobs.pop(jid, None)
            self._cancel_flags.pop(jid, None)
        self._job_order = [jid for jid in self._job_order if jid not in to_remove]

    def _persist_jobs_locked(self) -> None:
        self._prune_jobs_locked()
        try:
            rows = []
            for idx, jid in enumerate(self._job_order):
                job = self._jobs.get(jid)
                if job is None:
                    continue
                payload = job.to_dict()
                rows.append((
                    job.id,
                    idx,
                    job.status,
                    json.dumps(payload, ensure_ascii=False),
                    float(job.updated_at or job.created_at or time.time()),
                ))
            with self._db.transaction() as conn:
                conn.execute("DELETE FROM vod_jobs")
                if rows:
                    conn.executemany(
                        "INSERT INTO vod_jobs(id, sort_idx, status, payload_json, updated_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        rows,
                    )
        except Exception as exc:
            logger.warning("Failed to persist VOD queue state to SQLite: %s", exc)

    def _migrate_legacy_json(self) -> None:
        def _importer(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            raw_jobs = parsed.get("jobs") or []
            conn.execute("DELETE FROM vod_jobs")
            idx = 0
            for item in raw_jobs:
                if not isinstance(item, dict) or not item.get("id") or not item.get("m3u8_url"):
                    continue
                conn.execute(
                    "INSERT INTO vod_jobs(id, sort_idx, status, payload_json, updated_at) "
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

        def _verifier(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            raw_jobs = parsed.get("jobs") or []
            expected = sum(1 for it in raw_jobs if isinstance(it, dict) and it.get("id") and it.get("m3u8_url"))
            row = conn.execute("SELECT COUNT(*) AS cnt FROM vod_jobs").fetchone()
            if row is None or int(row["cnt"]) < expected:
                raise RuntimeError("VodRecoveryService SQLite migration integrity check failed")

        self._db.migrate_json_if_needed("vod_queue", self._queue_state_path, _importer, _verifier)

    def _load_persisted_jobs(self) -> None:
        self._migrate_legacy_json()
        try:
            with self._db.read() as conn:
                rows = conn.execute(
                    "SELECT payload_json FROM vod_jobs ORDER BY sort_idx ASC"
                ).fetchall()
            if not rows:
                return
            resumed_cnt = 0
            valid_fields = {f.name for f in DownloadJob.__dataclass_fields__.values()}
            for row in rows:
                try:
                    item = json.loads(row["payload_json"])
                except Exception:
                    continue
                if not isinstance(item, dict) or not item.get("id") or not item.get("m3u8_url"):
                    continue
                filtered = {k: v for k, v in item.items() if k in valid_fields}
                job = DownloadJob(**filtered)
                if job.status in ACTIVE_JOB_STATUSES:
                    job.status = "queued"
                    job.speed_bps = 0.0
                    job.phase_message = "이어받기 자동 재개 대기 중..."
                    resumed_cnt += 1
                self._jobs[job.id] = job
                self._job_order.append(job.id)
                self._cancel_flags[job.id] = threading.Event()
            self._prune_jobs_locked()
            if resumed_cnt > 0:
                self._log(f"[VOD 이어받기] 이전 대기열 {resumed_cnt}건 자동 재개 준비")
        except Exception as exc:
            logger.warning("Failed to load persisted VOD queue from SQLite: %s", exc)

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

        # Pick best metadata across TwitchTracker and vodvod.top, falling back to SullyGnome page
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

        # Auto-enqueue recoverable broadcasts immediately when requested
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
            _terminate_process(proc_to_terminate)
        if cleanup_streamer:
            # Perform potentially slow recursive directory deletion outside self._lock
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
            asyncio.run(self._execute_job(job_id))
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

    async def _execute_job(self, job_id: str) -> None:
        job = self.get_job(job_id)
        if not job:
            return
        cancel_flag = self._cancel_flags.get(job_id) or threading.Event()
        ffmpeg_exe = find_ffmpeg_exe()
        if not ffmpeg_exe:
            self._update_job(
                job_id,
                status="failed",
                phase_message="FFmpeg 누락",
                error="MP4 병합에 필요한 FFmpeg가 감지되지 않았습니다.",
            )
            return

        target_dir = Path(self._resolve_target_dir(job.streamer_login))
        target_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = target_dir / f".tmp_vod_{job_id}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        # Clean up any incomplete .part files left by an interrupted session
        for part_f in tmp_dir.glob("*.part"):
            part_f.unlink(missing_ok=True)

        out_path = build_output_path(
            target_dir,
            job.streamer_login,
            job.title,
            job.started_at,
            job.quality_id,
        )
        preserve_tmp_for_resume = False

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=25.0, write=10.0, pool=10.0),
                follow_redirects=True,
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=12),
                headers={"User-Agent": USER_AGENT},
            ) as client:
                playlist_url = job.m3u8_url
                m3u8_text = ""

                if job.auto_unmute and job.unmuted_m3u8_url:
                    try:
                        r_unm = await client.get(job.unmuted_m3u8_url)
                        if r_unm.status_code == 200 and "#EXTM3U" in r_unm.text:
                            playlist_url = job.unmuted_m3u8_url
                            m3u8_text = r_unm.text
                    except Exception:
                        pass

                if not m3u8_text:
                    r_pl = await client.get(playlist_url)
                    if r_pl.status_code == 403:
                        raise RuntimeError(
                            "트위치 CDN에서 HTTP 403(한국 IP VOD 지역 제한 등 접근 차단)이 반환되어 다운로드할 수 없습니다."
                        )
                    if r_pl.status_code != 200 or "#EXTM3U" not in r_pl.text:
                        raise RuntimeError(
                            f"트위치 CDN 플레이리스트를 불러오지 못했습니다 (HTTP {r_pl.status_code})."
                        )
                    m3u8_text = r_pl.text

                if cancel_flag.is_set() or self._stopping_for_shutdown:
                    if self._stopping_for_shutdown:
                        preserve_tmp_for_resume = True
                        self._update_job(job_id, status="queued", phase_message="서버 종료로 일시정지 (재시작 시 이어받기)", speed_bps=0.0)
                    else:
                        self._update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                    return

                template_lines, init_map, segments = parse_hls_for_download(m3u8_text, playlist_url)
                if not segments:
                    raise RuntimeError("플레이리스트에서 다운로드할 영상 세그먼트를 찾지 못했습니다.")

                total_segs = len(segments)
                self._update_job(
                    job_id,
                    status="downloading",
                    total_segments=total_segs,
                    phase_message=f"다운로드 준비 중 (0 / {total_segs:,})",
                    progress=1.0,
                )

                if init_map:
                    remote_map, local_map = init_map
                    map_dest = tmp_dir / local_map
                    if not (map_dest.is_file() and map_dest.stat().st_size > 0):
                        ok_map = await self._download_binary_with_retry(
                            client, remote_map, map_dest, cancel_flag
                        )
                        if not ok_map:
                            if self._stopping_for_shutdown:
                                preserve_tmp_for_resume = True
                                self._update_job(job_id, status="queued", phase_message="서버 종료로 일시정지 (재시작 시 이어받기)", speed_bps=0.0)
                                return
                            if cancel_flag.is_set():
                                self._update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                                return
                            raise RuntimeError("초기화 세그먼트(init.mp4) 다운로드에 실패했습니다.")

                seg_files: Dict[int, str] = {}
                muted_indices: set[int] = set()
                failed_segments: List[int] = []
                downloaded_count = 0
                resumed_count = 0
                total_bytes = 0
                newly_downloaded_bytes = 0
                unmuted_recovered = 0
                muted_kept = 0
                unmuted_403_streak = 0
                start_time = time.monotonic()
                last_emit = 0.0

                async def _process_segment(idx: int, remote_url: str, orig_uri: str, _dur: float) -> None:
                    nonlocal downloaded_count, resumed_count, total_bytes, newly_downloaded_bytes
                    nonlocal unmuted_recovered, muted_kept, unmuted_403_streak, last_emit
                    if cancel_flag.is_set() or self._stopping_for_shutdown:
                        return

                    ext = Path(urllib.parse.urlparse(orig_uri).path).suffix or ".ts"
                    local_name = f"seg_{idx:06d}{ext}"
                    dest = tmp_dir / local_name
                    is_muted_tagged = "-muted." in orig_uri
                    is_unmuted_tagged = "-unmuted." in orig_uri

                    # Resume: reuse already-downloaded intact segment without re-fetching!
                    if dest.is_file():
                        existing_sz = dest.stat().st_size
                        if existing_sz > 0:
                            seg_files[idx] = local_name
                            downloaded_count += 1
                            resumed_count += 1
                            total_bytes += existing_sz
                            if is_muted_tagged or is_unmuted_tagged:
                                muted_kept += 1
                                muted_indices.add(idx)
                            return

                    # Construct urls_to_try inside the bounded worker right before fetching
                    # so the unmuted_403_streak >= 5 circuit breaker takes effect immediately.
                    urls_to_try: List[Tuple[str, bool]] = []
                    if is_muted_tagged:
                        if job.auto_unmute and unmuted_403_streak < 5:
                            for cand_uri in derive_unmute_candidates(orig_uri):
                                urls_to_try.append((urllib.parse.urljoin(playlist_url, cand_uri), True))
                        urls_to_try.append((remote_url, False))
                    elif is_unmuted_tagged:
                        fallbacks = [
                            (urllib.parse.urljoin(playlist_url, fb_uri), False)
                            for fb_uri in derive_muted_fallbacks(orig_uri)
                        ]
                        if job.auto_unmute and unmuted_403_streak < 5:
                            urls_to_try.append((remote_url, True))
                            urls_to_try.extend(fallbacks)
                        else:
                            urls_to_try.extend(fallbacks)
                            urls_to_try.append((remote_url, True))
                    else:
                        urls_to_try.append((remote_url, False))

                    written_bytes = 0
                    used_unmute = False
                    succeeded = False
                    for pos, (cand_url, is_unmute_try) in enumerate(urls_to_try):
                        if cancel_flag.is_set() or self._stopping_for_shutdown:
                            return
                        has_fallback = pos + 1 < len(urls_to_try)
                        retries = 1 if (is_unmute_try and has_fallback) else 3
                        size = await self._download_binary_with_retry(
                            client, cand_url, dest, cancel_flag, retries=retries
                        )
                        if size > 0:
                            written_bytes = size
                            used_unmute = is_unmute_try
                            succeeded = True
                            if is_unmute_try:
                                unmuted_403_streak = 0
                            break
                        if is_unmute_try and has_fallback:
                            unmuted_403_streak += 1

                    if cancel_flag.is_set() or self._stopping_for_shutdown:
                        return

                    if succeeded:
                        seg_files[idx] = local_name
                        downloaded_count += 1
                        total_bytes += written_bytes
                        newly_downloaded_bytes += written_bytes
                        if is_muted_tagged or is_unmuted_tagged:
                            if used_unmute:
                                unmuted_recovered += 1
                            else:
                                muted_kept += 1
                                muted_indices.add(idx)
                    else:
                        failed_segments.append(idx)

                    now_mono = time.monotonic()
                    if (now_mono - last_emit) >= 0.4 or downloaded_count == total_segs:
                        last_emit = now_mono
                        elapsed = max(0.1, now_mono - start_time)
                        speed = newly_downloaded_bytes / elapsed
                        pct = 1.0 + (downloaded_count / total_segs) * 93.0
                        msg = (
                            f"이어받기 중 ({downloaded_count:,} / {total_segs:,} · 기존 {resumed_count:,}재사용)"
                            if resumed_count > 0
                            else f"다운로드 중 ({downloaded_count:,} / {total_segs:,})"
                        )
                        self._update_job(
                            job_id,
                            downloaded_segments=downloaded_count,
                            downloaded_bytes=total_bytes,
                            speed_bps=speed,
                            unmuted_segments_recovered=unmuted_recovered,
                            muted_segments_kept=muted_kept,
                            progress=round(min(94.0, pct), 1),
                            phase_message=msg,
                        )

                seg_iter = iter(segments)

                async def _worker() -> None:
                    for idx, remote_url, orig_uri, dur in seg_iter:
                        if cancel_flag.is_set() or self._stopping_for_shutdown:
                            break
                        await _process_segment(idx, remote_url, orig_uri, dur)

                worker_count = min(8, len(segments))
                await asyncio.gather(*(_worker() for _ in range(worker_count)))

                if self._stopping_for_shutdown:
                    preserve_tmp_for_resume = True
                    pct = round(min(94.0, 1.0 + (downloaded_count / max(1, total_segs)) * 93.0), 1)
                    self._update_job(
                        job_id,
                        status="queued",
                        downloaded_segments=downloaded_count,
                        downloaded_bytes=total_bytes,
                        progress=pct,
                        phase_message=f"일시정지됨 ({downloaded_count:,}/{total_segs:,} · 재시작 시 이어받기)",
                        speed_bps=0.0,
                    )
                    return

                if cancel_flag.is_set():
                    self._update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                    return

                if not seg_files or (len(failed_segments) / total_segs) > 0.05:
                    raise RuntimeError(
                        f"일부 영상 구간 손실로 다운로드가 중단되었습니다 "
                        f"(실패 {len(failed_segments)} / 전체 {total_segs} 구간)."
                    )

                local_m3u8_lines: List[str] = []
                i_line = 0
                while i_line < len(template_lines):
                    ln = template_lines[i_line]
                    if (
                        ln.startswith("#EXTINF:")
                        and i_line + 1 < len(template_lines)
                        and template_lines[i_line + 1].startswith("__SEG_")
                    ):
                        seg_idx = int(template_lines[i_line + 1].split("_")[3])
                        if seg_idx in seg_files:
                            local_m3u8_lines.append(ln)
                            local_m3u8_lines.append(seg_files[seg_idx])
                        i_line += 2
                        continue
                    if ln.startswith("__SEG_"):
                        seg_idx = int(ln.split("_")[3])
                        if seg_idx in seg_files:
                            local_m3u8_lines.append(seg_files[seg_idx])
                    else:
                        local_m3u8_lines.append(ln)
                    i_line += 1

                local_playlist = tmp_dir / "local_playlist.m3u8"
                await asyncio.to_thread(
                    local_playlist.write_text,
                    "\n".join(local_m3u8_lines) + "\n",
                    "utf-8",
                )

            self._update_job(
                job_id,
                status="muxing",
                progress=95.0,
                speed_bps=0.0,
                phase_message="MP4 무손실 병합 중...",
            )

            sample_file = next(iter(seg_files.values()))
            is_ts = sample_file.lower().endswith(".ts")
            cmd = [
                ffmpeg_exe,
                "-y",
                "-hide_banner",
                "-loglevel", "error",
                "-protocol_whitelist", "file,crypto,data",
                "-allowed_extensions", "ALL",
                "-i", str(local_playlist),
                "-c", "copy",
            ]
            if is_ts:
                cmd.extend(["-bsf:a", "aac_adtstoasc"])
            cmd.extend(["-movflags", "+faststart", str(out_path)])

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
            )
            with self._lock:
                self._active_procs[job_id] = proc

            _, stderr_bytes = await asyncio.to_thread(proc.communicate)

            if self._stopping_for_shutdown:
                preserve_tmp_for_resume = True
                out_path.unlink(missing_ok=True)
                self._update_job(
                    job_id,
                    status="queued",
                    progress=94.0,
                    phase_message="병합 전 일시정지됨 (재시작 시 바로 MP4 병합)",
                    speed_bps=0.0,
                )
                return

            if cancel_flag.is_set():
                out_path.unlink(missing_ok=True)
                self._update_job(job_id, status="cancelled", phase_message="취소됨")
                return

            if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
                err_msg = (stderr_bytes or b"").decode("utf-8", errors="ignore").strip()
                out_path.unlink(missing_ok=True)
                raise RuntimeError(f"MP4 병합 실패: {err_msg[:220] if err_msg else f'코드 {proc.returncode}'}")

            # Save copyright-muted intervals for the streaming player's muted-zone badge
            muted_ranges = compute_merged_muted_ranges(segments, seg_files, muted_indices)
            if muted_ranges:
                save_video_muted_ranges(
                    self._config.get_output_dir(),
                    out_path,
                    muted_ranges,
                    store_path=self._muted_ranges_path,
                    db_path=self._db_path,
                )

            final_size = out_path.stat().st_size
            summary = "MP4 저장 완료"
            if unmuted_recovered > 0:
                summary += f" (음소거 {unmuted_recovered}구간 복구)"
            elif muted_kept > 0 and job.is_muted_source:
                summary += f" (음소거 {muted_kept}구간 원본 폴백)"
            if failed_segments:
                summary += f" · 경미 손실 {len(failed_segments)}구간 건너뜀"

            self._update_job(
                job_id,
                status="completed",
                progress=100.0,
                phase_message=summary,
                output_path=str(out_path),
                output_filename=out_path.name,
                file_size_bytes=final_size,
                speed_bps=0.0,
                error=None,
            )
            self._log(f"[VOD 저장 완료] {out_path.name}")
            if self._on_library_changed:
                self._on_library_changed()
        finally:
            if not preserve_tmp_for_resume:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    async def _download_binary_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        dest: Path,
        cancel_flag: threading.Event,
        retries: int = 3,
    ) -> int:
        part_dest = dest.with_suffix(dest.suffix + ".part")

        def _write_sync(payload: bytes) -> int:
            part_dest.write_bytes(payload)
            os.replace(part_dest, dest)
            return len(payload)

        for attempt in range(retries):
            if cancel_flag.is_set() or self._stopping_for_shutdown:
                return 0
            try:
                resp = await client.get(url)
                if resp.status_code == 200 and resp.content:
                    return await asyncio.to_thread(_write_sync, resp.content)
                if resp.status_code in {403, 404, 410}:
                    return 0
            except Exception:
                await asyncio.to_thread(part_dest.unlink, missing_ok=True)
            if attempt + 1 < retries:
                await asyncio.sleep(0.5 * (attempt + 1))
        await asyncio.to_thread(part_dest.unlink, missing_ok=True)
        return 0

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
            _terminate_process(proc)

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


__all__ = [
    "ACTIVE_JOB_STATUSES",
    "CLOUDFRONT_DOMAINS",
    "DownloadJob",
    "FINISHED_JOB_STATUSES",
    "MAX_FINISHED_CARDS",
    "MAX_FINISHED_JOBS",
    "MUTED_RANGES_FILE",
    "QUALITY_CANDIDATES",
    "QualityVariant",
    "SULLYGNOME_STREAM_RE",
    "TWITCH_CLIENT_ID",
    "TWITCH_GQL_URL",
    "TWITCH_PUBLIC_CLIENT_ID",
    "USER_AGENT",
    "VOD_QUEUE_STATE_FILE",
    "VodCard",
    "VodRecoveryService",
    "WINDOWS_FORBIDDEN_RE",
    "WINDOWS_RESERVED_NAMES",
    "_extract_twitchtracker_title",
    "_fetch_gql_display_name",
    "_fetch_sullygnome_page",
    "_fetch_twitchtracker_single",
    "_fetch_vodvod_single",
    "_probe_cdn_hash",
    "analyze_media_playlist",
    "build_output_path",
    "check_disk_warning",
    "compute_cdn_key",
    "compute_merged_muted_ranges",
    "derive_muted_fallbacks",
    "derive_unmute_candidates",
    "estimate_disk_requirement_gb",
    "parse_hls_for_download",
    "parse_sullygnome_links",
    "sanitize_filename",
    "save_video_muted_ranges",
]
