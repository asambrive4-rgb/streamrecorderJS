# -*- coding: utf-8 -*-
# 역할: VOD 카드·다운로드 작업 모델, 디스크 용량 추정, 음소거 구간 및 작업 상태 SQLite 영속화
"""VOD models, disk estimation, muted-ranges persistence, and SQLite job store."""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import PROJECT_ROOT, get_disk_space_info
from .db import AppStateDB
from .utils import DEFAULT_MUTED_RANGES_FILE, MutedRangesStore, muted_ranges_store
from .vod_probe import QualityVariant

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
        gb_per_hour = 2.9
    est_mp4 = round(max(0.1, hours * gb_per_hour), 2)
    needed = round(max(0.5, est_mp4 * 2.15), 2)
    return est_mp4, needed


def check_disk_warning(
    target_dir: Path, duration_seconds: Optional[int], quality_id: str = "chunked"
) -> Tuple[float, Optional[str]]:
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


def prune_vod_cards(
    cards: Dict[str, VodCard],
    card_order: List[str],
    *,
    max_finished: int = MAX_FINISHED_CARDS,
) -> List[str]:
    finished_keys = [
        k for k in card_order
        if k in cards and cards[k].status != "analyzing"
    ]
    excess = len(finished_keys) - max_finished
    if excess <= 0:
        return card_order
    to_remove = set(finished_keys[:excess])
    for k in to_remove:
        cards.pop(k, None)
    return [k for k in card_order if k not in to_remove]


def prune_vod_jobs(
    jobs: Dict[str, DownloadJob],
    job_order: List[str],
    cancel_flags: Dict[str, threading.Event],
    *,
    max_finished: int = MAX_FINISHED_JOBS,
) -> List[str]:
    finished_ids = [
        jid for jid in job_order
        if jid in jobs and jobs[jid].status in FINISHED_JOB_STATUSES
    ]
    excess = len(finished_ids) - max_finished
    if excess <= 0:
        return job_order
    finished_ids.sort(
        key=lambda jid: (
            jobs[jid].updated_at or jobs[jid].created_at,
            jobs[jid].created_at,
        )
    )
    to_remove = set(finished_ids[:excess])
    for jid in to_remove:
        jobs.pop(jid, None)
        cancel_flags.pop(jid, None)
    return [jid for jid in job_order if jid not in to_remove]


def persist_vod_jobs(
    db: AppStateDB,
    jobs: Dict[str, DownloadJob],
    job_order: List[str],
    cancel_flags: Dict[str, threading.Event],
) -> List[str]:
    new_order = prune_vod_jobs(jobs, job_order, cancel_flags)
    try:
        rows = []
        for idx, jid in enumerate(new_order):
            job = jobs.get(jid)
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
        with db.transaction() as conn:
            conn.execute("DELETE FROM vod_jobs")
            if rows:
                conn.executemany(
                    "INSERT INTO vod_jobs(id, sort_idx, status, payload_json, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    rows,
                )
    except Exception as exc:
        logger.warning("Failed to persist VOD queue state to SQLite: %s", exc)
    return new_order


def migrate_vod_legacy_json(db: AppStateDB, queue_state_path: Path) -> None:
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

    db.migrate_json_if_needed("vod_queue", queue_state_path, _importer, _verifier)


def load_vod_jobs(
    db: AppStateDB,
    queue_state_path: Path,
    *,
    on_log: Optional[Callable[[str], None]] = None,
) -> Tuple[Dict[str, DownloadJob], List[str], Dict[str, threading.Event]]:
    migrate_vod_legacy_json(db, queue_state_path)
    jobs: Dict[str, DownloadJob] = {}
    job_order: List[str] = []
    cancel_flags: Dict[str, threading.Event] = {}
    try:
        with db.read() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM vod_jobs ORDER BY sort_idx ASC"
            ).fetchall()
        if not rows:
            return jobs, job_order, cancel_flags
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
            jobs[job.id] = job
            job_order.append(job.id)
            cancel_flags[job.id] = threading.Event()
        job_order = prune_vod_jobs(jobs, job_order, cancel_flags)
        if resumed_cnt > 0 and on_log:
            on_log(f"[VOD 이어받기] 이전 대기열 {resumed_cnt}건 자동 재개 준비")
    except Exception as exc:
        logger.warning("Failed to load persisted VOD queue from SQLite: %s", exc)
    return jobs, job_order, cancel_flags
