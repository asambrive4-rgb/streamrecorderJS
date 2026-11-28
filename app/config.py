# -*- coding: utf-8 -*-
"""Unified configuration, path resolution, and tool discovery for streamrecorderJS."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
DEFAULT_RECORDINGS_DIR = PROJECT_ROOT / "recordings"
PLUGINS_DIR = PROJECT_ROOT / "plugins"
LOGS_DIR = PROJECT_ROOT / "logs"
AVATAR_CACHE_DIR = PROJECT_ROOT / ".avatar_cache"
WEBAPP_DIR = PROJECT_ROOT / "webapp"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

PYTHON_DIR = os.path.dirname(sys.executable)

STREAMLINK_CANDIDATES = [
    os.path.join(PYTHON_DIR, "Scripts", "streamlink.exe"),
    r"C:\Users\joajo\AppData\Local\Programs\Python\Python312\Scripts\streamlink.exe",
    r"C:\Users\joajo\AppData\Local\Programs\Python\Python38\Scripts\streamlink.exe",
    "streamlink",
]

FFMPEG_CANDIDATES = [
    r"C:\Users\joajo\Downloads\ffmpeg-8.1-essentials_build\ffmpeg-8.1-essentials_build\bin\ffmpeg.exe",
    r"C:\Users\joajo\AppData\Local\ms-playwright\ffmpeg-1011\ffmpeg-win64.exe",
    str(PROJECT_ROOT / "ffmpeg.exe"),
    "ffmpeg",
]

FFPROBE_CANDIDATES = [
    r"C:\Users\joajo\Downloads\ffmpeg-8.1-essentials_build\ffmpeg-8.1-essentials_build\bin\ffprobe.exe",
    str(PROJECT_ROOT / "ffprobe.exe"),
    "ffprobe",
]

DEFAULT_PROXY_URLS = "https://eu.luminous.dev,https://lb-as.cdn-perfprod.com,https://eu2.luminous.dev"

DEFAULT_CONFIG: Dict[str, Any] = {
    "streamer_id": "",
    "streamers": [],
    "quality": "best",
    "segment_duration": "01:00:00",
    "file_ext": "ts",
    "output_dir": str(DEFAULT_RECORDINGS_DIR),
    "use_streamer_subfolder": True,
    "use_adblock_proxy": True,
    "proxy_urls": DEFAULT_PROXY_URLS,
    "auto_convert_mp4": True,
    "converter_delete_original": False,
    "vod_max_concurrent": 1,
    "vod_auto_unmute": True,
    "media_server_autostart": False,
    "theme_mode": "Dark",
}


def find_streamlink_exe() -> Optional[str]:
    for cand in STREAMLINK_CANDIDATES:
        if cand == "streamlink":
            found = shutil.which("streamlink")
            if found:
                return found
        elif os.path.isfile(cand):
            return cand
    return None


def find_ffmpeg_exe() -> Optional[str]:
    for cand in FFMPEG_CANDIDATES:
        if cand == "ffmpeg":
            found = shutil.which("ffmpeg")
            if found:
                return found
        elif os.path.isfile(cand):
            return cand
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass
    return None


def find_ffprobe_exe() -> Optional[str]:
    for cand in FFPROBE_CANDIDATES:
        if cand == "ffprobe":
            found = shutil.which("ffprobe")
            if found:
                return found
        elif os.path.isfile(cand):
            return cand
    return None


def normalize_root_output_dir(
    output_dir: str,
    default_root: str,
    known_streamer_ids: Optional[List[str] | set[str]] = None,
) -> str:
    """Normalize output_dir so legacy per-streamer paths lift back to root without double nesting."""
    raw = (output_dir or "").strip()
    if not raw:
        return os.path.normpath(default_root)

    norm = os.path.normpath(raw)
    known_lower = {s.strip().lower() for s in (known_streamer_ids or []) if s and s.strip()}

    for _ in range(2):
        parent, leaf = os.path.split(norm)
        if leaf and parent and leaf.lower() in known_lower:
            parent_leaf = os.path.basename(parent).lower()
            if parent_leaf == "recordings" or os.path.normcase(parent) == os.path.normcase(os.path.normpath(default_root)):
                norm = parent
                continue
            if parent_leaf == leaf.lower():
                norm = parent
                continue
        break
    return norm


def resolve_streamer_save_dir(
    root_dir: str,
    streamer_id: str,
    use_subfolder: bool = True,
    default_root: Optional[str] = None,
) -> str:
    """Resolve save folder for a streamer without ever duplicating `<id>/<id>`."""
    fallback = default_root or str(DEFAULT_RECORDINGS_DIR)
    base = os.path.normpath((root_dir or "").strip() or fallback)
    clean_id = (streamer_id or "").strip().lower()
    if not use_subfolder or not clean_id:
        return base
    if os.path.basename(base).lower() == clean_id:
        return base
    return os.path.join(base, clean_id)


def get_disk_space_info(target_dir: str | Path) -> Dict[str, Any]:
    """Return free/total/used bytes and GB for the drive hosting `target_dir`."""
    p = Path(target_dir).expanduser()
    check_path = p
    while not check_path.exists() and check_path.parent != check_path:
        check_path = check_path.parent
    try:
        usage = shutil.disk_usage(str(check_path))
        return {
            "path": str(p),
            "drive": check_path.drive or str(check_path.anchor),
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "free_gb": round(usage.free / (1024 ** 3), 2),
            "total_gb": round(usage.total / (1024 ** 3), 2),
        }
    except Exception:
        return {
            "path": str(p),
            "drive": "",
            "total_bytes": 0,
            "used_bytes": 0,
            "free_bytes": 0,
            "free_gb": 0.0,
            "total_gb": 0.0,
        }


def open_in_windows_explorer(target_path: str | Path, *, select_file: bool = False) -> tuple[bool, str]:
    """Open Windows File Explorer to a folder or highlight a specific file."""
    try:
        resolved = Path(target_path).resolve()
        if select_file and resolved.exists() and resolved.is_file():
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", str(resolved)])
                return True, str(resolved)
        folder = resolved.parent if resolved.is_file() else resolved
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(folder)])
            return True, str(folder)
        return False, "Windows 환경에서만 탐색기 열기를 지원합니다."
    except Exception as exc:
        return False, str(exc)


def open_with_default_app(target_path: str | Path) -> tuple[bool, str]:
    """Launch a local file with the OS default media player."""
    try:
        resolved = Path(target_path).resolve()
        if not resolved.exists() or not resolved.is_file():
            return False, "파일을 찾을 수 없습니다."
        if sys.platform == "win32":
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return True, str(resolved)
        return False, "Windows 환경에서만 기본 플레이어 실행을 지원합니다."
    except Exception as exc:
        return False, str(exc)


class ConfigStore:
    """Thread-safe, backward-compatible store for streamrecorderJS `config.json`."""

    def __init__(self, config_path: Path = CONFIG_PATH) -> None:
        self._path = Path(config_path)
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        merged = dict(DEFAULT_CONFIG)
        merged["streamers"] = []
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged.update(raw)
            except Exception:
                pass

        # Sanitize and clamp unified settings while preserving legacy keys
        streamers = merged.get("streamers")
        if not isinstance(streamers, list):
            streamers = []
        merged["streamers"] = streamers

        known_ids = [str(s.get("id", "")).strip().lower() for s in streamers if isinstance(s, dict) and s.get("id")]
        top_id = str(merged.get("streamer_id") or "").strip().lower()
        if top_id:
            known_ids.append(top_id)

        merged["output_dir"] = normalize_root_output_dir(
            str(merged.get("output_dir") or str(DEFAULT_RECORDINGS_DIR)),
            str(DEFAULT_RECORDINGS_DIR),
            known_ids,
        )
        merged["use_streamer_subfolder"] = bool(merged.get("use_streamer_subfolder", True))
        merged["use_adblock_proxy"] = bool(merged.get("use_adblock_proxy", True))
        merged["proxy_urls"] = str(merged.get("proxy_urls") or DEFAULT_PROXY_URLS).strip()
        merged["auto_convert_mp4"] = bool(merged.get("auto_convert_mp4", True))
        merged["converter_delete_original"] = bool(merged.get("converter_delete_original", False))
        merged["quality"] = str(merged.get("quality") or "best").strip() or "best"
        merged["segment_duration"] = str(merged.get("segment_duration") or "01:00:00").strip() or "01:00:00"
        merged["file_ext"] = "ts"

        try:
            vod_conc = int(merged.get("vod_max_concurrent", 1))
        except (TypeError, ValueError):
            vod_conc = 1
        merged["vod_max_concurrent"] = max(1, min(2, vod_conc))
        merged["vod_auto_unmute"] = bool(merged.get("vod_auto_unmute", True))
        merged["media_server_autostart"] = bool(merged.get("media_server_autostart", False))

        theme = str(merged.get("theme_mode") or "Dark").strip()
        if theme not in ("Dark", "Light", "System"):
            theme = "Dark"
        merged["theme_mode"] = theme

        return merged

    def _save_locked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def get_all(self) -> Dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def get_output_dir(self) -> Path:
        with self._lock:
            raw = str(self._data.get("output_dir") or str(DEFAULT_RECORDINGS_DIR)).strip()
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        return p

    def update(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            allowed_bool = {
                "use_streamer_subfolder",
                "use_adblock_proxy",
                "auto_convert_mp4",
                "converter_delete_original",
                "vod_auto_unmute",
                "media_server_autostart",
            }
            for k in allowed_bool:
                if k in changes and changes[k] is not None:
                    self._data[k] = bool(changes[k])

            if "output_dir" in changes and changes["output_dir"]:
                candidate = Path(str(changes["output_dir"]).strip()).expanduser()
                if not candidate.is_absolute():
                    candidate = (PROJECT_ROOT / candidate).resolve()
                candidate.mkdir(parents=True, exist_ok=True)
                self._data["output_dir"] = str(candidate)

            if "quality" in changes and str(changes["quality"]).strip():
                self._data["quality"] = str(changes["quality"]).strip()

            if "segment_duration" in changes and str(changes["segment_duration"]).strip():
                self._data["segment_duration"] = str(changes["segment_duration"]).strip()

            if "proxy_urls" in changes and changes["proxy_urls"] is not None:
                self._data["proxy_urls"] = str(changes["proxy_urls"]).strip()

            if "vod_max_concurrent" in changes and changes["vod_max_concurrent"] is not None:
                try:
                    val = int(changes["vod_max_concurrent"])
                except (TypeError, ValueError):
                    val = 1
                self._data["vod_max_concurrent"] = max(1, min(2, val))

            if "theme_mode" in changes and str(changes["theme_mode"]).strip() in ("Dark", "Light", "System"):
                self._data["theme_mode"] = str(changes["theme_mode"]).strip()

            if "streamer_id" in changes and changes["streamer_id"] is not None:
                self._data["streamer_id"] = str(changes["streamer_id"]).strip().lower()

            if "streamers" in changes and isinstance(changes["streamers"], list):
                self._data["streamers"] = changes["streamers"]

            self._save_locked()
            return json.loads(json.dumps(self._data))
