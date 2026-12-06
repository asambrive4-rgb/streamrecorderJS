# -*- coding: utf-8 -*-
# 역할: 볼 영상 상태의 SQLite WAL 저장·로드·정규화 및 레거시 JSON 마이그레이션
"""SQLite WAL persistence, state normalization, and legacy JSON migration for Watchlist."""

from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

from .db import AppStateDB
from .watchlist_metadata import VALID_PLATFORMS, parse_watchlist_input

logger = logging.getLogger("streamrecorderJS.watchlist")


def new_uid() -> str:
    return uuid.uuid4().hex[:12]


def normalize_watchlist_item(raw: Dict[str, Any], default_order: int = 0) -> Dict[str, Any]:
    url = str(raw.get("url") or "").strip()
    parsed = parse_watchlist_input(url)
    platform = str(raw.get("platform") or parsed["platform"]).strip()
    if platform not in VALID_PLATFORMS:
        platform = parsed["platform"]
    title = str(raw.get("title") or "").strip() or parsed["title"] or url
    channel = str(raw.get("channel") or "").strip()
    folder_id = str(raw.get("folderId") or "").strip()
    memo = str(raw.get("memo") or "").strip()
    thumb = str(raw.get("thumbnail") or "").strip()
    if not thumb and platform == "youtube":
        thumb = parsed["thumbnail"]
    try:
        order = int(raw.get("order", default_order))
    except Exception:
        order = default_order
    try:
        created_at = int(raw.get("createdAt") or int(time.time() * 1000))
    except Exception:
        created_at = int(time.time() * 1000)

    return {
        "id": str(raw.get("id") or new_uid()),
        "url": parsed["url"] or url,
        "title": title,
        "platform": platform,
        "channel": channel,
        "folderId": folder_id,
        "memo": memo,
        "thumbnail": thumb,
        "isLocal": bool(raw.get("isLocal", parsed["isLocal"])),
        "isPlaylist": bool(raw.get("isPlaylist", parsed["isPlaylist"])),
        "order": order,
        "createdAt": created_at,
    }


def normalize_watchlist_state(raw: Dict[str, Any]) -> Dict[str, Any]:
    items_raw = raw.get("items") if isinstance(raw.get("items"), list) else []
    items = [normalize_watchlist_item(it, idx) for idx, it in enumerate(items_raw) if isinstance(it, dict)]

    folders_raw = raw.get("folders") if isinstance(raw.get("folders"), list) else []
    folders = []
    for f in folders_raw:
        if isinstance(f, dict) and str(f.get("name") or "").strip():
            folders.append(
                {
                    "id": str(f.get("id") or new_uid()),
                    "name": str(f["name"]).strip(),
                    "color": str(f.get("color") or "#3b82f6").strip(),
                }
            )

    streamers_raw = raw.get("streamers") if isinstance(raw.get("streamers"), list) else []
    seen_s: set[str] = set()
    streamers: List[str] = []
    for s in streamers_raw:
        name = str(s or "").strip()
        if name and name.lower() not in seen_s:
            seen_s.add(name.lower())
            streamers.append(name)

    settings_raw = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    view = settings_raw.get("view") if settings_raw.get("view") in ("list", "grid") else "list"
    sort = (
        settings_raw.get("sort")
        if settings_raw.get("sort") in ("manual", "newest", "oldest", "title")
        else "manual"
    )
    return {
        "items": items,
        "folders": folders,
        "streamers": streamers,
        "settings": {"view": view, "sort": sort},
    }


def write_watchlist_state_to_conn(conn: Any, state: Dict[str, Any]) -> None:
    conn.execute("DELETE FROM watchlist_items")
    conn.execute("DELETE FROM watchlist_folders")
    conn.execute("DELETE FROM watchlist_streamers")
    conn.execute("DELETE FROM watchlist_settings")

    item_rows = [
        (
            str(it["id"]),
            str(it["url"]),
            str(it["title"]),
            str(it["platform"]),
            str(it.get("channel") or ""),
            str(it.get("folderId") or ""),
            str(it.get("memo") or ""),
            str(it.get("thumbnail") or ""),
            1 if it.get("isLocal") else 0,
            1 if it.get("isPlaylist") else 0,
            int(it.get("order", 0)),
            int(it.get("createdAt", 0)),
        )
        for it in state.get("items", [])
    ]
    if item_rows:
        conn.executemany(
            "INSERT INTO watchlist_items(id, url, title, platform, channel, folder_id, memo, "
            "thumbnail, is_local, is_playlist, sort_order, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            item_rows,
        )

    folder_rows = [
        (str(f["id"]), str(f["name"]), str(f.get("color") or "#3b82f6"), idx)
        for idx, f in enumerate(state.get("folders", []))
    ]
    if folder_rows:
        conn.executemany(
            "INSERT INTO watchlist_folders(id, name, color, sort_idx) VALUES (?, ?, ?, ?)",
            folder_rows,
        )

    streamer_rows = [(str(s), idx) for idx, s in enumerate(state.get("streamers", []))]
    if streamer_rows:
        conn.executemany(
            "INSERT INTO watchlist_streamers(name, sort_idx) VALUES (?, ?)",
            streamer_rows,
        )

    settings = state.get("settings") or {}
    setting_rows = [(str(k), json.dumps(v, ensure_ascii=False)) for k, v in settings.items()]
    if setting_rows:
        conn.executemany(
            "INSERT INTO watchlist_settings(key, value_json) VALUES (?, ?)",
            setting_rows,
        )


def migrate_watchlist_legacy_json(db: AppStateDB, state_path: Path) -> None:
    def _importer(conn: Any, parsed: Any) -> None:
        if not isinstance(parsed, dict):
            return
        normalized = normalize_watchlist_state(parsed)
        write_watchlist_state_to_conn(conn, normalized)

    def _verifier(conn: Any, parsed: Any) -> None:
        if not isinstance(parsed, dict):
            return
        normalized = normalize_watchlist_state(parsed)
        row_i = conn.execute("SELECT COUNT(*) AS cnt FROM watchlist_items").fetchone()
        row_f = conn.execute("SELECT COUNT(*) AS cnt FROM watchlist_folders").fetchone()
        row_s = conn.execute("SELECT COUNT(*) AS cnt FROM watchlist_streamers").fetchone()
        if (
            row_i is None
            or row_f is None
            or row_s is None
            or int(row_i["cnt"]) != len(normalized["items"])
            or int(row_f["cnt"]) != len(normalized["folders"])
            or int(row_s["cnt"]) != len(normalized["streamers"])
        ):
            raise RuntimeError("WatchlistService SQLite migration integrity check failed")

    db.migrate_json_if_needed("watchlist", state_path, _importer, _verifier)


def load_watchlist_state(db: AppStateDB, state_path: Path) -> Dict[str, Any]:
    default_state: Dict[str, Any] = {
        "items": [],
        "folders": [],
        "streamers": [],
        "settings": {"view": "list", "sort": "manual"},
    }
    migrate_watchlist_legacy_json(db, state_path)
    try:
        with db.read() as conn:
            items_rows = conn.execute(
                "SELECT id, url, title, platform, channel, folder_id, memo, thumbnail, "
                "is_local, is_playlist, sort_order, created_at "
                "FROM watchlist_items ORDER BY sort_order ASC, rowid ASC"
            ).fetchall()
            folder_rows = conn.execute(
                "SELECT id, name, color FROM watchlist_folders ORDER BY sort_idx ASC"
            ).fetchall()
            streamer_rows = conn.execute(
                "SELECT name FROM watchlist_streamers ORDER BY sort_idx ASC"
            ).fetchall()
            setting_rows = conn.execute("SELECT key, value_json FROM watchlist_settings").fetchall()

        if not (items_rows or folder_rows or streamer_rows or setting_rows):
            return default_state

        settings: Dict[str, Any] = {}
        for row in setting_rows:
            try:
                settings[str(row["key"])] = json.loads(row["value_json"])
            except Exception:
                pass

        raw = {
            "items": [
                {
                    "id": r["id"],
                    "url": r["url"],
                    "title": r["title"],
                    "platform": r["platform"],
                    "channel": r["channel"],
                    "folderId": r["folder_id"],
                    "memo": r["memo"],
                    "thumbnail": r["thumbnail"],
                    "isLocal": bool(r["is_local"]),
                    "isPlaylist": bool(r["is_playlist"]),
                    "order": int(r["sort_order"]),
                    "createdAt": int(r["created_at"]),
                }
                for r in items_rows
            ],
            "folders": [
                {"id": r["id"], "name": r["name"], "color": r["color"]}
                for r in folder_rows
            ],
            "streamers": [str(r["name"]) for r in streamer_rows],
            "settings": settings,
        }
        return normalize_watchlist_state(raw)
    except Exception as exc:
        logger.warning("Failed to load watchlist state from SQLite: %s", exc)
        return default_state


def save_watchlist_state(db: AppStateDB, state: Dict[str, Any]) -> None:
    try:
        with db.transaction() as conn:
            write_watchlist_state_to_conn(conn, state)
    except Exception as exc:
        logger.warning("Failed to save watchlist state to SQLite: %s", exc)
