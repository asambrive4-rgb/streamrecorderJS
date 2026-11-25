# -*- coding: utf-8 -*-
"""
Core Recording Session & Manager architecture.
- Encapsulates each streamer's recording lifecycle in `RecordingSession`
  so future multi-streamer concurrent recording can be enabled cleanly.
- Guarantees safe, non-nested per-streamer folder resolution.
"""

from __future__ import annotations

import datetime
import os
import subprocess
import threading
import time
from typing import Callable

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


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


def normalize_root_output_dir(
    output_dir: str,
    default_root: str,
    known_streamer_ids: list[str] | set[str] | None = None,
) -> str:
    """
    Normalizes the configured output_dir so that a legacy per-streamer path
    (e.g., `.../recordings/zukivors`) is cleanly lifted back to its root
    (`.../recordings`) without losing existing files or causing `zukivors/zukivors`.
    """
    raw = (output_dir or "").strip()
    if not raw:
        return os.path.normpath(default_root)

    norm = os.path.normpath(raw)
    known_lower = {s.strip().lower() for s in (known_streamer_ids or []) if s and s.strip()}

    # Peel off trailing segments that match a known streamer id when parent exists
    # (handles both .../recordings/zukivors and .../recordings/zukivors/zukivors)
    for _ in range(2):
        parent, leaf = os.path.split(norm)
        if leaf and parent and leaf.lower() in known_lower:
            parent_leaf = os.path.basename(parent).lower()
            if parent_leaf == "recordings" or os.path.normcase(parent) == os.path.normcase(os.path.normpath(default_root)):
                norm = parent
                continue
            # Also peel if there's an immediate duplicate like .../zukivors/zukivors
            if parent_leaf == leaf.lower():
                norm = parent
                continue
        break

    return norm


def resolve_streamer_save_dir(root_dir: str, streamer_id: str, default_root: str) -> str:
    """
    Returns `<root_dir>/<streamer_id>` while guaranteeing that the streamer name
    is never duplicated/nested (e.g. never `.../zukivors/zukivors`).
    """
    clean_id = (streamer_id or "").strip().lower()
    base = os.path.normpath((root_dir or "").strip() or default_root)
    if not clean_id:
        return base

    # Prevent duplicate nesting if user manually picked a folder named after the streamer
    if os.path.basename(base).lower() == clean_id:
        return base
    return os.path.join(base, clean_id)


class RecordingSession:
    """
    Encapsulates one streamer's recording loop, subprocess, metrics, and callbacks.
    Designed to run independently so multiple sessions can coexist in the future.
    """

    def __init__(
        self,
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
        on_log: Callable[[str], None] | None = None,
        on_part_saved: Callable[[str, str, int], None] | None = None,
        on_files_changed: Callable[[], None] | None = None,
        on_finished: Callable[["RecordingSession"], None] | None = None,
    ):
        self.streamer_id = streamer_id.strip().lower()
        self.save_dir = save_dir
        self.streamlink_exe = streamlink_exe
        self.plugins_dir = plugins_dir
        self.quality = quality.strip() or "720p60,720p,best"
        self.segment_duration = segment_duration.strip() or "01:00:00"
        self.use_proxy = use_proxy
        self.proxy_urls = proxy_urls.strip()
        self.auto_convert_mp4 = auto_convert_mp4

        self.is_running = False
        self.stop_requested = False
        self.split_requested = False
        self.current_process: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None

        self.current_part_index = max(0, int(start_part) - 1)
        self.current_file_path: str = ""
        self.session_start_time: float | None = None
        self.part_start_time: float | None = None

        self._on_log = on_log
        self._on_part_saved = on_part_saved
        self._on_files_changed = on_files_changed
        self._on_finished = on_finished

    def _log(self, msg: str):
        if self._on_log:
            self._on_log(msg)

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self.stop_requested = False
        self.split_requested = False
        self.session_start_time = None
        self.part_start_time = None
        self.thread = threading.Thread(target=self._run_worker, daemon=True)
        self.thread.start()

    def request_split(self) -> bool:
        """Finalizes current segment and immediately advances to next part."""
        if not self.is_running or self.stop_requested or self.split_requested:
            return False
        has_data = bool(
            self.current_file_path
            and os.path.exists(self.current_file_path)
            and os.path.getsize(self.current_file_path) > 0
        )
        if not has_data:
            self._log("[안내] 아직 수신된 스트림 데이터가 없어 다음 파트로 분할할 수 없습니다.")
            return False

        curr_part = max(1, self.current_part_index + 1)
        next_part = curr_part + 1
        self.split_requested = True
        self._log(
            f"[수동 파트 분할] @{self.streamer_id} Part #{curr_part:02d}을(를) 현재 시점까지 저장하고 즉시 Part #{next_part:02d}(으)로 넘어갑니다..."
        )
        self._terminate_current_process()
        return True

    def request_stop(self):
        if not self.is_running:
            return
        self.stop_requested = True
        self._log(f"[정지 요청] @{self.streamer_id} 녹화를 안전하게 마감하고 스트림 연결을 닫습니다...")
        self._terminate_current_process()

    def _terminate_current_process(self):
        proc = self.current_process
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _run_worker(self):
        os.makedirs(self.save_dir, exist_ok=True)
        seg_dur_sec = duration_str_to_seconds(self.segment_duration)
        effective_seg_str = seconds_to_hms(seg_dur_sec)

        self._log("=" * 68)
        self._log(
            f"[녹화 시작] 채널: https://www.twitch.tv/{self.streamer_id} | "
            f"화질: {self.quality} | 분할: {self.segment_duration}"
        )
        self._log(f"[저장 경로] {self.save_dir}")

        while not self.stop_requested:
            target_part = self.current_part_index + 1
            now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{self.streamer_id}_{now_str}_part{target_part:02d}.ts"
            filepath = os.path.join(self.save_dir, filename)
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
                "--retry-max", "0",
            ]

            if self.use_proxy and self.proxy_urls:
                cmd.extend([
                    "--twitch-proxy-playlist", self.proxy_urls,
                    "--twitch-proxy-playlist-fallback",
                ])

            self._log(
                f"[대기/녹화 준비] @{self.streamer_id} Part #{target_part:02d} 세션 대기 중: "
                f"{filename} (분할 목표: {effective_seg_str})"
            )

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
                        self._log(f"  {line}")
                        if (
                            "Opening stream" in line or "Writing stream to output" in line
                        ) and self.part_start_time is None:
                            now_t = time.time()
                            self.part_start_time = now_t
                            if self.session_start_time is None:
                                self.session_start_time = now_t
                    if self.stop_requested or self.split_requested:
                        break
                try:
                    self.current_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.current_process.kill()
                    self.current_process.wait(timeout=2)
            except Exception as e:
                self._log(f"[프로세스 예외] {e}")
            finally:
                self.current_process = None

            if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                self.current_part_index = target_part
                size_str = format_bytes(os.path.getsize(filepath))
                self._log(f"[Part #{self.current_part_index:02d} 저장 완료] {filename} ({size_str})")
                if self._on_part_saved:
                    self._on_part_saved(self.streamer_id, filepath, self.current_part_index)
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

            if self.split_requested:
                self.split_requested = False
                self._log("[다음 파트 즉시 전환] 대기 없이 다음 분할 번호 녹화를 바로 시작합니다...")
            else:
                self._log("[다음 파트 전환] 2초 후 다음 분할 파일 녹화를 이어갑니다...")
                for _ in range(4):
                    if self.stop_requested:
                        break
                    time.sleep(0.5)

        self.is_running = False
        self.stop_requested = False
        self.split_requested = False
        self.part_start_time = None
        self.session_start_time = None
        self._log(f"[녹화 종료] @{self.streamer_id} 녹화 작업이 안전하게 마감되었습니다.")
        self._log("=" * 68)
        if self._on_finished:
            self._on_finished(self)


class RecordingManager:
    """
    Manages RecordingSession instances keyed by streamer_id.
    - Currently defaults to `allow_concurrent=False` (single active recording at a time),
      but stores sessions in a dict so enabling concurrent multi-streamer recording later
      only requires toggling `allow_concurrent=True` and wiring per-card controls.
    """

    def __init__(self, allow_concurrent: bool = False):
        self.allow_concurrent = allow_concurrent
        self._lock = threading.Lock()
        self.sessions: dict[str, RecordingSession] = {}

    def is_any_recording(self) -> bool:
        with self._lock:
            return any(s.is_running for s in self.sessions.values())

    def is_recording(self, streamer_id: str) -> bool:
        clean = (streamer_id or "").strip().lower()
        with self._lock:
            sess = self.sessions.get(clean)
            return bool(sess and sess.is_running)

    def get_session(self, streamer_id: str) -> RecordingSession | None:
        clean = (streamer_id or "").strip().lower()
        with self._lock:
            sess = self.sessions.get(clean)
            return sess if (sess and sess.is_running) else None

    def get_active_sessions(self) -> list[RecordingSession]:
        with self._lock:
            return [s for s in self.sessions.values() if s.is_running]

    def get_primary_active_session(self) -> RecordingSession | None:
        active = self.get_active_sessions()
        return active[0] if active else None

    def start_session(self, session: RecordingSession) -> tuple[bool, str]:
        with self._lock:
            existing = self.sessions.get(session.streamer_id)
            if existing and existing.is_running:
                return False, f"@{session.streamer_id}은(는) 이미 녹화 중입니다."
            if not self.allow_concurrent:
                active = [s for s in self.sessions.values() if s.is_running]
                if active:
                    return False, f"현재 @{active[0].streamer_id} 녹화가 진행 중입니다."
            self.sessions[session.streamer_id] = session

        session.start()
        return True, ""

    def remove_finished_session(self, session: RecordingSession):
        with self._lock:
            cur = self.sessions.get(session.streamer_id)
            if cur is session and not session.is_running:
                self.sessions.pop(session.streamer_id, None)

    def stop_session(self, streamer_id: str | None = None):
        if streamer_id:
            sess = self.get_session(streamer_id)
            if sess:
                sess.request_stop()
        else:
            for sess in self.get_active_sessions():
                sess.request_stop()

    def stop_all(self):
        for sess in self.get_active_sessions():
            sess.request_stop()
