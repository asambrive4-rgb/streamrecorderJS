# -*- coding: utf-8 -*-
"""Unit and HTTP API integration tests for WatchlistService and Patreon metadata fetcher."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from typing import Any, Dict

from app.config import ConfigStore
from app.events import EventBus
from app.server import UnifiedAppContext, create_server
from app.watchlist_metadata import (
    _extract_patreon_from_api_payload,
    parse_watchlist_input,
)
from app.watchlist_service import WatchlistService


class _FakeResp:
    def __init__(self, status_code: int = 200, *, json_data: Any = None, text: str = "", content: bytes = b"", headers: Dict[str, str] | None = None):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.content = content
        self.headers = headers or {}

    def json(self) -> Any:
        return self._json


class TestWatchlistParserAndPatreonMeta(unittest.TestCase):
    def test_parse_inputs(self) -> None:
        yt = parse_watchlist_input("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123")
        self.assertEqual(yt["platform"], "youtube")
        self.assertTrue(yt["isPlaylist"])
        self.assertIn("dQw4w9WgXcQ", yt["thumbnail"])

        pat_post = parse_watchlist_input("https://www.patreon.com/posts/my-special-video-12345678")
        self.assertEqual(pat_post["platform"], "patreon")
        self.assertFalse(pat_post["isPlaylist"])
        self.assertEqual(pat_post["title"], "my special video")

        pat_col = parse_watchlist_input("https://www.patreon.com/collection/2283448?view=expanded")
        self.assertEqual(pat_col["platform"], "patreon")
        self.assertTrue(pat_col["isPlaylist"])

        local = parse_watchlist_input("zukivors_20261129_100000_part01.mp4")
        self.assertEqual(local["platform"], "streamrecorderJS")
        self.assertTrue(local["isLocal"])
        self.assertEqual(local["channel"], "zukivors")

    def test_patreon_api_extraction_and_thumb_caching(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            cfg = ConfigStore(config_path=base / "config.json")
            ev = EventBus()

            fake_jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 256

            def fake_http_get(url: str, **kwargs: Any) -> _FakeResp:
                if "/api/posts/98765432" in url:
                    return _FakeResp(
                        200,
                        json_data={
                            "data": {
                                "id": "98765432",
                                "type": "post",
                                "attributes": {
                                    "title": "Exclusive Dance Practice | Patreon",
                                    "image": {"large_url": "https://c10.patreonusercontent.com/4/sample.jpg"},
                                },
                            },
                            "included": [
                                {
                                    "type": "campaign",
                                    "attributes": {"name": "StarCreator", "vanity": "starcreator"},
                                }
                            ],
                        },
                    )
                if "patreonusercontent.com/4/sample.jpg" in url:
                    return _FakeResp(200, content=fake_jpeg, headers={"Content-Type": "image/jpeg"})
                return _FakeResp(404)

            svc = WatchlistService(
                cfg,
                ev,
                state_path=base / "watchlist_state.json",
                thumbs_dir=base / ".watchlist_thumbs",
                patreon_cookies_path=base / ".patreon_cookies.txt",
                http_get=fake_http_get,
            )

            meta = svc.fetch_link_metadata("https://www.patreon.com/posts/exclusive-dance-98765432", "patreon")
            self.assertIsNotNone(meta)
            assert meta is not None
            self.assertEqual(meta["title"], "Exclusive Dance Practice")
            self.assertEqual(meta["channel"], "StarCreator")
            self.assertTrue(meta["thumbnail"].startswith("/api/watchlist/thumbs/"))
            fname = meta["thumbnail"].split("/")[-1]
            self.assertIsNotNone(svc.resolve_thumb_path(fname))

    def test_patreon_collection_api_payload_helper(self) -> None:
        extracted = _extract_patreon_from_api_payload(
            {
                "data": {
                    "type": "collection",
                    "attributes": {
                        "title": "2026 Full Replays",
                        "thumbnail": {"url": "https://c10.patreonusercontent.com/col.png"},
                    },
                },
                "included": [{"type": "campaign", "attributes": {"name": "CreatorA"}}],
            }
        )
        self.assertEqual(extracted["title"], "2026 Full Replays")
        self.assertEqual(extracted["channel"], "CreatorA")
        self.assertEqual(extracted["thumbnail"], "https://c10.patreonusercontent.com/col.png")


class TestWatchlistHttpApi(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.base = Path(self._td.name)
        self.ctx = UnifiedAppContext(
            config_path=self.base / "config.json",
            start_background_threads=False,
        )
        self.server = create_server("127.0.0.1", 0, ctx=self.ctx)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.ctx.shutdown()
        self.server.shutdown()
        self.server.server_close()
        self._td.cleanup()

    def _req(self, method: str, path: str, body: Dict[str, Any] | None = None) -> tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_full_watchlist_crud_and_snapshot(self) -> None:
        # 1. Snapshot includes watchlist
        code, snap = self._req("GET", "/api/state")
        self.assertEqual(code, 200)
        self.assertIn("watchlist", snap)
        self.assertEqual(snap["watchlist"]["items"], [])

        # 2. Add item (local path, no network fetch needed)
        code, created = self._req(
            "POST",
            "/api/watchlist/items",
            {"url": "zukivors_20261129_100000_part01.mp4", "memo": "레전드 구간"},
        )
        self.assertEqual(code, 201)
        item = created["item"]
        self.assertEqual(item["channel"], "zukivors")
        self.assertEqual(item["platform"], "streamrecorderJS")

        # 3. Create folder & assign item to folder
        code, f_res = self._req("POST", "/api/watchlist/folders", {"name": "주말용", "color": "#ef4444"})
        self.assertEqual(code, 201)
        fid = f_res["folder"]["id"]

        code, upd = self._req("PUT", f"/api/watchlist/items/{item['id']}", {"folderId": fid, "title": "수정된 제목"})
        self.assertEqual(code, 200)
        self.assertEqual(upd["item"]["folderId"], fid)
        self.assertEqual(upd["item"]["title"], "수정된 제목")

        # 4. Delete & Restore
        code, del_res = self._req("DELETE", f"/api/watchlist/items/{item['id']}")
        self.assertEqual(code, 200)
        self.assertTrue(del_res["ok"])

        code, rest_res = self._req("POST", "/api/watchlist/items/restore", {"item": upd["item"], "index": 0})
        self.assertEqual(code, 200)
        self.assertEqual(rest_res["item"]["id"], item["id"])

        # 5. Import merge
        code, imp_res = self._req(
            "POST",
            "/api/watchlist/import",
            {
                "mode": "merge",
                "data": {
                    "items": [{"url": "https://example.com/v2", "title": "외부 영상"}],
                    "folders": [],
                    "streamers": ["Tester"],
                },
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(imp_res["imported"], 1)
        self.assertEqual(imp_res["total"], 2)

        # 6. Persisted SQLite DB exists and contains both items
        db_file = self.base / "app_state.db"
        self.assertTrue(db_file.is_file())
        with self.ctx.db.read() as conn:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM watchlist_items").fetchone()["c"]
        self.assertEqual(cnt, 2)

    def test_system_restart_endpoint_triggers_callback(self) -> None:
        triggered = threading.Event()
        received: list[str] = []

        def _on_restart(resume_ids: list[str]) -> None:
            received.extend(resume_ids)
            triggered.set()

        self.ctx._on_request_restart = _on_restart
        # Simulate an active live recording session
        self.ctx.recorder.get_active_count = lambda: 1  # type: ignore[method-assign]
        self.ctx.recorder.list_active_streamer_ids = lambda: ["zukivors"]  # type: ignore[method-assign]

        # With auto_stop_recordings=True & resume_recordings=True, should NOT 409 and should pass active IDs
        code, res = self._req(
            "POST",
            "/api/system/restart",
            {"force": False, "auto_stop_recordings": True, "resume_recordings": True},
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["stopped_recordings"], 1)
        self.assertEqual(res["resume_streamers"], ["zukivors"])
        self.assertTrue(triggered.wait(timeout=2.0))
        self.assertEqual(received, ["zukivors"])

    def test_system_shutdown_auto_stops_recordings(self) -> None:
        triggered = threading.Event()
        self.ctx._on_request_shutdown = triggered.set
        self.ctx.recorder.get_active_count = lambda: 2  # type: ignore[method-assign]

        code, res = self._req(
            "POST",
            "/api/system/shutdown",
            {"force": False, "auto_stop_recordings": True},
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["stopped_recordings"], 2)
        self.assertTrue(triggered.wait(timeout=2.0))


if __name__ == "__main__":
    unittest.main()
