# -*- coding: utf-8 -*-
"""FastAPI application factory for the Main Unified Recorder & VOD Dashboard Server."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from ..config import PROJECT_ROOT, WEBAPP_DIR
from .routers.library import create_library_router
from .routers.live import create_live_router
from .routers.patreon import create_patreon_router
from .routers.system import create_system_router
from .routers.vod import create_vod_router
from .routers.watchlist import create_watchlist_router
from .static_files import PathTraversalAndHeadersMiddleware, serve_static_path

if TYPE_CHECKING:
    from ..server import UnifiedAppContext

DIST_WEBAPP_DIR = PROJECT_ROOT / "frontend" / "dist" / "webapp"


def resolve_webapp_static_root(explicit: Optional[Path] = None) -> Path:
    if explicit is not None:
        return Path(explicit)
    if (DIST_WEBAPP_DIR / "index.html").is_file():
        return DIST_WEBAPP_DIR
    return WEBAPP_DIR


def create_main_fastapi_app(
    ctx: "UnifiedAppContext",
    *,
    static_dir: Optional[Path] = None,
) -> FastAPI:
    app = FastAPI(
        title="streamrecorderJS Unified API",
        version="2.0.0",
        docs_url=None,
        redoc_url=None,
    )

    @app.exception_handler(RequestValidationError)
    async def _validation_exc_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": f"요청 형식 오류: {exc}"})

    @app.exception_handler(HTTPException)
    async def _http_exc_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "요청 처리 오류"
        return JSONResponse(status_code=exc.status_code, content={"error": detail})

    app.include_router(create_system_router(ctx))
    app.include_router(create_live_router(ctx))
    app.include_router(create_vod_router(ctx))
    app.include_router(create_patreon_router(ctx))
    app.include_router(create_library_router(ctx))
    app.include_router(
        create_watchlist_router(
            lambda: ctx.watchlist,
            lambda: ctx.config,
            get_converter=lambda: ctx.converter,
            support_head=False,
        )
    )

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
    def unknown_api(rest: str) -> JSONResponse:
        _ = rest
        return JSONResponse(status_code=404, content={"error": "알 수 없는 API 경로입니다."})

    @app.get("/", include_in_schema=False)
    def serve_index() -> Response:
        root = resolve_webapp_static_root(static_dir)
        return serve_static_path(root, "index.html", cache_control="no-cache")

    @app.get("/{rel_path:path}", include_in_schema=False)
    def serve_static(rel_path: str) -> Response:
        root = resolve_webapp_static_root(static_dir)
        cache_ctrl = "public, max-age=31536000, immutable" if rel_path.startswith("assets/") else "no-cache"
        return serve_static_path(root, rel_path, cache_control=cache_ctrl, spa_fallback=False)

    app.add_middleware(
        PathTraversalAndHeadersMiddleware,
        default_api_headers={"Cache-Control": "no-store"},
    )
    return app
