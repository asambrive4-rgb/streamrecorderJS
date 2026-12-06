# -*- coding: utf-8 -*-
# 역할: 단일 스트리머 실시간 녹화 세션의 방송 대기·분할·서브프로세스 수명주기 관리
"""Single-streamer lossless split recording session."""

from __future__ import annotations

import datetime
import os
import subprocess
import threading
import time
from typing import Any, Callable, Dict, Optional

from .config import CREATE_NO_WINDOW
from .streamer_metadata import (
    duration_str_to_seconds,
    fetch_twitch_batch_metadata,
    format_bytes,
    seconds_to_hms,
)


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
