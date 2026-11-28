# -*- coding: utf-8 -*-
"""Unified Server-Sent Events (SSE) broadcast bus."""

from __future__ import annotations

import queue
import threading
from typing import Any, Dict, List


class EventBus:
    """Thread-safe fan-out event bus for real-time browser updates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def emit(self, event_type: str, data: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers)
        item = {"type": event_type, "data": data}
        for q in subs:
            try:
                q.put_nowait(item)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(item)
                except Exception:
                    pass
