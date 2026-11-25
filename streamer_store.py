# -*- coding: utf-8 -*-
"""
Streamer Profile Store, Input Validation, Twitch Metadata (Live + Avatar) Fetcher,
and Circular Avatar Image Cache with Initial-Badge Fallback.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import urllib.request
from dataclasses import dataclass, asdict
from typing import Any

from PIL import Image, ImageDraw, ImageFont

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Toss-inspired curated profile accent palette
PROFILE_COLORS = [
    "#3182F6",  # Toss Blue
    "#00C471",  # Mint Green
    "#7B61FF",  # Soft Violet
    "#F04452",  # Coral Red
    "#FF8A00",  # Warm Orange
    "#00A8C6",  # Cyan Teal
    "#E04F9E",  # Berry Pink
    "#5C6BC0",  # Indigo
]

TWITCH_GQL_URL = "https://gql.twitch.tv/gql"
TWITCH_PUBLIC_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"

_VALID_TWITCH_ID_RE = re.compile(r"^[a-z0-9_]{2,25}$")
_TWITCH_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/([a-zA-Z0-9_]{2,25})(?:[/?#].*)?$",
    re.IGNORECASE,
)


def parse_streamer_id(raw_text: str) -> str:
    """
    Lenient parser for backward compatibility (CLI args / legacy config).
    Extracts channel login from a Twitch URL or plain ID.
    """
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


def validate_streamer_input(raw_text: str) -> tuple[str | None, str | None]:
    """
    Strict validator for Add/Edit Streamer modal.
    Returns `(clean_id, None)` on success or `(None, user_friendly_error)` on failure.
    """
    text = (raw_text or "").strip()
    if not text:
        return None, "스트리머 ID 또는 트위치 채널 주소를 입력해 주세요."

    if text.startswith("@"):
        text = text[1:].strip()

    # Check if user entered a URL from another site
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
        return (
            None,
            "스트리머 ID는 영문 소문자, 숫자, 밑줄(_)만 사용하며 2~25자여야 합니다.",
        )

    reserved = {"directory", "videos", "downloads", "jobs", "p", "settings", "subscriptions", "inventory", "wallet"}
    if clean in reserved:
        return None, f"'{clean}'은(는) 트위치 시스템 경로입니다. 실제 스트리머 ID를 입력해 주세요."

    return clean, None


def pick_color_for_id(streamer_id: str) -> str:
    h = int(hashlib.md5((streamer_id or "default").encode("utf-8")).hexdigest(), 16)
    return PROFILE_COLORS[h % len(PROFILE_COLORS)]


@dataclass
class StreamerProfile:
    id: str
    name: str = ""
    color: str = ""
    avatar_url: str = ""

    def __post_init__(self):
        self.id = parse_streamer_id(self.id)
        if not self.name:
            self.name = self.id
        if not self.color or not self.color.startswith("#"):
            self.color = pick_color_for_id(self.id)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StreamerProfile | None":
        sid = parse_streamer_id(str(data.get("id", "")))
        if not sid:
            return None
        return cls(
            id=sid,
            name=str(data.get("name", "")).strip() or sid,
            color=str(data.get("color", "")).strip() or pick_color_for_id(sid),
            avatar_url=str(data.get("avatar_url", "")).strip(),
        )


def discover_existing_streamers(root_dir: str) -> list[str]:
    """
    Scans immediate subdirectories of `root_dir` (e.g. `recordings/zukivors`,
    `recordings/optimishreal`) that look like valid Twitch streamer folders.
    """
    found: list[str] = []
    if not root_dir or not os.path.isdir(root_dir):
        return found
    try:
        for entry in sorted(os.listdir(root_dir)):
            full = os.path.join(root_dir, entry)
            if not os.path.isdir(full):
                continue
            clean, err = validate_streamer_input(entry)
            if clean and not err and clean not in found:
                found.append(clean)
    except OSError:
        pass
    return found


def build_initial_profiles(
    saved_list: list[dict] | None,
    legacy_streamer_id: str,
    root_recordings_dir: str,
) -> list[StreamerProfile]:
    """
    Loads saved profiles from config.json, or migrates seamlessly from
    legacy `streamer_id` + existing recording folders on first run.
    """
    profiles: list[StreamerProfile] = []
    seen: set[str] = set()

    if isinstance(saved_list, list):
        for item in saved_list:
            if isinstance(item, dict):
                p = StreamerProfile.from_dict(item)
                if p and p.id not in seen:
                    profiles.append(p)
                    seen.add(p.id)

    # First-time migration when no profiles were saved yet
    if not profiles:
        legacy = parse_streamer_id(legacy_streamer_id)
        if legacy and legacy not in seen:
            profiles.append(StreamerProfile(id=legacy, name=legacy))
            seen.add(legacy)

        for folder_id in discover_existing_streamers(root_recordings_dir):
            if folder_id not in seen:
                profiles.append(StreamerProfile(id=folder_id, name=folder_id))
                seen.add(folder_id)

    return profiles


# ==============================================================================
# Twitch Live Status & Profile Metadata Fetcher (Batch GQL + Streamlink Fallback)
# ==============================================================================
def fetch_twitch_batch_metadata(streamer_ids: list[str], timeout: float = 6.0) -> dict[str, dict[str, Any]] | None:
    """
    Queries Twitch public GQL in a single HTTP request for all registered streamers.
    Returns `{streamer_id: {"is_live": bool, "display_name": str, "avatar_url": str}}`
    or `None` if the request failed (caller can fall back to streamlink).
    """
    clean_ids = [s.strip().lower() for s in streamer_ids if _VALID_TWITCH_ID_RE.match((s or "").strip().lower())]
    if not clean_ids:
        return {}

    query_parts = []
    alias_to_id: dict[str, str] = {}
    for idx, sid in enumerate(clean_ids):
        alias = f"u{idx}"
        alias_to_id[alias] = sid
        query_parts.append(
            f'{alias}: user(login: "{sid}") {{ login displayName profileImageURL(width: 150) stream {{ id }} }}'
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

    results: dict[str, dict[str, Any]] = {}
    for alias, sid in alias_to_id.items():
        user_obj = data.get(alias)
        if not isinstance(user_obj, dict):
            results[sid] = {"is_live": False, "display_name": "", "avatar_url": ""}
            continue
        results[sid] = {
            "is_live": bool(user_obj.get("stream")),
            "display_name": str(user_obj.get("displayName") or "").strip(),
            "avatar_url": str(user_obj.get("profileImageURL") or "").strip(),
        }
    return results


def check_live_via_streamlink(streamlink_exe: str, plugins_dir: str, streamer_id: str) -> bool:
    cmd = [
        streamlink_exe,
        "--plugin-dirs", plugins_dir,
        f"https://www.twitch.tv/{streamer_id}",
        "--stream-url",
    ]
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=7,
            creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0 and "http" in r.stdout
    except Exception:
        return False


# ==============================================================================
# Circular Avatar Image Cache & Initial-Badge Fallback (PIL)
# ==============================================================================
def _make_circular(img: Image.Image, size: int) -> Image.Image:
    """Center-crops an image to square and applies an anti-aliased circular mask."""
    img = img.convert("RGBA")
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    img = img.crop((left, top, left + side, top + side))

    scale = 2
    hi = size * scale
    img = img.resize((hi, hi), Image.Resampling.LANCZOS)

    mask = Image.new("L", (hi, hi), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, hi - 1, hi - 1), fill=255)
    img.putalpha(mask)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def create_initial_badge_image(label: str, hex_color: str, size: int = 72) -> Image.Image:
    """Generates a crisp anti-aliased circular badge with 1~2 initials."""
    scale = 2
    hi = size * scale
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    color = hex_color if (hex_color and hex_color.startswith("#")) else "#3182F6"
    draw.ellipse((0, 0, hi - 1, hi - 1), fill=color)

    clean = (label or "?").strip()
    initial = clean[:2].upper() if clean.isascii() else clean[:1]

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

    return img.resize((size, size), Image.Resampling.LANCZOS)


class AvatarCache:
    """Downloads, caches on disk, and returns circular PIL images for streamers."""

    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)
        self._mem_pil: dict[tuple[str, int], Image.Image] = {}

    def _cache_path(self, streamer_id: str) -> str:
        return os.path.join(self.cache_dir, f"{streamer_id.lower()}.png")

    def download_avatar(self, streamer_id: str, avatar_url: str, timeout: float = 5.0) -> bool:
        if not streamer_id or not avatar_url:
            return False
        try:
            req = urllib.request.Request(avatar_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            img = Image.open(io.BytesIO(raw))
            circ = _make_circular(img, 96)
            circ.save(self._cache_path(streamer_id), format="PNG")
            # Clear cached sizes for this streamer so next get reloads fresh avatar
            for k in list(self._mem_pil.keys()):
                if k[0] == streamer_id.lower():
                    self._mem_pil.pop(k, None)
            return True
        except Exception:
            return False

    def has_cached_avatar(self, streamer_id: str) -> bool:
        p = self._cache_path(streamer_id)
        return os.path.exists(p) and os.path.getsize(p) > 200

    def get_pil_avatar(self, profile: StreamerProfile, size: int = 38) -> Image.Image:
        key = (profile.id.lower(), size)
        cached = self._mem_pil.get(key)
        if cached is not None:
            return cached

        p = self._cache_path(profile.id)
        if os.path.exists(p) and os.path.getsize(p) > 200:
            try:
                img = Image.open(p).convert("RGBA")
                if img.size != (size, size):
                    img = img.resize((size, size), Image.Resampling.LANCZOS)
                self._mem_pil[key] = img
                return img
            except Exception:
                pass

        return create_initial_badge_image(profile.name or profile.id, profile.color, size=size * 2).resize(
            (size, size), Image.Resampling.LANCZOS
        )

    def invalidate(self, streamer_id: str):
        sid = streamer_id.lower()
        for k in list(self._mem_pil.keys()):
            if k[0] == sid:
                self._mem_pil.pop(k, None)
