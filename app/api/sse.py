# -*- coding: utf-8 -*-
"""Shared Server-Sent Events (SSE) async streaming helper backed by EventBus."""

from __future__ import annotations

import json
import queue
import time
from typing import Any, Callable, Dict, Iterable, Optional

import anyio
from fastapi import Request
from fastapi.responses import Response, StreamingResponse

from ..events import EventBus


def _poll_queue(sub: queue.Queue, timeout: float = 0.5) -> tuple[bool, Any]:
    try:
        return True, sub.get(timeout=timeout)
    except queue.Empty:
        return False, None


def create_sse_response(
    request: Request,
    event_bus: Optional[EventBus],
    *,
    initial_event: Optional[str] = None,
    initial_data_fn: Optional[Callable[[], Any]] = None,
    allowed_events: Optional[Iterable[str]] = None,
    register_sub: Optional[Callable[[queue.Queue], None]] = None,
    unregister_sub: Optional[Callable[[queue.Queue], None]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    keepalive_sec: float = 15.0,
) -> Response:
    """Return a FastAPI StreamingResponse (or HEAD headers-only Response) for `/api/events`."""
    headers = {
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    if extra_headers:
        headers.update(extra_headers)

    if event_bus is None:
        return Response(
            content=json.dumps({"error": "SSE unavailable"}, ensure_ascii=False),
            status_code=404,
            media_type="application/json; charset=utf-8",
        )

    if request.method.upper() == "HEAD":
        return Response(status_code=200, headers=headers)

    allowed_set = set(allowed_events) if allowed_events is not None else None

    async def _event_stream():
        sub = event_bus.subscribe()
        if register_sub is not None:
            register_sub(sub)
        last_sent = time.monotonic()
        try:
            if initial_event and initial_data_fn is not None:
                snap = json.dumps(initial_data_fn(), ensure_ascii=False)
                yield f"event: {initial_event}\ndata: {snap}\n\n".encode("utf-8")
                last_sent = time.monotonic()

            while True:
                if await request.is_disconnected():
                    break
                got, evt = await anyio.to_thread.run_sync(_poll_queue, sub, 0.35)
                if not got:
                    if time.monotonic() - last_sent >= keepalive_sec:
                        yield b": keepalive\n\n"
                        last_sent = time.monotonic()
                    continue
                if evt is None:
                    break
                etype = str(evt.get("type", "message"))
                if allowed_set is not None and etype not in allowed_set:
                    continue
                edata = json.dumps(evt.get("data", {}), ensure_ascii=False)
                yield f"event: {etype}\ndata: {edata}\n\n".encode("utf-8")
                last_sent = time.monotonic()
        except Exception:
            pass
        finally:
            if unregister_sub is not None:
                unregister_sub(sub)
            event_bus.unsubscribe(sub)

    return StreamingResponse(
        _event_stream(),
        status_code=200,
        media_type="text/event-stream; charset=utf-8",
        headers=headers,
    )
