# -*- coding: utf-8 -*-
"""Watchlist Service: Server-side Persistence, SSE Sync, and Metadata Fetcher (YouTube, Patreon, etc.)."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import logging
import re
import subprocess
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from .config import CREATE_NO_WINDOW, PROJECT_ROOT, ConfigStore, find_yt_dlp_exe
from .db import AppStateDB, resolve_db_path
from .events import EventBus
from .patreon_auth import parse_netscape_cookies_to_dict
from .utils import USER_AGENT

logger = logging.getLogger("streamrecorderJS.watchlist")

VALID_PLATFORMS = frozenset(("youtube", "patreon", "streamrecorderJS", "other"))
LOCAL_VIDEO_EXT_RE = re.compile(r"\.(mp4|mkv|ts|webm|flv|mov|avi|m4v)$", re.IGNORECASE)
SR_FILENAME_RE = re.compile(
    r"^(.+?)_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})(?:_(part\d+))?",
    re.IGNORECASE,
)
GENERIC_TITLE_RE = re.compile(
    r"^(patreon|youtube|log\s*in|sign\s*in|just a moment|access denied|attention required|403 forbidden|404 not found)",
    re.IGNORECASE,
)
PATREON_POST_ID_RE = re.compile(r"/posts/(?:[^/?#]*-)?(\d+)(?:[/?#]|$)", re.IGNORECASE)
PATREON_COLLECTION_ID_RE = re.compile(r"/collections?/(\d+)(?:[/?#]|$)", re.IGNORECASE)
PATREON_RESERVED_SEGMENTS = frozenset(
    (
        "posts",
        "home",
        "login",
        "signup",
        "join",
        "checkout",
        "collection",
        "collections",
        "cw",
        "messages",
        "settings",
        "search",
        "c",
    )
)
STREAMING_HOSTS = (
    "twitch.tv",
    "chzzk.naver.com",
    "sooplive.co.kr",
    "afreecatv.com",
    "kick.com",
    "twitcasting.tv",
)


def _uid() -> str:
    return uuid.uuid4().hex[:12]


def is_local_path(raw: str) -> bool:
    s = (raw or "").strip()
    if not s:
        return False
    if re.match(r"^https?://", s, re.IGNORECASE):
        return False
    if re.match(r"^file://", s, re.IGNORECASE):
        return True
    if re.match(r"^[a-zA-Z]:[\\/]", s):
        return True
    if re.match(r"^\.?\.?[\\/]", s):
        return True
    if re.match(r"^recordings[\\/]", s, re.IGNORECASE):
        return True
    if LOCAL_VIDEO_EXT_RE.search(s):
        return True
    return False


def extract_youtube_id(url: str) -> Optional[str]:
    try:
        u = urllib.parse.urlparse(url)
        host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
        if host == "youtu.be":
            seg = u.path.lstrip("/").split("/")[0]
            return seg or None
        if "youtube.com" in host:
            qs = urllib.parse.parse_qs(u.query)
            if qs.get("v"):
                return qs["v"][0]
            m = re.match(r"^/(shorts|live|embed|v)/([^/?#]+)", u.path)
            if m:
                return m.group(2)
    except Exception:
        pass
    return None


def parse_watchlist_input(raw_input: str) -> Dict[str, Any]:
    """Parse a raw URL or local path into platform, channel, title, thumbnail, flags."""
    raw = (raw_input or "").strip()
    result: Dict[str, Any] = {
        "url": raw,
        "platform": "other",
        "channel": "",
        "title": "",
        "thumbnail": "",
        "isLocal": False,
        "isPlaylist": False,
    }
    if not raw:
        return result

    if is_local_path(raw):
        result["platform"] = "streamrecorderJS"
        result["isLocal"] = True
        clean = re.sub(r"^file:///?", "", raw, flags=re.IGNORECASE)
        parts = [p for p in re.split(r"[\\/]", clean) if p]
        filename = parts[-1] if parts else clean
        base_name = re.sub(r"\.[^.]+$", "", filename)
        m = SR_FILENAME_RE.match(base_name)
        if m:
            streamer, yy, mm, dd, hh, mi, _ss, part = m.groups()
            result["channel"] = streamer
            result["title"] = f"{streamer} ({yy}-{mm}-{dd} {hh}:{mi}{' ' + part if part else ''})"
            if len(parts) == 1:
                result["url"] = f"./recordings/{streamer}/{filename}"
        else:
            lower_parts = [p.lower() for p in parts]
            if "recordings" in lower_parts:
                idx = lower_parts.index("recordings")
                if idx + 1 < len(parts) - 1:
                    result["channel"] = parts[idx + 1]
            result["title"] = base_name
        return result

    normalized = raw
    if not re.match(r"^https?://", normalized, re.IGNORECASE) and re.match(
        r"^[a-z0-9.-]+\.[a-z]{2,}", normalized, re.IGNORECASE
    ):
        normalized = "https://" + normalized
        result["url"] = normalized

    try:
        u = urllib.parse.urlparse(normalized)
        host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
        path_parts = [urllib.parse.unquote(p) for p in u.path.split("/") if p]
        qs = urllib.parse.parse_qs(u.query)

        # YouTube
        if host == "youtu.be" or host.endswith("youtube.com"):
            result["platform"] = "youtube"
            vid = extract_youtube_id(normalized)
            list_id = (qs.get("list") or [""])[0]
            if (path_parts and path_parts[0] == "playlist") or list_id:
                result["isPlaylist"] = True
            if vid:
                result["thumbnail"] = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                result["title"] = f"YouTube 재생목록 영상 ({vid})" if list_id else f"YouTube 영상 ({vid})"
            elif path_parts and path_parts[0] == "playlist" and list_id:
                result["title"] = f"YouTube 재생목록 ({list_id[:12]})"
            if path_parts and path_parts[0].startswith("@"):
                result["channel"] = path_parts[0]
                if not vid and not result["isPlaylist"]:
                    result["title"] = f"{result['channel']} (YouTube 채널)"
            elif len(path_parts) >= 2 and path_parts[0] in ("c", "user"):
                result["channel"] = path_parts[1]
                if not vid and not result["isPlaylist"]:
                    result["title"] = f"{result['channel']} (YouTube 채널)"
            return result

        # Patreon
        if host.endswith("patreon.com"):
            result["platform"] = "patreon"
            if len(path_parts) >= 2 and path_parts[0].lower() in ("c", "cw"):
                result["channel"] = path_parts[1]
            elif path_parts and path_parts[0].lower() not in PATREON_RESERVED_SEGMENTS:
                result["channel"] = path_parts[0]

            lower_parts = [p.lower() for p in path_parts]
            col_idx = -1
            for idx, seg in enumerate(lower_parts):
                if seg in ("collection", "collections"):
                    col_idx = idx
                    break
            if col_idx != -1:
                result["isPlaylist"] = True
                col_id = path_parts[col_idx + 1] if col_idx + 1 < len(path_parts) else ""
                if result["channel"]:
                    result["title"] = f"{result['channel']} 컬렉션 #{col_id}" if col_id else f"{result['channel']} 컬렉션"
                else:
                    result["title"] = f"Patreon 컬렉션 #{col_id}" if col_id else "Patreon 컬렉션"
            elif len(path_parts) >= 2 and path_parts[0].lower() == "posts":
                slug = re.sub(r"-\d+$", "", path_parts[1]).replace("-", " ").strip()
                result["title"] = slug or "Patreon 포스트"
            elif result["channel"]:
                result["title"] = f"{result['channel']} — Patreon"
            else:
                result["title"] = "Patreon 링크"
            return result

        # Streaming platforms
        if any(host == h or host.endswith("." + h) for h in STREAMING_HOSTS):
            result["platform"] = "streamrecorderJS"
            if host.endswith("twitch.tv") or host.endswith("kick.com"):
                if path_parts and path_parts[0].lower() != "videos":
                    result["channel"] = path_parts[0]
            elif path_parts and path_parts[0].lower() not in ("live", "video", "videos"):
                result["channel"] = path_parts[0]
            result["title"] = f"{result['channel']} ({host})" if result["channel"] else f"{host}{u.path}"
            return result

        result["platform"] = "other"
        result["title"] = f"{host}{u.path if u.path != '/' else ''}"
    except Exception:
        result["title"] = raw

    return result


def clean_fetched_title(raw_title: str) -> str:
    t = html_lib.unescape(str(raw_title or "")).strip()
    if not t:
        return ""
    t = re.sub(r"\s*[-|—]\s*(YouTube|Patreon)\s*$", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"\s*\|\s*Patreon\s*$", "", t, flags=re.IGNORECASE).strip()
    if not t or GENERIC_TITLE_RE.match(t):
        return ""
    return t


def _extract_meta_tags(html_text: str) -> Dict[str, str]:
    """Extract og:title, og:image, twitter:title, twitter:image, and <title> from HTML."""
    out: Dict[str, str] = {}
    if not html_text:
        return out
    for m in re.finditer(r"<meta\s+([^>]+?)/?>", html_text, re.IGNORECASE | re.DOTALL):
        attrs_raw = m.group(1)
        prop_m = re.search(r'(?:property|name)\s*=\s*["\']([^"\']+)["\']', attrs_raw, re.IGNORECASE)
        cont_m = re.search(r'content\s*=\s*["\']([^"\']*)["\']', attrs_raw, re.IGNORECASE)
        if prop_m and cont_m:
            key = prop_m.group(1).strip().lower()
            val = html_lib.unescape(cont_m.group(1).strip())
            if val and key not in out:
                out[key] = val
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.IGNORECASE | re.DOTALL)
    if title_m:
        out["title"] = html_lib.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip())
    return out


def _pick_patreon_image_url(obj: Any) -> str:
    """Recursively extract the best image URL from a Patreon API image/media/attributes object."""
    if not obj:
        return ""
    if isinstance(obj, str):
        return obj if obj.startswith("http") else ""
    if isinstance(obj, dict):
        for k in ("large_url", "default", "url", "thumb_url", "thumbnail_url", "original", "thumbnail"):
            v = obj.get(k)
            if isinstance(v, str) and v.startswith("http"):
                return v
            if isinstance(v, dict):
                nested = _pick_patreon_image_url(v)
                if nested:
                    return nested
    return ""


def _is_usable_thumbnail(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    if re.search(r"patreon.*favicon|default_avatar|apple-touch-icon", url, re.IGNORECASE):
        return False
    return True


def _extract_patreon_from_api_payload(payload: Dict[str, Any]) -> Dict[str, str]:
    """Extract title, channel, and thumbnail from a Patreon JSON:API response."""
    result = {"title": "", "channel": "", "thumbnail": ""}
    if not isinstance(payload, dict):
        return result

    data = payload.get("data")
    included = payload.get("included") if isinstance(payload.get("included"), list) else []

    if isinstance(data, dict):
        attrs = data.get("attributes") or {}
        if isinstance(attrs, dict):
            raw_title = attrs.get("title") or attrs.get("name") or attrs.get("creation_name") or ""
            result["title"] = clean_fetched_title(str(raw_title))

            # Direct image fields on post or collection
            for key in ("image", "thumbnail", "thumbnail_url", "cover_photo_url", "image_url"):
                cand = _pick_patreon_image_url(attrs.get(key))
                if _is_usable_thumbnail(cand):
                    result["thumbnail"] = cand
                    break

            # Embed thumbnail fallback (e.g., Vimeo/YouTube embed inside Patreon post)
            if not result["thumbnail"] and isinstance(attrs.get("embed"), dict):
                cand = _pick_patreon_image_url(attrs["embed"])
                if _is_usable_thumbnail(cand):
                    result["thumbnail"] = cand

    # Inspect included resources for campaign/creator name & media/image thumbnails
    campaign_thumb = ""
    for inc in included:
        if not isinstance(inc, dict):
            continue
        itype = str(inc.get("type") or "").lower()
        iattrs = inc.get("attributes") or {}
        if not isinstance(iattrs, dict):
            continue

        if itype == "campaign":
            if not result["channel"]:
                result["channel"] = str(
                    iattrs.get("name") or iattrs.get("vanity") or iattrs.get("creation_name") or ""
                ).strip()
            if not campaign_thumb:
                cand = _pick_patreon_image_url(
                    iattrs.get("avatar_photo_image_urls")
                    or iattrs.get("avatar_photo_url")
                    or iattrs.get("image_url")
                )
                if _is_usable_thumbnail(cand):
                    campaign_thumb = cand

        elif itype == "user":
            if not result["channel"]:
                result["channel"] = str(iattrs.get("full_name") or iattrs.get("vanity") or "").strip()

        elif itype in ("media", "image", "attachment"):
            if not result["thumbnail"]:
                cand = _pick_patreon_image_url(
                    iattrs.get("image_urls") or iattrs.get("thumbnail_url") or iattrs.get("download_url")
                )
                if _is_usable_thumbnail(cand):
                    result["thumbnail"] = cand

    if not result["thumbnail"] and campaign_thumb:
        result["thumbnail"] = campaign_thumb

    return result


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

        self._lock = threading.RLock()
        self._state: Dict[str, Any] = {
            "items": [],
            "folders": [],
            "streamers": [],
            "settings": {"view": "list", "sort": "manual"},
        }
        self._load_state()

    def _log(self, msg: str) -> None:
        if self._on_log:
            try:
                self._on_log(msg)
            except Exception:
                pass

    def _write_state_to_conn(self, conn: Any, state: Dict[str, Any]) -> None:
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

    def _migrate_legacy_json(self) -> None:
        def _importer(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            normalized = self._normalize_state(parsed)
            self._write_state_to_conn(conn, normalized)

        def _verifier(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            normalized = self._normalize_state(parsed)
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

        self._db.migrate_json_if_needed("watchlist", self.state_path, _importer, _verifier)

    def _load_state(self) -> None:
        self._migrate_legacy_json()
        try:
            with self._db.read() as conn:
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
                return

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
            self._state = self._normalize_state(raw)
        except Exception as exc:
            logger.warning("Failed to load watchlist state from SQLite: %s", exc)

    def _normalize_item(self, raw: Dict[str, Any], default_order: int = 0) -> Dict[str, Any]:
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
            "id": str(raw.get("id") or _uid()),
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

    def _normalize_state(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        items_raw = raw.get("items") if isinstance(raw.get("items"), list) else []
        items = [self._normalize_item(it, idx) for idx, it in enumerate(items_raw) if isinstance(it, dict)]

        folders_raw = raw.get("folders") if isinstance(raw.get("folders"), list) else []
        folders = []
        for f in folders_raw:
            if isinstance(f, dict) and str(f.get("name") or "").strip():
                folders.append(
                    {
                        "id": str(f.get("id") or _uid()),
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

    def _save_and_emit(self) -> Dict[str, Any]:
        with self._lock:
            persisted = json.loads(json.dumps(self._state, ensure_ascii=False))
        try:
            with self._db.transaction() as conn:
                self._write_state_to_conn(conn, persisted)
        except Exception as exc:
            logger.warning("Failed to save watchlist state to SQLite: %s", exc)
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
                "id": _uid(),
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
            normalized = self._normalize_item(item)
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
            folder = {"id": _uid(), "name": clean, "color": (color or "#3b82f6").strip()}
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
        normalized = self._normalize_state(payload)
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
            else:
                self._state = normalized
                self._save_and_emit()
                return {"imported": len(self._state["items"]), "total": len(self._state["items"])}

    # ------------------------------------------------------------------
    # Thumbnail Caching (Solves Patreon signed URL expiry & hotlink blocking)
    # ------------------------------------------------------------------
    def _cache_thumbnail_image(
        self,
        image_url: str,
        *,
        cookies: Optional[Dict[str, str]] = None,
        referer: str = "",
    ) -> str:
        """Download a remote thumbnail locally and return `/api/watchlist/thumbs/<file>`."""
        if not _is_usable_thumbnail(image_url):
            return ""
        try:
            self.thumbs_dir.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha1(image_url.encode("utf-8")).hexdigest()[:20]
            # Check if already cached
            for ext in (".jpg", ".png", ".webp"):
                existing = self.thumbs_dir / f"{digest}{ext}"
                if existing.is_file() and existing.stat().st_size > 128:
                    return f"/api/watchlist/thumbs/{existing.name}"

            headers = {
                "User-Agent": USER_AGENT,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
            if referer:
                headers["Referer"] = referer
            resp = self._http_get(image_url, cookies=cookies or None, headers=headers, timeout=10)
            if resp.status_code != 200 or not resp.content or len(resp.content) < 128:
                return image_url
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "png" in ctype:
                ext = ".png"
            elif "webp" in ctype:
                ext = ".webp"
            elif "image/" in ctype:
                ext = ".jpg"
            else:
                return image_url

            target = self.thumbs_dir / f"{digest}{ext}"
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(resp.content)
            tmp.replace(target)
            return f"/api/watchlist/thumbs/{target.name}"
        except Exception as exc:
            logger.debug("Thumbnail cache fallback for %s: %s", image_url, exc)
            return image_url

    def resolve_thumb_path(self, filename: str) -> Optional[Path]:
        clean = Path(filename).name
        if not clean or clean != filename:
            return None
        if not re.match(r"^[a-f0-9]{12,40}\.(jpg|jpeg|png|webp)$", clean, re.IGNORECASE):
            return None
        cand = self.thumbs_dir / clean
        return cand if cand.is_file() else None

    # ------------------------------------------------------------------
    # Server-Side Metadata Fetcher (YouTube, Patreon, Generic Web)
    # ------------------------------------------------------------------
    def _fetch_patreon_metadata(self, url: str) -> Dict[str, str]:
        result = {"title": "", "channel": "", "thumbnail": ""}
        cookies = parse_netscape_cookies_to_dict(self.patreon_cookies_path)
        api_headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.patreon.com/",
        }

        # 1. Patreon JSON API for Posts
        post_m = PATREON_POST_ID_RE.search(url)
        if post_m:
            post_id = post_m.group(1)
            api_url = (
                f"https://www.patreon.com/api/posts/{post_id}"
                "?include=campaign,user,images,media"
                "&fields[post]=title,image,embed,post_metadata,url"
                "&fields[campaign]=name,vanity,avatar_photo_url,avatar_photo_image_urls,image_url"
                "&fields[user]=full_name,vanity"
                "&fields[media]=image_urls,download_url"
            )
            try:
                resp = self._http_get(api_url, cookies=cookies or None, headers=api_headers, timeout=10)
                if resp.status_code == 200:
                    extracted = _extract_patreon_from_api_payload(resp.json())
                    result.update({k: v for k, v in extracted.items() if v})
            except Exception as exc:
                logger.debug("Patreon post API fetch failed (%s): %s", post_id, exc)

        # 2. Patreon JSON API for Collections (Playlists)
        col_m = PATREON_COLLECTION_ID_RE.search(url)
        if col_m and (not result["title"] or not result["thumbnail"]):
            col_id = col_m.group(1)
            api_url = (
                f"https://www.patreon.com/api/collection/{col_id}"
                "?include=campaign"
                "&fields[collection]=title,description,thumbnail,num_posts"
                "&fields[campaign]=name,vanity,avatar_photo_url,avatar_photo_image_urls,image_url"
            )
            try:
                resp = self._http_get(api_url, cookies=cookies or None, headers=api_headers, timeout=10)
                if resp.status_code == 200:
                    extracted = _extract_patreon_from_api_payload(resp.json())
                    for k in ("title", "channel", "thumbnail"):
                        if not result[k] and extracted.get(k):
                            result[k] = extracted[k]
            except Exception as exc:
                logger.debug("Patreon collection API fetch failed (%s): %s", col_id, exc)

        # 3. Direct HTML fetch with cookies (parses __NEXT_DATA__ & OpenGraph tags)
        if not result["title"] or not result["thumbnail"]:
            try:
                resp = self._http_get(
                    url,
                    cookies=cookies or None,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
                    },
                    timeout=10,
                )
                if resp.status_code == 200 and resp.text:
                    html_text = resp.text
                    # Try Next.js __NEXT_DATA__ JSON first (Patreon embeds full post/collection bootstrap)
                    next_m = re.search(
                        r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                        html_text,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if next_m:
                        try:
                            nd = json.loads(next_m.group(1))
                            env = (
                                nd.get("props", {})
                                .get("pageProps", {})
                                .get("bootstrapEnvelope", {})
                                .get("pageBootstrap", {})
                            )
                            for key in ("post", "collection", "campaign"):
                                block = env.get(key)
                                if isinstance(block, dict):
                                    extracted = _extract_patreon_from_api_payload(block)
                                    for k in ("title", "channel", "thumbnail"):
                                        if not result[k] and extracted.get(k):
                                            result[k] = extracted[k]
                        except Exception:
                            pass

                    meta = _extract_meta_tags(html_text)
                    if not result["title"]:
                        for k in ("og:title", "twitter:title", "title"):
                            cand = clean_fetched_title(meta.get(k, ""))
                            if cand:
                                result["title"] = cand
                                break
                    if not result["thumbnail"]:
                        for k in ("og:image", "twitter:image"):
                            cand = meta.get(k, "")
                            if _is_usable_thumbnail(cand):
                                result["thumbnail"] = cand
                                break
            except Exception as exc:
                logger.debug("Patreon HTML fetch failed (%s): %s", url, exc)

        # 4. yt-dlp fallback (uses Netscape cookies.txt & handles video-only posts/embeds)
        if not result["title"] or not result["thumbnail"]:
            yt_meta = self._fetch_via_yt_dlp(url, use_patreon_cookies=True)
            if yt_meta:
                for k in ("title", "channel", "thumbnail"):
                    if not result[k] and yt_meta.get(k):
                        result[k] = yt_meta[k]

        # 5. Cache Patreon thumbnail locally so signed URLs don't expire & hotlink/Referer never breaks
        if result["thumbnail"] and result["thumbnail"].startswith("http"):
            result["thumbnail"] = self._cache_thumbnail_image(
                result["thumbnail"],
                cookies=cookies or None,
                referer="https://www.patreon.com/",
            )

        return result

    def _fetch_via_yt_dlp(self, url: str, *, use_patreon_cookies: bool = False) -> Optional[Dict[str, str]]:
        yt_dlp = find_yt_dlp_exe()
        if not yt_dlp:
            return None
        cmd = [
            yt_dlp,
            "--dump-single-json",
            "--skip-download",
            "--no-warnings",
            "--playlist-items",
            "1",
            "--socket-timeout",
            "10",
        ]
        if use_patreon_cookies and self.patreon_cookies_path.is_file():
            cmd.extend(["--cookies", str(self.patreon_cookies_path)])
        cmd.append(url)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=18,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return None
            info = json.loads(proc.stdout.strip().splitlines()[-1])
            if not isinstance(info, dict):
                return None
            title = clean_fetched_title(str(info.get("title") or ""))
            channel = str(
                info.get("uploader") or info.get("channel") or info.get("creator") or ""
            ).strip()
            thumb = str(info.get("thumbnail") or "").strip()
            if not thumb and isinstance(info.get("thumbnails"), list) and info["thumbnails"]:
                last_t = info["thumbnails"][-1]
                if isinstance(last_t, dict):
                    thumb = str(last_t.get("url") or "").strip()
            if not thumb and isinstance(info.get("entries"), list) and info["entries"]:
                first_e = info["entries"][0]
                if isinstance(first_e, dict):
                    thumb = str(first_e.get("thumbnail") or "").strip()
            return {
                "title": title,
                "channel": channel,
                "thumbnail": thumb if _is_usable_thumbnail(thumb) else "",
            }
        except Exception as exc:
            logger.debug("yt-dlp metadata fetch failed (%s): %s", url, exc)
            return None

    def _fetch_youtube_metadata(self, url: str) -> Dict[str, str]:
        result = {"title": "", "channel": "", "thumbnail": ""}
        headers = {"User-Agent": USER_AGENT}
        # 1. Official YouTube oEmbed
        try:
            resp = self._http_get(
                f"https://www.youtube.com/oembed?url={urllib.parse.quote(url, safe='')}&format=json",
                headers=headers,
                timeout=6,
            )
            if resp.status_code == 200:
                d = resp.json()
                result["title"] = clean_fetched_title(d.get("title", ""))
                result["channel"] = str(d.get("author_name") or "").strip()
                result["thumbnail"] = str(d.get("thumbnail_url") or "").strip()
        except Exception:
            pass

        # 2. noembed fallback
        if not result["title"] or not result["thumbnail"]:
            try:
                resp = self._http_get(
                    f"https://noembed.com/embed?url={urllib.parse.quote(url, safe='')}",
                    headers=headers,
                    timeout=6,
                )
                if resp.status_code == 200:
                    d = resp.json()
                    if isinstance(d, dict) and not d.get("error"):
                        if not result["title"]:
                            result["title"] = clean_fetched_title(d.get("title", ""))
                        if not result["channel"]:
                            result["channel"] = str(d.get("author_name") or "").strip()
                        if not result["thumbnail"]:
                            result["thumbnail"] = str(d.get("thumbnail_url") or "").strip()
            except Exception:
                pass

        # 3. Direct HTML OpenGraph fallback (especially useful for playlists)
        if not result["title"] or not result["thumbnail"]:
            og = self._fetch_generic_og(url)
            for k in ("title", "channel", "thumbnail"):
                if not result[k] and og.get(k):
                    result[k] = og[k]

        return result

    def _fetch_generic_og(self, url: str) -> Dict[str, str]:
        result = {"title": "", "channel": "", "thumbnail": ""}
        try:
            resp = self._http_get(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
                },
                timeout=8,
            )
            if resp.status_code == 200 and resp.text:
                meta = _extract_meta_tags(resp.text[:250_000])
                for k in ("og:title", "twitter:title", "title"):
                    cand = clean_fetched_title(meta.get(k, ""))
                    if cand:
                        result["title"] = cand
                        break
                for k in ("og:image", "twitter:image"):
                    cand = meta.get(k, "")
                    if _is_usable_thumbnail(cand):
                        result["thumbnail"] = cand
                        break
                author = meta.get("author") or meta.get("og:site_name") or ""
                if author and not re.match(r"^(patreon|youtube)$", author.strip(), re.IGNORECASE):
                    result["channel"] = author.strip()
        except Exception as exc:
            logger.debug("Generic OG fetch failed (%s): %s", url, exc)
        return result

    def fetch_link_metadata(self, url: str, platform: str = "auto") -> Optional[Dict[str, str]]:
        """Fetch title, channel, and thumbnail server-side without browser CORS restrictions."""
        clean_url = (url or "").strip()
        if not re.match(r"^https?://", clean_url, re.IGNORECASE):
            return None

        parsed = parse_watchlist_input(clean_url)
        plat = platform if platform in VALID_PLATFORMS else parsed["platform"]

        if plat == "patreon":
            res = self._fetch_patreon_metadata(clean_url)
        elif plat == "youtube":
            res = self._fetch_youtube_metadata(clean_url)
        else:
            res = self._fetch_generic_og(clean_url)

        if any(res.values()):
            return res
        return None
