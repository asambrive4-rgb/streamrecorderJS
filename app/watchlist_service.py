# -*- coding: utf-8 -*-
# 역할: 볼 영상 목록·폴더·스트리머 CRUD 오케스트레이션, 백그라운드 보강 및 SSE 발행
"""Watchlist Service: Server-side Persistence, SSE Sync, and CRUD Orchestration."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from .config import PROJECT_ROOT, ConfigStore
from .db import AppStateDB, resolve_db_path
from .events import EventBus
from .watchlist_metadata import (
    VALID_PLATFORMS,
    WatchlistMetadataFetcher,
    parse_watchlist_input,
)
from .watchlist_store import (
    load_watchlist_state,
    new_uid,
    normalize_watchlist_item,
    normalize_watchlist_state,
    save_watchlist_state,
)


class WatchlistService:
    """Thread-safe Watchlist state manager with SQLite persistence, SSE sync, and metadata fetching."""

    def __init__(
        self,
        config: ConfigStore,
        events: EventBus,
        *,
        state_path: Optional[Path] = None,
        thumbs_dir: Optional[Path] = None,
        patreon_cookies_path: Optional[Path] = None,
        http_get: Optional[Callable[..., Any]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.events = events
        self.state_path = state_path or (PROJECT_ROOT / "watchlist_state.json")
        self._db = AppStateDB(resolve_db_path(self.state_path, db_path))
        self.thumbs_dir = thumbs_dir or (PROJECT_ROOT / ".watchlist_thumbs")
        self.patreon_cookies_path = patreon_cookies_path or (PROJECT_ROOT / ".patreon_cookies.txt")
        self._http_get = http_get or requests.get
        self._on_log = on_log

        self._fetcher = WatchlistMetadataFetcher(
            thumbs_dir=self.thumbs_dir,
            patreon_cookies_path=self.patreon_cookies_path,
            http_get=self._http_get,
        )
        self._lock = threading.RLock()
        self._state: Dict[str, Any] = load_watchlist_state(self._db, self.state_path)

    def _log(self, msg: str) -> None:
        if self._on_log:
            try:
                self._on_log(msg)
            except Exception:
                pass

    def _save_and_emit(self) -> Dict[str, Any]:
        with self._lock:
            persisted = json.loads(json.dumps(self._state, ensure_ascii=False))
        save_watchlist_state(self._db, persisted)
        snapshot = self.get_state()
        self.events.emit("watchlist_update", snapshot)
        return snapshot

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            snap = json.loads(json.dumps(self._state, ensure_ascii=False))
        snap.setdefault("settings", {})["auto_add_on_paste"] = bool(
            self.config.get("watchlist_auto_add_on_paste", True)
        )
        return snap

    # ------------------------------------------------------------------
    # CRUD: Items
    # ------------------------------------------------------------------
    def add_item(
        self,
        *,
        url: str,
        title: str = "",
        channel: str = "",
        platform: str = "auto",
        folder_id: str = "",
        memo: str = "",
        thumbnail: str = "",
        fetch_meta_async: bool = True,
    ) -> Dict[str, Any]:
        raw_url = (url or "").strip()
        if not raw_url:
            raise ValueError("영상 링크 또는 파일 경로를 입력해 주세요.")

        parsed = parse_watchlist_input(raw_url)
        final_platform = platform if platform in VALID_PLATFORMS else parsed["platform"]
        final_channel = (channel or "").strip() or parsed["channel"]
        final_title = (title or "").strip() or parsed["title"] or parsed["url"]
        final_thumb = (thumbnail or "").strip() or parsed["thumbnail"]

        with self._lock:
            min_order = min((int(it.get("order", 0)) for it in self._state["items"]), default=0)
            item = {
                "id": new_uid(),
                "url": parsed["url"],
                "title": final_title,
                "platform": final_platform,
                "channel": final_channel,
                "folderId": (folder_id or "").strip(),
                "memo": (memo or "").strip(),
                "thumbnail": final_thumb,
                "isLocal": bool(parsed["isLocal"]),
                "isPlaylist": bool(parsed["isPlaylist"]),
                "order": min_order - 1,
                "createdAt": int(time.time() * 1000),
            }
            self._state["items"].insert(0, item)
            self._save_and_emit()

        should_fetch = (
            fetch_meta_async
            and not item["isLocal"]
            and re.match(r"^https?://", item["url"], re.IGNORECASE)
            and (not (title or "").strip() or not final_thumb or not final_channel)
        )
        if should_fetch:
            threading.Thread(
                target=self._background_enrich_item,
                args=(
                    item["id"],
                    item["url"],
                    item["platform"],
                    bool((title or "").strip()),
                    bool((channel or "").strip()),
                    bool((thumbnail or "").strip()),
                ),
                daemon=True,
                name=f"watchlist-meta-{item['id']}",
            ).start()

        return dict(item)

    def _background_enrich_item(
        self,
        item_id: str,
        url: str,
        platform: str,
        has_explicit_title: bool,
        has_explicit_channel: bool,
        has_explicit_thumb: bool,
    ) -> None:
        meta = self.fetch_link_metadata(url, platform)
        if not meta:
            return
        with self._lock:
            target = next((it for it in self._state["items"] if it["id"] == item_id), None)
            if not target:
                return
            changed = False
            if not has_explicit_title and meta.get("title"):
                target["title"] = meta["title"]
                changed = True
            if not has_explicit_channel and not target.get("channel") and meta.get("channel"):
                target["channel"] = meta["channel"]
                changed = True
            if not has_explicit_thumb and meta.get("thumbnail"):
                target["thumbnail"] = meta["thumbnail"]
                changed = True
            if changed:
                self._save_and_emit()

    def update_item(self, item_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            target = next((it for it in self._state["items"] if it["id"] == item_id), None)
            if not target:
                raise KeyError("항목을 찾을 수 없습니다.")

            if "url" in updates:
                new_url = str(updates.get("url") or "").strip()
                if not new_url:
                    raise ValueError("링크/경로는 비어 있을 수 없습니다.")
                parsed = parse_watchlist_input(new_url)
                target["url"] = parsed["url"]
                target["isLocal"] = bool(parsed["isLocal"])
                target["isPlaylist"] = bool(parsed["isPlaylist"])
                if "platform" not in updates:
                    target["platform"] = parsed["platform"]

            if "platform" in updates:
                plat = str(updates.get("platform") or "").strip()
                if plat in VALID_PLATFORMS:
                    target["platform"] = plat

            if "title" in updates:
                t = str(updates.get("title") or "").strip()
                target["title"] = t or target["url"]
            if "channel" in updates:
                target["channel"] = str(updates.get("channel") or "").strip()
            if "folderId" in updates:
                target["folderId"] = str(updates.get("folderId") or "").strip()
            if "memo" in updates:
                target["memo"] = str(updates.get("memo") or "").strip()
            if "thumbnail" in updates:
                target["thumbnail"] = str(updates.get("thumbnail") or "").strip()

            self._save_and_emit()
            return dict(target)

    def delete_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for idx, it in enumerate(self._state["items"]):
                if it["id"] == item_id:
                    removed = self._state["items"].pop(idx)
                    self._save_and_emit()
                    return removed
        return None

    def restore_item(self, item: Dict[str, Any], index: int = 0) -> Dict[str, Any]:
        with self._lock:
            normalized = normalize_watchlist_item(item)
            self._state["items"] = [x for x in self._state["items"] if x["id"] != normalized["id"]]
            pos = max(0, min(int(index), len(self._state["items"])))
            self._state["items"].insert(pos, normalized)
            self._save_and_emit()
            return dict(normalized)

    def reorder_items(self, source_id: str, target_id: str, insert_before: bool = True) -> bool:
        with self._lock:
            sorted_items = sorted(self._state["items"], key=lambda x: int(x.get("order", 0)))
            from_idx = next((i for i, x in enumerate(sorted_items) if x["id"] == source_id), -1)
            if from_idx == -1:
                return False
            moved = sorted_items.pop(from_idx)
            to_idx = next((i for i, x in enumerate(sorted_items) if x["id"] == target_id), -1)
            if to_idx == -1:
                return False
            if not insert_before:
                to_idx += 1
            sorted_items.insert(to_idx, moved)
            for idx, it in enumerate(sorted_items):
                it["order"] = idx
            self._state["items"] = sorted_items
            self._state["settings"]["sort"] = "manual"
            self._save_and_emit()
            return True

    def refetch_item_metadata(self, item_id: str) -> Dict[str, Any]:
        with self._lock:
            target = next((it for it in self._state["items"] if it["id"] == item_id), None)
            if not target:
                raise KeyError("항목을 찾을 수 없습니다.")
            url = target["url"]
            platform = target["platform"]

        meta = self.fetch_link_metadata(url, platform)
        with self._lock:
            target = next((it for it in self._state["items"] if it["id"] == item_id), None)
            if not target:
                raise KeyError("항목을 찾을 수 없습니다.")
            if meta:
                if meta.get("title"):
                    target["title"] = meta["title"]
                if meta.get("channel"):
                    target["channel"] = meta["channel"]
                if meta.get("thumbnail"):
                    target["thumbnail"] = meta["thumbnail"]
                self._save_and_emit()
            return {"item": dict(target), "meta": meta}

    # ------------------------------------------------------------------
    # CRUD: Folders & Streamers & Settings & Import
    # ------------------------------------------------------------------
    def create_folder(self, name: str, color: str = "#3b82f6") -> Dict[str, Any]:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("폴더 이름을 입력해 주세요.")
        with self._lock:
            folder = {"id": new_uid(), "name": clean, "color": (color or "#3b82f6").strip()}
            self._state["folders"].append(folder)
            self._save_and_emit()
            return dict(folder)

    def update_folder(self, folder_id: str, name: str, color: Optional[str] = None) -> Dict[str, Any]:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("폴더 이름을 입력해 주세요.")
        with self._lock:
            folder = next((f for f in self._state["folders"] if f["id"] == folder_id), None)
            if not folder:
                raise KeyError("폴더를 찾을 수 없습니다.")
            folder["name"] = clean
            if color:
                folder["color"] = color.strip()
            self._save_and_emit()
            return dict(folder)

    def delete_folder(self, folder_id: str) -> bool:
        with self._lock:
            before = len(self._state["folders"])
            self._state["folders"] = [f for f in self._state["folders"] if f["id"] != folder_id]
            if len(self._state["folders"]) == before:
                return False
            for it in self._state["items"]:
                if it.get("folderId") == folder_id:
                    it["folderId"] = ""
            self._save_and_emit()
            return True

    def add_streamer(self, name: str) -> str:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("스트리머 이름을 입력해 주세요.")
        with self._lock:
            if not any(s.lower() == clean.lower() for s in self._state["streamers"]):
                self._state["streamers"].append(clean)
                self._save_and_emit()
            return clean

    def rename_streamer(self, old_name: str, new_name: str) -> int:
        old_clean = (old_name or "").strip()
        new_clean = (new_name or "").strip()
        if not old_clean or not new_clean:
            raise ValueError("이름을 입력해 주세요.")
        old_lower = old_clean.lower()
        with self._lock:
            count = 0
            for it in self._state["items"]:
                if (it.get("channel") or "").strip().lower() == old_lower:
                    it["channel"] = new_clean
                    count += 1
            next_streamers: List[str] = []
            seen: set[str] = set()
            for s in self._state["streamers"]:
                cand = new_clean if s.lower() == old_lower else s
                if cand.lower() not in seen:
                    seen.add(cand.lower())
                    next_streamers.append(cand)
            self._state["streamers"] = next_streamers
            self._save_and_emit()
            return count

    def remove_streamer(self, name: str, clear_items: bool = True) -> int:
        clean = (name or "").strip()
        if not clean:
            return 0
        lower = clean.lower()
        with self._lock:
            cleared = 0
            if clear_items:
                for it in self._state["items"]:
                    if (it.get("channel") or "").strip().lower() == lower:
                        it["channel"] = ""
                        cleared += 1
            self._state["streamers"] = [s for s in self._state["streamers"] if s.lower() != lower]
            self._save_and_emit()
            return cleared

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            s = self._state["settings"]
            if updates.get("view") in ("list", "grid"):
                s["view"] = updates["view"]
            if updates.get("sort") in ("manual", "newest", "oldest", "title"):
                s["sort"] = updates["sort"]
            self._save_and_emit()
            return dict(s)

    def import_state(self, payload: Dict[str, Any], *, mode: str = "replace") -> Dict[str, Any]:
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            raise ValueError("올바른 볼 영상 목록 JSON 형식이 아닙니다.")
        normalized = normalize_watchlist_state(payload)
        with self._lock:
            if mode == "merge":
                existing_urls = {(it.get("url") or "").strip() for it in self._state["items"]}
                existing_folder_ids = {f["id"] for f in self._state["folders"]}
                for f in normalized["folders"]:
                    if f["id"] not in existing_folder_ids:
                        self._state["folders"].append(f)
                        existing_folder_ids.add(f["id"])
                existing_streamers = {s.lower() for s in self._state["streamers"]}
                for s in normalized["streamers"]:
                    if s.lower() not in existing_streamers:
                        self._state["streamers"].append(s)
                        existing_streamers.add(s.lower())
                added = 0
                min_order = min((int(it.get("order", 0)) for it in self._state["items"]), default=0)
                for it in normalized["items"]:
                    if it["url"] not in existing_urls:
                        min_order -= 1
                        it["order"] = min_order
                        self._state["items"].insert(0, it)
                        existing_urls.add(it["url"])
                        added += 1
                self._save_and_emit()
                return {"imported": added, "total": len(self._state["items"])}
            self._state = normalized
            self._save_and_emit()
            return {"imported": len(self._state["items"]), "total": len(self._state["items"])}

    # ------------------------------------------------------------------
    # Metadata & Thumbnail Delegation
    # ------------------------------------------------------------------
    def resolve_thumb_path(self, filename: str) -> Optional[Path]:
        return self._fetcher.resolve_thumb_path(filename)

    def fetch_link_metadata(self, url: str, platform: str = "auto") -> Optional[Dict[str, str]]:
        return self._fetcher.fetch_link_metadata(url, platform)
