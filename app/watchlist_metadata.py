# -*- coding: utf-8 -*-
# 역할: 볼 영상 URL·로컬 경로 파싱, YouTube·Patreon·OG 메타데이터 및 썸네일 캐시 수집
"""Watchlist URL/local-path parser, server-side metadata fetcher, and thumbnail cache."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import logging
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .config import CREATE_NO_WINDOW, find_yt_dlp_exe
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

            for key in ("image", "thumbnail", "thumbnail_url", "cover_photo_url", "image_url"):
                cand = _pick_patreon_image_url(attrs.get(key))
                if _is_usable_thumbnail(cand):
                    result["thumbnail"] = cand
                    break

            if not result["thumbnail"] and isinstance(attrs.get("embed"), dict):
                cand = _pick_patreon_image_url(attrs["embed"])
                if _is_usable_thumbnail(cand):
                    result["thumbnail"] = cand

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


class WatchlistMetadataFetcher:
    """Server-side metadata fetcher & local thumbnail cache for Watchlist items."""

    def __init__(
        self,
        *,
        thumbs_dir: Path,
        patreon_cookies_path: Path,
        http_get: Callable[..., Any],
    ) -> None:
        self.thumbs_dir = thumbs_dir
        self.patreon_cookies_path = patreon_cookies_path
        self._http_get = http_get

    def cache_thumbnail_image(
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

    def _fetch_patreon_metadata(self, url: str) -> Dict[str, str]:
        result = {"title": "", "channel": "", "thumbnail": ""}
        cookies = parse_netscape_cookies_to_dict(self.patreon_cookies_path)
        api_headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.patreon.com/",
        }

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

        if not result["title"] or not result["thumbnail"]:
            yt_meta = self._fetch_via_yt_dlp(url, use_patreon_cookies=True)
            if yt_meta:
                for k in ("title", "channel", "thumbnail"):
                    if not result[k] and yt_meta.get(k):
                        result[k] = yt_meta[k]

        if result["thumbnail"] and result["thumbnail"].startswith("http"):
            result["thumbnail"] = self.cache_thumbnail_image(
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
