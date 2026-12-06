# -*- coding: utf-8 -*-
"""Patreon downloader & authentication FastAPI routes."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse

from ...config import open_in_windows_explorer
from ..schemas import (
    OkResponse,
    OpenFolderResponse,
    PatreonAuthResponse,
    PatreonClearFinishedResponse,
    PatreonCookieRequest,
    PatreonDirectEnqueueRequest,
    PatreonEnqueueRequest,
    PatreonJobResponse,
    PatreonOpenCreatorFolderRequest,
)

if TYPE_CHECKING:
    from ...server import UnifiedAppContext


def create_patreon_router(ctx: "UnifiedAppContext") -> APIRouter:
    router = APIRouter(tags=["patreon"])

    @router.post("/api/patreon/auth/login", response_model=PatreonAuthResponse)
    def patreon_auth_login() -> JSONResponse:
        try:
            st = ctx.patreon.start_browser_login()
            return JSONResponse(status_code=200, content={"auth": st})
        except (ValueError, RuntimeError) as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/patreon/auth/cancel-login", response_model=PatreonAuthResponse)
    def patreon_auth_cancel_login() -> JSONResponse:
        return JSONResponse(status_code=200, content={"auth": ctx.patreon.cancel_browser_login()})

    @router.post("/api/patreon/auth/verify", response_model=PatreonAuthResponse)
    def patreon_auth_verify() -> JSONResponse:
        return JSONResponse(status_code=200, content={"auth": ctx.patreon.verify_auth()})

    @router.post("/api/patreon/auth/cookie", response_model=PatreonAuthResponse)
    def patreon_auth_cookie(payload: PatreonCookieRequest) -> JSONResponse:
        try:
            st = ctx.patreon.set_manual_cookie(payload.cookie)
            return JSONResponse(status_code=200, content={"auth": st})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/patreon/auth/logout", response_model=PatreonAuthResponse)
    def patreon_auth_logout() -> JSONResponse:
        return JSONResponse(status_code=200, content={"auth": ctx.patreon.logout()})

    @router.post("/api/patreon/downloads", status_code=201)
    def enqueue_patreon_downloads(payload: PatreonEnqueueRequest) -> JSONResponse:
        try:
            res = ctx.patreon.enqueue_urls(
                payload.text,
                skip_duplicates=payload.skip_duplicates,
                include_embeds=payload.include_embeds,
            )
            return JSONResponse(status_code=201, content=res)
        except (ValueError, RuntimeError) as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/patreon/downloads/direct", status_code=201)
    def enqueue_direct_patreon_download(payload: PatreonDirectEnqueueRequest) -> JSONResponse:
        try:
            res = ctx.patreon.enqueue_direct_stream(
                payload.url,
                referer=payload.referer,
                title=payload.title,
                creator_name=payload.creator_name,
                page_url=payload.page_url,
                skip_duplicates=payload.skip_duplicates,
            )
            return JSONResponse(status_code=201, content=res)
        except (ValueError, RuntimeError) as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/patreon/downloads/clear-finished", response_model=PatreonClearFinishedResponse)
    def clear_finished_patreon_downloads() -> JSONResponse:
        removed = ctx.patreon.clear_finished_jobs()
        return JSONResponse(status_code=200, content={"removed": removed})

    @router.post("/api/patreon/creators/open-folder", response_model=OpenFolderResponse)
    def open_patreon_creator_folder(
        payload: PatreonOpenCreatorFolderRequest = Body(default_factory=PatreonOpenCreatorFolderRequest),
    ) -> JSONResponse:
        folder = payload.folder.strip()
        target = Path(folder) if folder else ctx.config.get_patreon_output_dir()
        ok, info = open_in_windows_explorer(target, select_file=False)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "path": info})

    @router.post("/api/patreon/downloads/{job_id}/cancel", response_model=PatreonJobResponse)
    def cancel_patreon_download(job_id: str) -> JSONResponse:
        job = ctx.patreon.cancel_job(job_id)
        if not job:
            return JSONResponse(status_code=404, content={"error": "작업을 찾을 수 없습니다."})
        return JSONResponse(status_code=200, content={"job": job.to_dict()})

    @router.post("/api/patreon/downloads/{job_id}/retry", response_model=PatreonJobResponse)
    def retry_patreon_download(job_id: str) -> JSONResponse:
        try:
            job = ctx.patreon.retry_job(job_id)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        if not job:
            return JSONResponse(status_code=404, content={"error": "작업을 찾을 수 없습니다."})
        return JSONResponse(status_code=200, content={"job": job.to_dict()})

    @router.post("/api/patreon/downloads/{job_id}/open-folder", response_model=OpenFolderResponse)
    def open_patreon_download_folder(job_id: str) -> JSONResponse:
        job = ctx.patreon.get_job(job_id)
        if job and job.output_path and Path(job.output_path).exists():
            ok, info = open_in_windows_explorer(job.output_path, select_file=True)
        elif job and job.output_dir and Path(job.output_dir).exists():
            ok, info = open_in_windows_explorer(job.output_dir, select_file=False)
        else:
            ok, info = open_in_windows_explorer(ctx.config.get_patreon_output_dir(), select_file=False)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "path": info})

    @router.delete("/api/patreon/downloads/{job_id}", response_model=OkResponse)
    def remove_patreon_download(job_id: str) -> JSONResponse:
        ok = ctx.patreon.remove_job(job_id)
        if not ok:
            return JSONResponse(status_code=400, content={"error": "진행 중인 작업은 취소 후 삭제할 수 있습니다."})
        return JSONResponse(status_code=200, content={"ok": True})

    return router
