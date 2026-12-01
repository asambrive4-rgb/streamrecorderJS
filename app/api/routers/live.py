# -*- coding: utf-8 -*-
"""Live streamers, recording control, logs, and avatar FastAPI routes."""

from __future__ import annotations

import threading
import urllib.parse
from typing import TYPE_CHECKING

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse, Response

from ..schemas import (
    OkResponse,
    RecordingSplitResponse,
    RecordingStartResponse,
    RecordingTargetRequest,
    SelectStreamerResponse,
    StreamerCreateRequest,
    StreamerResponse,
    StreamerSelectRequest,
    StreamerUpdateRequest,
)

if TYPE_CHECKING:
    from ...server import UnifiedAppContext


def create_live_router(ctx: "UnifiedAppContext") -> APIRouter:
    router = APIRouter(tags=["live"])

    @router.get("/api/avatar/{sid}")
    def get_avatar(sid: str) -> Response:
        clean_sid = urllib.parse.unquote(sid).strip()
        png = ctx.recorder.get_avatar_png(clean_sid)
        return Response(
            content=png,
            status_code=200,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @router.post("/api/streamers", response_model=StreamerResponse, status_code=201)
    def add_streamer(payload: StreamerCreateRequest) -> JSONResponse:
        try:
            profile = ctx.recorder.add_streamer(payload.id, payload.name, payload.color)
            return JSONResponse(status_code=201, content={"streamer": profile})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/streamers/select", response_model=SelectStreamerResponse)
    def select_streamer(payload: StreamerSelectRequest) -> JSONResponse:
        try:
            sid = ctx.recorder.select_streamer(payload.id)
            return JSONResponse(status_code=200, content={"selected_streamer_id": sid})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/streamers/refresh-live", response_model=OkResponse)
    def refresh_live_statuses() -> JSONResponse:
        threading.Thread(target=ctx.recorder.refresh_live_statuses, daemon=True).start()
        return JSONResponse(status_code=200, content={"ok": True})

    @router.put("/api/streamers/{sid}", response_model=StreamerResponse)
    def update_streamer(sid: str, payload: StreamerUpdateRequest) -> JSONResponse:
        try:
            updated = ctx.recorder.update_streamer(
                urllib.parse.unquote(sid),
                name=payload.name,
                color=payload.color,
            )
            return JSONResponse(status_code=200, content={"streamer": updated})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.delete("/api/streamers/{sid}", response_model=OkResponse)
    def delete_streamer(sid: str) -> JSONResponse:
        try:
            ctx.recorder.delete_streamer(urllib.parse.unquote(sid))
            return JSONResponse(status_code=200, content={"ok": True})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/recording/start", response_model=RecordingStartResponse)
    def start_recording(payload: RecordingTargetRequest = Body(default_factory=RecordingTargetRequest)) -> JSONResponse:
        try:
            status = ctx.recorder.start_recording(payload.streamer_id)
            return JSONResponse(status_code=200, content={"session": status})
        except (ValueError, RuntimeError) as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/recording/stop", response_model=OkResponse)
    def stop_recording(payload: RecordingTargetRequest = Body(default_factory=RecordingTargetRequest)) -> JSONResponse:
        ctx.recorder.stop_recording(payload.streamer_id)
        return JSONResponse(status_code=200, content={"ok": True})

    @router.post("/api/recording/split", response_model=RecordingSplitResponse)
    def split_recording(payload: RecordingTargetRequest = Body(default_factory=RecordingTargetRequest)) -> JSONResponse:
        sid = str(payload.streamer_id or ctx.recorder.get_selected_streamer_id())
        ok, msg = ctx.recorder.split_recording(sid)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "message": msg})

    @router.post("/api/logs/clear", response_model=OkResponse)
    def clear_logs() -> JSONResponse:
        ctx.recorder.clear_logs()
        return JSONResponse(status_code=200, content={"ok": True})

    return router
