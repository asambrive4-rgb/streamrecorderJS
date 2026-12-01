# -*- coding: utf-8 -*-
"""FastAPI application factory for the LAN/Mobile Media Streaming Server."""

from __future__ import annotations

import email.utils
import math
import queue
import re
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ..config import AVATAR_CACHE_DIR, PROJECT_ROOT, ConfigStore
from ..events import EventBus
from ..media_common import MEDIA_WEB_DIR, STREAM_CHUNK_SIZE
from ..media_library import MediaLibraryProvider, _parse_range_header
from ..watchlist_service import WatchlistService
from .routers.watchlist import create_watchlist_router
from .schemas import (
    MediaDeleteRequest,
    MediaDeleteResponse,
    MediaLibraryResponse,
    MediaPingResponse,
    MediaPrefsRequest,
    MediaPrefsResponse,
    MediaProgressRequest,
    MediaProgressResponse,
)
from .sse import create_sse_response
from .static_files import PathTraversalAndHeadersMiddleware, serve_static_path

DIST_MEDIA_DIR = PROJECT_ROOT / "frontend" / "dist" / "media"


def resolve_media_static_root(explicit: Optional[Path] = None) -> Path:
    if explicit is not None and Path(explicit) != MEDIA_WEB_DIR:
        return Path(explicit)
    if (DIST_MEDIA_DIR / "index.html").is_file():
        return DIST_MEDIA_DIR
    return Path(explicit) if explicit is not None else MEDIA_WEB_DIR


def _read_chunk(fp: Any, size: int) -> bytes:
    return fp.read(size)


def create_media_fastapi_app(
    provider: MediaLibraryProvider,
    *,
    web_dir: Path = MEDIA_WEB_DIR,
    event_bus: Optional[EventBus] = None,
    watchlist_service: Optional[WatchlistService] = None,
    register_sse: Optional[Callable[[queue.Queue], None]] = None,
    unregister_sse: Optional[Callable[[queue.Queue], None]] = None,
    config_store: Optional[ConfigStore] = None,
) -> FastAPI:
    cfg_store = config_store or provider._config
    app = FastAPI(
        title="streamrecorderJS Media Server API",
        version="2.0.0",
        docs_url=None,
        redoc_url=None,
    )

    @app.exception_handler(RequestValidationError)
    async def _validation_exc_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": str(exc)})

    @app.exception_handler(HTTPException)
    async def _http_exc_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request error"
        return JSONResponse(status_code=exc.status_code, content={"error": detail})

    @app.get("/api/events")
    def sse_events(request: Request) -> Response:
        return create_sse_response(
            request,
            event_bus,
            initial_event="watchlist_snapshot" if watchlist_service is not None else None,
            initial_data_fn=watchlist_service.get_state if watchlist_service is not None else None,
            allowed_events=("watchlist_update", "library_changed"),
            register_sub=register_sse,
            unregister_sub=unregister_sse,
            extra_headers={"Access-Control-Allow-Origin": "*"},
        )

    @app.get("/api/ping", response_model=MediaPingResponse)
    def ping() -> JSONResponse:
        return JSONResponse(status_code=200, content={"ok": True, "app": "streamrecorderJS-media"})

    @app.get("/api/library", response_model=MediaLibraryResponse)
    def get_library() -> JSONResponse:
        return JSONResponse(status_code=200, content=provider.scan())

    app.add_api_route("/api/events", sse_events, methods=["HEAD"], include_in_schema=False)
    app.add_api_route("/api/ping", ping, methods=["HEAD"], include_in_schema=False)
    app.add_api_route("/api/library", get_library, methods=["HEAD"], include_in_schema=False)

    if watchlist_service is not None:
        app.include_router(
            create_watchlist_router(
                lambda: watchlist_service,
                lambda: cfg_store,
                get_media_provider=lambda: provider,
                support_head=True,
            )
        )
    else:
        @app.post("/api/watchlist/resolve-media")
        def resolve_media_only(payload: Dict[str, Any]) -> JSONResponse:
            return JSONResponse(status_code=200, content=provider.resolve_local_media_item(str(payload.get("path") or "")))

    @app.get("/api/stream/{rel_path:path}")
    async def stream_video(request: Request, rel_path: str) -> Response:
        resolved = provider.resolve_video_path(rel_path)
        if not resolved:
            return JSONResponse(status_code=404, content={"error": "Video not found"})
        _, abs_path = resolved
        try:
            st = abs_path.stat()
        except OSError:
            return JSONResponse(status_code=404, content={"error": "File unavailable"})

        file_size = st.st_size
        etag = f'"{st.st_mtime_ns:x}-{file_size:x}"'
        last_mod = email.utils.formatdate(st.st_mtime, usegmt=True)
        mime = {
            ".mp4": "video/mp4",
            ".m4v": "video/mp4",
            ".webm": "video/webm",
            ".mov": "video/quicktime",
        }.get(abs_path.suffix.lower(), "application/octet-stream")

        range_hdr = request.headers.get("range")
        if_range = (request.headers.get("if-range") or "").strip()
        use_range = bool(range_hdr)
        if use_range and if_range:
            if if_range.startswith('"') or if_range.startswith('W/"'):
                use_range = if_range == etag
            else:
                use_range = if_range == last_mod

        if use_range and range_hdr:
            rng = _parse_range_header(range_hdr, file_size)
            if rng is None:
                return Response(
                    status_code=416,
                    headers={
                        "Accept-Ranges": "bytes",
                        "Content-Range": f"bytes */{file_size}",
                        "Content-Length": "0",
                    },
                )
            start, end = rng
            content_length = end - start + 1
            status_code = 206
            headers = {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
            }
        else:
            start, end = 0, file_size - 1
            content_length = file_size
            status_code = 200
            headers = {}

        headers.update(
            {
                "Content-Type": mime,
                "Accept-Ranges": "bytes",
                "Content-Length": str(content_length),
                "ETag": etag,
                "Last-Modified": last_mod,
                "Cache-Control": "private, no-cache, no-transform",
            }
        )

        if request.method.upper() == "HEAD":
            return Response(status_code=status_code, media_type=mime, headers=headers)

        async def _stream_range():
            remaining = content_length
            with open(abs_path, "rb") as fp:
                fp.seek(start)
                while remaining > 0:
                    chunk = await anyio.to_thread.run_sync(
                        _read_chunk, fp, min(STREAM_CHUNK_SIZE, remaining)
                    )
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(
            _stream_range(),
            status_code=status_code,
            media_type=mime,
            headers=headers,
        )

    @app.get("/api/preview/{rel_path:path}")
    def preview_frame(request: Request, rel_path: str, t: str = "0") -> Response:
        resolved = provider.resolve_video_path(rel_path)
        if not resolved:
            return JSONResponse(status_code=404, content={"error": "Not found"})
        rel, abs_path = resolved
        try:
            st = abs_path.stat()
            t_sec = float(t or 0.0)
        except (OSError, ValueError):
            return JSONResponse(status_code=400, content={"error": "Invalid preview request"})
        jpg = provider.meta_cache.get_preview_frame(rel, abs_path, st.st_size, st.st_mtime_ns, t_sec)
        if not jpg:
            return JSONResponse(status_code=404, content={"error": "Preview unavailable"})
        headers = {
            "Cache-Control": "public, max-age=3600",
            "Content-Length": str(len(jpg)),
        }
        if request.method.upper() == "HEAD":
            return Response(status_code=200, media_type="image/jpeg", headers=headers)
        return Response(content=jpg, status_code=200, media_type="image/jpeg", headers=headers)

    @app.get("/api/thumb/{rel_path:path}")
    def thumb_image(request: Request, rel_path: str) -> Response:
        resolved = provider.resolve_video_path(rel_path)
        if not resolved:
            return JSONResponse(status_code=404, content={"error": "Not found"})
        rel, abs_path = resolved
        try:
            st = abs_path.stat()
        except OSError:
            return JSONResponse(status_code=404, content={"error": "Stat failed"})
        thumb = provider.meta_cache.get_or_create_thumbnail(rel, abs_path, st.st_size, st.st_mtime_ns)
        if not thumb or not thumb.is_file():
            return JSONResponse(status_code=404, content={"error": "No thumb"})
        data = thumb.read_bytes()
        headers = {
            "Cache-Control": "public, max-age=604800, immutable",
            "Content-Length": str(len(data)),
        }
        if request.method.upper() == "HEAD":
            return Response(status_code=200, media_type="image/jpeg", headers=headers)
        return Response(content=data, status_code=200, media_type="image/jpeg", headers=headers)

    @app.get("/api/avatar/{sid}")
    def avatar_image(request: Request, sid: str) -> Response:
        clean_sid = re.sub(r"[^a-zA-Z0-9_\-]", "", sid.strip().lower())
        av = AVATAR_CACHE_DIR / f"{clean_sid}.png"
        if not clean_sid or not av.is_file():
            return JSONResponse(status_code=404, content={"error": "Avatar not found"})
        data = av.read_bytes()
        headers = {
            "Cache-Control": "public, max-age=86400",
            "Content-Length": str(len(data)),
        }
        if request.method.upper() == "HEAD":
            return Response(status_code=200, media_type="image/png", headers=headers)
        return Response(content=data, status_code=200, media_type="image/png", headers=headers)

    app.add_api_route("/api/stream/{rel_path:path}", stream_video, methods=["HEAD"], include_in_schema=False)
    app.add_api_route("/api/preview/{rel_path:path}", preview_frame, methods=["HEAD"], include_in_schema=False)
    app.add_api_route("/api/thumb/{rel_path:path}", thumb_image, methods=["HEAD"], include_in_schema=False)
    app.add_api_route("/api/avatar/{sid}", avatar_image, methods=["HEAD"], include_in_schema=False)

    @app.post("/api/progress", response_model=MediaProgressResponse)
    def save_progress(payload: MediaProgressRequest) -> JSONResponse:
        vid = (payload.id or "").strip()
        if not vid:
            return JSONResponse(status_code=400, content={"error": "Missing id"})
        try:
            pos = float(0.0 if payload.position is None else payload.position)
            dur = float(payload.duration) if payload.duration is not None else None
        except (TypeError, ValueError):
            return JSONResponse(status_code=400, content={"error": "Invalid position or duration"})
        if not math.isfinite(pos) or (dur is not None and not math.isfinite(dur)):
            return JSONResponse(status_code=400, content={"error": "Invalid position or duration"})
        upd = provider.progress.update_progress(vid, pos, dur)
        return JSONResponse(status_code=200, content={"ok": True, "progress": upd})

    @app.post("/api/prefs", response_model=MediaPrefsResponse)
    def save_prefs(payload: MediaPrefsRequest) -> JSONResponse:
        prefs = provider.progress.update_prefs(payload.model_dump(exclude_none=True))
        return JSONResponse(status_code=200, content={"ok": True, "prefs": prefs})

    @app.post("/api/delete", response_model=MediaDeleteResponse)
    def delete_video(payload: MediaDeleteRequest) -> JSONResponse:
        ok, info = provider.delete_video(payload.id)
        if not ok:
            return JSONResponse(status_code=400, content={"error": info})
        return JSONResponse(status_code=200, content={"ok": True, "deleted": info})

    @app.api_route("/api/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "DELETE"], include_in_schema=False)
    def unknown_api(rest: str) -> JSONResponse:
        _ = rest
        return JSONResponse(status_code=404, content={"error": "Unknown API endpoint"})

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_index(request: Request) -> Response:
        root = resolve_media_static_root(web_dir)
        return serve_static_path(
            root,
            "index.html",
            cache_control="no-store",
            head_only=request.method.upper() == "HEAD",
        )

    @app.api_route("/{rel_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_static(request: Request, rel_path: str) -> Response:
        root = resolve_media_static_root(web_dir)
        cache_ctrl = "public, max-age=31536000, immutable" if rel_path.startswith("assets/") else "no-store"
        return serve_static_path(
            root,
            rel_path,
            cache_control=cache_ctrl,
            head_only=request.method.upper() == "HEAD",
        )

    app.add_middleware(
        PathTraversalAndHeadersMiddleware,
        default_api_headers={
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": "*",
        },
    )
    return app
