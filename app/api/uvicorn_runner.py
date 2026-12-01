# -*- coding: utf-8 -*-
"""Threaded Uvicorn server adapter compatible with stdlib HTTPServer lifecycle hooks."""

from __future__ import annotations

import asyncio
import socket
import sys
import threading
from typing import Any, Optional, Tuple

import uvicorn


class _ThreadedUvicornServer(uvicorn.Server):
    """Uvicorn server subclass that skips signal handler registration on worker threads."""

    def install_signal_handlers(self) -> None:
        return


class UvicornServerAdapter:
    """Binds a TCP socket upfront and exposes `.serve_forever()`, `.shutdown()`, `.server_close()`."""

    def __init__(self, app: Any, host: str, port: int) -> None:
        self._host = host
        self._requested_port = int(port)

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform != "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, self._requested_port))
            sock.listen(128)
            sock.setblocking(False)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

        self._sock: Optional[socket.socket] = sock
        addr = sock.getsockname()
        self.server_address: Tuple[str, int] = (str(addr[0]), int(addr[1]))
        self.server_port: int = int(addr[1])

        config = uvicorn.Config(
            app=app,
            host=host,
            port=self.server_port,
            log_config=None,
            access_log=False,
            lifespan="off",
        )
        self._uvicorn = _ThreadedUvicornServer(config=config)
        self._served = threading.Event()
        self._finished = threading.Event()
        self._lock = threading.Lock()

    def serve_forever(self, poll_interval: float = 0.4) -> None:
        _ = poll_interval
        if self._sock is None:
            return
        self._served.set()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._uvicorn.serve(sockets=[self._sock]))
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            asyncio.set_event_loop(None)
            loop.close()
            self._finished.set()

    def shutdown(self) -> None:
        self._uvicorn.should_exit = True
        if self._served.is_set():
            self._finished.wait(timeout=5.0)

    def server_close(self) -> None:
        with self._lock:
            sock = self._sock
            self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
