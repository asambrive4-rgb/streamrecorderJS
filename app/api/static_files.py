# -*- coding: utf-8 -*-
"""Safe static file serving, ASGI path-traversal guard, and response header middleware."""

from __future__ import annotations

import json
import mimetypes
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi.responses import JSONResponse, Response

_MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def guess_static_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _MIME_MAP:
        return _MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def serve_static_path(
    base_dir: Path,
    rel_path: str,
    *,
    cache_control: str = "no-cache",
    head_only: bool = False,
    spa_fallback: bool = False,
) -> Response:
    """Safely serve a static file under `base_dir`, blocking directory traversal."""
    clean = (rel_path or "").lstrip("/") or "index.html"
    norm_slashes = clean.replace("\\", "/")
    if ".." in [seg for seg in norm_slashes.split("/") if seg]:
        return JSONResponse(status_code=403, content={"error": "접근할 수 없는 경로입니다."})

    root = Path(base_dir).resolve()
    target = (root / clean).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return JSONResponse(status_code=403, content={"error": "접근할 수 없는 경로입니다."})

    if not target.is_file():
        if spa_fallback and "." not in Path(clean).name:
            index_target = root / "index.html"
            if index_target.is_file():
                target = index_target
            else:
                return JSONResponse(status_code=404, content={"error": "파일을 찾을 수 없습니다."})
        else:
            return JSONResponse(status_code=404, content={"error": "파일을 찾을 수 없습니다."})

    data = target.read_bytes()
    ctype = guess_static_mime(target)
    headers = {
        "Cache-Control": cache_control,
        "Content-Length": str(len(data)),
    }
    if head_only:
        return Response(status_code=200, media_type=ctype, headers=headers)
    return Response(content=data, status_code=200, media_type=ctype, headers=headers)


class PathTraversalAndHeadersMiddleware:
    """Raw ASGI middleware enforcing traversal rejection before URL normalization and default API headers."""

    def __init__(
        self,
        app: Any,
        *,
        default_api_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.app = app
        self.default_api_headers = default_api_headers or {}

    async def __call__(self, scope: Dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        raw_bytes = scope.get("raw_path") or b""
        raw_str = raw_bytes.decode("latin-1", errors="ignore") if raw_bytes else str(scope.get("path") or "")
        decoded = urllib.parse.unquote(raw_str).replace("\\", "/")
        segments = [seg for seg in decoded.split("/") if seg]
        if ".." in segments or ".." in [seg for seg in raw_str.replace("\\", "/").split("/") if seg]:
            is_api = decoded.startswith("/api/") or raw_str.startswith("/api/")
            status = 404 if is_api else 403
            msg = "Not found" if is_api else "접근할 수 없는 경로입니다."
            body = json.dumps({"error": msg}, ensure_ascii=False).encode("utf-8")
            resp_headers = [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
            ]
            for hk, hv in self.default_api_headers.items():
                resp_headers.append((hk.lower().encode("ascii"), hv.encode("latin-1")))
            await send({"type": "http.response.start", "status": status, "headers": resp_headers})
            await send({"type": "http.response.body", "body": body})
            return

        path = str(scope.get("path") or "")
        if not path.startswith("/api/") or not self.default_api_headers:
            await self.app(scope, receive, send)
            return

        async def _send_wrapper(message: Dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                existing_keys = {k.lower() for k, _ in headers}
                for hk, hv in self.default_api_headers.items():
                    key_b = hk.lower().encode("ascii")
                    if key_b not in existing_keys:
                        headers.append((key_b, hv.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send_wrapper)
