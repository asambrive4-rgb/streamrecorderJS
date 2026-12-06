# -*- coding: utf-8 -*-
"""Shared FastAPI Watchlist router mounted on both Main and Media servers."""

from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from ...config import PROJECT_ROOT, ConfigStore, open_with_default_app
from ...watchlist_metadata import LOCAL_VIDEO_EXT_RE
from ...watchlist_service import WatchlistService
from ..schemas import (
    OpenFolderResponse,
    WatchlistFolderCreateRequest,
    WatchlistFolderUpdateRequest,
    WatchlistImportRequest,
    WatchlistItemCreateRequest,
    WatchlistItemReorderRequest,
    WatchlistItemRestoreRequest,
    WatchlistMetadataRequest,
    WatchlistOpenLocalRequest,
    WatchlistResolveMediaResponse,
    WatchlistStateResponse,
    WatchlistStreamerCreateRequest,
    WatchlistStreamerRenameRequest,
)

if TYPE_CHECKING:
    from ...converter_service import ConverterLibraryService
    from ...media_library import MediaLibraryProvider


def _strip_file_scheme_and_unquote(raw_path: str) -> str:
    cleaned = (raw_path or "").strip()
    if cleaned.lower().startswith("file:///"):
        cleaned = cleaned[8:]
    elif cleaned.lower().startswith("file://"):
        cleaned = cleaned[7:]
    return urllib.parse.unquote(cleaned).strip()


def _is_within_root(candidate: Path, root: Path) -> bool:
    try:
        candidate.relative_to(root)
        return True
    except ValueError:
        return False


def resolve_open_local_path(
    raw_path: str,
    config: ConfigStore,
    converter: Optional["ConverterLibraryService"] = None,
) -> Optional[Path]:
    """Safely resolve a Watchlist local file path for launching via the OS default player."""
    cleaned = _strip_file_scheme_and_unquote(raw_path)
    if not cleaned:
        return None

    out_root = config.get_output_dir().resolve()
    patreon_root = config.get_patreon_output_dir().resolve()
    project_root = PROJECT_ROOT.resolve()
    allowed_roots = (out_root, patreon_root, project_root)

    cand_input = Path(cleaned)
    if cand_input.is_absolute() or bool(cand_input.drive):
        cand = cand_input.resolve()
        if not cand.is_file():
            return None
        if any(_is_within_root(cand, base) for base in allowed_roots):
            return cand
        if LOCAL_VIDEO_EXT_RE.search(cand.name):
            return cand
        return None

    norm_slashes = cleaned.replace("\\", "/")
    if ".." in [seg for seg in norm_slashes.split("/") if seg]:
        return None

    if converter is not None:
        resolved = converter.resolve_safe_path(cleaned)
        if resolved and resolved.is_file():
            return resolved

    rel_clean = cleaned
    while (
        rel_clean.startswith("./")
        or rel_clean.startswith(".\\")
        or rel_clean.startswith("/")
        or rel_clean.startswith("\\")
    ):
        if rel_clean.startswith("./") or rel_clean.startswith(".\\"):
            rel_clean = rel_clean[2:]
        else:
            rel_clean = rel_clean[1:]
    if not rel_clean:
        return None

    for base in allowed_roots:
        cand = (base / rel_clean).resolve()
        if _is_within_root(cand, base) and cand.is_file():
            return cand

    norm_rel = rel_clean.replace("\\", "/")
    if norm_rel.lower().startswith("recordings/"):
        sub = norm_rel[len("recordings/"):]
        if sub:
            cand2 = (out_root / sub).resolve()
            if _is_within_root(cand2, out_root) and cand2.is_file():
                return cand2

    return None


def create_watchlist_router(
    get_watchlist: Callable[[], Optional[WatchlistService]],
    get_config: Callable[[], ConfigStore],
    *,
    get_converter: Optional[Callable[[], Optional["ConverterLibraryService"]]] = None,
    get_media_provider: Optional[Callable[[], Optional["MediaLibraryProvider"]]] = None,
    support_head: bool = False,
) -> APIRouter:
    router = APIRouter(tags=["watchlist"])

    def _wl() -> WatchlistService:
        svc = get_watchlist()
        if svc is None:
            raise KeyError("Watchlist unavailable")
        return svc

    @router.get("/api/watchlist", response_model=WatchlistStateResponse)
    def get_watchlist_state(request: Request) -> Response:
        data = _wl().get_state()
        if request.method.upper() == "HEAD":
            import json
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            return Response(status_code=200, media_type="application/json; charset=utf-8", headers={"Content-Length": str(len(raw))})
        return JSONResponse(status_code=200, content=data)

    @router.get("/api/watchlist/thumbs/{fname:path}")
    def get_watchlist_thumb(request: Request, fname: str) -> Response:
        clean_name = urllib.parse.unquote(fname).strip()
        thumb_path = _wl().resolve_thumb_path(clean_name)
        if not thumb_path:
            return JSONResponse(status_code=404, content={"error": "썸네일을 찾을 수 없습니다."})
        ext = thumb_path.suffix.lower()
        ctype = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        data = thumb_path.read_bytes()
        headers = {
            "Cache-Control": "public, max-age=86400",
            "Content-Length": str(len(data)),
        }
        if request.method.upper() == "HEAD":
            return Response(status_code=200, media_type=ctype, headers=headers)
        return Response(content=data, status_code=200, media_type=ctype, headers=headers)

    if support_head:
        router.add_api_route("/api/watchlist", get_watchlist_state, methods=["HEAD"], include_in_schema=False)
        router.add_api_route("/api/watchlist/thumbs/{fname:path}", get_watchlist_thumb, methods=["HEAD"], include_in_schema=False)

    if get_media_provider is not None:
        @router.post("/api/watchlist/resolve-media", response_model=WatchlistResolveMediaResponse)
        def resolve_watchlist_media(payload: WatchlistOpenLocalRequest) -> JSONResponse:
            provider = get_media_provider()
            if provider is None:
                return JSONResponse(status_code=503, content={"error": "Media provider unavailable"})
            res = provider.resolve_local_media_item(payload.path)
            return JSONResponse(status_code=200, content=res)

    @router.post("/api/watchlist/items")
    def add_watchlist_items(payload: WatchlistItemCreateRequest) -> JSONResponse:
        wl = _wl()
        try:
            if isinstance(payload.items, list):
                created = []
                for entry in payload.items:
                    if not isinstance(entry, dict):
                        continue
                    url_val = str(entry.get("url") or "").strip()
                    if not url_val:
                        continue
                    created.append(
                        wl.add_item(
                            url=url_val,
                            title=str(entry.get("title") or ""),
                            channel=str(entry.get("channel") or ""),
                            platform=str(entry.get("platform") or "auto"),
                            folder_id=str(entry.get("folderId") or ""),
                            memo=str(entry.get("memo") or ""),
                            thumbnail=str(entry.get("thumbnail") or ""),
                        )
                    )
                return JSONResponse(status_code=201, content={"items": created, "count": len(created)})

            item = wl.add_item(
                url=str(payload.url or ""),
                title=str(payload.title or ""),
                channel=str(payload.channel or ""),
                platform=str(payload.platform or "auto"),
                folder_id=str(payload.folderId or ""),
                memo=str(payload.memo or ""),
                thumbnail=str(payload.thumbnail or ""),
            )
            return JSONResponse(status_code=201, content={"item": item})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/watchlist/items/reorder")
    def reorder_watchlist_items(payload: WatchlistItemReorderRequest) -> JSONResponse:
        ok = _wl().reorder_items(
            payload.source_id,
            payload.target_id,
            insert_before=bool(payload.insert_before),
        )
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok})

    @router.post("/api/watchlist/items/restore")
    def restore_watchlist_item(payload: WatchlistItemRestoreRequest) -> JSONResponse:
        if not isinstance(payload.item, dict):
            return JSONResponse(status_code=400, content={"error": "복원할 항목 데이터가 올바르지 않습니다."})
        try:
            idx = int(payload.index)
        except (TypeError, ValueError):
            idx = 0
        restored = _wl().restore_item(payload.item, index=idx)
        return JSONResponse(status_code=200, content={"item": restored})

    @router.post("/api/watchlist/items/{item_id}/refetch")
    def refetch_watchlist_item(item_id: str) -> JSONResponse:
        try:
            res = _wl().refetch_item_metadata(urllib.parse.unquote(item_id))
            return JSONResponse(status_code=200, content=res)
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})

    @router.post("/api/watchlist/metadata")
    def fetch_watchlist_metadata(payload: WatchlistMetadataRequest) -> JSONResponse:
        meta = _wl().fetch_link_metadata(payload.url.strip(), payload.platform.strip() or "auto")
        return JSONResponse(status_code=200, content={"meta": meta})

    @router.post("/api/watchlist/folders")
    def create_watchlist_folder(payload: WatchlistFolderCreateRequest) -> JSONResponse:
        try:
            folder = _wl().create_folder(payload.name, payload.color or "#3b82f6")
            return JSONResponse(status_code=201, content={"folder": folder})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/watchlist/streamers")
    def create_watchlist_streamer(payload: WatchlistStreamerCreateRequest) -> JSONResponse:
        try:
            name = _wl().add_streamer(payload.name)
            return JSONResponse(status_code=201, content={"name": name})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/watchlist/settings")
    def update_watchlist_settings(body: Dict[str, Any]) -> JSONResponse:
        updated = _wl().update_settings(body)
        return JSONResponse(status_code=200, content={"settings": updated})

    @router.post("/api/watchlist/import")
    def import_watchlist(payload: WatchlistImportRequest) -> JSONResponse:
        try:
            raw_dict = payload.model_dump()
            data = payload.data if isinstance(payload.data, dict) else raw_dict
            res = _wl().import_state(data, mode=payload.mode or "replace")
            return JSONResponse(status_code=200, content=res)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/api/watchlist/open-local", response_model=OpenFolderResponse)
    def open_watchlist_local(payload: WatchlistOpenLocalRequest) -> JSONResponse:
        raw_path = payload.path.strip()
        if not raw_path:
            return JSONResponse(status_code=400, content={"error": "파일 경로가 비어 있습니다."})
        conv = get_converter() if get_converter is not None else None
        target = resolve_open_local_path(raw_path, get_config(), converter=conv)
        if not target or not target.exists():
            return JSONResponse(
                status_code=404,
                content={"error": f"로컬 파일을 찾을 수 없거나 허용되지 않은 경로입니다: {raw_path}"},
            )
        ok, info = open_with_default_app(target)
        return JSONResponse(status_code=200 if ok else 400, content={"ok": ok, "path": info})

    @router.put("/api/watchlist/items/{item_id}")
    def update_watchlist_item(item_id: str, body: Dict[str, Any]) -> JSONResponse:
        try:
            updated = _wl().update_item(urllib.parse.unquote(item_id), body)
            return JSONResponse(status_code=200, content={"item": updated})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.put("/api/watchlist/folders/{folder_id}")
    def update_watchlist_folder(folder_id: str, payload: WatchlistFolderUpdateRequest) -> JSONResponse:
        try:
            updated = _wl().update_folder(
                urllib.parse.unquote(folder_id),
                payload.name,
                payload.color,
            )
            return JSONResponse(status_code=200, content={"folder": updated})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.put("/api/watchlist/streamers/rename")
    def rename_watchlist_streamer(payload: WatchlistStreamerRenameRequest) -> JSONResponse:
        try:
            count = _wl().rename_streamer(payload.old_name, payload.new_name)
            return JSONResponse(status_code=200, content={"count": count})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.delete("/api/watchlist/items/{item_id}")
    def delete_watchlist_item(item_id: str) -> JSONResponse:
        removed = _wl().delete_item(urllib.parse.unquote(item_id))
        if not removed:
            return JSONResponse(status_code=404, content={"error": "항목을 찾을 수 없습니다."})
        return JSONResponse(status_code=200, content={"ok": True, "item": removed})

    @router.delete("/api/watchlist/folders/{folder_id}")
    def delete_watchlist_folder(folder_id: str) -> JSONResponse:
        ok = _wl().delete_folder(urllib.parse.unquote(folder_id))
        return JSONResponse(status_code=200 if ok else 404, content={"ok": ok})

    @router.delete("/api/watchlist/streamers/{name}")
    def delete_watchlist_streamer(name: str) -> JSONResponse:
        cleared = _wl().remove_streamer(urllib.parse.unquote(name))
        return JSONResponse(status_code=200, content={"ok": True, "cleared": cleared})

    return router
