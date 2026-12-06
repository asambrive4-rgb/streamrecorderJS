# -*- coding: utf-8 -*-
# 역할: Patreon 다운로드 작업·크리에이터 이력 SQLite 저장 및 레거시 JSON 마이그레이션
"""SQLite persistence and legacy JSON migration for Patreon download jobs and creators."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .db import AppStateDB
from .patreon_parser import FINISHED_STATUSES, MAX_FINISHED_JOBS, PatreonJob

logger = logging.getLogger("streamrecorderJS.patreon")


def prune_finished_jobs(
    jobs: List[PatreonJob],
    cancelled_ids: set[str],
    *,
    max_finished: int = MAX_FINISHED_JOBS,
) -> Tuple[List[PatreonJob], List[str]]:
    """Cap finished jobs while never pruning queued or active jobs."""
    finished_entries = [
        (j.updated_at or j.created_at or 0.0, idx, j.id)
        for idx, j in enumerate(jobs)
        if j.status in FINISHED_STATUSES
    ]
    if len(finished_entries) <= max_finished:
        return jobs, []
    finished_entries.sort(key=lambda item: (item[0], item[1]))
    to_remove = finished_entries[:-max_finished]
    remove_indices = {item[1] for item in to_remove}
    removed_ids = [item[2] for item in to_remove]
    kept = [j for idx, j in enumerate(jobs) if idx not in remove_indices]
    for jid in removed_ids:
        cancelled_ids.discard(jid)
    return kept, removed_ids


def migrate_patreon_legacy_json(db: AppStateDB, state_path: Path) -> None:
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

    db.migrate_json_if_needed("patreon_queue", state_path, _importer, _verifier)


def load_patreon_state(
    db: AppStateDB,
    state_path: Path,
) -> Tuple[List[PatreonJob], Dict[str, Dict[str, Any]]]:
    migrate_patreon_legacy_json(db, state_path)
    jobs: List[PatreonJob] = []
    recent_creators: Dict[str, Dict[str, Any]] = {}
    try:
        with db.read() as conn:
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
            # Cleanly convert interrupted in-flight jobs to cancelled on restart
            if st in ("preparing", "downloading", "muxing"):
                st = "cancelled"
                item["phase_message"] = "이전 실행 종료로 중단됨 (재시도 가능)"
            filtered = {k: v for k, v in item.items() if k in valid_fields}
            filtered["status"] = st
            jobs.append(PatreonJob(**filtered))
        jobs, _ = prune_finished_jobs(jobs, set())

        for cr in creator_rows:
            k = str(cr["key"])
            recent_creators[k] = {
                "key": k,
                "name": str(cr["name"]),
                "folder": str(cr["folder"]),
                "video_count": int(cr["video_count"]),
                "last_title": str(cr["last_title"]),
                "last_downloaded_at": float(cr["last_downloaded_at"]),
            }
    except Exception as exc:
        logger.warning("Failed to load Patreon queue state from SQLite: %s", exc)
    return jobs, recent_creators


def save_patreon_state(
    db: AppStateDB,
    jobs: List[PatreonJob],
    recent_creators: Dict[str, Dict[str, Any]],
) -> None:
    try:
        job_rows = [
            (
                j.id,
                idx,
                j.status,
                json.dumps(j.to_dict(), ensure_ascii=False),
                float(j.updated_at or j.created_at or time.time()),
            )
            for idx, j in enumerate(jobs)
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
            for ck, cv in recent_creators.items()
            if isinstance(cv, dict)
        ]
        with db.transaction() as conn:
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
