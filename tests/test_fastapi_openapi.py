# -*- coding: utf-8 -*-
"""Verify OpenAPI schema generation for both Main and Media FastAPI apps."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.api.export_openapi import export_openapi_schemas


class TestFastApiOpenApi(unittest.TestCase):
    def test_exports_main_and_media_openapi_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            main_path, media_path = export_openapi_schemas(Path(td))
            self.assertTrue(main_path.is_file())
            self.assertTrue(media_path.is_file())

            main_doc = json.loads(main_path.read_text(encoding="utf-8"))
            media_doc = json.loads(media_path.read_text(encoding="utf-8"))

            self.assertIn("/api/health", main_doc["paths"])
            self.assertIn("/api/state", main_doc["paths"])
            self.assertIn("/api/streamers", main_doc["paths"])
            self.assertIn("/api/vod/analyze", main_doc["paths"])
            self.assertIn("/api/patreon/downloads", main_doc["paths"])
            self.assertIn("/api/watchlist/items", main_doc["paths"])
            self.assertIn("/api/settings", main_doc["paths"])

            self.assertIn("/api/ping", media_doc["paths"])
            self.assertIn("/api/library", media_doc["paths"])
            self.assertIn("/api/stream/{rel_path}", media_doc["paths"])
            self.assertIn("/api/progress", media_doc["paths"])
            self.assertIn("/api/prefs", media_doc["paths"])
            self.assertIn("/api/watchlist/resolve-media", media_doc["paths"])
