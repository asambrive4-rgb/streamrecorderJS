# -*- coding: utf-8 -*-
# 역할: 다중 스트리머 라이브 폴링, 녹화 세션 관리 및 실시간 로그·이벤트 발행
"""Live Twitch Recording Manager, Streamer Store, and Live Status Monitor."""

from __future__ import annotations

import datetime
import os
import threading
from typing import IO, Any, Callable, Dict, List, Optional

from .config import (
    AVATAR_CACHE_DIR,
    DEFAULT_RECORDINGS_DIR,
    LOGS_DIR,
    PLUGINS_DIR,
    ConfigStore,
    find_streamlink_exe,
    resolve_streamer_save_dir,
)
from .events import EventBus
from .recording_session import RecordingSession
from .streamer_metadata import (
    AvatarStore,
    StreamerProfile,
    fetch_twitch_batch_metadata,
    format_recent_broadcast_date,
    parse_streamer_id,
    pick_color_for_id,
    validate_streamer_input,
)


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
                    "is_live": live_info.get("is_live"),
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
