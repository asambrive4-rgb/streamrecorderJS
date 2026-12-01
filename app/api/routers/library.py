# -*- coding: utf-8 -*-
"""Library, MP4 converter, thumbnail, and OS file explorer FastAPI routes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Body, Query
from fastapi.responses import JSONResponse, Response

from ...config import get_disk_space_info, open_in_windows_explorer, open_with_default_app, resolve_streamer_save_dir
from ..schemas import (
    ConvertRequest,
    ConvertResponse,
    DeleteLibraryFileResponse,
    FileOpenExternalRequest,
    FileOpenFolderRequest,
    MainLibraryResponse,
    OkResponse,
    OpenFolderResponse,
)

if TYPE_CHECKING:
    from ...server import UnifiedAppContext


def create_library_router(ctx: "UnifiedAppContext") -> APIRouter:
    router = APIRouter(tags=["library"])

    @router.get("/api/library", response_model=MainLibraryResponse)
    def get_library() -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content={
                "library": ctx.converter.scan_library(),
                "converter": ctx.converter.get_status(),
                "disk": get_disk_space_info(ctx.config.get_output_dir()),
            },
        )

    @router.get("/api/library/thumb")
    def get_library_thumb(p: str = Query(default="")) -> Response:
        thumb = ctx.converter.get_thumbnail(p)
        if not thumb:
            return JSONResponse(status_code=404, content={"error": "썸네일을 만들 수 없습니다."})
        return Response(
            content=thumb.read_bytes(),
            status_code=200,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @router.post("/api/convert", response_model=ConvertResponse)
    def enqueue_convert(payload: ConvertRequest) -> JSONResponse:
        try:
            if payload.mode == "all":
                added, msg = ctx.converter.enqueue_all_unconverted(payload.streamer_id)
            else:
                added, msg = ctx.converter.enqueue_by_rel_paths(
                    [str(x) for x in payload.rel_paths],
                    force_overwrite=bool(payload.force_overwrite),
                )
            return JSONResponse(status_code=200, content={"added": added, "message": msg})
        except (ValueError, RuntimeError) as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/convert/cancel", response_model=OkResponse)
    def cancel_convert() -> JSONResponse:
        ctx.converter.cancel()
        return JSONResponse(status_code=200, content={"ok": True})

    @router.post("/api/files/open-folder", response_model=OpenFolderResponse)
    def open_folder(payload: FileOpenFolderRequest = Body(default_factory=FileOpenFolderRequest)) -> JSONResponse:
        rel_path = payload.rel_path.strip()
        streamer_id = payload.streamer_id.strip().lower()
        if rel_path:
            resolved = ctx.converter.resolve_safe_path(rel_path)
            if not resolved:
                return JSONResponse(status_code=404, content={"error": "파일을 찾을 수 없습니다."})
            ok, info = open_in_windows_explorer(resolved, select_file=True)
        elif streamer_id and streamer_id != "all":
            folder = resolve_streamer_save_dir(
                str(ctx.config.get_output_dir()),
                streamer_id,
                use_subfolder=bool(ctx.config.get("use_streamer_subfolder", True)),
            )
            ok, info = open_in_windows_explorer(folder, select_file=False)
        else:
            ok, info = open_in_windows_explorer(ctx.config.get_output_dir(), select_file=False)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "path": info})

    @router.post("/api/files/open-external", response_model=OpenFolderResponse)
    def open_external(payload: FileOpenExternalRequest) -> JSONResponse:
        rel_path = payload.rel_path.strip()
        resolved = ctx.converter.resolve_safe_path(rel_path)
        if not resolved:
            return JSONResponse(status_code=404, content={"error": "파일을 찾을 수 없습니다."})
        ok, info = open_with_default_app(resolved)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "path": info})

    @router.delete("/api/library/file", response_model=DeleteLibraryFileResponse)
    def delete_library_file(p: str = Query(default="")) -> JSONResponse:
        ok, info = ctx.converter.delete_file(p)
        return JSONResponse(
            status_code=200 if ok else 400,
            content={"ok": ok, "message": info, "error": "" if ok else info},
        )

    return router
