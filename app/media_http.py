# -*- coding: utf-8 -*-
"""FastAPI lifecycle controller for the local LAN/Mobile Media Streaming Server."""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .api.media_app import create_media_fastapi_app
from .api.uvicorn_runner import UvicornServerAdapter
from .config import ConfigStore
from .events import EventBus
from .media_common import (
    DEFAULT_MEDIA_HOST,
    DEFAULT_MEDIA_PORT,
    HOTSPOT_FIXED_IP,
    MEDIA_CACHE_DIR,
    MEDIA_WEB_DIR,
    MUTED_RANGES_FILE,
    PROGRESS_FILE,
)
from .media_library import MediaLibraryProvider
from .media_state import MetadataAndThumbCache, ProgressStore
from .watchlist_service import WatchlistService

# Compatibility symbol for app.media_service re-exports
_make_media_handler = create_media_fastapi_app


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
        db_path: Optional[Path] = None,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._on_log = on_log
        self._web_dir = web_dir
        self._progress_file = progress_file
        self._cache_dir = cache_dir
        self._muted_ranges_file = muted_ranges_file
        self._watchlist = watchlist_service
        self._db_path = db_path

        self._lock = threading.Lock()
        self._sse_lock = threading.Lock()
        self._sse_queues: set[queue.Queue] = set()
        self._server: Optional[UvicornServerAdapter] = None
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
                progress_store=ProgressStore(path=self._progress_file, db_path=self._db_path),
                meta_cache=MetadataAndThumbCache(cache_dir=self._cache_dir),
                on_changed=lambda: self._bus.emit("library_changed", {}),
                muted_ranges_file=self._muted_ranges_file,
                db_path=self._db_path,
            )
            fastapi_app = create_media_fastapi_app(
                provider,
                web_dir=self._web_dir,
                event_bus=self._bus,
                watchlist_service=self._watchlist,
                register_sse=self._register_sse,
                unregister_sse=self._unregister_sse,
                config_store=self._config,
            )
            try:
                server = UvicornServerAdapter(fastapi_app, DEFAULT_MEDIA_HOST, fixed_port)
            except OSError as exc:
                provider.progress.shutdown()
                provider.meta_cache.shutdown()
                raise RuntimeError(
                    f"고정 포트 {fixed_port}가 이미 사용 중입니다. 기존 서버를 종료한 뒤 다시 시도해 주세요. ({exc})"
                ) from exc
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
