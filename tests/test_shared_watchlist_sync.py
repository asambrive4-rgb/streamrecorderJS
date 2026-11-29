# -*- coding: utf-8 -*-
"""Comprehensive integration & security tests for shared Watchlist, Media SSE sync,
local media resolution, /shared/ static serving, and frontend asset contracts.
"""

from __future__ import annotations

import http.client
import json
import queue
import tempfile
import threading
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

import httpx

from app.config import PROJECT_ROOT
from app.server import UnifiedAppContext, create_server
from app.utils import MutedRangesStore


class _SseClient:
    """Lightweight streaming SSE client built on http.client for deterministic tests."""

    def __init__(self, host: str, port: int, path: str = "/api/events", timeout: float = 10.0) -> None:
        self._conn = http.client.HTTPConnection(host, port, timeout=timeout)
        self._conn.request("GET", path, headers={"Accept": "text/event-stream"})
        self._resp = self._conn.getresponse()
        self.status = self._resp.status
        self.content_type = self._resp.getheader("Content-Type", "")
        self.events: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self.eof = threading.Event()
        self._closed = False
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _read_loop(self) -> None:
        ev_name = "message"
        data_lines: List[str] = []
        try:
            while not self._closed:
                raw_line = self._resp.fp.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if line == "":
                    if data_lines:
                        raw_data = "\n".join(data_lines)
                        try:
                            parsed: Any = json.loads(raw_data)
                        except json.JSONDecodeError:
                            parsed = raw_data
                        self.events.put((ev_name, parsed))
                    ev_name = "message"
                    data_lines = []
                elif line.startswith(":"):
                    continue
                elif line.startswith("event:"):
                    ev_name = line[6:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
        except Exception:
            pass
        finally:
            self.eof.set()

    def wait_for_event(
        self,
        expected_type: str,
        predicate: Optional[Any] = None,
        timeout: float = 3.0,
    ) -> Tuple[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"Timed out waiting for SSE event {expected_type!r}")
            try:
                etype, payload = self.events.get(timeout=rem)
            except queue.Empty as exc:
                raise TimeoutError(f"Timed out waiting for SSE event {expected_type!r}") from exc
            if etype != expected_type:
                continue
            if predicate is None or predicate(payload):
                return etype, payload

    def close(self) -> None:
        self._closed = True
        try:
            self._conn.close()
        except Exception:
            pass
        self._thread.join(timeout=1.5)


class _DomInspector(HTMLParser):
    """Minimal HTML structure inspector tracking element IDs, attributes, and ancestor IDs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._id_stack: List[str] = []
        self._tag_stack: List[str] = []
        self.elements_by_id: Dict[str, Dict[str, Any]] = {}
        self.links: List[Dict[str, str]] = []
        self.scripts: List[Dict[str, str]] = []
        self.media_tabs: Dict[str, Dict[str, Any]] = {}

    _VOID_TAGS = frozenset({
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "source", "track", "wbr",
    })

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        el_id = attr_map.get("id", "")
        ancestors = list(self._id_stack)

        if el_id:
            self.elements_by_id[el_id] = {
                "tag": tag,
                "attrs": attr_map,
                "ancestors": ancestors,
            }
        if tag == "link":
            self.links.append(attr_map)
        elif tag == "script":
            self.scripts.append(attr_map)
        if "data-media-tab" in attr_map:
            self.media_tabs[attr_map["data-media-tab"]] = {
                "tag": tag,
                "attrs": attr_map,
                "ancestors": ancestors,
            }

        if tag.lower() not in self._VOID_TAGS:
            self._tag_stack.append(tag.lower())
            self._id_stack.append(el_id)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in self._VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        target = tag.lower()
        if target in self._VOID_TAGS or target not in self._tag_stack:
            return
        while self._tag_stack:
            popped = self._tag_stack.pop()
            self._id_stack.pop()
            if popped == target:
                break


class _DualServerTestBase(unittest.TestCase):
    """Shared test harness starting both Recorder Server and ManagedMediaServer on ephemeral ports."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.base = Path(self._td.name)
        self.rec_dir = self.base / "recordings"
        self.patreon_dir = self.base / "patreon"
        self.rec_dir.mkdir(parents=True, exist_ok=True)
        self.patreon_dir.mkdir(parents=True, exist_ok=True)

        self.cfg_path = self.base / "config.json"
        self.cfg_path.write_text(
            json.dumps(
                {
                    "streamer_id": "zukivors",
                    "streamers": [{"id": "zukivors", "name": "ZukiVors", "color": "#5C6BC0"}],
                    "output_dir": str(self.rec_dir),
                    "patreon_output_dir": str(self.patreon_dir),
                    "use_streamer_subfolder": True,
                    "theme_mode": "Dark",
                }
            ),
            encoding="utf-8",
        )

        self.ctx = UnifiedAppContext(
            config_path=self.cfg_path,
            start_background_threads=False,
        )
        self.rec_server = create_server("127.0.0.1", 0, ctx=self.ctx)
        self.rec_port = self.rec_server.server_address[1]
        self.rec_thread = threading.Thread(target=self.rec_server.serve_forever, daemon=True)
        self.rec_thread.start()

        self.ctx.media.start(port=0)
        assert self.ctx.media._server is not None
        self.media_port = self.ctx.media._server.server_address[1]

        self.rec_url = f"http://127.0.0.1:{self.rec_port}"
        self.media_url = f"http://127.0.0.1:{self.media_port}"

    def tearDown(self) -> None:
        try:
            self.ctx.shutdown()
        finally:
            try:
                self.rec_server.shutdown()
                self.rec_server.server_close()
            finally:
                self._td.cleanup()

    def _raw_get(self, port: int, raw_path: str) -> Tuple[int, Dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
        try:
            conn.request("GET", raw_path)
            resp = conn.getresponse()
            body = resp.read()
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, body
        finally:
            conn.close()


class TestSharedWatchlistSingleSource(_DualServerTestBase):
    def test_single_source_mutations_sync_bidirectionally_across_both_servers(self) -> None:
        with httpx.Client(timeout=5.0) as client:
            # --- 1. Media Server -> Recorder Server ---
            r_folder = client.post(f"{self.media_url}/api/watchlist/folders", json={"name": "MediaFolder", "color": "#22c55e"})
            self.assertEqual(r_folder.status_code, 201)
            fid = r_folder.json()["folder"]["id"]

            r_upd_folder = client.put(f"{self.media_url}/api/watchlist/folders/{fid}", json={"name": "MediaFolderRenamed", "color": "#f97316"})
            self.assertEqual(r_upd_folder.status_code, 200)

            r_i1 = client.post(
                f"{self.media_url}/api/watchlist/items",
                json={
                    "url": "zukivors_20261129_100000_part01.mp4",
                    "title": "First Local Item",
                    "channel": "zukivors",
                    "folderId": fid,
                    "memo": "via media",
                },
            )
            self.assertEqual(r_i1.status_code, 201)
            id1 = r_i1.json()["item"]["id"]

            r_i2 = client.post(
                f"{self.media_url}/api/watchlist/items",
                json={
                    "url": "https://example.com/watch?v=2",
                    "title": "Second External Item",
                    "channel": "CreatorTwo",
                    "thumbnail": "https://example.com/t2.jpg",
                },
            )
            self.assertEqual(r_i2.status_code, 201)
            id2 = r_i2.json()["item"]["id"]

            # Recorder /api/watchlist and /api/state reflect Media mutations immediately
            wl_rec = client.get(f"{self.rec_url}/api/watchlist").json()
            state_rec = client.get(f"{self.rec_url}/api/state").json()["watchlist"]
            self.assertEqual(wl_rec, state_rec)
            self.assertEqual([f["name"] for f in wl_rec["folders"]], ["MediaFolderRenamed"])
            self.assertEqual([it["id"] for it in wl_rec["items"]], [id2, id1])

            # Edit & Reorder on Media Server -> verify on Recorder Server
            r_edit = client.put(f"{self.media_url}/api/watchlist/items/{id1}", json={"title": "Edited On Media", "memo": "updated"})
            self.assertEqual(r_edit.status_code, 200)

            r_reord = client.post(
                f"{self.media_url}/api/watchlist/items/reorder",
                json={"source_id": id1, "target_id": id2, "insert_before": True},
            )
            self.assertEqual(r_reord.status_code, 200)
            wl_rec = client.get(f"{self.rec_url}/api/watchlist").json()
            self.assertEqual([it["id"] for it in wl_rec["items"]], [id1, id2])
            self.assertEqual(wl_rec["items"][0]["title"], "Edited On Media")

            # Delete & Restore on Media Server -> verify on Recorder Server
            r_del = client.delete(f"{self.media_url}/api/watchlist/items/{id2}")
            self.assertEqual(r_del.status_code, 200)
            deleted_obj = r_del.json()["item"]
            self.assertEqual([it["id"] for it in client.get(f"{self.rec_url}/api/watchlist").json()["items"]], [id1])

            r_rest = client.post(f"{self.media_url}/api/watchlist/items/restore", json={"item": deleted_obj, "index": 1})
            self.assertEqual(r_rest.status_code, 200)
            self.assertEqual([it["id"] for it in client.get(f"{self.rec_url}/api/watchlist").json()["items"]], [id1, id2])

            # Streamers, settings, and JSON import on Media Server -> verify on Recorder Server
            self.assertEqual(client.post(f"{self.media_url}/api/watchlist/streamers", json={"name": "Alpha"}).status_code, 201)
            self.assertEqual(
                client.put(f"{self.media_url}/api/watchlist/streamers/rename", json={"old_name": "Alpha", "new_name": "Beta"}).status_code,
                200,
            )
            wl_rec = client.get(f"{self.rec_url}/api/watchlist").json()
            self.assertIn("Beta", wl_rec["streamers"])
            self.assertNotIn("Alpha", wl_rec["streamers"])

            r_set = client.post(f"{self.media_url}/api/watchlist/settings", json={"view": "list", "sort": "newest"})
            self.assertEqual(r_set.status_code, 200)
            wl_rec = client.get(f"{self.rec_url}/api/watchlist").json()
            self.assertEqual(wl_rec["settings"]["view"], "list")
            self.assertEqual(wl_rec["settings"]["sort"], "newest")

            r_imp = client.post(
                f"{self.media_url}/api/watchlist/import",
                json={
                    "mode": "merge",
                    "data": {
                        "items": [{"url": "https://example.com/imported", "title": "Imported Item", "channel": "ImpCh", "thumbnail": "https://example.com/imp.jpg"}],
                        "folders": [{"id": "fld_imp", "name": "ImportedFolder", "color": "#8b5cf6"}],
                        "streamers": ["Gamma"],
                    },
                },
            )
            self.assertEqual(r_imp.status_code, 200)
            self.assertEqual(r_imp.json()["imported"], 1)
            wl_rec = client.get(f"{self.rec_url}/api/watchlist").json()
            state_rec = client.get(f"{self.rec_url}/api/state").json()["watchlist"]
            self.assertEqual(wl_rec, state_rec)
            self.assertEqual(len(wl_rec["items"]), 3)
            self.assertIn("Gamma", wl_rec["streamers"])

            # --- 2. Recorder Server -> Media Server ---
            r_rec_item = client.post(
                f"{self.rec_url}/api/watchlist/items",
                json={
                    "url": "zukivors_20261129_110000_part02.mp4",
                    "title": "Created On Recorder",
                    "channel": "zukivors",
                },
            )
            self.assertEqual(r_rec_item.status_code, 201)
            rec_id = r_rec_item.json()["item"]["id"]

            r_rec_edit = client.put(f"{self.rec_url}/api/watchlist/items/{rec_id}", json={"memo": "edited via recorder"})
            self.assertEqual(r_rec_edit.status_code, 200)

            wl_media = client.get(f"{self.media_url}/api/watchlist").json()
            self.assertEqual(wl_media["items"][0]["id"], rec_id)
            self.assertEqual(wl_media["items"][0]["memo"], "edited via recorder")

            # Reorder, delete, restore, streamer delete, settings, folder delete on Recorder -> Media
            self.assertEqual(
                client.post(f"{self.rec_url}/api/watchlist/items/reorder", json={"source_id": id1, "target_id": rec_id, "insert_before": True}).status_code,
                200,
            )
            wl_media = client.get(f"{self.media_url}/api/watchlist").json()
            self.assertEqual(wl_media["items"][0]["id"], id1)

            del_rec = client.delete(f"{self.rec_url}/api/watchlist/items/{rec_id}")
            self.assertEqual(del_rec.status_code, 200)
            self.assertNotIn(rec_id, [it["id"] for it in client.get(f"{self.media_url}/api/watchlist").json()["items"]])

            self.assertEqual(
                client.post(f"{self.rec_url}/api/watchlist/items/restore", json={"item": del_rec.json()["item"], "index": 0}).status_code,
                200,
            )
            self.assertEqual(client.get(f"{self.media_url}/api/watchlist").json()["items"][0]["id"], rec_id)

            self.assertEqual(client.delete(f"{self.rec_url}/api/watchlist/streamers/Beta").status_code, 200)
            self.assertEqual(client.post(f"{self.rec_url}/api/watchlist/settings", json={"view": "grid", "sort": "manual"}).status_code, 200)
            self.assertEqual(client.delete(f"{self.rec_url}/api/watchlist/folders/{fid}").status_code, 200)

            wl_media_final = client.get(f"{self.media_url}/api/watchlist").json()
            wl_rec_final = client.get(f"{self.rec_url}/api/watchlist").json()
            self.assertEqual(wl_media_final, wl_rec_final)
            self.assertNotIn("Beta", wl_media_final["streamers"])
            self.assertEqual(wl_media_final["settings"]["view"], "grid")
            self.assertEqual(wl_media_final["settings"]["sort"], "manual")
            self.assertNotIn(fid, [f["id"] for f in wl_media_final["folders"]])

    def test_cached_watchlist_thumbs_identical_on_both_servers_and_head_on_media(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00\x01\x02\x03" * 32
        thumb_name = "deadbeef0123456789ab.png"
        self.ctx.watchlist.thumbs_dir.mkdir(parents=True, exist_ok=True)
        (self.ctx.watchlist.thumbs_dir / thumb_name).write_bytes(png_bytes)

        with httpx.Client(timeout=5.0) as client:
            r_rec = client.get(f"{self.rec_url}/api/watchlist/thumbs/{thumb_name}")
            r_med = client.get(f"{self.media_url}/api/watchlist/thumbs/{thumb_name}")
            r_head = client.head(f"{self.media_url}/api/watchlist/thumbs/{thumb_name}")

            self.assertEqual(r_rec.status_code, 200)
            self.assertEqual(r_med.status_code, 200)
            self.assertEqual(r_head.status_code, 200)

            self.assertEqual(r_rec.content, png_bytes)
            self.assertEqual(r_med.content, png_bytes)
            self.assertEqual(r_rec.headers.get("content-type"), "image/png")
            self.assertEqual(r_med.headers.get("content-type"), "image/png")
            self.assertEqual(r_head.headers.get("content-type"), "image/png")
            self.assertEqual(r_head.headers.get("content-length"), str(len(png_bytes)))
            self.assertEqual(r_head.content, b"")


class TestBidirectionalSseSyncAndTeardown(_DualServerTestBase):
    def test_realtime_bidirectional_sse_sync_and_clean_media_stop_teardown(self) -> None:
        with httpx.Client(timeout=5.0) as client:
            # Pre-seed an initial item so watchlist_snapshot has concrete content
            seed = client.post(
                f"{self.rec_url}/api/watchlist/items",
                json={"url": "zukivors_20261129_090000_part01.mp4", "title": "Seed Video", "channel": "zukivors"},
            )
            self.assertEqual(seed.status_code, 201)
            seed_id = seed.json()["item"]["id"]

            media_sse = _SseClient("127.0.0.1", self.media_port, "/api/events")
            rec_sse = _SseClient("127.0.0.1", self.rec_port, "/api/events")
            try:
                self.assertEqual(media_sse.status, 200)
                self.assertIn("text/event-stream", media_sse.content_type)
                self.assertEqual(rec_sse.status, 200)
                self.assertIn("text/event-stream", rec_sse.content_type)

                # Initial snapshot on both streams
                _, m_snap = media_sse.wait_for_event("watchlist_snapshot", timeout=2.0)
                self.assertEqual([it["id"] for it in m_snap["items"]], [seed_id])
                _, r_snap = rec_sse.wait_for_event("snapshot", timeout=2.0)
                self.assertIn("watchlist", r_snap)

                # 1. Recorder mutations -> Media SSE receives watchlist_update immediately
                r_add = client.post(
                    f"{self.rec_url}/api/watchlist/items",
                    json={"url": "zukivors_20261129_100000_part01.mp4", "title": "Rec Added", "channel": "zukivors"},
                )
                self.assertEqual(r_add.status_code, 201)
                new_id = r_add.json()["item"]["id"]
                _, m_upd1 = media_sse.wait_for_event(
                    "watchlist_update",
                    predicate=lambda p: any(it["id"] == new_id for it in p.get("items", [])),
                    timeout=2.0,
                )
                self.assertEqual(m_upd1["items"][0]["title"], "Rec Added")

                r_put = client.put(f"{self.rec_url}/api/watchlist/items/{new_id}", json={"title": "Rec Edited"})
                self.assertEqual(r_put.status_code, 200)
                _, m_upd2 = media_sse.wait_for_event(
                    "watchlist_update",
                    predicate=lambda p: any(it["id"] == new_id and it["title"] == "Rec Edited" for it in p.get("items", [])),
                    timeout=2.0,
                )
                self.assertTrue(any(it["title"] == "Rec Edited" for it in m_upd2["items"]))

                r_fld = client.post(f"{self.rec_url}/api/watchlist/folders", json={"name": "SSE Folder", "color": "#06b6d4"})
                self.assertEqual(r_fld.status_code, 201)
                fid = r_fld.json()["folder"]["id"]
                _, m_upd3 = media_sse.wait_for_event(
                    "watchlist_update",
                    predicate=lambda p: any(f["id"] == fid for f in p.get("folders", [])),
                    timeout=2.0,
                )
                self.assertTrue(any(f["name"] == "SSE Folder" for f in m_upd3["folders"]))

                r_del = client.delete(f"{self.rec_url}/api/watchlist/items/{new_id}")
                self.assertEqual(r_del.status_code, 200)
                _, m_upd4 = media_sse.wait_for_event(
                    "watchlist_update",
                    predicate=lambda p: all(it["id"] != new_id for it in p.get("items", [])),
                    timeout=2.0,
                )
                self.assertFalse(any(it["id"] == new_id for it in m_upd4["items"]))

                # Drain any earlier watchlist_update events on rec_sse before testing Media -> Recorder
                while not rec_sse.events.empty():
                    rec_sse.events.get_nowait()

                # 2. Media mutation -> Recorder SSE receives watchlist_update immediately
                m_add = client.post(
                    f"{self.media_url}/api/watchlist/items",
                    json={"url": "zukivors_20261129_120000_part01.mp4", "title": "Media Added", "channel": "zukivors"},
                )
                self.assertEqual(m_add.status_code, 201)
                m_id = m_add.json()["item"]["id"]
                _, r_upd = rec_sse.wait_for_event(
                    "watchlist_update",
                    predicate=lambda p: any(it["id"] == m_id for it in p.get("items", [])),
                    timeout=2.0,
                )
                self.assertEqual(r_upd["items"][0]["title"], "Media Added")

                # 3. Clean teardown: ctx.media.stop() wakes & closes Media SSE < 2s without closing ctx.events
                t0 = time.monotonic()
                self.ctx.media.stop()
                closed_in_time = media_sse.eof.wait(timeout=2.0)
                elapsed = time.monotonic() - t0
                self.assertTrue(closed_in_time, "Media SSE client did not close within 2s after ctx.media.stop()")
                self.assertLess(elapsed, 2.0)
                self.assertFalse(self.ctx.events._closed)

                # Recorder SSE must continue receiving updates after Media Server stopped
                after_stop = client.post(
                    f"{self.rec_url}/api/watchlist/items",
                    json={"url": "zukivors_20261129_130000_part01.mp4", "title": "After Media Stop", "channel": "zukivors"},
                )
                self.assertEqual(after_stop.status_code, 201)
                after_id = after_stop.json()["item"]["id"]
                _, r_after = rec_sse.wait_for_event(
                    "watchlist_update",
                    predicate=lambda p: any(it["id"] == after_id for it in p.get("items", [])),
                    timeout=2.0,
                )
                self.assertEqual(r_after["items"][0]["title"], "After Media Stop")
            finally:
                media_sse.close()
                rec_sse.close()


class TestLocalMediaResolutionAndSecurity(_DualServerTestBase):
    def test_resolve_media_path_variants_and_rejection_rules(self) -> None:
        z_dir = self.rec_dir / "zukivors"
        z_dir.mkdir(parents=True, exist_ok=True)
        mp4_path = z_dir / "zukivors_20261129_100000_part01.mp4"
        ts_path = z_dir / "zukivors_20261129_100000_part01.ts"
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x11" * 2048
        mp4_path.write_bytes(mp4_bytes)
        ts_path.write_bytes(b"\x47" * 1024)

        outside_mp4 = self.base / "outside.mp4"
        outside_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x22" * 512)
        secret_mp4 = self.base / "secret.mp4"
        secret_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x33" * 512)

        rel_id = "zukivors/zukivors_20261129_100000_part01.mp4"
        MutedRangesStore(self.base / "media_muted_ranges.json").save_ranges(rel_id, [[10.0, 25.0]])

        with httpx.Client(timeout=5.0) as client:
            r_prog = client.post(
                f"{self.media_url}/api/progress",
                json={"id": rel_id, "position": 42.5, "duration": 300},
            )
            self.assertEqual(r_prog.status_code, 200)

            variants = [
                "zukivors/zukivors_20261129_100000_part01.mp4",
                "./recordings/zukivors/zukivors_20261129_100000_part01.mp4",
                "recordings/zukivors/zukivors_20261129_100000_part01.mp4",
                str(mp4_path),
                mp4_path.as_uri(),
            ]
            for variant in variants:
                with self.subTest(variant=variant):
                    resp = client.post(f"{self.media_url}/api/watchlist/resolve-media", json={"path": variant})
                    self.assertEqual(resp.status_code, 200)
                    data = resp.json()
                    self.assertTrue(data["streamable"], f"Expected streamable=True for {variant}: {data}")
                    video = data["video"]
                    self.assertEqual(video["id"], rel_id)
                    self.assertTrue(video["stream_url"].startswith("/api/stream/"))
                    self.assertTrue(video["thumb_url"].startswith("/api/thumb/"))
                    self.assertTrue(video["preview_url"].startswith("/api/preview/"))
                    self.assertEqual(video["position"], 42.5)
                    self.assertEqual(video["muted_ranges"], [[10.0, 25.0]])

            # Unconverted .ts -> unsupported_format
            r_ts = client.post(
                f"{self.media_url}/api/watchlist/resolve-media",
                json={"path": "zukivors/zukivors_20261129_100000_part01.ts"},
            )
            self.assertEqual(r_ts.status_code, 200)
            self.assertFalse(r_ts.json()["streamable"])
            self.assertEqual(r_ts.json()["reason"], "unsupported_format")

            # External MP4 outside output_dir -> streamable: False
            r_ext = client.post(f"{self.media_url}/api/watchlist/resolve-media", json={"path": str(outside_mp4)})
            self.assertEqual(r_ext.status_code, 200)
            self.assertFalse(r_ext.json()["streamable"])

            # Traversal -> streamable: False
            r_trav = client.post(f"{self.media_url}/api/watchlist/resolve-media", json={"path": "../secret.mp4"})
            self.assertEqual(r_trav.status_code, 200)
            self.assertFalse(r_trav.json()["streamable"])

    def test_shared_static_assets_and_security_boundaries(self) -> None:
        expected_shared = {
            "/shared/watchlist_component.js": ("javascript", (PROJECT_ROOT / "shared_web" / "watchlist_component.js").read_bytes()),
            "/shared/watchlist.css": ("text/css", (PROJECT_ROOT / "shared_web" / "watchlist.css").read_bytes()),
            "/shared/tab_hash.js": ("javascript", (PROJECT_ROOT / "shared_web" / "tab_hash.js").read_bytes()),
        }

        with httpx.Client(timeout=5.0) as client:
            for port_name, base_url in (("recorder", self.rec_url), ("media", self.media_url)):
                for path, (ctype_sub, expected_bytes) in expected_shared.items():
                    with self.subTest(server=port_name, path=path):
                        r = client.get(f"{base_url}{path}")
                        self.assertEqual(r.status_code, 200)
                        self.assertIn(ctype_sub, r.headers.get("content-type", ""))
                        self.assertEqual(r.content, expected_bytes)

            # Raw path traversal checks on /shared/ (use http.client so '..' is not stripped client-side)
            for port_name, port in (("recorder", self.rec_port), ("media", self.media_port)):
                for trav_path in ("/shared/../config.json", "/shared/..%2fconfig.json"):
                    with self.subTest(server=port_name, trav_path=trav_path):
                        status, _, _ = self._raw_get(port, trav_path)
                        self.assertIn(status, (403, 404))
                        self.assertNotEqual(status, 200)

            # POST /api/watchlist/open-local blocks traversal and non-video files outside allowed roots
            with tempfile.TemporaryDirectory() as external_td:
                ext_dir = Path(external_td)
                ext_exe = ext_dir / "payload.exe"
                ext_bat = ext_dir / "script.bat"
                ext_txt = ext_dir / "notes.txt"
                for fp in (ext_exe, ext_bat, ext_txt):
                    fp.write_text("blocked", encoding="utf-8")

                with patch("app.watchlist_http.open_with_default_app", return_value=(True, "mock")) as mock_open:
                    for base_url in (self.rec_url, self.media_url):
                        for blocked_path in ("../../config.json", str(ext_exe), str(ext_bat), str(ext_txt)):
                            r_blk = client.post(f"{base_url}/api/watchlist/open-local", json={"path": blocked_path})
                            self.assertEqual(r_blk.status_code, 404, f"Expected 404 for {blocked_path} on {base_url}")
                    mock_open.assert_not_called()

            # Existing Media Server traversal protections on /api/delete and /api/stream/
            outside_mp4 = self.base / "outside.mp4"
            outside_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x44" * 256)

            r_del_trav = client.post(f"{self.media_url}/api/delete", json={"id": "../outside.mp4"})
            self.assertEqual(r_del_trav.status_code, 400)
            self.assertTrue(outside_mp4.exists())

            for stream_trav in ("/api/stream/../outside.mp4", "/api/stream/..%2foutside.mp4"):
                status, _, _ = self._raw_get(self.media_port, stream_trav)
                self.assertIn(status, (400, 404))
                self.assertNotEqual(status, 200)


class TestFrontendAssetSanity(unittest.TestCase):
    def test_webapp_index_html_contract(self) -> None:
        html_text = (PROJECT_ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
        dom = _DomInspector()
        dom.feed(html_text)
        dom.close()

        self.assertTrue(
            any(lnk.get("rel") == "stylesheet" and lnk.get("href") == "/shared/watchlist.css" for lnk in dom.links),
            "webapp/index.html must reference /shared/watchlist.css",
        )
        self.assertIn("watchlistMount", dom.elements_by_id)
        self.assertIn("btnTopbarRefresh", dom.elements_by_id)
        self.assertNotIn("btnTopbarRestart", dom.elements_by_id)
        self.assertIn("serverPopover", dom.elements_by_id)
        self.assertIn("btnPopRestart", dom.elements_by_id)
        self.assertIn("serverPopover", dom.elements_by_id["btnPopRestart"]["ancestors"])
        for removed_id in ("chkVodAutoEnqueue", "chkPatreonAutoEnqueue", "chkPatreonSkipDup", "chkPatreonEmbeds"):
            self.assertNotIn(removed_id, dom.elements_by_id)
        for settings_id in ("setVodAutoEnqueue", "setPatreonAutoEnqueue", "setWatchlistAutoAdd", "setPatreonSkipDup", "setPatreonEmbeds"):
            self.assertIn(settings_id, dom.elements_by_id)
            self.assertIn("tab-settings", dom.elements_by_id[settings_id]["ancestors"])

    def test_auto_paste_settings_defaults_and_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ctx = UnifiedAppContext(config_path=base / "config.json", start_background_threads=False)
            try:
                cfg = ctx.config.get_all()
                self.assertTrue(cfg["vod_auto_enqueue"])
                self.assertTrue(cfg["patreon_auto_enqueue"])
                self.assertTrue(cfg["watchlist_auto_add_on_paste"])
                self.assertTrue(ctx.watchlist.get_state()["settings"]["auto_add_on_paste"])

                ctx.config.update({"watchlist_auto_add_on_paste": False})
                self.assertFalse(ctx.watchlist.get_state()["settings"]["auto_add_on_paste"])
            finally:
                ctx.shutdown()

    def test_media_web_index_html_contract(self) -> None:
        html_text = (PROJECT_ROOT / "media_web" / "index.html").read_text(encoding="utf-8")
        dom = _DomInspector()
        dom.feed(html_text)
        dom.close()

        self.assertTrue(
            any(lnk.get("rel") == "stylesheet" and lnk.get("href") == "/shared/watchlist.css" for lnk in dom.links),
            "media_web/index.html must reference /shared/watchlist.css",
        )
        self.assertTrue(
            any(sc.get("type") == "module" and sc.get("src") == "/app.js" for sc in dom.scripts),
            "media_web/index.html must load /app.js with type='module'",
        )
        self.assertIn("archive", dom.media_tabs)
        self.assertIn("watchlist", dom.media_tabs)
        self.assertEqual(dom.media_tabs["archive"]["ancestors"], dom.media_tabs["watchlist"]["ancestors"])
        self.assertNotIn("badgeMediaWatchlist", dom.elements_by_id)
        self.assertIn("mediaWatchlistMount", dom.elements_by_id)


if __name__ == "__main__":
    unittest.main()
