# -*- coding: utf-8 -*-
"""Pure SullyGnome link parsing, TwitchTracker/vodvod metadata scraping,
Twitch CloudFront CDN hash probing, and HLS M3U8 playlist parsing helpers.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import urllib.parse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from lxml import html as lxml_html

from .utils import (
    TWITCH_GQL_URL,
    TWITCH_PUBLIC_CLIENT_ID,
    USER_AGENT,
    WINDOWS_FORBIDDEN_RE,
)

TWITCH_CLIENT_ID = TWITCH_PUBLIC_CLIENT_ID

SULLYGNOME_STREAM_RE = re.compile(
    r"(?:https?://)?(?:www\.)?sullygnome\.com/channel/([a-zA-Z0-9_]{2,25})(?:/[^/?#\s]+)*/stream/(\d{6,16})",
    re.IGNORECASE,
)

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
) -> Tuple[List[str], Optional[Tuple[str, str]], List[Tuple[int, str, str, float]]]:
    """Parse HLS playlist into template lines, optional init map, and segments (idx, url, uri, duration_sec)."""
    template_lines: List[str] = []
    init_map: Optional[Tuple[str, str]] = None
    segments: List[Tuple[int, str, str, float]] = []
    next_extinf = 10.0

    for raw_line in m3u8_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            try:
                next_extinf = float(line.split(":", 1)[1].split(",", 1)[0].strip())
            except ValueError:
                next_extinf = 10.0
            template_lines.append(line)
        elif line.startswith("#EXT-X-MAP:"):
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
            segments.append((idx, remote_seg, line, next_extinf))
            template_lines.append(f"__SEG_{idx}__")

    if "#EXT-X-ENDLIST" not in template_lines:
        template_lines.append("#EXT-X-ENDLIST")

    return template_lines, init_map, segments


def compute_merged_muted_ranges(
    segments: List[Tuple[int, str, str, float]],
    seg_files: Dict[int, str],
    muted_indices: set[int],
) -> List[List[float]]:
    """Compute merged [start_sec, end_sec] intervals for segments kept muted in the final MP4."""
    if not muted_indices:
        return []
    ranges: List[List[float]] = []
    cursor = 0.0
    for idx, _url, _uri, dur in segments:
        if idx not in seg_files:
            continue
        seg_start = cursor
        seg_end = cursor + max(0.0, float(dur))
        cursor = seg_end
        if idx in muted_indices:
            if ranges and abs(seg_start - ranges[-1][1]) <= 0.5:
                ranges[-1][1] = round(seg_end, 2)
            else:
                ranges.append([round(seg_start, 2), round(seg_end, 2)])
    return ranges


async def _fetch_gql_display_name(client: httpx.AsyncClient, login: str) -> str:
    query = 'query($login: String!) { user(login: $login) { displayName } }'
    try:
        r = await client.post(
            TWITCH_GQL_URL,
            headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID},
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


def _extract_twitchtracker_title(html_text: str) -> str:
    """Extract the authentic Twitch broadcast title from a TwitchTracker single-stream page."""
    try:
        doc = lxml_html.fromstring(html_text)
    except Exception:
        return ""

    xpaths = (
        "//section[@id='stream-single-title']//p[contains(@class,'text-muted')]//text()",
        "//section[@id='stream-single-title']//p//text()",
        "//div[contains(@class,'stream-headline')]//text()",
        "//div[contains(@class,'status')]//text()",
    )
    for xp in xpaths:
        vals = [v.strip() for v in doc.xpath(xp) if v.strip()]
        if not vals:
            continue
        cand = re.sub(r"\s+", " ", " ".join(vals)).strip()
        low = cand.lower()
        if len(cand) > 2 and "evaluate stats" not in low and "view chart" not in low:
            return cand[:200]
    return ""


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

        title = _extract_twitchtracker_title(text)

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
        pending = {
            asyncio.create_task(_check_one(f"{domain}/{compute_cdn_key(login, stream_id, base_ts + delta)}/chunked/index-dvr.m3u8", base_ts + delta))
            for delta in deltas
            for domain in CLOUDFRONT_DOMAINS
        }
        try:
            while pending and not found_url:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    try:
                        res_url, res_ts, code = task.result()
                    except asyncio.CancelledError:
                        continue
                    except Exception:
                        continue
                    if code == 200 and res_url:
                        found_url, found_ts = res_url, res_ts
                        break
                    if code == 403:
                        saw_403_on_cdn = True
        finally:
            if pending:
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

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


__all__ = [
    "CLOUDFRONT_DOMAINS",
    "QUALITY_CANDIDATES",
    "QualityVariant",
    "SULLYGNOME_STREAM_RE",
    "TWITCH_CLIENT_ID",
    "TWITCH_GQL_URL",
    "TWITCH_PUBLIC_CLIENT_ID",
    "USER_AGENT",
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
    "compute_cdn_key",
    "compute_merged_muted_ranges",
    "derive_muted_fallbacks",
    "derive_unmute_candidates",
    "parse_hls_for_download",
    "parse_sullygnome_links",
    "sanitize_filename",
]
