# -*- coding: utf-8 -*-
"""Unified Application Context and FastAPI/Uvicorn Server entry factory."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .api.main_app import create_main_fastapi_app
from .api.uvicorn_runner import UvicornServerAdapter
from .config import (
    CONFIG_PATH,
    DEFAULT_HOST,
    DEFAULT_PORT,
    PROJECT_ROOT,
    ConfigStore,
    find_ffmpeg_exe,
    find_ffprobe_exe,
    find_streamlink_exe,
    find_yt_dlp_exe,
    get_disk_space_info,
)
from .converter_service import ConverterLibraryService
from .db import AppStateDB
from .events import EventBus
from .media_http import ManagedMediaServer
from .patreon_service import PatreonDownloadService
from .recording_service import LiveRecordingService
from .vod_service import VodRecoveryService
from .watchlist_service import WatchlistService


class UnifiedAppContext:
    """Shared single-server application state holding all core services."""

    def __init__(
        self,
        config_path: Path = CONFIG_PATH,
        *,
        start_background_threads: bool = True,
        on_request_shutdown: Optional[Callable[[], None]] = None,
        on_request_restart: Optional[Callable[[], None]] = None,
        recorder_url: str = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}",
        db_path: Optional[Path] = None,
    ) -> None:
        is_default_cfg = Path(config_path).resolve() == CONFIG_PATH.resolve()
        state_base = PROJECT_ROOT if is_default_cfg else Path(config_path).resolve().parent
        self.db = AppStateDB(db_path if db_path is not None else (state_base / "app_state.db"))

        self.config = ConfigStore(config_path=config_path, db_path=self.db.db_path)
        self.events = EventBus()
        self._on_request_shutdown = on_request_shutdown
        self._on_request_restart = on_request_restart
        self.recorder_url = recorder_url

        self.recorder = LiveRecordingService(
            self.config,
            self.events,
            on_segment_ready=self._handle_recording_segment_ready,
            on_library_changed=self._notify_library_changed,
            start_background_threads=start_background_threads,
        )
        self.converter = ConverterLibraryService(
            self.config,
            self.events,
            is_file_recording_cb=self.recorder.is_file_currently_recording,
            on_log=self.recorder.log,
        )

        self.vod = VodRecoveryService(
            self.config,
            self.events,
            on_library_changed=self._notify_library_changed,
            on_log=self.recorder.log,
            queue_state_path=state_base / "vod_queue_state.json",
            muted_ranges_path=state_base / "media_muted_ranges.json",
            db_path=self.db.db_path,
        )
        self.patreon = PatreonDownloadService(
            self.config,
            self.events,
            on_library_changed=self._notify_library_changed,
            on_log=self.recorder.log,
            state_base_dir=state_base,
            start_worker=start_background_threads,
            db_path=self.db.db_path,
        )
        self.watchlist = WatchlistService(
            self.config,
            self.events,
            state_path=state_base / "watchlist_state.json",
            thumbs_dir=state_base / ".watchlist_thumbs",
            patreon_cookies_path=state_base / ".patreon_cookies.txt",
            on_log=self.recorder.log,
            db_path=self.db.db_path,
        )
        self.media = ManagedMediaServer(
            self.config,
            self.events,
            on_log=self.recorder.log,
            progress_file=state_base / "media_progress.json",
            cache_dir=state_base / ".media_cache",
            muted_ranges_file=state_base / "media_muted_ranges.json",
            watchlist_service=self.watchlist,
            db_path=self.db.db_path,
        )
        if start_background_threads and self.config.get("media_server_autostart", False):
            try:
                self.media.start()
            except Exception as exc:
                self.recorder.log(f"[영상 스트리밍 서버 자동 시작 실패] {exc}")

    def _handle_recording_segment_ready(self, ts_filepath: str) -> None:
        try:
            self.converter.enqueue_files([ts_filepath], force_overwrite=False)
        except Exception as exc:
            self.recorder.log(f"[자동 MP4 변환 대기열 등록 실패] {exc}")

    def _notify_library_changed(self) -> None:
        self.events.emit("library_changed", {})

    def get_active_work_summary(self) -> Dict[str, Any]:
        rec_cnt = self.recorder.get_active_count()
        vod_cnt = self.vod.get_active_download_count()
        patreon_cnt = self.patreon.get_active_download_count()
        conv_active = self.converter.is_converting()
        return {
            "recording_count": rec_cnt,
            "vod_active_count": vod_cnt,
            "patreon_active_count": patreon_cnt,
            "is_converting": conv_active,
            "has_active_work": (rec_cnt > 0 or vod_cnt > 0 or patreon_cnt > 0 or conv_active),
        }

    def build_snapshot(self) -> Dict[str, Any]:
        cfg = self.config.get_all()
        out_dir = self.config.get_output_dir()
        patreon_dir = self.config.get_patreon_output_dir()
        return {
            "app": "streamrecorderJS-unified",
            "config": cfg,
            "selected_streamer_id": self.recorder.get_selected_streamer_id(),
            "streamers": self.recorder.list_streamers(),
            "recordings": self.recorder.list_active_sessions(),
            "logs": self.recorder.get_logs(),
            "converter": self.converter.get_status(),
            "vod_cards": self.vod.list_cards(),
            "vod_jobs": self.vod.list_jobs(),
            "patreon_auth": self.patreon.get_auth_status(),
            "patreon_jobs": self.patreon.list_jobs(),
            "patreon_creators": self.patreon.list_recent_creators(),
            "patreon_disk": get_disk_space_info(patreon_dir),
            "watchlist": self.watchlist.get_state(),
            "media_server": self.media.get_status(),
            "recorder_server": {"url": self.recorder_url},
            "disk": get_disk_space_info(out_dir),
            "tools": {
                "streamlink": find_streamlink_exe(),
                "ffmpeg": find_ffmpeg_exe(),
                "ffprobe": find_ffprobe_exe(),
                "yt_dlp": find_yt_dlp_exe(),
            },
        }

    def trigger_shutdown(self) -> None:
        if self._on_request_shutdown:
            threading.Thread(target=self._on_request_shutdown, daemon=True).start()

    def trigger_restart(self, resume_streamers: Optional[list[str]] = None) -> None:
        cb = self._on_request_restart or self._on_request_shutdown
        if cb:
            def _run() -> None:
                try:
                    cb(resume_streamers or [])  # type: ignore[misc]
                except TypeError:
                    cb()
            threading.Thread(target=_run, daemon=True).start()

    def shutdown(self) -> None:
        self.events.close()
        self.media.shutdown()
        self.recorder.shutdown()
        self.converter.shutdown()
        self.vod.shutdown()
        self.patreon.shutdown()


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    ctx: Optional[UnifiedAppContext] = None,
) -> UvicornServerAdapter:
    app_ctx = ctx or UnifiedAppContext()
    fastapi_app = create_main_fastapi_app(app_ctx)
    return UvicornServerAdapter(fastapi_app, host, port)
