# -*- coding: utf-8 -*-
"""Live Twitch Recording Manager, Streamer Store, Live Status Monitor & Avatar Cache."""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from collections import OrderedDict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import IO, Any, Callable, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

from .config import (
    AVATAR_CACHE_DIR,
    CREATE_NO_WINDOW,
    DEFAULT_RECORDINGS_DIR,
    LOGS_DIR,
    PLUGINS_DIR,
    ConfigStore,
    find_streamlink_exe,
    resolve_streamer_save_dir,
)
from .events import EventBus
from .utils import TWITCH_GQL_URL, TWITCH_PUBLIC_CLIENT_ID

PROFILE_COLORS = [
    "#3182F6",
    "#00C471",
    "#7B61FF",
    "#F04452",
    "#FF8A00",
    "#00A8C6",
    "#E04F9E",
    "#5C6BC0",
]

_VALID_TWITCH_ID_RE = re.compile(r"^[a-z0-9_]{2,25}$")
_TWITCH_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/([a-zA-Z0-9_]{2,25})(?:[/?#].*)?$",
    re.IGNORECASE,
)


def duration_str_to_seconds(dur_str: str) -> int:
    try:
        parts = [int(p) for p in dur_str.strip().split(":")]
        if len(parts) == 3:
            return max(60, parts[0] * 3600 + parts[1] * 60 + parts[2])
        if len(parts) == 2:
            return max(60, parts[0] * 60 + parts[1])
        if len(parts) == 1:
            return max(60, parts[0])
    except Exception:
        pass
    return 3600


def seconds_to_hms(sec: float) -> str:
    sec = max(0, int(sec))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_bytes(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 ** 3:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    return f"{size_bytes / (1024 ** 3):.2f} GB"


def parse_streamer_id(raw_text: str) -> str:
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


def validate_streamer_input(raw_text: str) -> tuple[Optional[str], Optional[str]]:
    text = (raw_text or "").strip()
    if not text:
        return None, "스트리머 ID 또는 트위치 채널 주소를 입력해 주세요."
    if text.startswith("@"):
        text = text[1:].strip()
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
        return None, "스트리머 ID는 영문 소문자, 숫자, 밑줄(_)만 사용하며 2~25자여야 합니다."
    reserved = {"directory", "videos", "downloads", "jobs", "p", "settings", "subscriptions", "inventory", "wallet"}
    if clean in reserved:
        return None, f"'{clean}'은(는) 트위치 시스템 경로입니다. 실제 스트리머 ID를 입력해 주세요."
    return clean, None


def pick_color_for_id(streamer_id: str) -> str:
    h = int(hashlib.md5((streamer_id or "default").encode("utf-8")).hexdigest(), 16)
    return PROFILE_COLORS[h % len(PROFILE_COLORS)]


def format_recent_broadcast_date(iso_str: str) -> str:
    raw = (iso_str or "").strip()
    if not raw:
        return ""
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt_local = datetime.datetime.fromisoformat(raw).astimezone()
        now_local = datetime.datetime.now().astimezone()
        if dt_local.year == now_local.year:
            return dt_local.strftime("%m.%d")
        return dt_local.strftime("%y.%m.%d")
    except Exception:
        return ""


@dataclass
class StreamerProfile:
    id: str
    name: str = ""
    color: str = ""
    avatar_url: str = ""
    last_broadcast_at: str = ""

    def __post_init__(self) -> None:
        self.id = parse_streamer_id(self.id)
        if not self.name:
            self.name = self.id
        if not self.color or not self.color.startswith("#"):
            self.color = pick_color_for_id(self.id)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Optional["StreamerProfile"]:
        sid = parse_streamer_id(str(data.get("id", "")))
        if not sid:
            return None
        return cls(
            id=sid,
            name=str(data.get("name", "")).strip() or sid,
            color=str(data.get("color", "")).strip() or pick_color_for_id(sid),
            avatar_url=str(data.get("avatar_url", "")).strip(),
            last_broadcast_at=str(data.get("last_broadcast_at", "")).strip(),
        )


def fetch_twitch_batch_metadata(streamer_ids: List[str], timeout: float = 6.0) -> Optional[Dict[str, Dict[str, Any]]]:
    clean_ids = [s.strip().lower() for s in streamer_ids if _VALID_TWITCH_ID_RE.match((s or "").strip().lower())]
    if not clean_ids:
        return {}

    query_parts = []
    alias_to_id: Dict[str, str] = {}
    for idx, sid in enumerate(clean_ids):
        alias = f"u{idx}"
        alias_to_id[alias] = sid
        query_parts.append(
            f'{alias}: user(login: "{sid}") {{ login displayName profileImageURL(width: 150) '
            f'stream {{ id title createdAt viewersCount game {{ name }} }} '
            f'lastBroadcast {{ startedAt }} }}'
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

    results: Dict[str, Dict[str, Any]] = {}
    for alias, sid in alias_to_id.items():
        user_obj = data.get(alias)
        if not isinstance(user_obj, dict):
            results[sid] = {
                "is_live": False,
                "stream_id": "",
                "display_name": "",
                "avatar_url": "",
                "last_broadcast_at": "",
                "stream_title": "",
                "viewers": 0,
                "game": "",
            }
            continue
        stream_obj = user_obj.get("stream")
        last_bc_obj = user_obj.get("lastBroadcast")
        stream_id = ""
        last_broadcast_at = ""
        stream_title = ""
        viewers = 0
        game = ""
        if isinstance(stream_obj, dict):
            stream_id = str(stream_obj.get("id") or "").strip()
            last_broadcast_at = str(stream_obj.get("createdAt") or "").strip()
            stream_title = str(stream_obj.get("title") or "").strip()
            viewers = int(stream_obj.get("viewersCount") or 0)
            game_obj = stream_obj.get("game")
            if isinstance(game_obj, dict):
                game = str(game_obj.get("name") or "").strip()
        elif isinstance(last_bc_obj, dict) and last_bc_obj.get("startedAt"):
            last_broadcast_at = str(last_bc_obj.get("startedAt") or "").strip()

        results[sid] = {
            "is_live": bool(stream_obj),
            "stream_id": stream_id,
            "display_name": str(user_obj.get("displayName") or "").strip(),
            "avatar_url": str(user_obj.get("profileImageURL") or "").strip(),
            "last_broadcast_at": last_broadcast_at,
            "stream_title": stream_title,
            "viewers": viewers,
            "game": game,
        }
    return results


def _make_circular_png(raw_bytes: bytes, size: int = 96) -> bytes:
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    img = img.crop((left, top, left + side, top + side))
    hi = size * 2
    img = img.resize((hi, hi), Image.Resampling.LANCZOS)
    mask = Image.new("L", (hi, hi), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, hi - 1, hi - 1), fill=255)
    img.putalpha(mask)
    out = img.resize((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


_BADGE_CACHE_LOCK = threading.Lock()
_BADGE_CACHE: "OrderedDict[tuple[str, str, int], bytes]" = OrderedDict()
_BADGE_CACHE_MAX = 256


def create_initial_badge_png(label: str, hex_color: str, size: int = 96) -> bytes:
    clean = (label or "?").strip()
    initial = clean[:2].upper() if clean.isascii() else clean[:1]
    color = hex_color if (hex_color and hex_color.startswith("#")) else "#3182F6"
    cache_key = (initial, color, int(size))
    with _BADGE_CACHE_LOCK:
        cached = _BADGE_CACHE.get(cache_key)
        if cached is not None:
            _BADGE_CACHE.move_to_end(cache_key)
            return cached

    hi = size * 2
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, hi - 1, hi - 1), fill=color)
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
    out = img.resize((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    with _BADGE_CACHE_LOCK:
        _BADGE_CACHE[cache_key] = png_bytes
        _BADGE_CACHE.move_to_end(cache_key)
        while len(_BADGE_CACHE) > _BADGE_CACHE_MAX:
            _BADGE_CACHE.popitem(last=False)
    return png_bytes


class AvatarStore:
    """Disk-backed avatar cache for streamers."""

    def __init__(self, cache_dir: Path = AVATAR_CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()

    def _path(self, streamer_id: str) -> Path:
        safe = re.sub(r"[^a-z0-9_]", "", (streamer_id or "").lower())
        return self.cache_dir / f"{safe}.png"

    def has_cached(self, streamer_id: str) -> bool:
        p = self._path(streamer_id)
        try:
            return p.is_file() and p.stat().st_size > 200
        except OSError:
            return False

    def download(self, streamer_id: str, avatar_url: str, timeout: float = 5.0) -> bool:
        if not streamer_id or not avatar_url:
            return False
        sid = streamer_id.strip().lower()
        with self._lock:
            if sid in self._in_flight:
                return False
            self._in_flight.add(sid)
        try:
            req = urllib.request.Request(avatar_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            png_bytes = _make_circular_png(raw, size=96)
            target = self._path(sid)
            tmp = target.with_suffix(".png.tmp")
            tmp.write_bytes(png_bytes)
            os.replace(tmp, target)
            return True
        except Exception:
            return False
        finally:
            with self._lock:
                self._in_flight.discard(sid)

    def get_png_bytes(self, streamer_id: str, label: str = "", color: str = "#3182F6") -> bytes:
        p = self._path(streamer_id)
        try:
            if p.is_file() and p.stat().st_size > 200:
                return p.read_bytes()
        except OSError:
            pass
        return create_initial_badge_png(label or streamer_id, color, size=96)


class RecordingSession:
    """Encapsulates one streamer's lossless split recording loop."""

    def __init__(
        self,
        *,
        streamer_id: str,
        save_dir: str,
        streamlink_exe: str,
        plugins_dir: str,
        quality: str,
        segment_duration: str,
        use_proxy: bool,
        proxy_urls: str,
        auto_convert_mp4: bool,
        start_part: int = 1,
        check_live_info: Optional[Callable[[], Optional[Dict[str, Any]]]] = None,
        get_cached_live_info: Optional[Callable[[], Optional[Dict[str, Any]]]] = None,
        on_state_changed: Optional[Callable[[], None]] = None,
        standby_poll_interval: float = 5.0,
        segment_retry_wait: float = 2.0,
        on_log: Optional[Callable[[str], None]] = None,
        on_part_saved: Optional[Callable[[str, str, int], None]] = None,
        on_files_changed: Optional[Callable[[], None]] = None,
        on_finished: Optional[Callable[["RecordingSession"], None]] = None,
    ) -> None:
        self.streamer_id = streamer_id.strip().lower()
        self.save_dir = save_dir
        self.streamlink_exe = streamlink_exe
        self.plugins_dir = plugins_dir
        self.quality = quality.strip() or "best"
        self.segment_duration = segment_duration.strip() or "01:00:00"
        self.use_proxy = use_proxy
        self.proxy_urls = proxy_urls.strip()
        self.auto_convert_mp4 = auto_convert_mp4

        self.is_running = False
        self.stop_requested = False
        self.split_requested = False
        self._stop_event = threading.Event()
        self.current_process: Optional[subprocess.Popen] = None
        self.thread: Optional[threading.Thread] = None

        self.current_part_index = max(0, int(start_part) - 1)
        self.current_file_path: str = ""
        self.session_start_time: Optional[float] = None
        self.part_start_time: Optional[float] = None
        self.saved_parts_count: int = 0
        self.total_saved_bytes: int = 0
        self.active_stream_id: str = ""
        self._ended_stream_id: str = ""
        self._ended_stream_at: float = 0.0

        self._check_live_info = check_live_info or self._default_check_live_info
        self._get_cached_live_info = get_cached_live_info or (lambda: None)
        self._on_state_changed = on_state_changed
        self.standby_poll_interval = max(0.005, float(standby_poll_interval))
        self.segment_retry_wait = max(0.0, float(segment_retry_wait))

        self._on_log = on_log
        self._on_part_saved = on_part_saved
        self._on_files_changed = on_files_changed
        self._on_finished = on_finished

    def _default_check_live_info(self) -> Optional[Dict[str, Any]]:
        meta = fetch_twitch_batch_metadata([self.streamer_id])
        if meta is None:
            return None
        return meta.get(self.streamer_id)

    def _emit_state_changed(self) -> None:
        if self._on_state_changed:
            try:
                self._on_state_changed()
            except Exception:
                pass

    def _reset_broadcast_state(self, ended_stream_id: str = "") -> None:
        self.current_part_index = 0
        self.saved_parts_count = 0
        self.total_saved_bytes = 0
        self.session_start_time = None
        self.part_start_time = None
        self.active_stream_id = ""
        if ended_stream_id:
            self._ended_stream_id = ended_stream_id
            self._ended_stream_at = time.time()

    def _wait_until_live(self) -> tuple[bool, Optional[Dict[str, Any]]]:
        while not self.stop_requested:
            info = self._check_live_info()
            if info is None:
                return False, None
            if not info.get("is_live"):
                self._ended_stream_id = ""
                self._stop_event.wait(timeout=self.standby_poll_interval)
                continue
            sid = str(info.get("stream_id") or "").strip()
            if (
                sid
                and self._ended_stream_id
                and sid == self._ended_stream_id
                and (time.time() - self._ended_stream_at) < 60.0
            ):
                self._stop_event.wait(timeout=self.standby_poll_interval)
                continue
            self._ended_stream_id = ""
            return True, info
        return False, None

    @property
    def is_actively_recording(self) -> bool:
        if not self.is_running:
            return False
        if self.current_file_size() > 0:
            return True
        return self.part_start_time is not None

    @property
    def state(self) -> str:
        if not self.is_running:
            return "idle"
        return "recording" if self.is_actively_recording else "waiting"

    def current_file_size(self) -> int:
        fp = self.current_file_path
        if fp:
            try:
                return os.path.getsize(fp)
            except OSError:
                return 0
        return 0

    def to_status_dict(self) -> Dict[str, Any]:
        now = time.time()
        elapsed_sec = int(max(0.0, now - self.session_start_time)) if self.session_start_time else 0
        part_elapsed_sec = int(max(0.0, now - self.part_start_time)) if self.part_start_time else 0
        cur_bytes = self.current_file_size()
        is_active = bool(self.is_running and (cur_bytes > 0 or self.part_start_time is not None))
        state_str = ("recording" if is_active else "waiting") if self.is_running else "idle"
        return {
            "streamer_id": self.streamer_id,
            "state": state_str,
            "is_running": self.is_running,
            "is_actively_recording": is_active,
            "part_number": self.current_part_index + 1,
            "saved_parts_count": self.saved_parts_count,
            "elapsed_sec": elapsed_sec,
            "elapsed_hms": seconds_to_hms(elapsed_sec),
            "part_elapsed_sec": part_elapsed_sec,
            "part_elapsed_hms": seconds_to_hms(part_elapsed_sec),
            "current_file_name": os.path.basename(self.current_file_path) if self.current_file_path else "",
            "current_file_bytes": cur_bytes,
            "current_file_size": format_bytes(cur_bytes),
            "total_session_bytes": self.total_saved_bytes + cur_bytes,
            "total_session_size": format_bytes(self.total_saved_bytes + cur_bytes),
            "save_dir": self.save_dir,
            "quality": self.quality,
            "segment_duration": self.segment_duration,
            "use_proxy": self.use_proxy,
            "auto_convert_mp4": self.auto_convert_mp4,
            "can_split": self.is_running and not self.stop_requested and not self.split_requested and cur_bytes > 0,
        }

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def start(self) -> None:
        if self.is_running:
            return
        self.is_running = True
        self.stop_requested = False
        self.split_requested = False
        self._stop_event.clear()
        self.session_start_time = None
        self.part_start_time = None
        self.active_stream_id = ""
        self._ended_stream_id = ""
        self._ended_stream_at = 0.0
        self.thread = threading.Thread(target=self._run_worker, daemon=True, name=f"rec-{self.streamer_id}")
        self.thread.start()

    def request_split(self) -> tuple[bool, str]:
        if not self.is_running or self.stop_requested or self.split_requested:
            return False, "현재 파트 분할을 수행할 수 없는 상태입니다."
        if self.current_file_size() <= 0:
            msg = f"@{self.streamer_id} 아직 수신된 스트림 데이터가 없어 다음 파트로 분할할 수 없습니다."
            self._log(f"[안내] {msg}")
            return False, msg
        curr_part = max(1, self.current_part_index + 1)
        next_part = curr_part + 1
        self.split_requested = True
        self._log(f"[수동 파트 분할] @{self.streamer_id} Part #{curr_part:02d} 마감 → Part #{next_part:02d} 즉시 전환")
        self._terminate_current_process()
        return True, f"Part #{next_part:02d}(으)로 분할 전환 중..."

    def request_stop(self) -> None:
        if not self.is_running:
            return
        self.stop_requested = True
        self._stop_event.set()
        self._terminate_current_process()

    def _terminate_current_process(self) -> None:
        proc = self.current_process
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _run_worker(self) -> None:
        os.makedirs(self.save_dir, exist_ok=True)
        seg_dur_sec = duration_str_to_seconds(self.segment_duration)
        effective_seg_str = seconds_to_hms(seg_dur_sec)

        self._log(f"[녹화 시작] @{self.streamer_id} ({self.quality})")

        cached_initial = self._get_cached_live_info()
        need_standby_wait = bool(cached_initial is not None and cached_initial.get("is_live") is False)
        if not need_standby_wait and cached_initial and cached_initial.get("is_live") is True:
            self.active_stream_id = str(cached_initial.get("stream_id") or "").strip()
        was_split = False

        while not self.stop_requested:
            gql_failed_fallback = False
            if need_standby_wait:
                gql_ok, live_info = self._wait_until_live()
                if self.stop_requested:
                    break
                need_standby_wait = False
                if live_info and live_info.get("stream_id"):
                    self.active_stream_id = str(live_info["stream_id"]).strip()
                gql_failed_fallback = not gql_ok

            if self.current_part_index > 0 and not was_split:
                cached = self._get_cached_live_info()
                if cached and cached.get("is_live") is True:
                    new_sid = str(cached.get("stream_id") or "").strip()
                    if new_sid and self.active_stream_id and new_sid != self.active_stream_id:
                        self._reset_broadcast_state()
                        self.active_stream_id = new_sid
                        self._log(
                            f"[새 방송 감지] @{self.streamer_id} 새로운 방송이 시작되어 Part #01부터 새로 녹화합니다."
                        )
                        self._emit_state_changed()

            target_part = self.current_part_index + 1
            now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{self.streamer_id}_{now_str}_part{target_part:02d}.ts"
            filepath = os.path.join(self.save_dir, filename)
            suffix_idx = 1
            while os.path.exists(filepath):
                filename = f"{self.streamer_id}_{now_str}_part{target_part:02d}_{suffix_idx}.ts"
                filepath = os.path.join(self.save_dir, filename)
                suffix_idx += 1
            self.current_file_path = filepath
            self.part_start_time = None

            cmd = [
                self.streamlink_exe,
                "--plugin-dirs", self.plugins_dir,
                f"https://www.twitch.tv/{self.streamer_id}",
                self.quality,
                "-o", filepath,
                "--stream-segmented-duration", effective_seg_str,
                "--stream-segment-threads", "3",
                "--stream-segment-attempts", "5",
                "--stream-segment-timeout", "15.0",
                "--stream-timeout", "60.0",
                "--hls-playlist-reload-attempts", "5",
                "--hls-segment-stream-data",
                "--retry-streams", "5",
                "--retry-max", "1",
            ]
            if self.use_proxy and self.proxy_urls:
                cmd.extend([
                    "--twitch-proxy-playlist", self.proxy_urls,
                    "--twitch-proxy-playlist-fallback",
                ])

            try:
                self.current_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                )
                assert self.current_process.stdout is not None
                for raw_line in self.current_process.stdout:
                    line = raw_line.strip()
                    if line:
                        if ("Opening stream" in line or "Writing stream to output" in line) and self.part_start_time is None:
                            now_t = time.time()
                            self.part_start_time = now_t
                            if self.session_start_time is None:
                                self.session_start_time = now_t
                            if not self.active_stream_id:
                                live_cached = self._get_cached_live_info()
                                if live_cached and live_cached.get("is_live") and live_cached.get("stream_id"):
                                    self.active_stream_id = str(live_cached["stream_id"]).strip()
                            self._log(f"[수신 시작] @{self.streamer_id} Part #{target_part:02d}")
                            self._emit_state_changed()
                        elif "error:" in line.lower() and "no playable streams found" not in line.lower():
                            self._log(f"[오류] @{self.streamer_id}: {line[:120]}")
                    if self.stop_requested or self.split_requested:
                        break
                try:
                    self.current_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.current_process.kill()
                    self.current_process.wait(timeout=2)
                finally:
                    if self.current_process.stdout:
                        try:
                            self.current_process.stdout.close()
                        except Exception:
                            pass
            except Exception as e:
                self._log(f"[녹화 오류] @{self.streamer_id}: {e}")
            finally:
                self.current_process = None
                self.current_file_path = ""
                self.part_start_time = None

            if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                saved_sz = os.path.getsize(filepath)
                self.current_part_index = target_part
                self.saved_parts_count += 1
                self.total_saved_bytes += saved_sz
                self._log(f"[저장 완료] @{self.streamer_id} Part #{self.current_part_index:02d} ({format_bytes(saved_sz)})")
                if self._on_part_saved:
                    self._on_part_saved(self.streamer_id, filepath, self.current_part_index)
                if self._on_files_changed:
                    self._on_files_changed()
                if self.stop_requested:
                    break
                was_split = self.split_requested
                if self.split_requested:
                    self.split_requested = False
                elif self.segment_retry_wait > 0:
                    self._stop_event.wait(timeout=self.segment_retry_wait)
            else:
                if os.path.exists(filepath) and os.path.getsize(filepath) == 0:
                    try:
                        os.remove(filepath)
                    except OSError:
                        pass
                if self._on_files_changed:
                    self._on_files_changed()
                if self.stop_requested:
                    break
                was_split = False
                if self.current_part_index > 0:
                    prev_sid = self.active_stream_id
                    prev_parts = self.saved_parts_count
                    self._reset_broadcast_state(ended_stream_id=prev_sid)
                    self._log(
                        f"[방송 종료] @{self.streamer_id} 방송 종료 확인 (총 {prev_parts}파트 저장) — 다음 방송 시작 시 Part #01부터 새로 녹화합니다."
                    )
                    self._emit_state_changed()
                need_standby_wait = True
                if gql_failed_fallback:
                    self._stop_event.wait(timeout=self.standby_poll_interval)

        self.is_running = False
        self.stop_requested = False
        self.split_requested = False
        self.part_start_time = None
        self.session_start_time = None
        self._log(f"[녹화 종료] @{self.streamer_id}")
        if self._on_finished:
            self._on_finished(self)


class LiveRecordingService:
    """Manages registered streamers, periodic LIVE/OFFLINE checks, and active RecordingSessions."""

    def __init__(
        self,
        config_store: ConfigStore,
        event_bus: EventBus,
        *,
        on_segment_ready: Optional[Callable[[str], None]] = None,
        on_library_changed: Optional[Callable[[], None]] = None,
        start_background_threads: bool = True,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_segment_ready = on_segment_ready
        self._on_library_changed = on_library_changed

        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._log_file_lock = threading.Lock()
        self._log_file_date: str = ""
        self._log_file_handle: Optional[IO[str]] = None
        self._sessions: Dict[str, RecordingSession] = {}
        self._live_map: Dict[str, Dict[str, Any]] = {}
        self._logs: List[Dict[str, str]] = []
        self._stop_event = threading.Event()
        self.avatars = AvatarStore(AVATAR_CACHE_DIR)
        self.streamlink_exe = find_streamlink_exe()

        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self._ensure_initial_profiles()

        if start_background_threads:
            self._live_thread = threading.Thread(target=self._live_poll_loop, daemon=True, name="live-poll")
            self._live_thread.start()
            self._metrics_thread = threading.Thread(target=self._metrics_tick_loop, daemon=True, name="rec-metrics")
            self._metrics_thread.start()

    def _ensure_initial_profiles(self) -> None:
        cfg = self._config.get_all()
        raw_list = cfg.get("streamers") or []
        profiles: List[StreamerProfile] = []
        seen = set()
        for item in raw_list:
            if isinstance(item, dict):
                p = StreamerProfile.from_dict(item)
                if p and p.id not in seen:
                    profiles.append(p)
                    seen.add(p.id)
        legacy = parse_streamer_id(str(cfg.get("streamer_id") or ""))
        if not profiles and legacy:
            profiles.append(StreamerProfile(id=legacy, name=legacy))
            seen.add(legacy)
        selected = legacy if legacy in seen else (profiles[0].id if profiles else "")
        self._config.update({"streamers": [p.to_dict() for p in profiles], "streamer_id": selected})

    def log(self, message: str) -> None:
        now_dt = datetime.datetime.now()
        ts = now_dt.strftime("%H:%M:%S")
        today = now_dt.strftime("%Y%m%d")
        entry = {"ts": ts, "msg": message}
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 300:
                self._logs = self._logs[-300:]
        with self._log_file_lock:
            try:
                if self._log_file_handle is None or self._log_file_date != today:
                    if self._log_file_handle is not None:
                        try:
                            self._log_file_handle.close()
                        except Exception:
                            pass
                        self._log_file_handle = None
                    LOGS_DIR.mkdir(parents=True, exist_ok=True)
                    log_file = LOGS_DIR / f"recorder_{today}.log"
                    self._log_file_handle = open(log_file, "a", encoding="utf-8")
                    self._log_file_date = today
                self._log_file_handle.write(f"[{ts}] {message}\n")
                self._log_file_handle.flush()
            except Exception:
                pass
        self._bus.emit("recorder_log", entry)

    def get_logs(self) -> List[Dict[str, str]]:
        with self._lock:
            return list(self._logs)

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()
        self._bus.emit("recorder_logs_cleared", {})

    def list_streamers(self) -> List[Dict[str, Any]]:
        cfg = self._config.get_all()
        raw = cfg.get("streamers") or []
        with self._lock:
            live_copy = dict(self._live_map)
            sess_copy = {sid: s.to_status_dict() for sid, s in self._sessions.items() if s.is_running}

        out: List[Dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "").strip().lower()
            if not sid:
                continue
            live_info = live_copy.get(sid) or {}
            out.append(
                {
                    "id": sid,
                    "name": str(item.get("name") or sid),
                    "color": str(item.get("color") or pick_color_for_id(sid)),
                    "avatar_url": f"/api/avatar/{sid}",
                    "last_broadcast_at": str(item.get("last_broadcast_at") or ""),
                    "last_broadcast_label": format_recent_broadcast_date(str(item.get("last_broadcast_at") or "")),
                    "is_live": live_info.get("is_live"),  # True / False / None (checking)
                    "stream_title": live_info.get("stream_title", ""),
                    "viewers": live_info.get("viewers", 0),
                    "game": live_info.get("game", ""),
                    "recording": sess_copy.get(sid),
                }
            )
        return out

    def get_selected_streamer_id(self) -> str:
        return str(self._config.get("streamer_id") or "").strip().lower()

    def select_streamer(self, streamer_id: str) -> str:
        clean = parse_streamer_id(streamer_id)
        cfg = self._config.get_all()
        ids = {str(s.get("id") or "").lower() for s in (cfg.get("streamers") or []) if isinstance(s, dict)}
        if clean not in ids:
            raise ValueError("등록되지 않은 스트리머입니다.")
        self._config.update({"streamer_id": clean})
        self._emit_streamers_state()
        return clean

    def add_streamer(self, raw_id: str, display_name: str = "", color: str = "") -> Dict[str, Any]:
        clean, err = validate_streamer_input(raw_id)
        if err or not clean:
            raise ValueError(err or "올바른 스트리머 ID를 입력해 주세요.")
        cfg = self._config.get_all()
        streamers = list(cfg.get("streamers") or [])
        if any(str(s.get("id") or "").lower() == clean for s in streamers if isinstance(s, dict)):
            raise ValueError(f"@{clean} 스트리머는 이미 등록되어 있습니다.")

        profile = StreamerProfile(
            id=clean,
            name=display_name.strip() or clean,
            color=color.strip() or pick_color_for_id(clean),
        )
        streamers.append(profile.to_dict())
        self._config.update({"streamers": streamers, "streamer_id": clean})
        self.log(f"[스트리머 추가] {profile.name} (@{profile.id})")
        threading.Thread(target=self.refresh_live_statuses, args=([clean],), daemon=True).start()
        self._emit_streamers_state()
        return profile.to_dict()

    def update_streamer(self, streamer_id: str, *, name: Optional[str] = None, color: Optional[str] = None) -> Dict[str, Any]:
        clean = parse_streamer_id(streamer_id)
        cfg = self._config.get_all()
        streamers = list(cfg.get("streamers") or [])
        updated_item = None
        for item in streamers:
            if isinstance(item, dict) and str(item.get("id") or "").lower() == clean:
                if name is not None and name.strip():
                    item["name"] = name.strip()
                if color is not None and color.strip().startswith("#"):
                    item["color"] = color.strip()
                updated_item = item
                break
        if not updated_item:
            raise ValueError("수정할 스트리머를 찾을 수 없습니다.")
        self._config.update({"streamers": streamers})
        self._emit_streamers_state()
        return updated_item

    def delete_streamer(self, streamer_id: str) -> None:
        clean = parse_streamer_id(streamer_id)
        if self.is_recording(clean):
            raise ValueError("현재 녹화 중인 스트리머는 녹화를 종료한 뒤 삭제할 수 있습니다.")
        cfg = self._config.get_all()
        streamers = [s for s in (cfg.get("streamers") or []) if isinstance(s, dict) and str(s.get("id") or "").lower() != clean]
        selected = str(cfg.get("streamer_id") or "").lower()
        if selected == clean:
            selected = str(streamers[0]["id"]).lower() if streamers else ""
        self._config.update({"streamers": streamers, "streamer_id": selected})
        with self._lock:
            self._live_map.pop(clean, None)
        self.log(f"[스트리머 삭제] @{clean} (기존 녹화 파일은 그대로 보존됩니다)")
        self._emit_streamers_state()

    def get_avatar_png(self, streamer_id: str) -> bytes:
        clean = parse_streamer_id(streamer_id)
        cfg = self._config.get_all()
        label = clean
        color = pick_color_for_id(clean)
        for item in cfg.get("streamers") or []:
            if isinstance(item, dict) and str(item.get("id") or "").lower() == clean:
                label = str(item.get("name") or clean)
                color = str(item.get("color") or color)
                break
        return self.avatars.get_png_bytes(clean, label=label, color=color)

    def refresh_live_statuses(self, target_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        # Coalesce overlapping full-list refreshes (e.g., repeated button clicks)
        acquired = self._refresh_lock.acquire(blocking=target_ids is not None)
        if not acquired:
            return {}
        try:
            cfg = self._config.get_all()
            streamers = [s for s in (cfg.get("streamers") or []) if isinstance(s, dict) and s.get("id")]
            ids = target_ids if target_ids is not None else [str(s["id"]).lower() for s in streamers]
            if not ids:
                return {}

            meta = fetch_twitch_batch_metadata(ids)
            if meta is None:
                return {}

            config_dirty = False
            with self._lock:
                for sid, info in meta.items():
                    self._live_map[sid] = info

            for s in streamers:
                sid = str(s["id"]).lower()
                info = meta.get(sid)
                if not info:
                    continue
                if info.get("display_name") and s.get("name", "").lower() == sid and info["display_name"] != s.get("name"):
                    s["name"] = info["display_name"]
                    config_dirty = True
                if info.get("last_broadcast_at") and info["last_broadcast_at"] != s.get("last_broadcast_at"):
                    s["last_broadcast_at"] = info["last_broadcast_at"]
                    config_dirty = True
                new_avatar = info.get("avatar_url") or ""
                if new_avatar and (new_avatar != s.get("avatar_url") or not self.avatars.has_cached(sid)):
                    s["avatar_url"] = new_avatar
                    config_dirty = True
                    threading.Thread(target=self.avatars.download, args=(sid, new_avatar), daemon=True).start()

            if config_dirty:
                self._config.update({"streamers": streamers})
            self._emit_streamers_state()
            return meta
        finally:
            self._refresh_lock.release()

    def _live_poll_loop(self) -> None:
        # Initial quick fetch shortly after startup
        if self._stop_event.wait(timeout=0.6):
            return
        while not self._stop_event.is_set():
            try:
                self.refresh_live_statuses()
            except Exception:
                pass
            self._stop_event.wait(timeout=30.0)

    def _metrics_tick_loop(self) -> None:
        while not self._stop_event.is_set():
            if self.is_any_recording():
                self._emit_recording_state()
            self._stop_event.wait(timeout=1.0)

    def _emit_streamers_state(self) -> None:
        self._bus.emit(
            "streamers_update",
            {
                "selected_streamer_id": self.get_selected_streamer_id(),
                "streamers": self.list_streamers(),
            },
        )

    def _emit_recording_state(self) -> None:
        self._bus.emit("recording_update", {"sessions": self.list_active_sessions()})

    def is_recording(self, streamer_id: str) -> bool:
        clean = parse_streamer_id(streamer_id)
        with self._lock:
            s = self._sessions.get(clean)
            return bool(s and s.is_running)

    def is_any_recording(self) -> bool:
        with self._lock:
            return any(s.is_running for s in self._sessions.values())

    def get_active_count(self) -> int:
        with self._lock:
            return sum(1 for s in self._sessions.values() if s.is_running)

    def is_file_currently_recording(self, filepath: str) -> bool:
        if not filepath:
            return False
        target = os.path.normcase(os.path.abspath(filepath))
        with self._lock:
            for s in self._sessions.values():
                if s.is_running and s.current_file_path:
                    if os.path.normcase(os.path.abspath(s.current_file_path)) == target:
                        return True
        return False

    def list_active_sessions(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [s.to_status_dict() for s in self._sessions.values() if s.is_running]

    def _get_cached_live_info(self, streamer_id: str) -> Optional[Dict[str, Any]]:
        clean = parse_streamer_id(streamer_id)
        with self._lock:
            info = self._live_map.get(clean)
            return dict(info) if info is not None else None

    def _check_single_live_info(self, streamer_id: str) -> Optional[Dict[str, Any]]:
        clean = parse_streamer_id(streamer_id)
        meta = fetch_twitch_batch_metadata([clean])
        if meta is None:
            return None
        info = meta.get(clean)
        if info is None:
            return None
        changed = False
        with self._lock:
            prev = self._live_map.get(clean)
            if (
                prev is None
                or prev.get("is_live") != info.get("is_live")
                or prev.get("stream_id") != info.get("stream_id")
            ):
                changed = True
            self._live_map[clean] = info
        if changed:
            self._emit_streamers_state()
        return dict(info)

    def start_recording(self, streamer_id: Optional[str] = None) -> Dict[str, Any]:
        sid = parse_streamer_id(streamer_id or self.get_selected_streamer_id())
        if not sid:
            raise ValueError("녹화할 스트리머를 먼저 선택해 주세요.")

        exe = self.streamlink_exe or find_streamlink_exe()
        if not exe:
            raise RuntimeError("Streamlink 실행 파일을 찾을 수 없습니다. Streamlink가 설치되어 있는지 확인해 주세요.")
        self.streamlink_exe = exe

        with self._lock:
            existing = self._sessions.get(sid)
            if existing and existing.is_running:
                raise ValueError(f"@{sid} 채널은 이미 녹화 중입니다.")

        cfg = self._config.get_all()
        save_dir = resolve_streamer_save_dir(
            str(cfg.get("output_dir") or str(DEFAULT_RECORDINGS_DIR)),
            sid,
            use_subfolder=bool(cfg.get("use_streamer_subfolder", True)),
        )

        def _on_part_saved(_sid: str, filepath: str, _part: int) -> None:
            if self._config.get("auto_convert_mp4", True) and self._on_segment_ready:
                self._on_segment_ready(filepath)

        def _on_files_changed() -> None:
            if self._on_library_changed:
                self._on_library_changed()

        def _on_finished(sess: RecordingSession) -> None:
            with self._lock:
                if self._sessions.get(sess.streamer_id) is sess and not sess.is_running:
                    self._sessions.pop(sess.streamer_id, None)
            self._emit_recording_state()
            self._emit_streamers_state()

        session = RecordingSession(
            streamer_id=sid,
            save_dir=save_dir,
            streamlink_exe=exe,
            plugins_dir=str(PLUGINS_DIR),
            quality=str(cfg.get("quality") or "best"),
            segment_duration=str(cfg.get("segment_duration") or "01:00:00"),
            use_proxy=bool(cfg.get("use_adblock_proxy", True)),
            proxy_urls=str(cfg.get("proxy_urls") or ""),
            auto_convert_mp4=bool(cfg.get("auto_convert_mp4", True)),
            check_live_info=lambda s=sid: self._check_single_live_info(s),
            get_cached_live_info=lambda s=sid: self._get_cached_live_info(s),
            on_state_changed=self._emit_recording_state,
            on_log=self.log,
            on_part_saved=_on_part_saved,
            on_files_changed=_on_files_changed,
            on_finished=_on_finished,
        )
        with self._lock:
            self._sessions[sid] = session
        session.start()
        self._emit_recording_state()
        self._emit_streamers_state()
        return session.to_status_dict()

    def stop_recording(self, streamer_id: Optional[str] = None) -> None:
        if streamer_id:
            clean = parse_streamer_id(streamer_id)
            with self._lock:
                sess = self._sessions.get(clean)
            if sess and sess.is_running:
                sess.request_stop()
        else:
            with self._lock:
                active = [s for s in self._sessions.values() if s.is_running]
            for sess in active:
                sess.request_stop()
        self._emit_recording_state()

    def split_recording(self, streamer_id: str) -> tuple[bool, str]:
        clean = parse_streamer_id(streamer_id)
        with self._lock:
            sess = self._sessions.get(clean)
        if not sess or not sess.is_running:
            return False, f"@{clean} 채널은 현재 녹화 중이 아닙니다."
        ok, msg = sess.request_split()
        self._emit_recording_state()
        return ok, msg

    def list_active_streamer_ids(self) -> List[str]:
        with self._lock:
            return [sid for sid, sess in self._sessions.items() if sess.is_running]

    def shutdown(self) -> None:
        self._stop_event.set()
        self.stop_recording(None)
        with self._lock:
            threads = [s.thread for s in self._sessions.values() if s.thread and s.thread.is_alive()]
        for t in threads:
            t.join(timeout=7.0)
        with self._log_file_lock:
            if self._log_file_handle is not None:
                try:
                    self._log_file_handle.close()
                except Exception:
                    pass
                self._log_file_handle = None
                self._log_file_date = ""
