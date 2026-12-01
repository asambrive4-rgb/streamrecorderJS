# -*- coding: utf-8 -*-
"""Export OpenAPI 3.1 JSON schemas for Main and Media FastAPI apps without starting servers."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from ..config import CONFIG_PATH, PROJECT_ROOT, ConfigStore
from ..events import EventBus
from ..media_library import MediaLibraryProvider
from ..media_state import MetadataAndThumbCache, ProgressStore
from ..server import UnifiedAppContext
from ..watchlist_service import WatchlistService
from .main_app import create_main_fastapi_app
from .media_app import create_media_fastapi_app


def export_openapi_schemas(out_dir: Path | None = None) -> tuple[Path, Path]:
    target_dir = out_dir or (PROJECT_ROOT / "frontend")
    target_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        cfg_file = base / "config.json"
        if CONFIG_PATH.exists():
            cfg_file.write_text("{}", encoding="utf-8")

        ctx = UnifiedAppContext(config_path=cfg_file, start_background_threads=False)
        try:
            main_app = create_main_fastapi_app(ctx)
            main_schema = main_app.openapi()
            main_out = target_dir / "openapi-main.json"
            main_out.write_text(json.dumps(main_schema, ensure_ascii=False, indent=2), encoding="utf-8")
        finally:
            ctx.shutdown()

        cfg = ConfigStore(config_path=base / "media_cfg.json")
        bus = EventBus()
        wl = WatchlistService(cfg, bus, state_path=base / "wl.json", thumbs_dir=base / "thumbs")
        prog = ProgressStore(path=base / "prog.json", db_path=cfg._db.db_path)
        meta = MetadataAndThumbCache(cache_dir=base / "cache")
        try:
            provider = MediaLibraryProvider(
                cfg,
                progress_store=prog,
                meta_cache=meta,
                muted_ranges_file=base / "muted.json",
                db_path=cfg._db.db_path,
            )
            media_app = create_media_fastapi_app(
                provider,
                event_bus=bus,
                watchlist_service=wl,
                config_store=cfg,
            )
            media_schema = media_app.openapi()
            media_out = target_dir / "openapi-media.json"
            media_out.write_text(json.dumps(media_schema, ensure_ascii=False, indent=2), encoding="utf-8")
        finally:
            prog.shutdown()
            meta.shutdown()
            bus.close()

    return main_out, media_out


if __name__ == "__main__":
    m_out, md_out = export_openapi_schemas()
    print(f"Exported: {m_out} & {md_out}")
