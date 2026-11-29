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
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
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
from .utils import (
    DEFAULT_MUTED_RANGES_FILE,
    FILENAME_REC_RE,
    FILENAME_VOD_RE,
    JsonStaticHandlerMixin,
    MutedRangesStore,
    ReusableThreadingHTTPServer,
    atomic_write_json,
)
from .watchlist_http import (
    SHARED_WEB_DIR,
    handle_watchlist_delete,
    handle_watchlist_get,
    handle_watchlist_post,
    handle_watchlist_put,
)
from .watchlist_service import WatchlistService

MEDIA_CACHE_DIR = PROJECT_ROOT / ".media_cache"
PROGRESS_FILE = PROJECT_ROOT / "media_progress.json"
MUTED_RANGES_FILE = DEFAULT_MUTED_RANGES_FILE
MEDIA_WEB_DIR = PROJECT_ROOT / "media_web"

DEFAULT_MEDIA_HOST = "0.0.0.0"
DEFAULT_MEDIA_PORT = 8766
HOTSPOT_FIXED_IP = "192.168.137.1"
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".webm", ".mov"}
STREAM_CHUNK_SIZE = 256 * 1024

_FFMPEG_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_FFMPEG_VIDEO_RES_RE = re.compile(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})")


class ProgressStore:
    """Thread-safe playback position persistence (media_progress.json)."""

    def __init__(self, path: Path = PROGRESS_FILE, flush_delay: float = 2.0) -> None:
        self._path = path
        self._flush_delay = max(0.1, float(flush_delay))
        self._lock = threading.Lock()
        self._dirty = False
        self._closed = False
        self._flush_timer: Optional[threading.Timer] = None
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

    def _schedule_flush_locked(self) -> None:
        if self._closed or self._flush_timer is not None:
            return
        timer = threading.Timer(self._flush_delay, self.flush)
        timer.daemon = True
        self._flush_timer = timer
        timer.start()

    def _save_locked(self) -> None:
        if self._flush_timer is not None:
            self._flush_timer.cancel()
            self._flush_timer = None
        try:
            atomic_write_json(self._path, self._data)
            self._dirty = False
        except Exception:
            pass

    def flush(self) -> None:
        with self._lock:
            if self._flush_timer is not None:
                self._flush_timer.cancel()
                self._flush_timer = None
            if not self._dirty:
                return
            self._save_locked()

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
        self.flush()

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
            self._dirty = True
            self._schedule_flush_locked()
            return dict(entry)

    def delete_progress(self, video_id: str) -> None:
        vid = (video_id or "").strip().replace("\\", "/")
        if not vid:
            return
        with self._lock:
            videos = self._data.get("videos")
            if isinstance(videos, dict) and vid in videos:
                videos.pop(vid, None)
                self._dirty = True
                self._save_locked()

    def update_prefs(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            prefs = self._data.setdefault("prefs", {})
            for key in ("playbackRate", "volume", "autoPlayNext"):
                if key in updates:
                    prefs[key] = updates[key]
            self._dirty = True
            self._save_locked()
            return dict(prefs)


class MetadataAndThumbCache:
    """Caches video durations/resolutions and lazily generates JPEG thumbnails via FFmpeg."""

    _THUMB_LOCK_STRIPES = 64

    def __init__(self, cache_dir: Path = MEDIA_CACHE_DIR, flush_delay: float = 2.0) -> None:
        self._thumbs_dir = cache_dir / "thumbs"
        self._meta_file = cache_dir / "metadata.json"
        self._thumbs_dir.mkdir(parents=True, exist_ok=True)
        self._ffmpeg = find_ffmpeg_exe()
        self._ffprobe = find_ffprobe_exe()
        self._flush_delay = max(0.1, float(flush_delay))
        self._lock = threading.Lock()
        self._meta: Dict[str, Dict[str, Any]] = self._load_meta()
        self._meta_dirty = False
        self._closed = False
        self._meta_flush_timer: Optional[threading.Timer] = None
        self._probe_pending: set[str] = set()
        self._thumb_locks: Tuple[threading.Lock, ...] = tuple(
            threading.Lock() for _ in range(self._THUMB_LOCK_STRIPES)
        )
        self._thumb_sem = threading.Semaphore(2)
        self._preview_sem = threading.Semaphore(3)
        self._preview_cache: "OrderedDict[str, bytes]" = OrderedDict()
        self._preview_cache_max = 400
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

    def _schedule_meta_flush_locked(self) -> None:
        if self._closed or self._meta_flush_timer is not None:
            return
        timer = threading.Timer(self._flush_delay, self.flush)
        timer.daemon = True
        self._meta_flush_timer = timer
        timer.start()

    def _save_meta_locked(self) -> None:
        if self._meta_flush_timer is not None:
            self._meta_flush_timer.cancel()
            self._meta_flush_timer = None
        try:
            atomic_write_json(self._meta_file, self._meta)
            self._meta_dirty = False
        except Exception:
            pass

    def flush(self) -> None:
        with self._lock:
            if self._meta_flush_timer is not None:
                self._meta_flush_timer.cancel()
                self._meta_flush_timer = None
            if not self._meta_dirty:
                return
            self._save_meta_locked()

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
                    self._meta_dirty = True
                    self._schedule_meta_flush_locked()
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
                m = _FFMPEG_DURATION_RE.search(stderr)
                if m:
                    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                w, h = 0, 0
                mr = _FFMPEG_VIDEO_RES_RE.search(stderr)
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

        flock = self._thumb_locks[hash(digest) % len(self._thumb_locks)]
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

    def get_preview_frame(
        self, rel_path: str, abs_path: Path, size: int, mtime_ns: int, timestamp_sec: float
    ) -> Optional[bytes]:
        """Extract a fast keyframe JPEG (~40-80ms even on 20GB+ MP4s) for seekbar hover/drag preview."""
        if not self._ffmpeg or not abs_path.is_file():
            return None
        # Quantize to 2-second keyframe buckets so repeated scrubs hit RAM cache instantly
        q_sec = max(0, int(round(max(0.0, float(timestamp_sec)) / 2.0) * 2))
        cache_key = f"{rel_path}|{size}|{mtime_ns}|{q_sec}"

        with self._lock:
            cached = self._preview_cache.get(cache_key)
            if cached is not None:
                self._preview_cache.move_to_end(cache_key)
                return cached

        with self._preview_sem:
            with self._lock:
                cached = self._preview_cache.get(cache_key)
                if cached is not None:
                    self._preview_cache.move_to_end(cache_key)
                    return cached

            cmd = [
                self._ffmpeg,
                "-hide_banner",
                "-loglevel", "error",
                "-noaccurate_seek",
                "-ss", str(q_sec),
                "-i", str(abs_path),
                "-frames:v", "1",
                "-vf", "scale=320:-2",
                "-q:v", "6",
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "pipe:1",
            ]
            try:
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=8,
                    creationflags=CREATE_NO_WINDOW,
                )
                if res.returncode == 0 and res.stdout and len(res.stdout) > 200:
                    jpg = res.stdout
                    with self._lock:
                        self._preview_cache[cache_key] = jpg
                        self._preview_cache.move_to_end(cache_key)
                        while len(self._preview_cache) > self._preview_cache_max:
                            self._preview_cache.popitem(last=False)
                    return jpg
            except Exception:
                pass
        return None

    def remove_cached(self, rel_path: str) -> None:
        with self._lock:
            if rel_path in self._meta:
                self._meta.pop(rel_path, None)
                self._meta_dirty = True
                self._save_meta_locked()
            # Drop any preview frames for this file
            prefix = f"{rel_path}|"
            for k in [k for k in self._preview_cache if k.startswith(prefix)]:
                self._preview_cache.pop(k, None)

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        self.flush()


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
        on_changed: Optional[Callable[[], None]] = None,
        muted_ranges_file: Path = MUTED_RANGES_FILE,
    ) -> None:
        self._config = config_store
        self.progress = progress_store or ProgressStore()
        self.meta_cache = meta_cache or MetadataAndThumbCache()
        self._on_changed = on_changed
        self._muted_ranges_file = Path(muted_ranges_file)
        self._muted_store = MutedRangesStore(self._muted_ranges_file)

    def _load_muted_ranges(self) -> Dict[str, List[List[float]]]:
        return self._muted_store.load_all()

    def _delete_muted_ranges(self, rel_path: str) -> None:
        self._muted_store.delete_ranges(rel_path)

    def delete_video(self, rel_path: str) -> Tuple[bool, str]:
        resolved = self.resolve_video_path(rel_path)
        if not resolved:
            return False, "삭제할 영상 파일을 찾을 수 없습니다."
        clean_rel, abs_path = resolved
        # Brief retry loop on Windows in case a streaming Range socket is still closing its file handle
        last_err: Optional[Exception] = None
        for attempt in range(5):
            try:
                abs_path.unlink()
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.15 * (attempt + 1))
            except OSError as exc:
                return False, f"파일 삭제 실패: {exc}"
        if last_err is not None:
            return False, "파일이 다른 프로그램에서 사용 중이어서 삭제할 수 없습니다."

        self.progress.delete_progress(clean_rel)
        self.meta_cache.remove_cached(clean_rel)
        self._delete_muted_ranges(clean_rel)
        if self._on_changed:
            try:
                self._on_changed()
            except Exception:
                pass
        return True, abs_path.name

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

    def _get_streamer_map(self) -> Dict[str, Dict[str, Any]]:
        cfg = self._config.get_all()
        s_map: Dict[str, Dict[str, Any]] = {}
        for s in cfg.get("streamers") or []:
            if isinstance(s, dict) and s.get("id"):
                s_map[str(s["id"]).strip().lower()] = s
        return s_map

    def _build_video_entry(
        self,
        full: Path,
        root: Path,
        st: os.stat_result,
        s_map: Dict[str, Dict[str, Any]],
        prog_map: Dict[str, Dict[str, Any]],
        muted_map: Dict[str, List[List[float]]],
    ) -> Dict[str, Any]:
        fname = full.name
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
        return {
            "id": rel,
            "filename": fname,
            "title": title,
            "streamer_id": sid,
            "streamer_name": sname,
            "date": disp_date,
            "time": disp_time,
            "part": part_num,
            "sort_ts": sort_ts,
            "start_epoch_ms": int(rec_dt.timestamp() * 1000) if (rec_dt and m_rec) else None,
            "size_bytes": st.st_size,
            "duration": round(duration, 2),
            "position": round(position, 2),
            "updated_at": float(prog.get("updated_at") or 0.0),
            "stream_url": f"/api/stream/{enc}",
            "thumb_url": f"/api/thumb/{enc}?v={st.st_mtime_ns}",
            "preview_url": f"/api/preview/{enc}",
            "muted_ranges": muted_map.get(rel) or [],
        }

    def resolve_local_media_item(self, raw_path: str) -> Dict[str, Any]:
        """Resolve a local path or filename inside output_dir into a streamable media entry."""
        cleaned = (raw_path or "").strip()
        if cleaned.lower().startswith("file:///"):
            cleaned = cleaned[8:]
        elif cleaned.lower().startswith("file://"):
            cleaned = cleaned[7:]
        cleaned = urllib.parse.unquote(cleaned).strip()
        if not cleaned:
            return {"streamable": False, "reason": "not_found"}

        root = self.get_root()

        def _check_candidate(cand_path: Path) -> Optional[Dict[str, Any]]:
            resolved = cand_path.resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                return {"streamable": False, "reason": "outside_library"}
            if not resolved.is_file():
                return None
            if resolved.suffix.lower() not in VIDEO_EXTENSIONS:
                return {"streamable": False, "reason": "unsupported_format"}
            try:
                st = resolved.stat()
            except OSError:
                return None
            if st.st_size <= 0:
                return None
            prog_all = self.progress.get_all()
            entry = self._build_video_entry(
                resolved,
                root,
                st,
                self._get_streamer_map(),
                prog_all.get("videos") or {},
                self._load_muted_ranges(),
            )
            return {"streamable": True, "video": entry}

        cand_input = Path(cleaned)
        if cand_input.is_absolute() or bool(cand_input.drive):
            res = _check_candidate(cand_input)
            return res if res is not None else {"streamable": False, "reason": "not_found"}

        norm_slashes = cleaned.replace("\\", "/")
        if ".." in [seg for seg in norm_slashes.split("/") if seg]:
            return {"streamable": False, "reason": "outside_library"}

        rel_clean = norm_slashes
        while rel_clean.startswith("./") or rel_clean.startswith("/"):
            rel_clean = rel_clean[2:] if rel_clean.startswith("./") else rel_clean[1:]
        if not rel_clean:
            return {"streamable": False, "reason": "not_found"}

        candidates: List[Path] = [root / rel_clean]
        if rel_clean.lower().startswith("recordings/"):
            sub = rel_clean[len("recordings/"):]
            if sub:
                candidates.append(root / sub)

        if "/" not in rel_clean:
            stem = Path(rel_clean).stem
            m_rec = FILENAME_REC_RE.match(stem)
            m_vod = None if m_rec else FILENAME_VOD_RE.match(stem)
            prefix = ""
            if m_rec:
                prefix = m_rec.group("prefix").strip().lower()
            elif m_vod:
                prefix = m_vod.group("prefix").strip().lower()
            if prefix:
                candidates.append(root / prefix / rel_clean)
            if root.is_dir():
                try:
                    for child in root.iterdir():
                        if child.is_dir() and not child.name.startswith("."):
                            candidates.append(child / rel_clean)
                except OSError:
                    pass

        for cand in candidates:
            res = _check_candidate(cand)
            if res is not None:
                return res

        return {"streamable": False, "reason": "not_found"}

    def scan(self) -> Dict[str, Any]:
        root = self.get_root()
        s_map = self._get_streamer_map()

        prog_all = self.progress.get_all()
        prog_map: Dict[str, Dict[str, Any]] = prog_all.get("videos") or {}
        muted_map = self._load_muted_ranges()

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
                    videos.append(self._build_video_entry(full, root, st, s_map, prog_map, muted_map))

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


def _make_media_handler(
    provider: MediaLibraryProvider,
    web_dir: Path = MEDIA_WEB_DIR,
    *,
    event_bus: Optional[EventBus] = None,
    watchlist_service: Optional[WatchlistService] = None,
    register_sse: Optional[Callable[[queue.Queue], None]] = None,
    unregister_sse: Optional[Callable[[queue.Queue], None]] = None,
    config_store: Optional[ConfigStore] = None,
):
    cfg_store = config_store or provider._config

    class MediaHandler(JsonStaticHandlerMixin, BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        static_root = web_dir
        static_cache_control = "no-store"
        default_json_headers = {"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"}

        def log_message(self, format: str, *args: Any) -> None:
            if args and len(args) >= 2 and str(args[1]).startswith(("4", "5")):
                sys.stderr.write(f"[MediaServer] {self.address_string()} - {format % args}\n")

        def _handle_sse(self, head_only: bool = False) -> None:
            if event_bus is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "SSE unavailable"}, head_only=head_only)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if head_only:
                return

            sub = event_bus.subscribe()
            if register_sse:
                register_sse(sub)
            try:
                if watchlist_service is not None:
                    snap = json.dumps(watchlist_service.get_state(), ensure_ascii=False)
                    self.wfile.write(f"event: watchlist_snapshot\ndata: {snap}\n\n".encode("utf-8"))
                    self.wfile.flush()

                while True:
                    try:
                        evt = sub.get(timeout=15.0)
                        if evt is None:
                            break
                        etype = evt.get("type", "message")
                        if etype not in ("watchlist_update", "library_changed"):
                            continue
                        edata = json.dumps(evt.get("data", {}), ensure_ascii=False)
                        self.wfile.write(f"event: {etype}\ndata: {edata}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.close_connection = True
            finally:
                self.close_connection = True
                if unregister_sse:
                    unregister_sse(sub)
                event_bus.unsubscribe(sub)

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
            if_range = (self.headers.get("If-Range") or "").strip()
            use_range = bool(range_hdr)
            if use_range and if_range:
                if if_range.startswith('"') or if_range.startswith('W/"'):
                    use_range = if_range == etag
                else:
                    use_range = if_range == last_mod

            if use_range and range_hdr:
                rng = _parse_range_header(range_hdr, file_size)
                if rng is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Accept-Ranges", "bytes")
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
            self.send_header("Cache-Control", "private, no-cache, no-transform")
            self.end_headers()
            if head_only:
                return

            remaining = content_length
            try:
                with open(abs_path, "rb") as fp:
                    fp.seek(start)
                    while remaining > 0:
                        chunk = fp.read(min(STREAM_CHUNK_SIZE, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.close_connection = True
            else:
                if remaining > 0:
                    self.close_connection = True

        def _dispatch_get(self, head_only: bool = False) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            if path == "/api/events":
                self._handle_sse(head_only=head_only)
                return
            if path == "/api/ping":
                self._send_json(HTTPStatus.OK, {"ok": True, "app": "streamrecorderJS-media"}, head_only=head_only)
                return
            if path == "/api/library":
                self._send_json(HTTPStatus.OK, provider.scan(), head_only=head_only)
                return
            if watchlist_service is not None and handle_watchlist_get(
                self, path, watchlist_service, head_only=head_only
            ):
                return
            if path.startswith("/shared/"):
                self._serve_static(
                    path[len("/shared/"):],
                    static_root=SHARED_WEB_DIR,
                    head_only=head_only,
                )
                return
            if path.startswith("/api/stream/"):
                self._serve_stream(path[len("/api/stream/"):], head_only=head_only)
                return
            if path.startswith("/api/preview/"):
                resolved = provider.resolve_video_path(path[len("/api/preview/"):])
                if not resolved:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"}, head_only=head_only)
                    return
                rel, abs_path = resolved
                try:
                    st = abs_path.stat()
                    t_sec = float((qs.get("t") or ["0"])[0] or 0.0)
                except (OSError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid preview request"}, head_only=head_only)
                    return
                jpg = provider.meta_cache.get_preview_frame(rel, abs_path, st.st_size, st.st_mtime_ns, t_sec)
                if not jpg:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Preview unavailable"}, head_only=head_only)
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    jpg,
                    "image/jpeg",
                    {"Cache-Control": "public, max-age=3600"},
                    head_only=head_only,
                )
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
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if path == "/api/watchlist/resolve-media":
                res = provider.resolve_local_media_item(str(body.get("path") or ""))
                self._send_json(HTTPStatus.OK, res)
                return
            if watchlist_service is not None:
                parts = [p for p in path.split("/") if p]
                if handle_watchlist_post(
                    self,
                    path,
                    parts,
                    body,
                    watchlist_service,
                    cfg_store,
                ):
                    return
            if path == "/api/progress":
                vid = str(body.get("id") or "")
                if not vid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing id"})
                    return
                try:
                    raw_pos = body.get("position")
                    pos = float(0.0 if raw_pos is None else raw_pos)
                    raw_dur = body.get("duration")
                    dur = float(raw_dur) if raw_dur is not None else None
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid position or duration"})
                    return
                if not math.isfinite(pos) or (dur is not None and not math.isfinite(dur)):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid position or duration"})
                    return
                upd = provider.progress.update_progress(vid, pos, dur)
                self._send_json(HTTPStatus.OK, {"ok": True, "progress": upd})
                return
            if path == "/api/prefs":
                prefs = provider.progress.update_prefs(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "prefs": prefs})
                return
            if path == "/api/delete":
                vid = str(body.get("id") or "")
                ok, info = provider.delete_video(vid)
                if not ok:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": info})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "deleted": info})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})

        def do_PUT(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            parts = [p for p in path.split("/") if p]
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if watchlist_service is not None and handle_watchlist_put(
                self, parts, body, watchlist_service
            ):
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})

        def do_DELETE(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            parts = [p for p in path.split("/") if p]
            if watchlist_service is not None and handle_watchlist_delete(
                self, parts, watchlist_service
            ):
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})

    return MediaHandler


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
        muted_ranges_file: Path = MUTED_RANGES_FILE,
        watchlist_service: Optional[WatchlistService] = None,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_log = on_log
        self._web_dir = web_dir
        self._progress_file = progress_file
        self._cache_dir = cache_dir
        self._muted_ranges_file = muted_ranges_file
        self._watchlist = watchlist_service

        self._lock = threading.Lock()
        self._sse_lock = threading.Lock()
        self._sse_queues: set[queue.Queue] = set()
        self._server: Optional[ReusableThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._provider: Optional[MediaLibraryProvider] = None
        self._port: int = DEFAULT_MEDIA_PORT

    def _register_sse(self, q: queue.Queue) -> None:
        with self._sse_lock:
            self._sse_queues.add(q)

    def _unregister_sse(self, q: queue.Queue) -> None:
        with self._sse_lock:
            self._sse_queues.discard(q)

    def _wake_all_sse(self) -> None:
        with self._sse_lock:
            active = list(self._sse_queues)
            self._sse_queues.clear()
        for q in active:
            try:
                q.put_nowait(None)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(None)
                except Exception:
                    pass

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
                on_changed=lambda: self._bus.emit("library_changed", {}),
                muted_ranges_file=self._muted_ranges_file,
            )
            handler_cls = _make_media_handler(
                provider,
                web_dir=self._web_dir,
                event_bus=self._bus,
                watchlist_service=self._watchlist,
                register_sse=self._register_sse,
                unregister_sse=self._unregister_sse,
                config_store=self._config,
            )
            try:
                server = ReusableThreadingHTTPServer((DEFAULT_MEDIA_HOST, fixed_port), handler_cls)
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

        self._wake_all_sse()

        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        if provider is not None:
            try:
                provider.progress.shutdown()
            except Exception:
                pass
            try:
                provider.meta_cache.shutdown()
            except Exception:
                pass
        self._log("[영상 서버] 중지됨")
        st = self.get_status()
        self._emit_status()
        return st

    def shutdown(self) -> None:
        if self.is_running():
            self.stop()
