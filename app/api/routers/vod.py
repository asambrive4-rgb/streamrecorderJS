# -*- coding: utf-8 -*-
"""SullyGnome VOD recovery FastAPI routes."""

from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ...config import open_in_windows_explorer, resolve_streamer_save_dir
from ..schemas import (
    OkResponse,
    OpenFolderResponse,
    VodAnalyzeRequest,
    VodClearFinishedResponse,
    VodDownloadEnqueueRequest,
    VodJobResponse,
)

if TYPE_CHECKING:
    from ...server import UnifiedAppContext


def create_vod_router(ctx: "UnifiedAppContext") -> APIRouter:
    router = APIRouter(tags=["vod"])

    @router.post("/api/vod/analyze")
    def analyze_vod(payload: VodAnalyzeRequest) -> JSONResponse:
        try:
            res = ctx.vod.analyze_links_async(payload.text, auto_enqueue=bool(payload.auto_enqueue))
            return JSONResponse(status_code=200, content=res)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/vod/cards/clear", response_model=OkResponse)
    def clear_vod_cards() -> JSONResponse:
        ctx.vod.clear_cards()
        return JSONResponse(status_code=200, content={"ok": True})

    @router.delete("/api/vod/cards/{key}")
    def remove_vod_card(key: str) -> JSONResponse:
        ok = ctx.vod.remove_card(urllib.parse.unquote(key))
        return JSONResponse(status_code=200 if ok else 404, content={"ok": ok})

    @router.post("/api/vod/downloads", response_model=VodJobResponse, status_code=201)
    def enqueue_vod_download(payload: VodDownloadEnqueueRequest) -> JSONResponse:
        try:
            job = ctx.vod.enqueue_download(payload.model_dump())
            return JSONResponse(status_code=201, content={"job": job.to_dict()})
        except (ValueError, RuntimeError) as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/vod/downloads/clear-finished", response_model=VodClearFinishedResponse)
    def clear_finished_vod_downloads() -> JSONResponse:
        removed = ctx.vod.clear_finished_jobs()
        return JSONResponse(status_code=200, content={"ok": True, "removed": removed})

    @router.post("/api/vod/downloads/{job_id}/cancel", response_model=VodJobResponse)
    def cancel_vod_download(job_id: str) -> JSONResponse:
        job = ctx.vod.cancel_job(job_id)
        if not job:
            return JSONResponse(status_code=404, content={"error": "작업을 찾을 수 없습니다."})
        return JSONResponse(status_code=200, content={"job": job.to_dict()})

    @router.post("/api/vod/downloads/{job_id}/retry", response_model=VodJobResponse)
    def retry_vod_download(job_id: str) -> JSONResponse:
        job = ctx.vod.retry_job(job_id)
        if not job:
            return JSONResponse(status_code=404, content={"error": "작업을 찾을 수 없습니다."})
        return JSONResponse(status_code=200, content={"job": job.to_dict()})

    @router.post("/api/vod/downloads/{job_id}/open-folder", response_model=OpenFolderResponse)
    def open_vod_download_folder(job_id: str) -> JSONResponse:
        job = ctx.vod.get_job(job_id)
        if job and job.output_path and Path(job.output_path).exists():
            ok, info = open_in_windows_explorer(job.output_path, select_file=True)
        else:
            sid = job.streamer_login if job else ""
            folder = resolve_streamer_save_dir(
                str(ctx.config.get_output_dir()),
                sid,
                use_subfolder=bool(ctx.config.get("use_streamer_subfolder", True)),
            )
            ok, info = open_in_windows_explorer(folder, select_file=False)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "path": info})

    @router.delete("/api/vod/downloads/{job_id}", response_model=OkResponse)
    def remove_vod_download(job_id: str) -> JSONResponse:
        ok = ctx.vod.remove_job(job_id)
        if not ok:
            return JSONResponse(status_code=400, content={"error": "진행 중인 작업은 취소 후 삭제할 수 있습니다."})
        return JSONResponse(status_code=200, content={"ok": True})

    return router
