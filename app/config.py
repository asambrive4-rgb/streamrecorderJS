# -*- coding: utf-8 -*-
"""Unified configuration, path resolution, and tool discovery for streamrecorderJS."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .db import AppStateDB, resolve_db_path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
DEFAULT_RECORDINGS_DIR = PROJECT_ROOT / "recordings"
PLUGINS_DIR = PROJECT_ROOT / "plugins"
LOGS_DIR = PROJECT_ROOT / "logs"
AVATAR_CACHE_DIR = PROJECT_ROOT / ".avatar_cache"
WEBAPP_DIR = PROJECT_ROOT / "frontend" / "dist" / "webapp"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

PYTHON_DIR = os.path.dirname(sys.executable)
TOOL_CACHE_TTL_SEC = 15.0

_TOOL_CACHE_LOCK = threading.Lock()
_TOOL_CACHE: Dict[str, tuple[float, Optional[str]]] = {}


def clear_tool_cache() -> None:
    """Invalidate cached tool executable lookups (e.g. after config changes)."""
    with _TOOL_CACHE_LOCK:
        _TOOL_CACHE.clear()


def _cached_tool_lookup(key: str, resolver: Callable[[], Optional[str]]) -> Optional[str]:
    now = time.monotonic()
    with _TOOL_CACHE_LOCK:
        entry = _TOOL_CACHE.get(key)
        if entry is not None:
            ts, cached_val = entry
            if (now - ts) < TOOL_CACHE_TTL_SEC:
                return cached_val
    resolved = resolver()
    with _TOOL_CACHE_LOCK:
        _TOOL_CACHE[key] = (time.monotonic(), resolved)
    return resolved


def _resolve_env_exe(env_name: str) -> Optional[str]:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return None
    if os.path.isfile(raw):
        return raw
    return shutil.which(raw)


def _first_existing_file(candidates: List[Path | str]) -> Optional[str]:
    for cand in candidates:
        p = str(cand)
        if p and os.path.isfile(p):
            return p
    return None


def _python_script_candidates(exe_name: str) -> List[Path]:
    cands: List[Path] = [Path(PYTHON_DIR) / "Scripts" / exe_name]
    py_programs = Path.home() / "AppData" / "Local" / "Programs" / "Python"
    if py_programs.is_dir():
        for p in sorted(py_programs.glob(f"Python*/Scripts/{exe_name}"), reverse=True):
            cands.append(p)
    cands.append(PROJECT_ROOT / exe_name)
    return cands


def _downloads_ffmpeg_candidates(exe_name: str) -> List[Path]:
    cands: List[Path] = []
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        for pattern in (f"ffmpeg*/bin/{exe_name}", f"ffmpeg*/*/bin/{exe_name}"):
            for p in sorted(downloads.glob(pattern), reverse=True):
                cands.append(p)
    return cands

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
    "vod_auto_enqueue": True,
    "patreon_output_dir": "",
    "patreon_include_embeds": True,
    "patreon_skip_duplicates": True,
    "patreon_auto_enqueue": True,
    "patreon_concurrent_fragments": 8,
    "watchlist_auto_add_on_paste": True,
    "media_server_autostart": False,
    "theme_mode": "Dark",
}


def find_streamlink_exe() -> Optional[str]:
    def _resolve() -> Optional[str]:
        return (
            _resolve_env_exe("STREAMLINK_PATH")
            or _first_existing_file(_python_script_candidates("streamlink.exe"))
            or shutil.which("streamlink")
        )

    return _cached_tool_lookup("streamlink", _resolve)


def find_ffmpeg_exe() -> Optional[str]:
    def _resolve() -> Optional[str]:
        env_hit = _resolve_env_exe("FFMPEG_PATH")
        if env_hit:
            return env_hit
        cands: List[Path | str] = list(_downloads_ffmpeg_candidates("ffmpeg.exe"))
        pw_dir = Path.home() / "AppData" / "Local" / "ms-playwright"
        if pw_dir.is_dir():
            cands.extend(sorted(pw_dir.glob("ffmpeg-*/ffmpeg-win64.exe"), reverse=True))
        cands.append(PROJECT_ROOT / "ffmpeg.exe")
        local_hit = _first_existing_file(cands)
        if local_hit:
            return local_hit
        which_hit = shutil.which("ffmpeg")
        if which_hit:
            return which_hit
        try:
            import imageio_ffmpeg  # type: ignore

            exe = imageio_ffmpeg.get_ffmpeg_exe()
            if exe and os.path.isfile(exe):
                return exe
        except Exception:
            pass
        return None

    return _cached_tool_lookup("ffmpeg", _resolve)


def find_ffprobe_exe() -> Optional[str]:
    def _resolve() -> Optional[str]:
        env_hit = _resolve_env_exe("FFPROBE_PATH")
        if env_hit:
            return env_hit
        cands: List[Path | str] = list(_downloads_ffmpeg_candidates("ffprobe.exe"))
        cands.append(PROJECT_ROOT / "ffprobe.exe")
        return _first_existing_file(cands) or shutil.which("ffprobe")

    return _cached_tool_lookup("ffprobe", _resolve)


def find_yt_dlp_exe() -> Optional[str]:
    def _resolve() -> Optional[str]:
        return (
            _resolve_env_exe("YT_DLP_PATH")
            or _first_existing_file(_python_script_candidates("yt-dlp.exe"))
            or shutil.which("yt-dlp")
        )

    return _cached_tool_lookup("yt_dlp", _resolve)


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
    """Thread-safe SQLite-backed store for streamrecorderJS configuration."""

    def __init__(self, config_path: Path = CONFIG_PATH, *, db_path: Optional[Path] = None) -> None:
        self._path = Path(config_path)
        self._db = AppStateDB(resolve_db_path(self._path, db_path))
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = self._load()

    def _migrate_legacy_json(self) -> None:
        def _importer(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            now = time.time()
            for k, v in parsed.items():
                conn.execute(
                    "INSERT OR REPLACE INTO app_config(key, value_json, updated_at) VALUES (?, ?, ?)",
                    (str(k), json.dumps(v, ensure_ascii=False), now),
                )

        def _verifier(conn: Any, parsed: Any) -> None:
            if not isinstance(parsed, dict):
                return
            cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM app_config").fetchone()
            if cnt_row is None or int(cnt_row["cnt"]) < len(parsed):
                raise RuntimeError("ConfigStore SQLite migration integrity check failed")

        self._db.migrate_json_if_needed("config", self._path, _importer, _verifier)

    def _load(self) -> Dict[str, Any]:
        self._migrate_legacy_json()
        merged = dict(DEFAULT_CONFIG)
        merged["streamers"] = []
        try:
            with self._db.read() as conn:
                rows = conn.execute("SELECT key, value_json FROM app_config").fetchall()
                for row in rows:
                    try:
                        merged[str(row["key"])] = json.loads(row["value_json"])
                    except Exception:
                        pass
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
        merged["vod_auto_enqueue"] = bool(merged.get("vod_auto_enqueue", True))
        merged["patreon_output_dir"] = str(merged.get("patreon_output_dir") or "").strip()
        merged["patreon_include_embeds"] = bool(merged.get("patreon_include_embeds", True))
        merged["patreon_skip_duplicates"] = bool(merged.get("patreon_skip_duplicates", True))
        merged["patreon_auto_enqueue"] = bool(merged.get("patreon_auto_enqueue", True))
        try:
            pat_frag = int(merged.get("patreon_concurrent_fragments", 8))
        except (TypeError, ValueError):
            pat_frag = 8
        merged["patreon_concurrent_fragments"] = max(1, min(16, pat_frag))
        merged["watchlist_auto_add_on_paste"] = bool(merged.get("watchlist_auto_add_on_paste", True))
        merged["media_server_autostart"] = bool(merged.get("media_server_autostart", False))

        theme = str(merged.get("theme_mode") or "Dark").strip()
        if theme not in ("Dark", "Light", "System"):
            theme = "Dark"
        merged["theme_mode"] = theme

        return merged

    def _save_locked(self) -> None:
        now = time.time()
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM app_config")
            rows = [
                (str(k), json.dumps(v, ensure_ascii=False), now)
                for k, v in self._data.items()
            ]
            conn.executemany(
                "INSERT INTO app_config(key, value_json, updated_at) VALUES (?, ?, ?)",
                rows,
            )

    def get_all(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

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

    def get_patreon_output_dir(self) -> Path:
        with self._lock:
            raw = str(self._data.get("patreon_output_dir") or "").strip()
        if not raw:
            return self.get_output_dir()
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
                "vod_auto_enqueue",
                "patreon_include_embeds",
                "patreon_skip_duplicates",
                "patreon_auto_enqueue",
                "watchlist_auto_add_on_paste",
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

            if "patreon_output_dir" in changes and changes["patreon_output_dir"] is not None:
                raw_p = str(changes["patreon_output_dir"]).strip()
                if not raw_p:
                    self._data["patreon_output_dir"] = ""
                else:
                    candidate = Path(raw_p).expanduser()
                    if not candidate.is_absolute():
                        candidate = (PROJECT_ROOT / candidate).resolve()
                    candidate.mkdir(parents=True, exist_ok=True)
                    self._data["patreon_output_dir"] = str(candidate)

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

            if "patreon_concurrent_fragments" in changes and changes["patreon_concurrent_fragments"] is not None:
                try:
                    p_val = int(changes["patreon_concurrent_fragments"])
                except (TypeError, ValueError):
                    p_val = 8
                self._data["patreon_concurrent_fragments"] = max(1, min(16, p_val))

            if "theme_mode" in changes and str(changes["theme_mode"]).strip() in ("Dark", "Light", "System"):
                self._data["theme_mode"] = str(changes["theme_mode"]).strip()

            if "streamer_id" in changes and changes["streamer_id"] is not None:
                self._data["streamer_id"] = str(changes["streamer_id"]).strip().lower()

            if "streamers" in changes and isinstance(changes["streamers"], list):
                self._data["streamers"] = changes["streamers"]

            self._save_locked()
            clear_tool_cache()
            return copy.deepcopy(self._data)
