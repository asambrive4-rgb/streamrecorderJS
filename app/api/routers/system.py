# -*- coding: utf-8 -*-
"""System health, SSE, settings, media-server lifecycle, and shutdown/restart routes."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response

from ...config import (
    CREATE_NO_WINDOW,
    PROJECT_ROOT,
    find_ffmpeg_exe,
    find_streamlink_exe,
    get_disk_space_info,
)
from ..schemas import (
    BrowseFolderResponse,
    BrowsePatreonFolderResponse,
    HealthResponse,
    MediaServerAutostartRequest,
    MediaServerStartRequest,
    MediaServerStatus,
    RestartRequest,
    RestartResponse,
    SettingsUpdateRequest,
    SettingsUpdateResponse,
    ShutdownRequest,
    ShutdownResponse,
    UnifiedStateSnapshot,
)
from ..sse import create_sse_response

if TYPE_CHECKING:
    from ...server import UnifiedAppContext


def _pick_folder_dialog(initial_dir: str) -> Optional[str]:
    """Run folder picker in an isolated subprocess to avoid Tk thread-affinity crashes."""
    start_dir = initial_dir if Path(initial_dir).exists() else str(PROJECT_ROOT)
    script = (
        "import sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "root.attributes('-topmost', True)\n"
        "selected = filedialog.askdirectory(title='녹화 · VOD 기본 저장 폴더 선택', initialdir=sys.argv[1])\n"
        "root.destroy()\n"
        "if selected:\n"
        "    sys.stdout.write(selected)\n"
    )
    try:
        res = subprocess.run(
            [sys.executable, "-c", script, start_dir],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
        chosen = (res.stdout or "").strip()
        return chosen or None
    except Exception:
        return None


def create_system_router(ctx: "UnifiedAppContext") -> APIRouter:
    router = APIRouter(tags=["system"])

    @router.get("/api/events")
    def sse_events(request: Request) -> Response:
        return create_sse_response(
            request,
            ctx.events,
            initial_event="snapshot",
            initial_data_fn=ctx.build_snapshot,
        )

    @router.get("/api/health", response_model=HealthResponse)
    def health() -> JSONResponse:
        summary = ctx.get_active_work_summary()
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "app": "streamrecorderJS-unified",
                "ffmpeg_ready": bool(find_ffmpeg_exe()),
                "streamlink_ready": bool(find_streamlink_exe()),
                **summary,
            },
        )

    @router.get("/api/state", response_model=UnifiedStateSnapshot)
    def get_state() -> JSONResponse:
        return JSONResponse(status_code=200, content=ctx.build_snapshot())

    @router.get("/api/media-server", response_model=MediaServerStatus)
    def get_media_server_status() -> JSONResponse:
        return JSONResponse(status_code=200, content=ctx.media.get_status())

    @router.post("/api/settings", response_model=SettingsUpdateResponse)
    def update_settings(payload: SettingsUpdateRequest) -> JSONResponse:
        body = payload.model_dump(exclude_none=True)
        try:
            updated = ctx.config.update(body)
            ctx.vod.notify_settings_changed()
            disk_info = get_disk_space_info(ctx.config.get_output_dir())
            patreon_disk_info = get_disk_space_info(ctx.config.get_patreon_output_dir())
            result = {
                "config": updated,
                "disk": disk_info,
                "patreon_disk": patreon_disk_info,
            }
            ctx.events.emit("settings_update", result)
            if "watchlist_auto_add_on_paste" in body:
                ctx.events.emit("watchlist_update", ctx.watchlist.get_state())
            return JSONResponse(status_code=200, content=result)
        except Exception as exc:
            return JSONResponse(status_code=400, content={"error": f"설정 저장 실패: {exc}"})

    @router.post("/api/settings/browse-patreon-folder", response_model=BrowsePatreonFolderResponse)
    def browse_patreon_folder() -> JSONResponse:
        current = str(ctx.config.get_patreon_output_dir())
        chosen = _pick_folder_dialog(current)
        if chosen:
            updated = ctx.config.update({"patreon_output_dir": chosen})
            disk_info = get_disk_space_info(ctx.config.get_output_dir())
            patreon_disk_info = get_disk_space_info(ctx.config.get_patreon_output_dir())
            ctx.events.emit(
                "settings_update",
                {
                    "config": updated,
                    "disk": disk_info,
                    "patreon_disk": patreon_disk_info,
                },
            )
            return JSONResponse(
                status_code=200,
                content={
                    "selected": True,
                    "patreon_output_dir": updated["patreon_output_dir"],
                    "patreon_disk": patreon_disk_info,
                },
            )
        return JSONResponse(status_code=200, content={"selected": False, "patreon_output_dir": current})

    @router.post("/api/settings/browse-folder", response_model=BrowseFolderResponse)
    def browse_folder() -> JSONResponse:
        current = str(ctx.config.get_output_dir())
        chosen = _pick_folder_dialog(current)
        if chosen:
            updated = ctx.config.update({"output_dir": chosen})
            disk_info = get_disk_space_info(ctx.config.get_output_dir())
            ctx.events.emit(
                "settings_update",
                {"config": updated, "disk": disk_info},
            )
            return JSONResponse(
                status_code=200,
                content={
                    "selected": True,
                    "output_dir": updated["output_dir"],
                    "disk": disk_info,
                },
            )
        return JSONResponse(status_code=200, content={"selected": False, "output_dir": current})

    @router.post("/api/media-server/start", response_model=MediaServerStatus)
    def start_media_server(
        payload: MediaServerStartRequest = Body(default_factory=MediaServerStartRequest),
    ) -> JSONResponse:
        try:
            st = ctx.media.start(port=int(payload.port)) if payload.port else ctx.media.start()
            return JSONResponse(status_code=200, content=st)
        except Exception as exc:
            return JSONResponse(status_code=500, content={"error": f"영상 스트리밍 서버 시작 실패: {exc}"})

    @router.post("/api/media-server/stop", response_model=MediaServerStatus)
    def stop_media_server() -> JSONResponse:
        return JSONResponse(status_code=200, content=ctx.media.stop())

    @router.post("/api/media-server/autostart", response_model=MediaServerStatus)
    def set_media_server_autostart(payload: MediaServerAutostartRequest) -> JSONResponse:
        ctx.config.update({"media_server_autostart": bool(payload.enabled)})
        st = ctx.media.get_status()
        ctx.events.emit("media_server_update", st)
        return JSONResponse(status_code=200, content=st)

    @router.post("/api/system/shutdown", response_model=ShutdownResponse)
    def system_shutdown(
        payload: ShutdownRequest = Body(default_factory=ShutdownRequest),
    ) -> JSONResponse:
        summary = ctx.get_active_work_summary()
        has_other_work = (
            summary["vod_active_count"] > 0
            or summary["patreon_active_count"] > 0
            or summary["is_converting"]
        )
        blocked = has_other_work if payload.auto_stop_recordings else summary["has_active_work"]
        if blocked and not payload.force:
            return JSONResponse(
                status_code=409,
                content={
                    "error": "진행 중인 녹화, VOD/Patreon 다운로드 또는 MP4 변환 작업이 있습니다.",
                    "active": summary,
                },
            )
        stopped_cnt = summary["recording_count"]
        msg = (
            f"라이브 녹화 {stopped_cnt}건을 안전 중지·저장하고 통합 서버를 종료합니다."
            if stopped_cnt > 0
            else "통합 서버를 안전하게 종료합니다."
        )
        ctx.trigger_shutdown()
        return JSONResponse(
            status_code=200,
            content={"ok": True, "message": msg, "stopped_recordings": stopped_cnt},
        )

    @router.post("/api/system/restart", response_model=RestartResponse)
    def system_restart(
        payload: RestartRequest = Body(default_factory=RestartRequest),
    ) -> JSONResponse:
        summary = ctx.get_active_work_summary()
        has_other_work = (
            summary["vod_active_count"] > 0
            or summary["patreon_active_count"] > 0
            or summary["is_converting"]
        )
        blocked = has_other_work if payload.auto_stop_recordings else summary["has_active_work"]
        if blocked and not payload.force:
            return JSONResponse(
                status_code=409,
                content={
                    "error": "진행 중인 녹화, VOD/Patreon 다운로드 또는 MP4 변환 작업이 있습니다.",
                    "active": summary,
                },
            )
        active_ids = ctx.recorder.list_active_streamer_ids() if payload.resume_recordings else []
        stopped_cnt = summary["recording_count"]
        msg = (
            f"라이브 녹화 {stopped_cnt}건을 안전 중지·저장 후 재시작합니다."
            if stopped_cnt > 0
            else "통합 서버를 안전하게 재시작합니다."
        )
        ctx.trigger_restart(resume_streamers=active_ids)
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "message": msg,
                "stopped_recordings": stopped_cnt,
                "resume_streamers": active_ids,
            },
        )

    return router
