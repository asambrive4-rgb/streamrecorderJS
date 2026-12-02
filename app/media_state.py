"""Playback progress and media metadata/thumbnail caches."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .file_release import is_pending_delete
from .config import CREATE_NO_WINDOW, find_ffmpeg_exe, find_ffprobe_exe
from .db import AppStateDB, resolve_db_path
from .media_common import MEDIA_CACHE_DIR, PROGRESS_FILE
from .utils import atomic_write_json

_FFMPEG_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_FFMPEG_VIDEO_RES_RE = re.compile(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})")


class ProgressStore:
    """Thread-safe SQLite-backed playback position & preferences persistence."""

    def __init__(
        self,
        path: Path = PROGRESS_FILE,
        flush_delay: float = 2.0,
        *,
        db_path: Optional[Path] = None,
    ) -> None:
        self._path = Path(path)
        self._db = AppStateDB(resolve_db_path(self._path, db_path))
        self._flush_delay = max(0.1, float(flush_delay))
        self._lock = threading.Lock()
        self._dirty = False
        self._closed = False
        self._flush_timer: Optional[threading.Timer] = None
        self._data: Dict[str, Any] = self._load()

    def _migrate_legacy_json(self) -> None:
        def _importer(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            videos = parsed.get("videos")
            if isinstance(videos, dict):
                for vid, entry in videos.items():
                    if not isinstance(entry, dict) or not vid:
                        continue
                    pos = max(0.0, float(entry.get("position") or 0.0))
                    dur = entry.get("duration")
                    dur_val = float(dur) if (dur is not None and float(dur) > 0) else None
                    updated_at = float(entry.get("updated_at") or time.time())
                    extras = {k: v for k, v in entry.items() if k not in ("position", "duration", "updated_at")}
                    conn.execute(
                        "INSERT OR REPLACE INTO media_progress(video_id, position, duration, updated_at, extra_json) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (str(vid), pos, dur_val, updated_at, json.dumps(extras, ensure_ascii=False)),
                    )
            prefs = parsed.get("prefs")
            if isinstance(prefs, dict):
                for pk, pv in prefs.items():
                    conn.execute(
                        "INSERT OR REPLACE INTO media_prefs(key, value_json) VALUES (?, ?)",
                        (str(pk), json.dumps(pv, ensure_ascii=False)),
                    )

        def _verifier(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            videos = parsed.get("videos")
            if isinstance(videos, dict):
                expected_v = sum(1 for k, v in videos.items() if k and isinstance(v, dict))
                row = conn.execute("SELECT COUNT(*) AS cnt FROM media_progress").fetchone()
                if row is None or int(row["cnt"]) < expected_v:
                    raise RuntimeError("ProgressStore videos SQLite migration failed")
            prefs = parsed.get("prefs")
            if isinstance(prefs, dict):
                row_p = conn.execute("SELECT COUNT(*) AS cnt FROM media_prefs").fetchone()
                if row_p is None or int(row_p["cnt"]) < len(prefs):
                    raise RuntimeError("ProgressStore prefs SQLite migration failed")

        self._db.migrate_json_if_needed("media_progress", self._path, _importer, _verifier)

    def _load(self) -> Dict[str, Any]:
        self._migrate_legacy_json()
        default_prefs: Dict[str, Any] = {"playbackRate": 1.0, "volume": 1.0}
        videos: Dict[str, Any] = {}
        prefs: Dict[str, Any] = {}
        try:
            with self._db.read() as conn:
                for row in conn.execute(
                    "SELECT video_id, position, duration, updated_at, extra_json FROM media_progress"
                ).fetchall():
                    entry: Dict[str, Any] = {}
                    try:
                        extras = json.loads(row["extra_json"] or "{}")
                        if isinstance(extras, dict):
                            entry.update(extras)
                    except Exception:
                        pass
                    entry["position"] = float(row["position"])
                    if row["duration"] is not None:
                        entry["duration"] = float(row["duration"])
                    entry["updated_at"] = float(row["updated_at"])
                    videos[str(row["video_id"])] = entry
                for row in conn.execute("SELECT key, value_json FROM media_prefs").fetchall():
                    try:
                        prefs[str(row["key"])] = json.loads(row["value_json"])
                    except Exception:
                        pass
        except Exception:
            pass
        return {
            "videos": videos,
            "prefs": prefs if prefs else default_prefs,
        }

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
            videos = self._data.get("videos") or {}
            prefs = self._data.get("prefs") or {}
            with self._db.transaction() as conn:
                conn.execute("DELETE FROM media_progress")
                v_rows = []
                for vid, entry in videos.items():
                    if not isinstance(entry, dict):
                        continue
                    extras = {k: v for k, v in entry.items() if k not in ("position", "duration", "updated_at")}
                    v_rows.append((
                        str(vid),
                        float(entry.get("position") or 0.0),
                        float(entry["duration"]) if entry.get("duration") is not None else None,
                        float(entry.get("updated_at") or time.time()),
                        json.dumps(extras, ensure_ascii=False),
                    ))
                if v_rows:
                    conn.executemany(
                        "INSERT INTO media_progress(video_id, position, duration, updated_at, extra_json) "
                        "VALUES (?, ?, ?, ?, ?)",
                        v_rows,
                    )
                conn.execute("DELETE FROM media_prefs")
                p_rows = [(str(k), json.dumps(v, ensure_ascii=False)) for k, v in prefs.items()]
                if p_rows:
                    conn.executemany(
                        "INSERT INTO media_prefs(key, value_json) VALUES (?, ?)",
                        p_rows,
                    )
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
        if not abs_path.is_file() or is_pending_delete(abs_path):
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
        if not self._ffmpeg or not abs_path.is_file() or is_pending_delete(abs_path):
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
        if not self._ffmpeg or not abs_path.is_file() or is_pending_delete(abs_path):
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
