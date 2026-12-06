# -*- coding: utf-8 -*-
# 역할: Patreon·YouTube URL 파싱, 경로 정제, yt-dlp 오류 분류 및 작업 모델 정의
"""URL parsing, sanitization, yt-dlp error classification, and job model for Patreon/YouTube/Patreaction."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from .utils import WINDOWS_FORBIDDEN_RE

MAX_FINISHED_JOBS = 100
FINISHED_STATUSES = frozenset(("completed", "failed", "cancelled"))

PATREON_SYSTEM_SEGMENTS = {
    "",
    "login",
    "signup",
    "logout",
    "home",
    "settings",
    "pricing",
    "checkout",
    "notifications",
    "messages",
    "search",
    "explore",
    "about",
    "policy",
    "legal",
    "oauth2",
    "api",
}

YOUTUBE_HOSTS = frozenset(
    ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be")
)
_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,}$")


def sanitize_path_component(raw: str, max_len: int, default: str = "") -> str:
    """Sanitize a single folder or file stem component for Windows paths."""
    cleaned = WINDOWS_FORBIDDEN_RE.sub("_", (raw or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:max_len] or default


def sanitize_folder_name(name: str) -> str:
    return sanitize_path_component(name, 80, default="patreon")


def sanitize_filename_stem(raw: str, max_len: int = 100) -> str:
    return sanitize_path_component(raw, max_len, default="")


def escape_ytdlp_template(text: str) -> str:
    """Escape literal '%' so yt-dlp output templates do not interpret user text."""
    return (text or "").replace("%", "%%")


def validate_http_url(raw: str, *, field_name: str) -> str:
    """Validate that a string is a clean HTTP(S) URL without control characters."""
    val = (raw or "").strip()
    if not val:
        raise ValueError(f"{field_name}을(를) 입력해 주세요.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in val):
        raise ValueError(f"유효하지 않은 {field_name}입니다.")
    try:
        parsed = urllib.parse.urlparse(val)
    except Exception as exc:
        raise ValueError(f"유효하지 않은 {field_name}입니다.") from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"{field_name}은(는) http 또는 https 주소여야 합니다.")
    return val


def _parse_youtube_url(parsed: urllib.parse.ParseResult, host: str) -> Optional[Dict[str, str]]:
    segments = [urllib.parse.unquote(seg) for seg in parsed.path.split("/") if seg]
    qs = urllib.parse.parse_qs(parsed.query)

    def video(vid: str) -> Optional[Dict[str, str]]:
        vid = (vid or "").strip()
        if not _YT_ID_RE.match(vid):
            return None
        return {
            "url": f"https://www.youtube.com/watch?v={vid}",
            "kind": "video",
            "creator_hint": "",
            "display_label": f"YouTube ({vid})",
            "source": "youtube",
        }

    if host.endswith("youtu.be"):
        return video(segments[0]) if segments else None
    if not segments:
        return None
    first = segments[0].lower()
    if first == "watch":
        return video((qs.get("v") or [""])[0])
    if first in ("shorts", "live", "embed") and len(segments) >= 2:
        return video(segments[1])
    if first == "playlist":
        lid = (qs.get("list") or [""])[0].strip()
        if not lid:
            return None
        return {
            "url": f"https://www.youtube.com/playlist?list={lid}",
            "kind": "playlist",
            "creator_hint": "",
            "display_label": f"재생목록 ({lid})",
            "source": "youtube",
        }
    name = ""
    if first.startswith("@"):
        name = segments[0]
    elif first in ("channel", "c", "user") and len(segments) >= 2:
        name = segments[1]
    if not name:
        return None
    return {
        "url": f"https://www.youtube.com{parsed.path}",
        "kind": "channel",
        "creator_hint": name,
        "display_label": name,
        "source": "youtube",
    }


def parse_patreon_urls(raw_text: str) -> Tuple[List[Dict[str, str]], List[str]]:
    """Parse single or multiline Patreon post / creator URLs.

    Returns (valid_entries, invalid_lines). Invalid lines never block valid entries.
    """
    valid: List[Dict[str, str]] = []
    invalid: List[str] = []
    seen: set[str] = set()

    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Support pasting raw URL without scheme
        candidate = line
        if re.match(
            r"^(?:(?:www|m|music)\.)?(?:patreon\.com|youtube\.com)/|^youtu\.be/",
            candidate,
            re.IGNORECASE,
        ):
            candidate = "https://" + candidate

        try:
            parsed = urllib.parse.urlparse(candidate)
        except Exception:
            invalid.append(line)
            continue

        host = (parsed.hostname or "").lower()
        if parsed.scheme in ("http", "https") and host in YOUTUBE_HOSTS:
            yt = _parse_youtube_url(parsed, host)
            if yt is None:
                invalid.append(line)
                continue
            key = yt["url"].rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            valid.append(yt)
            continue
        if parsed.scheme not in ("http", "https") or host not in (
            "patreon.com",
            "www.patreon.com",
            "m.patreon.com",
        ):
            invalid.append(line)
            continue

        segments = [seg for seg in parsed.path.split("/") if seg]
        if not segments:
            invalid.append(line)
            continue

        first = segments[0].lower()
        if first in PATREON_SYSTEM_SEGMENTS:
            invalid.append(line)
            continue

        kind = "creator"
        creator_hint = ""
        display_label = ""

        if first == "posts" and len(segments) >= 2:
            kind = "post"
            slug = urllib.parse.unquote(segments[1])
            display_label = slug
            creator_hint = ""
        elif first in ("c", "cw") and len(segments) >= 2:
            kind = "creator"
            creator_hint = urllib.parse.unquote(segments[1])
            display_label = creator_hint
        elif first == "user":
            qs = urllib.parse.parse_qs(parsed.query)
            uid = (qs.get("u") or [""])[0].strip()
            if not uid:
                invalid.append(line)
                continue
            kind = "creator"
            creator_hint = f"user_{uid}"
            display_label = f"크리에이터 (u={uid})"
        elif first == "collection" and len(segments) >= 2:
            kind = "creator"
            creator_hint = f"collection_{segments[1]}"
            display_label = f"컬렉션 #{segments[1]}"
        else:
            kind = "creator"
            creator_hint = urllib.parse.unquote(segments[0])
            display_label = creator_hint

        norm_url = f"https://www.patreon.com{parsed.path}"
        if parsed.query:
            norm_url += f"?{parsed.query}"
        norm_key = norm_url.rstrip("/").lower()
        if norm_key in seen:
            continue
        seen.add(norm_key)

        valid.append(
            {
                "url": norm_url,
                "kind": kind,
                "creator_hint": creator_hint,
                "display_label": display_label or norm_url,
                "source": "patreon",
            }
        )

    return valid, invalid


def classify_yt_dlp_error(log_text: str, source: str = "patreon") -> Tuple[str, str]:
    """Classify yt-dlp error output into (error_code, user_friendly_korean_message)."""
    low = (log_text or "").lower()

    if any(
        k in low
        for k in (
            "http error 401",
            "unauthorized",
            "sign in",
            "log in",
            "login required",
            "session_id",
            "not logged in",
            "cookies are needed",
            "authentication",
        )
    ):
        if source == "youtube":
            return ("auth_required", "YouTube 인증이 필요하거나 연령/멤버십 제한 영상입니다.")
        if source == "patreaction":
            return ("auth_required", "스트림 인증에 실패했습니다. Patreaction 페이지에서 영상을 다시 로드한 뒤 시도해 주세요.")
        return (
            "auth_required",
            "인증이 필요하거나 세션이 만료되었습니다. 상단의 'Patreon 로그인' 버튼으로 다시 인증해 주세요.",
        )

    if any(
        k in low
        for k in (
            "http error 403",
            "for patrons only",
            "only available to",
            "higher tier",
            "unlock this post",
            "pledge",
            "forbidden",
            "access denied",
            "this post is locked",
            "patron-only",
        )
    ):
        if source == "patreaction":
            return (
                "access_denied",
                "스트림 접근이 거부되었습니다 (403). Referer 또는 만료된 영상 토큰을 확인해 주세요.",
            )
        return (
            "access_denied",
            "접근 권한 없음 (구독 티어가 부족하거나 비공개/잠금 게시물입니다).",
        )

    if any(k in low for k in ("http error 404", "not found", "does not exist")):
        if source == "youtube":
            return ("not_found", "영상을 찾을 수 없습니다 (404).")
        if source == "patreaction":
            return ("not_found", "영상 스트림을 찾을 수 없습니다 (404). 임시 스트림 주소가 만료되었을 수 있습니다.")
        return (
            "not_found",
            "게시물 또는 크리에이터 페이지를 찾을 수 없습니다 (404).",
        )

    if any(
        k in low
        for k in (
            "no video formats found",
            "unsupported url",
            "no media",
            "did not match filter",
        )
    ):
        return (
            "no_video",
            "이 링크에 다운로드 가능한 영상이 없거나 외부 임베드 옵션이 꺼져 있습니다.",
        )

    if any(k in low for k in ("no space left", "errno 28")):
        return ("disk_full", "디스크 저장 공간이 부족하여 다운로드가 중단되었습니다.")

    for line in reversed((log_text or "").splitlines()):
        s = line.strip()
        if s.startswith("ERROR:"):
            return ("download_failed", s[:220])

    return ("download_failed", "다운로드 중 오류가 발생했습니다. 인증 상태와 링크를 확인해 주세요.")


@dataclass
class PatreonJob:
    id: str
    url: str
    kind: str  # "post" | "creator" | "video" | "playlist" | "channel" | "stream" | "invalid"
    title: str
    creator_name: str = ""
    creator_folder: str = ""
    status: str = "queued"  # "queued" | "preparing" | "downloading" | "muxing" | "completed" | "failed" | "cancelled"
    phase_message: str = "대기 중 (순차 대기열)"
    progress: float = 0.0
    current_item_index: int = 0
    total_items: int = 0
    current_item_title: str = ""
    downloaded_count: int = 0
    skipped_count: int = 0
    speed_text: str = ""
    size_text: str = ""
    skip_duplicates: bool = True
    include_embeds: bool = True
    output_path: Optional[str] = None
    output_dir: Optional[str] = None
    disk_warning: Optional[str] = None
    error_code: Optional[str] = None
    error: Optional[str] = None
    created_at: float = 0.0
    updated_at: float = 0.0
    source: str = "patreon"  # "patreon" | "youtube" | "patreaction"
    referer: str = ""
    page_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
