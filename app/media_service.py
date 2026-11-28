# -*- coding: utf-8 -*-
"""Managed Local / LAN Media Streaming Server (HTTP Range 206, Auto-Resume, Thumbnails).

Runs inside the unified process on a dedicated LAN-accessible port (default 8766),
controlled from the main Recorder WebApp (ON/OFF toggle, URL/QR inspection, autostart).
"""

from __future__ import annotations

import datetime
import email.utils
import hashlib
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import (
    AVATAR_CACHE_DIR,
    CREATE_NO_WINDOW,
    PROJECT_ROOT,
    ConfigStore,
    find_ffmpeg_exe,
    find_ffprobe_exe,
)
from .events import EventBus

MEDIA_CACHE_DIR = PROJECT_ROOT / ".media_cache"
PROGRESS_FILE = PROJECT_ROOT / "media_progress.json"
MEDIA_WEB_DIR = PROJECT_ROOT / "media_web"

DEFAULT_MEDIA_HOST = "0.0.0.0"
DEFAULT_MEDIA_PORT = 8766
HOTSPOT_FIXED_IP = "192.168.137.1"
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".webm", ".mov"}
STREAM_CHUNK_SIZE = 256 * 1024

FILENAME_REC_RE = re.compile(
    r"^(?P<prefix>.+?)_(?P<date>\d{8})_(?P<time>\d{6})(?:_part(?P<part>\d+))?(?:_\d+)?$",
    re.IGNORECASE,
)
FILENAME_VOD_RE = re.compile(
    r"^\[(?P<date>\d{4}-\d{2}-\d{2})\]\s*(?P<prefix>[a-zA-Z0-9_\-]+)\s*-\s*(?P<title>.+)$",
    re.IGNORECASE,
)


def detect_lan_ipv4_addresses() -> List[str]:
    """Return local IPv4 addresses sorted with Windows Mobile Hotspot (192.168.137.1) first."""
    found: List[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
    except Exception:
        pass

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
    except Exception:
        pass

    if "192.168.137.1" not in found:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("192.168.137.1", 0))
                found.insert(0, "192.168.137.1")
        except OSError:
            pass

    def _priority(ip: str) -> Tuple[int, str]:
        if ip == "192.168.137.1":
            return (0, ip)
        if ip.startswith("192.168.137."):
            return (1, ip)
        if ip.startswith("192.168."):
            return (2, ip)
        if ip.startswith("172."):
            return (3, ip)
        if ip.startswith("10."):
            return (4, ip)
        return (5, ip)

    found.sort(key=_priority)
    return found


def _find_available_port(preferred: int = DEFAULT_MEDIA_PORT, max_tries: int = 20) -> int:
    for port in range(preferred, preferred + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    return preferred


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class ProgressStore:
    """Thread-safe playback position persistence (media_progress.json)."""

    def __init__(self, path: Path = PROGRESS_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        default_data: Dict[str, Any] = {"videos": {}, "prefs": {"playbackRate": 1.0, "volume": 1.0}}
        try:
            if self._path.exists():
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return {
                        "videos": raw.get("videos") if isinstance(raw.get("videos"), dict) else {},
                        "prefs": raw.get("prefs") if isinstance(raw.get("prefs"), dict) else default_data["prefs"],
                    }
        except Exception:
            pass
        return default_data

    def _save_locked(self) -> None:
        try:
            _atomic_write_json(self._path, self._data)
        except Exception:
            pass

    def get_all(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "videos": dict(self._data.get("videos", {})),
                "prefs": dict(self._data.get("prefs", {})),
            }

    def update_progress(self, video_id: str, position: float, duration: Optional[float] = None) -> Dict[str, Any]:
        vid = (video_id or "").strip().replace("\\", "/")
        if not vid:
            return {}
        now = time.time()
        with self._lock:
            videos = self._data.setdefault("videos", {})
            entry = dict(videos.get(vid) or {})
            pos = max(0.0, float(position))
            dur = float(duration) if (duration and duration > 0) else float(entry.get("duration") or 0.0)
            entry["position"] = round(pos, 2)
            if dur > 0:
                entry["duration"] = round(dur, 2)
            entry["updated_at"] = now
            videos[vid] = entry
            self._save_locked()
            return dict(entry)

    def update_prefs(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            prefs = self._data.setdefault("prefs", {})
            for key in ("playbackRate", "volume", "autoPlayNext"):
                if key in updates:
                    prefs[key] = updates[key]
            self._save_locked()
            return dict(prefs)


class MetadataAndThumbCache:
    """Caches video durations/resolutions and lazily generates JPEG thumbnails via FFmpeg."""

    def __init__(self, cache_dir: Path = MEDIA_CACHE_DIR) -> None:
        self._thumbs_dir = cache_dir / "thumbs"
        self._meta_file = cache_dir / "metadata.json"
        self._thumbs_dir.mkdir(parents=True, exist_ok=True)
        self._ffmpeg = find_ffmpeg_exe()
        self._ffprobe = find_ffprobe_exe()
        self._lock = threading.Lock()
        self._meta: Dict[str, Dict[str, Any]] = self._load_meta()
        self._probe_pending: set[str] = set()
        self._thumb_locks: Dict[str, threading.Lock] = {}
        self._thumb_sem = threading.Semaphore(2)
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="media-meta")

    def _load_meta(self) -> Dict[str, Dict[str, Any]]:
        try:
            if self._meta_file.exists():
                raw = json.loads(self._meta_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except Exception:
            pass
        return {}

    @staticmethod
    def _sig(size: int, mtime_ns: int) -> str:
        return f"{size}:{mtime_ns}"

    def get_cached(self, rel_path: str, size: int, mtime_ns: int) -> Optional[Dict[str, Any]]:
        sig = self._sig(size, mtime_ns)
        with self._lock:
            entry = self._meta.get(rel_path)
            if entry and entry.get("sig") == sig:
                return entry
        return None

    def schedule_probe(self, rel_path: str, abs_path: Path, size: int, mtime_ns: int) -> None:
        sig = self._sig(size, mtime_ns)
        key = f"{rel_path}|{sig}"
        with self._lock:
            entry = self._meta.get(rel_path)
            if (entry and entry.get("sig") == sig) or key in self._probe_pending:
                return
            self._probe_pending.add(key)
        self._executor.submit(self._run_probe, rel_path, abs_path, size, mtime_ns, key)

    def _run_probe(self, rel_path: str, abs_path: Path, size: int, mtime_ns: int, key: str) -> None:
        try:
            info = self._probe_file(abs_path)
            if info:
                info["sig"] = self._sig(size, mtime_ns)
                with self._lock:
                    self._meta[rel_path] = info
                    try:
                        _atomic_write_json(self._meta_file, self._meta)
                    except Exception:
                        pass
        finally:
            with self._lock:
                self._probe_pending.discard(key)

    def _probe_file(self, abs_path: Path) -> Optional[Dict[str, Any]]:
        if not abs_path.is_file():
            return None
        if self._ffprobe:
            try:
                res = subprocess.run(
                    [
                        self._ffprobe, "-v", "quiet", "-print_format", "json",
                        "-show_format", "-show_streams", str(abs_path),
                    ],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=10, creationflags=CREATE_NO_WINDOW,
                )
                if res.returncode == 0 and res.stdout.strip():
                    parsed = json.loads(res.stdout)
                    dur = float((parsed.get("format") or {}).get("duration") or 0.0)
                    w, h = 0, 0
                    for s in parsed.get("streams") or []:
                        if s.get("codec_type") == "video":
                            w = int(s.get("width") or 0)
                            h = int(s.get("height") or 0)
                            break
                    if dur > 0 or w > 0:
                        return {"duration": round(dur, 2), "width": w, "height": h}
            except Exception:
                pass
        if self._ffmpeg:
            try:
                res = subprocess.run(
                    [self._ffmpeg, "-hide_banner", "-i", str(abs_path)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=10, creationflags=CREATE_NO_WINDOW,
                )
                stderr = res.stderr or ""
                dur = 0.0
                m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
                if m:
                    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                w, h = 0, 0
                mr = re.search(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})", stderr)
                if mr:
                    w, h = int(mr.group(1)), int(mr.group(2))
                if dur > 0 or w > 0:
                    return {"duration": round(dur, 2), "width": w, "height": h}
            except Exception:
                pass
        return None

    def get_or_create_thumbnail(self, rel_path: str, abs_path: Path, size: int, mtime_ns: int) -> Optional[Path]:
        if not self._ffmpeg or not abs_path.is_file():
            return None
        digest = hashlib.sha1(f"{rel_path}|{size}|{mtime_ns}".encode("utf-8")).hexdigest()[:20]
        thumb_path = self._thumbs_dir / f"{digest}.jpg"
        if thumb_path.is_file() and thumb_path.stat().st_size > 0:
            return thumb_path

        with self._lock:
            flock = self._thumb_locks.setdefault(digest, threading.Lock())
        with flock:
            if thumb_path.is_file() and thumb_path.stat().st_size > 0:
                return thumb_path
            with self._thumb_sem:
                meta = self.get_cached(rel_path, size, mtime_ns)
                dur = float((meta or {}).get("duration") or 0.0)
                seek_sec = min(max(dur * 0.08, 2.0), 45.0) if dur > 0 else 15.0
                tmp_jpg = thumb_path.with_suffix(".tmp.jpg")
                for ss in (seek_sec, 2.0, 0.0):
                    try:
                        res = subprocess.run(
                            [
                                self._ffmpeg, "-hide_banner", "-loglevel", "error",
                                "-ss", f"{ss:.2f}", "-i", str(abs_path),
                                "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4",
                                "-y", str(tmp_jpg),
                            ],
                            capture_output=True, timeout=16, creationflags=CREATE_NO_WINDOW,
                        )
                        if res.returncode == 0 and tmp_jpg.is_file() and tmp_jpg.stat().st_size > 0:
                            os.replace(tmp_jpg, thumb_path)
                            return thumb_path
                    except Exception:
                        pass
                tmp_jpg.unlink(missing_ok=True)
        return None

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


def _parse_range_header(range_header: str, file_size: int) -> Optional[Tuple[int, int]]:
    if not range_header or not range_header.lower().startswith("bytes="):
        return None
    spec = range_header[6:].strip().split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = [x.strip() for x in spec.split("-", 1)]
    try:
        if start_s == "":
            suffix = int(end_s)
            if suffix <= 0:
                return None
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else file_size - 1
            if end >= file_size:
                end = file_size - 1
        if start < 0 or start > end or start >= file_size:
            return None
        return start, end
    except ValueError:
        return None


class MediaLibraryProvider:
    """Scans recordings for playable MP4/video files and resolves safe stream paths."""

    def __init__(
        self,
        config_store: ConfigStore,
        progress_store: Optional[ProgressStore] = None,
        meta_cache: Optional[MetadataAndThumbCache] = None,
    ) -> None:
        self._config = config_store
        self.progress = progress_store or ProgressStore()
        self.meta_cache = meta_cache or MetadataAndThumbCache()

    def get_root(self) -> Path:
        return self._config.get_output_dir().resolve()

    def resolve_video_path(self, rel_path: str) -> Optional[Tuple[str, Path]]:
        clean = urllib.parse.unquote(rel_path).strip().lstrip("/").replace("\\", "/")
        if not clean or ".." in clean.split("/"):
            return None
        root = self.get_root()
        target = (root / clean).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return None
        if not target.is_file() or target.suffix.lower() not in VIDEO_EXTENSIONS:
            return None
        return clean, target

    def scan(self) -> Dict[str, Any]:
        root = self.get_root()
        cfg = self._config.get_all()
        s_map: Dict[str, Dict[str, Any]] = {}
        for s in cfg.get("streamers") or []:
            if isinstance(s, dict) and s.get("id"):
                s_map[str(s["id"]).strip().lower()] = s

        prog_all = self.progress.get_all()
        prog_map: Dict[str, Dict[str, Any]] = prog_all.get("videos") or {}

        videos: List[Dict[str, Any]] = []
        if root.exists():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for fname in filenames:
                    if fname.startswith(".") or fname.endswith(".converting.mp4"):
                        continue
                    ext = Path(fname).suffix.lower()
                    if ext not in VIDEO_EXTENSIONS:
                        continue
                    full = Path(dirpath) / fname
                    try:
                        st = full.stat()
                    except OSError:
                        continue
                    if st.st_size <= 0:
                        continue

                    rel = full.relative_to(root).as_posix()
                    parts = rel.split("/")
                    folder_sid = parts[0].lower() if len(parts) > 1 else ""
                    stem = full.stem

                    m_rec = FILENAME_REC_RE.match(stem)
                    m_vod = None if m_rec else FILENAME_VOD_RE.match(stem)
                    parsed_prefix = ""
                    parsed_title = ""
                    rec_dt: Optional[datetime.datetime] = None
                    part_num: Optional[int] = None

                    if m_rec:
                        parsed_prefix = m_rec.group("prefix").strip().lower()
                        try:
                            rec_dt = datetime.datetime.strptime(
                                f"{m_rec.group('date')}{m_rec.group('time')}", "%Y%m%d%H%M%S"
                            )
                        except ValueError:
                            pass
                        if m_rec.group("part"):
                            part_num = int(m_rec.group("part"))
                    elif m_vod:
                        parsed_prefix = m_vod.group("prefix").strip().lower()
                        parsed_title = m_vod.group("title").strip()
                        try:
                            rec_dt = datetime.datetime.strptime(m_vod.group("date"), "%Y-%m-%d")
                        except ValueError:
                            pass

                    sid = folder_sid or parsed_prefix or "기타"
                    s_info = s_map.get(sid) or {}
                    sname = str(s_info.get("name") or sid)

                    cached = self.meta_cache.get_cached(rel, st.st_size, st.st_mtime_ns)
                    if cached is None:
                        self.meta_cache.schedule_probe(rel, full, st.st_size, st.st_mtime_ns)

                    prog = prog_map.get(rel) or {}
                    duration = float((cached or {}).get("duration") or prog.get("duration") or 0.0)
                    position = float(prog.get("position") or 0.0)
                    if duration > 0 and position > duration:
                        position = max(0.0, duration - 1.0)

                    sort_ts = rec_dt.timestamp() if rec_dt else st.st_mtime
                    disp_date = (
                        rec_dt.strftime("%Y-%m-%d")
                        if rec_dt
                        else datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
                    )
                    disp_time = (
                        rec_dt.strftime("%H:%M")
                        if (rec_dt and not m_vod)
                        else ("VOD" if m_vod else datetime.datetime.fromtimestamp(st.st_mtime).strftime("%H:%M"))
                    )

                    if part_num is not None:
                        title = f"{disp_date} {disp_time} · Part {part_num:02d}"
                    elif parsed_title:
                        title = parsed_title
                    else:
                        title = stem

                    enc = urllib.parse.quote(rel, safe="/")
                    videos.append(
                        {
                            "id": rel,
                            "filename": fname,
                            "title": title,
                            "streamer_id": sid,
                            "streamer_name": sname,
                            "date": disp_date,
                            "time": disp_time,
                            "part": part_num,
                            "sort_ts": sort_ts,
                            "size_bytes": st.st_size,
                            "duration": round(duration, 2),
                            "position": round(position, 2),
                            "updated_at": float(prog.get("updated_at") or 0.0),
                            "stream_url": f"/api/stream/{enc}",
                            "thumb_url": f"/api/thumb/{enc}?v={st.st_mtime_ns}",
                        }
                    )

        # Build streamer filter chips
        by_sid: Dict[str, Dict[str, Any]] = {}
        for v in videos:
            sid = v["streamer_id"]
            if sid not in by_sid:
                has_av = (AVATAR_CACHE_DIR / f"{sid}.png").is_file()
                by_sid[sid] = {
                    "id": sid,
                    "name": v["streamer_name"],
                    "avatar_url": f"/api/avatar/{urllib.parse.quote(sid)}" if has_av else "",
                    "count": 0,
                    "latest_ts": v["sort_ts"],
                }
            by_sid[sid]["count"] += 1
            by_sid[sid]["latest_ts"] = max(by_sid[sid]["latest_ts"], v["sort_ts"])

        streamers = sorted(by_sid.values(), key=lambda x: (-x["latest_ts"], x["name"].lower()))
        videos.sort(key=lambda x: (-x["sort_ts"], -(x["part"] or 0)))

        return {
            "total_videos": len(videos),
            "total_bytes": sum(v["size_bytes"] for v in videos),
            "streamers": streamers,
            "videos": videos,
            "prefs": prog_all.get("prefs") or {},
        }


def _make_media_handler(provider: MediaLibraryProvider, web_dir: Path = MEDIA_WEB_DIR):
    class MediaHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            if args and len(args) >= 2 and str(args[1]).startswith(("4", "5")):
                sys.stderr.write(f"[MediaServer] {self.address_string()} - {format % args}\n")

        def _send_bytes(
            self, status: int, body: bytes, content_type: str,
            extra_headers: Optional[Dict[str, str]] = None, head_only: bool = False,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if not head_only and body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass

        def _send_json(self, status: int, payload: Any, head_only: bool = False) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(
                status, raw, "application/json; charset=utf-8",
                {"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"},
                head_only=head_only,
            )

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 1024 * 1024:
                return {}
            try:
                parsed = json.loads(self.rfile.read(length).decode("utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

        def _serve_static(self, rel_path: str, head_only: bool = False) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            root = web_dir.resolve()
            target = (root / clean).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"}, head_only=head_only)
                return
            if not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"}, head_only=head_only)
                return
            ext = target.suffix.lower()
            mime_map = {
                ".html": "text/html; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".ico": "image/x-icon",
            }
            ctype = mime_map.get(ext) or (mimetypes.guess_type(str(target))[0] or "application/octet-stream")
            self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype, {"Cache-Control": "no-cache"}, head_only=head_only)

        def _serve_stream(self, encoded_rel: str, head_only: bool = False) -> None:
            resolved = provider.resolve_video_path(encoded_rel)
            if not resolved:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Video not found"}, head_only=head_only)
                return
            _, abs_path = resolved
            try:
                st = abs_path.stat()
            except OSError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File unavailable"}, head_only=head_only)
                return

            file_size = st.st_size
            etag = f'"{st.st_mtime_ns:x}-{file_size:x}"'
            last_mod = email.utils.formatdate(st.st_mtime, usegmt=True)
            mime = {
                ".mp4": "video/mp4",
                ".m4v": "video/mp4",
                ".webm": "video/webm",
                ".mov": "video/quicktime",
            }.get(abs_path.suffix.lower(), "application/octet-stream")

            range_hdr = self.headers.get("Range")
            if range_hdr:
                rng = _parse_range_header(range_hdr, file_size)
                if rng is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = rng
                content_length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            else:
                start, end = 0, file_size - 1
                content_length = file_size
                self.send_response(HTTPStatus.OK)

            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(content_length))
            self.send_header("ETag", etag)
            self.send_header("Last-Modified", last_mod)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            if head_only:
                return

            try:
                with open(abs_path, "rb") as fp:
                    fp.seek(start)
                    remaining = content_length
                    while remaining > 0:
                        chunk = fp.read(min(STREAM_CHUNK_SIZE, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass

        def _dispatch_get(self, head_only: bool = False) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/ping":
                self._send_json(HTTPStatus.OK, {"ok": True, "app": "streamrecorderJS-media"}, head_only=head_only)
                return
            if path == "/api/library":
                self._send_json(HTTPStatus.OK, provider.scan(), head_only=head_only)
                return
            if path.startswith("/api/stream/"):
                self._serve_stream(path[len("/api/stream/"):], head_only=head_only)
                return
            if path.startswith("/api/thumb/"):
                resolved = provider.resolve_video_path(path[len("/api/thumb/"):])
                if not resolved:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"}, head_only=head_only)
                    return
                rel, abs_path = resolved
                try:
                    st = abs_path.stat()
                except OSError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Stat failed"}, head_only=head_only)
                    return
                thumb = provider.meta_cache.get_or_create_thumbnail(rel, abs_path, st.st_size, st.st_mtime_ns)
                if not thumb or not thumb.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No thumb"}, head_only=head_only)
                    return
                self._send_bytes(
                    HTTPStatus.OK, thumb.read_bytes(), "image/jpeg",
                    {"Cache-Control": "public, max-age=604800, immutable"}, head_only=head_only,
                )
                return
            if path.startswith("/api/avatar/"):
                sid = re.sub(r"[^a-zA-Z0-9_\-]", "", urllib.parse.unquote(path[len("/api/avatar/"):]).strip().lower())
                av = AVATAR_CACHE_DIR / f"{sid}.png"
                if not sid or not av.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Avatar not found"}, head_only=head_only)
                    return
                self._send_bytes(HTTPStatus.OK, av.read_bytes(), "image/png", {"Cache-Control": "public, max-age=86400"}, head_only=head_only)
                return
            self._serve_static("index.html" if path == "/" else path, head_only=head_only)

        def do_GET(self) -> None:
            self._dispatch_get(head_only=False)

        def do_HEAD(self) -> None:
            self._dispatch_get(head_only=True)

        def do_POST(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            body = self._read_json()
            if path == "/api/progress":
                vid = str(body.get("id") or "")
                pos = float(body.get("position") or 0.0)
                dur = body.get("duration")
                if not vid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing id"})
                    return
                upd = provider.progress.update_progress(vid, pos, float(dur) if dur is not None else None)
                self._send_json(HTTPStatus.OK, {"ok": True, "progress": upd})
                return
            if path == "/api/prefs":
                prefs = provider.progress.update_prefs(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "prefs": prefs})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})

    return MediaHandler


class _ReusableMediaHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class ManagedMediaServer:
    """Lifecycle controller for the LAN/PC Media Streaming Server managed by UnifiedAppContext."""

    def __init__(
        self,
        config_store: ConfigStore,
        event_bus: EventBus,
        *,
        on_log: Optional[Callable[[str], None]] = None,
        web_dir: Path = MEDIA_WEB_DIR,
        progress_file: Path = PROGRESS_FILE,
        cache_dir: Path = MEDIA_CACHE_DIR,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_log = on_log
        self._web_dir = web_dir
        self._progress_file = progress_file
        self._cache_dir = cache_dir

        self._lock = threading.Lock()
        self._server: Optional[_ReusableMediaHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._provider: Optional[MediaLibraryProvider] = None
        self._port: int = DEFAULT_MEDIA_PORT

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def is_running(self) -> bool:
        with self._lock:
            return self._server is not None and self._thread is not None and self._thread.is_alive()

    def get_status(self) -> Dict[str, Any]:
        running = self.is_running()
        port = self._port
        hotspot_url = f"http://{HOTSPOT_FIXED_IP}:{port}"
        pc_url = f"http://127.0.0.1:{port}"
        return {
            "running": running,
            "port": port,
            "pc_url": pc_url,
            "hotspot_url": hotspot_url,
            "primary_url": hotspot_url,
            "autostart": bool(self._config.get("media_server_autostart", False)),
        }

    def _emit_status(self) -> None:
        self._bus.emit("media_server_update", self.get_status())

    def start(self, port: int = DEFAULT_MEDIA_PORT) -> Dict[str, Any]:
        with self._lock:
            if self._server is not None and self._thread is not None and self._thread.is_alive():
                return self.get_status()
            fixed_port = int(port)
            provider = MediaLibraryProvider(
                self._config,
                progress_store=ProgressStore(path=self._progress_file),
                meta_cache=MetadataAndThumbCache(cache_dir=self._cache_dir),
            )
            handler_cls = _make_media_handler(provider, web_dir=self._web_dir)
            try:
                server = _ReusableMediaHTTPServer((DEFAULT_MEDIA_HOST, fixed_port), handler_cls)
            except OSError as exc:
                raise RuntimeError(f"고정 포트 {fixed_port}가 이미 사용 중입니다. 기존 서버를 종료한 뒤 다시 시도해 주세요. ({exc})") from exc
            self._port = fixed_port
            self._provider = provider
            self._server = server
            t = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.4},
                daemon=True,
                name="media-streaming-server",
            )
            self._thread = t
            t.start()

        st = self.get_status()
        self._log(f"[영상 서버] 시작 ({st['hotspot_url']})")
        self._emit_status()
        return st

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            server = self._server
            provider = self._provider
            self._server = None
            self._thread = None
            self._provider = None

        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        if provider is not None:
            try:
                provider.meta_cache.shutdown()
            except Exception:
                pass
        self._log("[영상 스트리밍 서버] 중지됨")
        st = self.get_status()
        self._emit_status()
        return st

    def shutdown(self) -> None:
        if self.is_running():
            self.stop()
