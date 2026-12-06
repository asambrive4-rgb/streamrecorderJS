# -*- coding: utf-8 -*-
# 역할: 스트리머 ID 검증·포맷 유틸, 트위치 라이브 메타 조회 및 원형 아바타 캐시 저장소
"""Streamer ID validation, formatting utilities, Twitch GQL metadata fetcher, and AvatarStore."""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
import re
import threading
import urllib.request
from collections import OrderedDict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

from .config import AVATAR_CACHE_DIR
from .utils import TWITCH_GQL_URL, TWITCH_PUBLIC_CLIENT_ID

PROFILE_COLORS = [
    "#3182F6",
    "#00C471",
    "#7B61FF",
    "#F04452",
    "#FF8A00",
    "#00A8C6",
    "#E04F9E",
    "#5C6BC0",
]

_VALID_TWITCH_ID_RE = re.compile(r"^[a-z0-9_]{2,25}$")
_TWITCH_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/([a-zA-Z0-9_]{2,25})(?:[/?#].*)?$",
    re.IGNORECASE,
)


def duration_str_to_seconds(dur_str: str) -> int:
    try:
        parts = [int(p) for p in dur_str.strip().split(":")]
        if len(parts) == 3:
            return max(60, parts[0] * 3600 + parts[1] * 60 + parts[2])
        if len(parts) == 2:
            return max(60, parts[0] * 60 + parts[1])
        if len(parts) == 1:
            return max(60, parts[0])
    except Exception:
        pass
    return 3600


def seconds_to_hms(sec: float) -> str:
    sec = max(0, int(sec))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_bytes(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 ** 3:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    return f"{size_bytes / (1024 ** 3):.2f} GB"


def parse_streamer_id(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if not text:
        return ""
    if text.startswith("@"):
        text = text[1:].strip()
    m = _TWITCH_URL_RE.match(text)
    if m:
        return m.group(1).lower()
    if "twitch.tv/" in text.lower():
        text = re.split(r"twitch\.tv/", text, flags=re.IGNORECASE)[-1]
        text = text.split("?")[0].split("#")[0].split("/")[0]
    return text.strip().lower()


def validate_streamer_input(raw_text: str) -> tuple[Optional[str], Optional[str]]:
    text = (raw_text or "").strip()
    if not text:
        return None, "스트리머 ID 또는 트위치 채널 주소를 입력해 주세요."
    if text.startswith("@"):
        text = text[1:].strip()
    if ("://" in text or "." in text) and "twitch.tv" not in text.lower():
        return None, "올바른 트위치 채널 주소(twitch.tv/아이디) 또는 스트리머 ID를 입력해 주세요."
    if "twitch.tv" in text.lower():
        m = _TWITCH_URL_RE.match(text)
        if not m:
            return None, "트위치 채널 주소를 인식할 수 없습니다. 예: https://www.twitch.tv/zukivors"
        clean = m.group(1).lower()
    else:
        clean = text.lower()
    if not _VALID_TWITCH_ID_RE.match(clean):
        return None, "스트리머 ID는 영문 소문자, 숫자, 밑줄(_)만 사용하며 2~25자여야 합니다."
    reserved = {"directory", "videos", "downloads", "jobs", "p", "settings", "subscriptions", "inventory", "wallet"}
    if clean in reserved:
        return None, f"'{clean}'은(는) 트위치 시스템 경로입니다. 실제 스트리머 ID를 입력해 주세요."
    return clean, None


def pick_color_for_id(streamer_id: str) -> str:
    h = int(hashlib.md5((streamer_id or "default").encode("utf-8")).hexdigest(), 16)
    return PROFILE_COLORS[h % len(PROFILE_COLORS)]


def format_recent_broadcast_date(iso_str: str) -> str:
    raw = (iso_str or "").strip()
    if not raw:
        return ""
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt_local = datetime.datetime.fromisoformat(raw).astimezone()
        now_local = datetime.datetime.now().astimezone()
        if dt_local.year == now_local.year:
            return dt_local.strftime("%m.%d")
        return dt_local.strftime("%y.%m.%d")
    except Exception:
        return ""


@dataclass
class StreamerProfile:
    id: str
    name: str = ""
    color: str = ""
    avatar_url: str = ""
    last_broadcast_at: str = ""

    def __post_init__(self) -> None:
        self.id = parse_streamer_id(self.id)
        if not self.name:
            self.name = self.id
        if not self.color or not self.color.startswith("#"):
            self.color = pick_color_for_id(self.id)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Optional["StreamerProfile"]:
        sid = parse_streamer_id(str(data.get("id", "")))
        if not sid:
            return None
        return cls(
            id=sid,
            name=str(data.get("name", "")).strip() or sid,
            color=str(data.get("color", "")).strip() or pick_color_for_id(sid),
            avatar_url=str(data.get("avatar_url", "")).strip(),
            last_broadcast_at=str(data.get("last_broadcast_at", "")).strip(),
        )


def fetch_twitch_batch_metadata(streamer_ids: List[str], timeout: float = 6.0) -> Optional[Dict[str, Dict[str, Any]]]:
    clean_ids = [s.strip().lower() for s in streamer_ids if _VALID_TWITCH_ID_RE.match((s or "").strip().lower())]
    if not clean_ids:
        return {}

    query_parts = []
    alias_to_id: Dict[str, str] = {}
    for idx, sid in enumerate(clean_ids):
        alias = f"u{idx}"
        alias_to_id[alias] = sid
        query_parts.append(
            f'{alias}: user(login: "{sid}") {{ login displayName profileImageURL(width: 150) '
            f'stream {{ id title createdAt viewersCount game {{ name }} }} '
            f'lastBroadcast {{ startedAt }} }}'
        )
    query = "query { " + " ".join(query_parts) + " }"

    try:
        payload = json.dumps({"query": query}).encode("utf-8")
        req = urllib.request.Request(
            TWITCH_GQL_URL,
            data=payload,
            headers={
                "Client-ID": TWITCH_PUBLIC_CLIENT_ID,
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None

    data = body.get("data")
    if not isinstance(data, dict):
        return None

    results: Dict[str, Dict[str, Any]] = {}
    for alias, sid in alias_to_id.items():
        user_obj = data.get(alias)
        if not isinstance(user_obj, dict):
            results[sid] = {
                "is_live": False,
                "stream_id": "",
                "display_name": "",
                "avatar_url": "",
                "last_broadcast_at": "",
                "stream_title": "",
                "viewers": 0,
                "game": "",
            }
            continue
        stream_obj = user_obj.get("stream")
        last_bc_obj = user_obj.get("lastBroadcast")
        stream_id = ""
        last_broadcast_at = ""
        stream_title = ""
        viewers = 0
        game = ""
        if isinstance(stream_obj, dict):
            stream_id = str(stream_obj.get("id") or "").strip()
            last_broadcast_at = str(stream_obj.get("createdAt") or "").strip()
            stream_title = str(stream_obj.get("title") or "").strip()
            viewers = int(stream_obj.get("viewersCount") or 0)
            game_obj = stream_obj.get("game")
            if isinstance(game_obj, dict):
                game = str(game_obj.get("name") or "").strip()
        elif isinstance(last_bc_obj, dict) and last_bc_obj.get("startedAt"):
            last_broadcast_at = str(last_bc_obj.get("startedAt") or "").strip()

        results[sid] = {
            "is_live": bool(stream_obj),
            "stream_id": stream_id,
            "display_name": str(user_obj.get("displayName") or "").strip(),
            "avatar_url": str(user_obj.get("profileImageURL") or "").strip(),
            "last_broadcast_at": last_broadcast_at,
            "stream_title": stream_title,
            "viewers": viewers,
            "game": game,
        }
    return results


def _make_circular_png(raw_bytes: bytes, size: int = 96) -> bytes:
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    img = img.crop((left, top, left + side, top + side))
    hi = size * 2
    img = img.resize((hi, hi), Image.Resampling.LANCZOS)
    mask = Image.new("L", (hi, hi), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, hi - 1, hi - 1), fill=255)
    img.putalpha(mask)
    out = img.resize((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


_BADGE_CACHE_LOCK = threading.Lock()
_BADGE_CACHE: "OrderedDict[tuple[str, str, int], bytes]" = OrderedDict()
_BADGE_CACHE_MAX = 256


def create_initial_badge_png(label: str, hex_color: str, size: int = 96) -> bytes:
    clean = (label or "?").strip()
    initial = clean[:2].upper() if clean.isascii() else clean[:1]
    color = hex_color if (hex_color and hex_color.startswith("#")) else "#3182F6"
    cache_key = (initial, color, int(size))
    with _BADGE_CACHE_LOCK:
        cached = _BADGE_CACHE.get(cache_key)
        if cached is not None:
            _BADGE_CACHE.move_to_end(cache_key)
            return cached

    hi = size * 2
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, hi - 1, hi - 1), fill=color)
    font = None
    font_size = int(hi * (0.42 if len(initial) == 1 else 0.34))
    for font_name in ("malgunbd.ttf", "segoeuib.ttf", "arialbd.ttf"):
        try:
            font = ImageFont.truetype(font_name, font_size)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), initial, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (hi - tw) / 2 - bbox[0]
    ty = (hi - th) / 2 - bbox[1]
    draw.text((tx, ty), initial, fill="#FFFFFF", font=font)
    out = img.resize((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    with _BADGE_CACHE_LOCK:
        _BADGE_CACHE[cache_key] = png_bytes
        _BADGE_CACHE.move_to_end(cache_key)
        while len(_BADGE_CACHE) > _BADGE_CACHE_MAX:
            _BADGE_CACHE.popitem(last=False)
    return png_bytes


class AvatarStore:
    """Disk-backed avatar cache for streamers."""

    def __init__(self, cache_dir: Path = AVATAR_CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()

    def _path(self, streamer_id: str) -> Path:
        safe = re.sub(r"[^a-z0-9_]", "", (streamer_id or "").lower())
        return self.cache_dir / f"{safe}.png"

    def has_cached(self, streamer_id: str) -> bool:
        p = self._path(streamer_id)
        try:
            return p.is_file() and p.stat().st_size > 200
        except OSError:
            return False

    def download(self, streamer_id: str, avatar_url: str, timeout: float = 5.0) -> bool:
        if not streamer_id or not avatar_url:
            return False
        sid = streamer_id.strip().lower()
        with self._lock:
            if sid in self._in_flight:
                return False
            self._in_flight.add(sid)
        try:
            req = urllib.request.Request(avatar_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            png_bytes = _make_circular_png(raw, size=96)
            target = self._path(sid)
            tmp = target.with_suffix(".png.tmp")
            tmp.write_bytes(png_bytes)
            os.replace(tmp, target)
            return True
        except Exception:
            return False
        finally:
            with self._lock:
                self._in_flight.discard(sid)

    def get_png_bytes(self, streamer_id: str, label: str = "", color: str = "#3182F6") -> bytes:
        p = self._path(streamer_id)
        try:
            if p.is_file() and p.stat().st_size > 200:
                return p.read_bytes()
        except OSError:
            pass
        return create_initial_badge_png(label or streamer_id, color, size=96)
