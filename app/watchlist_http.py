# -*- coding: utf-8 -*-
"""Shared HTTP routing & safe local path resolution for Watchlist APIs and /shared/ assets."""

from __future__ import annotations

import urllib.parse
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from .config import PROJECT_ROOT, ConfigStore, open_with_default_app
from .watchlist_service import LOCAL_VIDEO_EXT_RE, WatchlistService

if TYPE_CHECKING:
    from .converter_service import ConverterLibraryService

SHARED_WEB_DIR = PROJECT_ROOT / "shared_web"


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
    """Safely resolve a Watchlist local file path for launching via the OS default player.

    - Relative paths: rejects `..` traversal segments and restricts matches to
      output_dir, patreon_output_dir, or PROJECT_ROOT (also mapping `recordings/...`
      under output_dir).
    - Absolute paths: allowed if inside one of those roots OR if the filename has
      a recognized video extension (blocks arbitrary executables/scripts outside roots).
    """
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

    # Relative path: strictly reject any parent directory traversal segments.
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


def handle_watchlist_get(
    handler: Any,
    path: str,
    watchlist: WatchlistService,
    *,
    head_only: bool = False,
) -> bool:
    """Handle Watchlist GET/HEAD endpoints. Returns True if the path was handled."""
    if path == "/api/watchlist":
        handler._send_json(HTTPStatus.OK, watchlist.get_state(), head_only=head_only)
        return True

    if path.startswith("/api/watchlist/thumbs/"):
        fname = urllib.parse.unquote(path[len("/api/watchlist/thumbs/"):]).strip()
        thumb_path = watchlist.resolve_thumb_path(fname)
        if not thumb_path:
            handler._send_json(
                HTTPStatus.NOT_FOUND,
                {"error": "썸네일을 찾을 수 없습니다."},
                head_only=head_only,
            )
            return True
        ext = thumb_path.suffix.lower()
        ctype = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        handler._send_bytes(
            HTTPStatus.OK,
            thumb_path.read_bytes(),
            ctype,
            {"Cache-Control": "public, max-age=86400"},
            head_only=head_only,
        )
        return True

    return False


def handle_watchlist_post(
    handler: Any,
    path: str,
    parts: List[str],
    body: Dict[str, Any],
    watchlist: WatchlistService,
    config: ConfigStore,
    converter: Optional["ConverterLibraryService"] = None,
) -> bool:
    """Handle Watchlist POST endpoints. Returns True if the path was handled."""
    if path == "/api/watchlist/items":
        try:
            batch = body.get("items")
            if isinstance(batch, list):
                created = []
                for entry in batch:
                    if not isinstance(entry, dict):
                        continue
                    url_val = str(entry.get("url") or "").strip()
                    if not url_val:
                        continue
                    created.append(
                        watchlist.add_item(
                            url=url_val,
                            title=str(entry.get("title") or ""),
                            channel=str(entry.get("channel") or ""),
                            platform=str(entry.get("platform") or "auto"),
                            folder_id=str(entry.get("folderId") or ""),
                            memo=str(entry.get("memo") or ""),
                            thumbnail=str(entry.get("thumbnail") or ""),
                        )
                    )
                handler._send_json(HTTPStatus.CREATED, {"items": created, "count": len(created)})
            else:
                item = watchlist.add_item(
                    url=str(body.get("url") or ""),
                    title=str(body.get("title") or ""),
                    channel=str(body.get("channel") or ""),
                    platform=str(body.get("platform") or "auto"),
                    folder_id=str(body.get("folderId") or ""),
                    memo=str(body.get("memo") or ""),
                    thumbnail=str(body.get("thumbnail") or ""),
                )
                handler._send_json(HTTPStatus.CREATED, {"item": item})
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    if path == "/api/watchlist/items/reorder":
        ok = watchlist.reorder_items(
            str(body.get("source_id") or ""),
            str(body.get("target_id") or ""),
            insert_before=bool(body.get("insert_before", True)),
        )
        handler._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok})
        return True

    if path == "/api/watchlist/items/restore":
        raw_item = body.get("item")
        if not isinstance(raw_item, dict):
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": "복원할 항목 데이터가 올바르지 않습니다."})
            return True
        try:
            index = int(body.get("index", 0))
        except (TypeError, ValueError):
            index = 0
        restored = watchlist.restore_item(raw_item, index=index)
        handler._send_json(HTTPStatus.OK, {"item": restored})
        return True

    if len(parts) == 5 and parts[0] == "api" and parts[1] == "watchlist" and parts[2] == "items" and parts[4] == "refetch":
        try:
            res = watchlist.refetch_item_metadata(urllib.parse.unquote(parts[3]))
            handler._send_json(HTTPStatus.OK, res)
        except KeyError as exc:
            handler._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        return True

    if path == "/api/watchlist/metadata":
        url_val = str(body.get("url") or "").strip()
        plat_val = str(body.get("platform") or "auto").strip()
        meta = watchlist.fetch_link_metadata(url_val, plat_val)
        handler._send_json(HTTPStatus.OK, {"meta": meta})
        return True

    if path == "/api/watchlist/folders":
        try:
            folder = watchlist.create_folder(
                str(body.get("name") or ""),
                str(body.get("color") or "#3b82f6"),
            )
            handler._send_json(HTTPStatus.CREATED, {"folder": folder})
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    if path == "/api/watchlist/streamers":
        try:
            name = watchlist.add_streamer(str(body.get("name") or ""))
            handler._send_json(HTTPStatus.CREATED, {"name": name})
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    if path == "/api/watchlist/settings":
        updated = watchlist.update_settings(body)
        handler._send_json(HTTPStatus.OK, {"settings": updated})
        return True

    if path == "/api/watchlist/import":
        try:
            data = body.get("data") if isinstance(body.get("data"), dict) else body
            mode = str(body.get("mode") or "replace")
            res = watchlist.import_state(data, mode=mode)
            handler._send_json(HTTPStatus.OK, res)
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    if path == "/api/watchlist/open-local":
        raw_path = str(body.get("path") or "").strip()
        if not raw_path:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": "파일 경로가 비어 있습니다."})
            return True
        target = resolve_open_local_path(raw_path, config, converter=converter)
        if not target or not target.exists():
            handler._send_json(
                HTTPStatus.NOT_FOUND,
                {"error": f"로컬 파일을 찾을 수 없거나 허용되지 않은 경로입니다: {raw_path}"},
            )
            return True
        ok, info = open_with_default_app(target)
        handler._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "path": info})
        return True

    return False


def handle_watchlist_put(
    handler: Any,
    parts: List[str],
    body: Dict[str, Any],
    watchlist: WatchlistService,
) -> bool:
    """Handle Watchlist PUT endpoints. Returns True if the path was handled."""
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "watchlist" and parts[2] == "items":
        item_id = urllib.parse.unquote(parts[3])
        try:
            updated = watchlist.update_item(item_id, body)
            handler._send_json(HTTPStatus.OK, {"item": updated})
        except KeyError as exc:
            handler._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    if len(parts) == 4 and parts[0] == "api" and parts[1] == "watchlist" and parts[2] == "folders":
        folder_id = urllib.parse.unquote(parts[3])
        try:
            updated = watchlist.update_folder(
                folder_id,
                str(body.get("name") or ""),
                body.get("color"),
            )
            handler._send_json(HTTPStatus.OK, {"folder": updated})
        except KeyError as exc:
            handler._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    if (
        len(parts) == 4
        and parts[0] == "api"
        and parts[1] == "watchlist"
        and parts[2] == "streamers"
        and parts[3] == "rename"
    ):
        try:
            count = watchlist.rename_streamer(
                str(body.get("old_name") or ""),
                str(body.get("new_name") or ""),
            )
            handler._send_json(HTTPStatus.OK, {"count": count})
        except ValueError as exc:
            handler._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return True

    return False


def handle_watchlist_delete(
    handler: Any,
    parts: List[str],
    watchlist: WatchlistService,
) -> bool:
    """Handle Watchlist DELETE endpoints. Returns True if the path was handled."""
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "watchlist" and parts[2] == "items":
        removed = watchlist.delete_item(urllib.parse.unquote(parts[3]))
        if not removed:
            handler._send_json(HTTPStatus.NOT_FOUND, {"error": "항목을 찾을 수 없습니다."})
            return True
        handler._send_json(HTTPStatus.OK, {"ok": True, "item": removed})
        return True

    if len(parts) == 4 and parts[0] == "api" and parts[1] == "watchlist" and parts[2] == "folders":
        ok = watchlist.delete_folder(urllib.parse.unquote(parts[3]))
        handler._send_json(HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND, {"ok": ok})
        return True

    if len(parts) == 4 and parts[0] == "api" and parts[1] == "watchlist" and parts[2] == "streamers":
        name = urllib.parse.unquote(parts[3])
        cleared = watchlist.remove_streamer(name)
        handler._send_json(HTTPStatus.OK, {"ok": True, "cleared": cleared})
        return True

    return False


__all__ = [
    "SHARED_WEB_DIR",
    "handle_watchlist_delete",
    "handle_watchlist_get",
    "handle_watchlist_post",
    "handle_watchlist_put",
    "resolve_open_local_path",
]
