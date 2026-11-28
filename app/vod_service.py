# -*- coding: utf-8 -*-
"""SullyGnome-centric Twitch VOD Recovery, CDN Probing, and Large-File Safe Downloader."""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
from lxml import html as lxml_html

from .config import (
    CREATE_NO_WINDOW,
    DEFAULT_RECORDINGS_DIR,
    ConfigStore,
    find_ffmpeg_exe,
    get_disk_space_info,
    resolve_streamer_save_dir,
)
from .events import EventBus

TWITCH_GQL_URL = "https://gql.twitch.tv/gql"
TWITCH_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)

SULLYGNOME_STREAM_RE = re.compile(
    r"(?:https?://)?(?:www\.)?sullygnome\.com/channel/([a-zA-Z0-9_]{2,25})(?:/[^/?#\s]+)*/stream/(\d{6,16})",
    re.IGNORECASE,
)

WINDOWS_FORBIDDEN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

CLOUDFRONT_DOMAINS: Tuple[str, ...] = (
    "https://d2e2de1etea730.cloudfront.net",
    "https://dqrpb9wgowsf5.cloudfront.net",
    "https://ds0h3roq6wcgc.cloudfront.net",
    "https://d2nvs31859zcd8.cloudfront.net",
    "https://d2aba1wr3818hz.cloudfront.net",
    "https://d3c27h4odz752x.cloudfront.net",
    "https://dgeft87wbj63p.cloudfront.net",
    "https://d1m7jfoe9zdc1j.cloudfront.net",
    "https://d3vd9lfkzbru3h.cloudfront.net",
    "https://d2vjef5jvl6bfs.cloudfront.net",
    "https://d1ymi26ma8va5x.cloudfront.net",
    "https://d1g1f25tn8m2e6.cloudfront.net",
    "https://dywqexolan831.cloudfront.net",
    "https://d2um2qdswy1tb0.cloudfront.net",
    "https://d3aqoihi2n8ty8.cloudfront.net",
    "https://d1mhjrowxxagfy.cloudfront.net",
    "https://d6d4ismr40iw.cloudfront.net",
    "https://d3fi1amfgojobc.cloudfront.net",
    "https://d2vyf52d43832m.cloudfront.net",
    "https://d1w2poirtb3as9.cloudfront.net",
    "https://d2vi6trrdongqn.cloudfront.net",
    "https://d1ndex63qxojbr.cloudfront.net",
    "https://d1oca24q5dwo6d.cloudfront.net",
    "https://d1xhnb4ptk05mw.cloudfront.net",
    "https://d2dylwb3shzel1.cloudfront.net",
    "https://d2xmjdvx03ij56.cloudfront.net",
    "https://d36nr0u3xmc4mm.cloudfront.net",
    "https://d3stzm2eumvgb4.cloudfront.net",
    "https://d6tizftlrpuof.cloudfront.net",
    "https://ddacn6pr5v0tl.cloudfront.net",
    "https://dykkng5hnh52u.cloudfront.net",
    "https://vod-secure.twitch.tv",
    "https://vod-metro.twitch.tv",
    "https://vod-pop-secure.twitch.tv",
)

QUALITY_CANDIDATES: Tuple[Tuple[str, str], ...] = (
    ("chunked", "원본 최고화질 (Source)"),
    ("1080p60", "1080p60"),
    ("1080p30", "1080p30"),
    ("1080p", "1080p"),
    ("720p60", "720p60"),
    ("720p30", "720p30"),
    ("480p30", "480p30"),
    ("360p30", "360p30"),
    ("160p30", "160p30"),
    ("audio_only", "오디오 전용"),
)


@dataclass
class QualityVariant:
    id: str
    label: str
    m3u8_url: str
    unmuted_m3u8_url: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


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


def parse_sullygnome_links(raw_text: str) -> Tuple[List[Dict[str, str]], List[str]]:
    """Extract deduplicated SullyGnome stream links from single or multiline pasted text."""
    entries: List[Dict[str, str]] = []
    invalid_lines: List[str] = []
    seen: set[str] = set()

    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matches = list(SULLYGNOME_STREAM_RE.finditer(line))
        if not matches:
            invalid_lines.append(line)
            continue
        for m in matches:
            login = m.group(1).lower()
            stream_id = m.group(2)
            key = f"sg:{login}:{stream_id}"
            if key in seen:
                continue
            seen.add(key)
            url = m.group(0)
            if not url.lower().startswith("http"):
                url = "https://" + url
            entries.append(
                {
                    "key": key,
                    "login": login,
                    "stream_id": stream_id,
                    "url": url,
                }
            )
    return entries, invalid_lines


def compute_cdn_key(login: str, stream_id: str, unix_ts: int) -> str:
    base = f"{login.lower()}_{stream_id}_{unix_ts}"
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]
    return f"{digest}_{base}"


def sanitize_filename(name: str, max_len: int = 110) -> str:
    cleaned = WINDOWS_FORBIDDEN_RE.sub("_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "twitch_vod"
    if cleaned.upper() in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned[:max_len].strip(" .")


def build_output_path(
    base_dir: Path,
    streamer_login: str,
    title: str,
    started_at: Optional[str],
    quality_id: str,
) -> Path:
    date_prefix = datetime.now().strftime("%Y-%m-%d")
    if started_at:
        try:
            dt = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            date_prefix = dt.astimezone().strftime("%Y-%m-%d")
        except Exception:
            pass
    safe_streamer = sanitize_filename(streamer_login, 30)
    safe_title = sanitize_filename(title, 80)
    safe_quality = sanitize_filename(quality_id, 20)
    stem = f"[{date_prefix}] {safe_streamer} - {safe_title} ({safe_quality})"
    candidate = base_dir / f"{stem}.mp4"
    counter = 2
    while candidate.exists():
        candidate = base_dir / f"{stem} ({counter}).mp4"
        counter += 1
    return candidate


def derive_unmute_candidates(seg_uri: str) -> List[str]:
    candidates: List[str] = []
    if "-muted.mp4" in seg_uri:
        candidates.append(seg_uri.replace("-muted.mp4", "-unmuted.mp4"))
        candidates.append(seg_uri.replace("-muted.mp4", ".mp4"))
    elif "-muted.ts" in seg_uri:
        candidates.append(seg_uri.replace("-muted.ts", "-unmuted.ts"))
        candidates.append(seg_uri.replace("-muted.ts", ".ts"))
    return candidates


def derive_muted_fallbacks(seg_uri: str) -> List[str]:
    fallbacks: List[str] = []
    if "-unmuted.mp4" in seg_uri:
        fallbacks.append(seg_uri.replace("-unmuted.mp4", "-muted.mp4"))
        fallbacks.append(seg_uri.replace("-unmuted.mp4", ".mp4"))
    elif "-unmuted.ts" in seg_uri:
        fallbacks.append(seg_uri.replace("-unmuted.ts", "-muted.ts"))
        fallbacks.append(seg_uri.replace("-unmuted.ts", ".ts"))
    return fallbacks


def analyze_media_playlist(m3u8_text: str) -> Dict[str, Any]:
    total_segments = 0
    muted_segments = 0
    muted_seconds = 0.0
    unmuted_tagged_segments = 0
    unmuted_tagged_seconds = 0.0
    sample_unmuted_uri: Optional[str] = None
    total_seconds = 0.0
    twitch_total_secs: Optional[float] = None
    last_extinf = 10.0

    for raw_line in m3u8_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-TWITCH-TOTAL-SECS:"):
            try:
                twitch_total_secs = float(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("#EXTINF:"):
            try:
                last_extinf = float(line.split(":", 1)[1].split(",", 1)[0].strip())
                total_seconds += last_extinf
            except ValueError:
                last_extinf = 10.0
        elif not line.startswith("#"):
            total_segments += 1
            if "-muted." in line:
                muted_segments += 1
                muted_seconds += last_extinf
            elif "-unmuted." in line:
                unmuted_tagged_segments += 1
                unmuted_tagged_seconds += last_extinf
                if sample_unmuted_uri is None:
                    sample_unmuted_uri = line

    final_duration = int(round(twitch_total_secs if twitch_total_secs is not None else total_seconds))
    return {
        "total_segments": total_segments,
        "muted_segments": muted_segments,
        "muted_seconds_est": int(round(muted_seconds)),
        "unmuted_tagged_segments": unmuted_tagged_segments,
        "unmuted_tagged_seconds_est": int(round(unmuted_tagged_seconds)),
        "sample_unmuted_uri": sample_unmuted_uri,
        "duration_seconds": final_duration if final_duration > 0 else None,
    }


def parse_hls_for_download(
    m3u8_text: str, playlist_url: str
) -> Tuple[List[str], Optional[Tuple[str, str]], List[Tuple[int, str, str]]]:
    template_lines: List[str] = []
    init_map: Optional[Tuple[str, str]] = None
    segments: List[Tuple[int, str, str]] = []

    for raw_line in m3u8_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-MAP:"):
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                orig_map = m.group(1)
                remote_map = urllib.parse.urljoin(playlist_url, orig_map)
                ext = Path(urllib.parse.urlparse(orig_map).path).suffix or ".mp4"
                local_map = f"init{ext}"
                init_map = (remote_map, local_map)
                line = re.sub(r'URI="[^"]+"', f'URI="{local_map}"', line)
            template_lines.append(line)
        elif line.startswith("#"):
            template_lines.append(line)
        else:
            idx = len(segments)
            remote_seg = urllib.parse.urljoin(playlist_url, line)
            segments.append((idx, remote_seg, line))
            template_lines.append(f"__SEG_{idx}__")

    if "#EXT-X-ENDLIST" not in template_lines:
        template_lines.append("#EXT-X-ENDLIST")

    return template_lines, init_map, segments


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


# ------------------------------------------------------------------------------
# Metadata Fetchers for SullyGnome Links (TwitchTracker + vodvod.top + SullyGnome)
# ------------------------------------------------------------------------------
async def _fetch_gql_display_name(client: httpx.AsyncClient, login: str) -> str:
    query = 'query($login: String!) { user(login: $login) { displayName } }'
    try:
        r = await client.post(
            TWITCH_GQL_URL,
            headers={"Client-ID": TWITCH_CLIENT_ID},
            json={"query": query, "variables": {"login": login}},
            timeout=6.0,
        )
        if r.status_code == 200:
            user = (r.json().get("data") or {}).get("user")
            if isinstance(user, dict) and user.get("displayName"):
                return str(user["displayName"]).strip()
    except Exception:
        pass
    return login


async def _fetch_twitchtracker_single(client: httpx.AsyncClient, login: str, stream_id: str) -> Optional[Dict[str, Any]]:
    url = f"https://twitchtracker.com/{urllib.parse.quote(login)}/streams/{stream_id}"
    try:
        resp = await client.get(url, timeout=10.0)
        if resp.status_code != 200:
            return None
        text = resp.text
        if "<title>just a moment" in text.lower():
            return None

        ts_matches = re.findall(r"(20\d{2}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", text)
        started_iso = None
        if ts_matches:
            try:
                dt = datetime.strptime(ts_matches[0], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                started_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass

        doc = lxml_html.fromstring(text)
        title = ""
        for xp in (
            "//div[contains(@class,'stream-headline')]//text()",
            "//div[contains(@class,'status')]//text()",
            "//meta[@property='og:description']/@content",
        ):
            vals = [v.strip() for v in doc.xpath(xp) if v.strip()]
            if vals:
                cand = " ".join(vals)
                if len(cand) > 2:
                    title = cand[:200]
                    break

        duration_seconds = None
        m_hr = re.search(r"(\d+(?:\.\d+)?)\s*(?:hrs?|hours?)", text, re.I)
        if m_hr:
            try:
                duration_seconds = int(float(m_hr.group(1)) * 3600)
            except ValueError:
                pass

        return {
            "started_at": started_iso,
            "precision": "second" if started_iso else "unknown",
            "title": title,
            "duration_seconds": duration_seconds,
        }
    except Exception:
        return None


async def _fetch_vodvod_single(client: httpx.AsyncClient, login: str, stream_id: str) -> Optional[Dict[str, Any]]:
    url = f"https://api.vodvod.top/channels/@{urllib.parse.quote(login)}"
    try:
        resp = await client.get(url, timeout=8.0)
        if resp.status_code != 200:
            return None
        entries = resp.json()
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            meta = entry.get("Metadata")
            if not isinstance(meta, dict):
                continue
            if str(meta.get("StreamID") or "").strip() != str(stream_id):
                continue
            started_raw = str(meta.get("StartTime") or "").strip()
            started_iso = None
            if started_raw:
                try:
                    dt = datetime.fromisoformat(started_raw.replace("Z", "+00:00")).astimezone(timezone.utc)
                    started_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                except ValueError:
                    started_iso = started_raw
            dur_sec = None
            hls_dur = meta.get("HlsDurationSeconds")
            if isinstance(hls_dur, dict) and hls_dur.get("Valid") and hls_dur.get("Float64"):
                try:
                    dur_sec = int(round(float(hls_dur["Float64"])))
                except (TypeError, ValueError):
                    pass
            return {
                "started_at": started_iso,
                "precision": "second" if started_iso else "unknown",
                "title": str(meta.get("TitleAtStart") or "").strip(),
                "duration_seconds": dur_sec,
            }
    except Exception:
        pass
    return None


async def _fetch_sullygnome_page(client: httpx.AsyncClient, source_url: str) -> Optional[Dict[str, Any]]:
    """Best-effort direct SullyGnome stream page fallback for timestamp/title."""
    try:
        resp = await client.get(source_url, timeout=10.0)
        if resp.status_code != 200:
            return None
        text = resp.text
        if "<title>just a moment" in text.lower() or "cf-challenge" in text.lower():
            return None

        started_iso = None
        precision = "unknown"
        m_iso = re.search(r"(20\d{2}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)", text)
        if m_iso:
            started_iso = m_iso.group(1)
            precision = "second"
        else:
            m_dt = re.search(r"(20\d{2}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", text)
            if m_dt:
                dt = datetime.strptime(m_dt.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                started_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                precision = "second"

        title = ""
        try:
            doc = lxml_html.fromstring(text)
            for xp in (
                "//meta[@property='og:description']/@content",
                "//div[contains(@class,'MiddleSubHeaderItemValue')]//text()",
                "//title/text()",
            ):
                vals = [v.strip() for v in doc.xpath(xp) if v.strip()]
                if vals:
                    cand = " ".join(vals)
                    if "sullygnome" not in cand.lower() and len(cand) > 2:
                        title = cand[:200]
                        break
        except Exception:
            pass

        return {
            "started_at": started_iso,
            "precision": precision,
            "title": title,
            "duration_seconds": None,
        }
    except Exception:
        return None


async def _probe_cdn_hash(
    client: httpx.AsyncClient,
    login: str,
    stream_id: str,
    started_at: str,
    precision: str = "second",
) -> Dict[str, Any]:
    """Probe Twitch CloudFront domains to classify alive / muted / blocked_403 / expired."""
    try:
        dt = datetime.fromisoformat(started_at.replace("Z", "+00:00")).astimezone(timezone.utc)
        base_ts = int(dt.timestamp())
    except Exception:
        return {"status": "expired", "reason": "방송 시작 시각을 해석할 수 없어 CDN 조회를 진행하지 못했습니다."}

    days_ago = max(0, (datetime.now(timezone.utc) - dt).days)
    is_past_retention = days_ago > 60

    if precision == "minute":
        waves = [list(range(0, 60)), [-1, -2, -3, 60, 61, 62]]
    else:
        waves = [[0], [-1, 1, -2, 2, -3, 3], [-4, 4, -5, 5]]

    found_url: Optional[str] = None
    found_ts: Optional[int] = None
    saw_403_on_cdn = False
    sem = asyncio.Semaphore(48)

    async def _check_one(url: str, ts_val: int) -> Tuple[Optional[str], int, int]:
        async with sem:
            try:
                r = await client.head(url, timeout=3.5)
                if r.status_code == 200:
                    return (url, ts_val, 200)
                if r.status_code == 403 and "twitch.tv" in url:
                    return (None, ts_val, 403)
            except Exception:
                pass
        return (None, ts_val, 0)

    for deltas in waves:
        tasks = []
        for delta in deltas:
            ts_val = base_ts + delta
            cdn_key = compute_cdn_key(login, stream_id, ts_val)
            for domain in CLOUDFRONT_DOMAINS:
                tasks.append(_check_one(f"{domain}/{cdn_key}/chunked/index-dvr.m3u8", ts_val))

        results = await asyncio.gather(*tasks)
        for res_url, res_ts, code in results:
            if code == 200 and res_url:
                found_url, found_ts = res_url, res_ts
                break
            if code == 403:
                saw_403_on_cdn = True
        if found_url:
            break

    if not found_url or found_ts is None:
        if saw_403_on_cdn and not is_past_retention:
            return {
                "status": "blocked_403",
                "reason": "트위치 CDN에서 HTTP 403(한국 IP VOD 지역 제한 등 접근 차단)이 반환되어 현재 네트워크에서는 다운로드할 수 없습니다.",
            }
        if is_past_retention:
            return {
                "status": "expired",
                "reason": f"트위치 서버 최대 보관 기간(60일) 경과({days_ago}일 전)로 원본이 영구 파기되어 복구할 수 없습니다.",
            }
        return {
            "status": "expired",
            "reason": "트위치 원본 CDN 조회 결과 이미 파기되었거나 보관되지 않은 방송입니다.",
        }

    cdn_base = found_url.rsplit("/chunked/", 1)[0]
    started_iso = datetime.fromtimestamp(found_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    async def _probe_quality(qid: str, qlabel: str) -> Optional[QualityVariant]:
        if qid == "chunked":
            return QualityVariant(id="chunked", label=qlabel, m3u8_url=found_url)
        qurl = f"{cdn_base}/{qid}/index-dvr.m3u8"
        try:
            rq = await client.head(qurl, timeout=3.5)
            if rq.status_code == 200:
                return QualityVariant(id=qid, label=qlabel, m3u8_url=qurl)
        except Exception:
            pass
        return None

    playlist_resp, *quality_results = await asyncio.gather(
        client.get(found_url, timeout=10.0),
        *(_probe_quality(qid, qlabel) for qid, qlabel in QUALITY_CANDIDATES),
    )

    if playlist_resp.status_code == 403:
        return {
            "status": "blocked_403",
            "reason": "트위치 CDN에서 HTTP 403(한국 IP VOD 지역 제한 등 접근 차단)이 반환되어 현재 네트워크에서는 다운로드할 수 없습니다.",
            "started_at": started_iso,
        }
    if playlist_resp.status_code != 200:
        return {
            "status": "expired",
            "reason": f"플레이리스트를 불러오지 못했습니다 (HTTP {playlist_resp.status_code}).",
            "started_at": started_iso,
        }

    stats = analyze_media_playlist(playlist_resp.text)
    variants = [q for q in quality_results if q is not None]
    if not variants:
        variants = [QualityVariant(id="chunked", label="원본 최고화질 (Source)", m3u8_url=found_url)]

    muted_segs = stats["muted_segments"]
    muted_secs = stats["muted_seconds_est"]
    unmute_recoverable = False

    if muted_segs == 0 and stats["unmuted_tagged_segments"] > 0 and stats["sample_unmuted_uri"]:
        sample_url = urllib.parse.urljoin(found_url, stats["sample_unmuted_uri"])
        sample_status = 200
        try:
            rs = await client.head(sample_url, timeout=4.0)
            sample_status = rs.status_code
        except Exception:
            pass
        is_partial_unmuted = stats["unmuted_tagged_segments"] < stats["total_segments"]
        if sample_status in {403, 404} or is_partial_unmuted:
            muted_segs = stats["unmuted_tagged_segments"]
            muted_secs = stats["unmuted_tagged_seconds_est"]
            unmute_recoverable = sample_status == 200

    if muted_segs > 0:
        muted_min = max(1, round(muted_secs / 60)) if muted_secs else 0
        status = "muted"
        if unmute_recoverable:
            reason = f"저작권 음소거 구간 포함({muted_segs}개 구간, 약 {muted_min}분) · 자동 음소거 해제 시도"
        else:
            reason = f"저작권 음소거 구간 포함({muted_segs}개 구간, 약 {muted_min}분) · 해제 시도 후 차단 구간은 음소거 원본 자동 폴백"
    else:
        status = "alive"
        reason = "트위치 원본 CDN 확인 완료 · 무손실 MP4 전체 다운로드 가능"

    return {
        "status": status,
        "reason": reason,
        "qualities": variants,
        "default_quality": variants[0].id,
        "duration_seconds": stats["duration_seconds"],
        "total_segments": stats["total_segments"],
        "muted_segments": muted_segs,
        "muted_seconds_est": muted_secs,
        "started_at": started_iso,
        "unmute_available": unmute_recoverable,
    }


class VodRecoveryService:
    """Manages SullyGnome link analysis, recovery cards, and large-file safe MP4 downloads."""

    def __init__(
        self,
        config_store: ConfigStore,
        event_bus: EventBus,
        *,
        on_library_changed: Optional[Callable[[], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_library_changed = on_library_changed
        self._on_log = on_log

        self._lock = threading.Lock()
        self._cards: Dict[str, VodCard] = {}
        self._card_order: List[str] = []

        self._jobs: Dict[str, DownloadJob] = {}
        self._job_order: List[str] = []
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._active_procs: Dict[str, subprocess.Popen] = {}

        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._running_count = 0
        self._dispatcher = threading.Thread(target=self._dispatch_loop, daemon=True, name="vod-dispatcher")
        self._dispatcher.start()

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def list_cards(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._cards[k].to_dict() for k in reversed(self._card_order) if k in self._cards]

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._jobs[jid].to_dict() for jid in reversed(self._job_order) if jid in self._jobs]

    def get_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def get_active_download_count(self) -> int:
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.status in {"queued", "preparing", "downloading", "muxing"})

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
            self._emit_card(card)
            created_cards.append(card.to_dict())

        threading.Thread(
            target=self._run_analyze_batch,
            args=(entries, auto_enqueue),
            daemon=True,
            name="vod-analyze",
        ).start()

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
            with self._lock:
                card = self._cards.get(key)
                if card:
                    card.streamer_display_name = display_name
                    card.title = title
                    card.status = "expired"
                    card.reason = "방송 시작 시각 메타데이터를 가져오지 못해 CDN 복구 조회를 완료하지 못했습니다."
                    self._emit_card(card)
            return

        probe = await _probe_cdn_hash(client, login, stream_id, started_at, precision)
        final_dur = probe.get("duration_seconds") or duration_sec
        final_started = probe.get("started_at") or started_at
        qualities: List[QualityVariant] = probe.get("qualities") or []
        default_q = probe.get("default_quality") or (qualities[0].id if qualities else None)

        save_dir = Path(self._resolve_target_dir(login))
        est_gb, disk_warn = check_disk_warning(save_dir, final_dur, default_q or "chunked")

        auto_job_id: Optional[str] = None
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
                    auto_job_id = job.id
                    with self._lock:
                        if key in self._cards:
                            self._cards[key].auto_enqueued_job_id = auto_job_id
                except Exception as exc:
                    self._log(f"[VOD 자동 등록 실패] {snapshot_card.title}: {exc}")

        with self._lock:
            card = self._cards.get(key)
            if card:
                self._emit_card(card)

    def _has_active_job_for_card(self, card_key: str) -> bool:
        with self._lock:
            for j in self._jobs.values():
                if j.card_key == card_key and j.status in {"queued", "preparing", "downloading", "muxing"}:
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
            snap = job.to_dict()

        self._log(f"[VOD 대기열 등록] @{streamer_login} · {job.title} ({job.quality_label})")
        self._emit_job(snap)
        self._wake_event.set()
        return job

    def cancel_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.status in {"completed", "failed", "cancelled"}:
                return job
            flag = self._cancel_flags.get(job_id)
            if flag:
                flag.set()
            proc = self._active_procs.get(job_id)
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if job.status == "queued":
                job.status = "cancelled"
                job.phase_message = "취소됨"
            else:
                job.phase_message = "취소 및 임시 파일 정리 중..."
            job.updated_at = time.time()
            snap = job.to_dict()
        self._emit_job(snap)
        return job

    def retry_job(self, job_id: str) -> Optional[DownloadJob]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.status not in {"failed", "cancelled"}:
                return job
            target_dir = Path(self._resolve_target_dir(job.streamer_login))
            _, disk_warn = check_disk_warning(target_dir, job.duration_seconds, job.quality_id)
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
        self._bus.emit("vod_job_removed", {"id": job_id})
        return True

    def notify_settings_changed(self) -> None:
        self._wake_event.set()

    def _update_job(self, job_id: str, **changes: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            for k, v in changes.items():
                setattr(job, k, v)
            job.updated_at = time.time()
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
                threading.Thread(
                    target=self._run_job_thread,
                    args=(next_job_id,),
                    daemon=True,
                    name=f"vod-dl-{next_job_id}",
                ).start()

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
        out_path = build_output_path(
            target_dir,
            job.streamer_login,
            job.title,
            job.started_at,
            job.quality_id,
        )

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

                if cancel_flag.is_set():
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
                    phase_message=f"다운로드 중 (0 / {total_segs:,})",
                    progress=1.0,
                )

                if init_map:
                    remote_map, local_map = init_map
                    ok_map = await self._download_binary_with_retry(
                        client, remote_map, tmp_dir / local_map, cancel_flag
                    )
                    if not ok_map:
                        if cancel_flag.is_set():
                            self._update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                            return
                        raise RuntimeError("초기화 세그먼트(init.mp4) 다운로드에 실패했습니다.")

                sem = asyncio.Semaphore(8)
                seg_files: Dict[int, str] = {}
                failed_segments: List[int] = []
                downloaded_count = 0
                total_bytes = 0
                unmuted_recovered = 0
                muted_kept = 0
                unmuted_403_streak = 0
                start_time = time.monotonic()
                last_emit = 0.0

                async def _fetch_segment(idx: int, remote_url: str, orig_uri: str) -> None:
                    nonlocal downloaded_count, total_bytes, unmuted_recovered, muted_kept, unmuted_403_streak, last_emit
                    if cancel_flag.is_set():
                        return

                    ext = Path(urllib.parse.urlparse(orig_uri).path).suffix or ".ts"
                    local_name = f"seg_{idx:06d}{ext}"
                    dest = tmp_dir / local_name

                    is_muted_tagged = "-muted." in orig_uri
                    is_unmuted_tagged = "-unmuted." in orig_uri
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

                    async with sem:
                        if cancel_flag.is_set():
                            return
                        written_bytes = 0
                        used_unmute = False
                        succeeded = False
                        for pos, (cand_url, is_unmute_try) in enumerate(urls_to_try):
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

                    if cancel_flag.is_set():
                        return

                    if succeeded:
                        seg_files[idx] = local_name
                        downloaded_count += 1
                        total_bytes += written_bytes
                        if is_muted_tagged or is_unmuted_tagged:
                            if used_unmute:
                                unmuted_recovered += 1
                            else:
                                muted_kept += 1
                    else:
                        failed_segments.append(idx)

                    now_mono = time.monotonic()
                    if (now_mono - last_emit) >= 0.4 or downloaded_count == total_segs:
                        last_emit = now_mono
                        elapsed = max(0.1, now_mono - start_time)
                        speed = total_bytes / elapsed
                        pct = 1.0 + (downloaded_count / total_segs) * 93.0
                        self._update_job(
                            job_id,
                            downloaded_segments=downloaded_count,
                            downloaded_bytes=total_bytes,
                            speed_bps=speed,
                            unmuted_segments_recovered=unmuted_recovered,
                            muted_segments_kept=muted_kept,
                            progress=round(min(94.0, pct), 1),
                            phase_message=f"다운로드 중 ({downloaded_count:,} / {total_segs:,})",
                        )

                await asyncio.gather(*(_fetch_segment(i, u, o) for i, u, o in segments))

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
                local_playlist.write_text("\n".join(local_m3u8_lines) + "\n", encoding="utf-8")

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

            if cancel_flag.is_set():
                out_path.unlink(missing_ok=True)
                self._update_job(job_id, status="cancelled", phase_message="취소됨")
                return

            if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
                err_msg = (stderr_bytes or b"").decode("utf-8", errors="ignore").strip()
                out_path.unlink(missing_ok=True)
                raise RuntimeError(f"MP4 병합 실패: {err_msg[:220] if err_msg else f'코드 {proc.returncode}'}")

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
            shutil.rmtree(tmp_dir, ignore_errors=True)

    async def _download_binary_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        dest: Path,
        cancel_flag: threading.Event,
        retries: int = 3,
    ) -> int:
        for attempt in range(retries):
            if cancel_flag.is_set():
                return 0
            try:
                resp = await client.get(url)
                if resp.status_code == 200 and resp.content:
                    dest.write_bytes(resp.content)
                    return len(resp.content)
                if resp.status_code in {403, 404, 410}:
                    return 0
            except Exception:
                pass
            if attempt + 1 < retries:
                await asyncio.sleep(0.5 * (attempt + 1))
        return 0

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            active_ids = [jid for jid, j in self._jobs.items() if j.status in {"queued", "preparing", "downloading", "muxing"}]
        for jid in active_ids:
            self.cancel_job(jid)
