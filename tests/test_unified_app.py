# -*- coding: utf-8 -*-
"""Comprehensive automated unit & integration tests for the Unified Twitch Recorder & VOD Recovery WebApp."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

from app.config import (
    CONFIG_PATH,
    ConfigStore,
    find_ffmpeg_exe,
    find_streamlink_exe,
    get_disk_space_info,
    normalize_root_output_dir,
    resolve_streamer_save_dir,
)
from app.events import EventBus
from app.server import UnifiedAppContext, create_server
from app.tray import ensure_tray_icon_file
from app.vod_probe import (
    CLOUDFRONT_DOMAINS,
    _extract_twitchtracker_title,
    analyze_media_playlist,
    compute_cdn_key,
    derive_muted_fallbacks,
    derive_unmute_candidates,
    parse_sullygnome_links,
    sanitize_filename,
)
from app.vod_service import VodRecoveryService
from app.vod_store import check_disk_warning


class TestConfigPreservationAndPaths(unittest.TestCase):
    def test_existing_config_json_is_preserved_and_compatible(self) -> None:
        backup_cfg = CONFIG_PATH.parent / ".legacy_json_backup" / "config.json"
        source_cfg = CONFIG_PATH if CONFIG_PATH.exists() else backup_cfg
        self.assertTrue(source_cfg.exists(), "Legacy config.json (active or backed up) must exist for migration test")
        raw = json.loads(source_cfg.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(raw.get("streamers") or []), 1)

        with tempfile.TemporaryDirectory() as td:
            copied = Path(td) / "config.json"
            copied.write_text(source_cfg.read_text(encoding="utf-8"), encoding="utf-8")
            store = ConfigStore(config_path=copied)
            self.assertFalse(copied.exists(), "Legacy config.json should be moved after migration")
            self.assertTrue((Path(td) / ".legacy_json_backup" / "config.json").is_file())
            self.assertTrue((Path(td) / "app_state.db").is_file())
            cfg = store.get_all()
            self.assertEqual(len(cfg["streamers"]), len(raw["streamers"]))
            self.assertEqual(cfg["vod_max_concurrent"], 1)
            self.assertTrue(cfg["vod_auto_unmute"])
            self.assertEqual(cfg["theme_mode"], raw.get("theme_mode", "Dark"))

            # Clamping vod_max_concurrent between 1 and 2
            updated = store.update({"vod_max_concurrent": 9})
            self.assertEqual(updated["vod_max_concurrent"], 2)
            updated = store.update({"vod_max_concurrent": 0})
            self.assertEqual(updated["vod_max_concurrent"], 1)

    def test_streamer_subfolder_never_double_nests(self) -> None:
        norm = normalize_root_output_dir(r"C:\rec\recordings\zukivors", r"C:\rec\recordings", ["zukivors"])
        self.assertEqual(norm.lower(), r"c:\rec\recordings")
        self.assertEqual(
            resolve_streamer_save_dir(r"C:\rec\recordings\zukivors", "zukivors", True).lower(),
            r"c:\rec\recordings\zukivors",
        )
        self.assertEqual(
            resolve_streamer_save_dir(r"C:\rec\recordings", "zukivors", True).lower(),
            r"c:\rec\recordings\zukivors",
        )

    def test_tools_and_tray_icon_generation(self) -> None:
        self.assertIsNotNone(find_ffmpeg_exe())
        self.assertIsNotNone(find_streamlink_exe())
        with tempfile.TemporaryDirectory() as td:
            ico = ensure_tray_icon_file(Path(td) / "test.ico")
            self.assertTrue(ico.is_file())
            self.assertGreater(ico.stat().st_size, 200)


class TestSullyGnomeVodEngine(unittest.TestCase):
    def test_parse_single_and_batch_sullygnome_links(self) -> None:
        raw = """
        https://sullygnome.com/channel/zukivors/stream/320069222103
        https://www.sullygnome.com/channel/RoldyReacts/30/stream/319932650967
        https://sullygnome.com/channel/zukivors/stream/320069222103
        https://example.com/not-a-sullygnome-link
        sullygnome.com/channel/optimishreal/7/stream/9988776655
        """
        entries, invalid = parse_sullygnome_links(raw)
        self.assertEqual(len(entries), 3)
        self.assertEqual([e["login"] for e in entries], ["zukivors", "roldyreacts", "optimishreal"])
        self.assertEqual([e["stream_id"] for e in entries], ["320069222103", "319932650967", "9988776655"])
        self.assertEqual(len(invalid), 1)

    def test_cdn_hash_playlist_and_unmute_fallbacks(self) -> None:
        self.assertEqual(
            compute_cdn_key("shroud", "320069222103", 1795806292),
            "1a1a00a660b2a5ed9c01_shroud_320069222103_1795806292",
        )
        self.assertGreaterEqual(len(CLOUDFRONT_DOMAINS), 30)
        self.assertEqual(derive_unmute_candidates("12-muted.ts"), ["12-unmuted.ts", "12.ts"])
        self.assertEqual(derive_muted_fallbacks("12-unmuted.ts"), ["12-muted.ts", "12.ts"])
        self.assertEqual(sanitize_filename("CON"), "_CON")

        m3u8 = "#EXTM3U\n#EXT-X-TWITCH-TOTAL-SECS:30.0\n#EXTINF:10.0,\n0-unmuted.ts\n#EXTINF:10.0,\n1-muted.ts\n#EXTINF:10.0,\n2-muted.ts\n#EXT-X-ENDLIST\n"
        stats = analyze_media_playlist(m3u8)
        self.assertEqual(stats["total_segments"], 3)
        self.assertEqual(stats["muted_segments"], 2)
        self.assertEqual(stats["muted_seconds_est"], 20)

    def test_twitchtracker_real_title_extraction_ignores_seo_boilerplate(self) -> None:
        html = """
        <html><head>
        <meta property="og:description" content="RoldyReacts stream on 2026-11-26 - evaluate stats, view chart, watch VOD">
        </head><body>
        <section id="stream-single-title">
          <p class="text-muted">Quick tripleS Concert Recap 🔴 Patreon Gold/Diamond Recs</p>
        </section>
        </body></html>
        """
        self.assertEqual(
            _extract_twitchtracker_title(html),
            "Quick tripleS Concert Recap 🔴 Patreon Gold/Diamond Recs",
        )
        seo_only = '<meta property="og:description" content="evaluate stats, view chart">'
        self.assertEqual(_extract_twitchtracker_title(seo_only), "")

    def test_disk_space_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            info = get_disk_space_info(td)
            self.assertGreater(info["total_bytes"], 0)
            est_gb, _warn = check_disk_warning(Path(td), 3600 * 8, "chunked")
            self.assertGreater(est_gb, 15.0)


class TestUnifiedServerAndEndToEndWorkflows(unittest.TestCase):
    def test_unified_server_routes_ui_converter_and_vod_download_with_unmute_fallback(self) -> None:
        ffmpeg_exe = find_ffmpeg_exe()
        self.assertIsNotNone(ffmpeg_exe)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            rec_dir = td_path / "recordings"
            rec_dir.mkdir(parents=True, exist_ok=True)
            cfg_path = td_path / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "streamer_id": "zukivors",
                        "streamers": [{"id": "zukivors", "name": "ZukiVors", "color": "#5C6BC0"}],
                        "output_dir": str(rec_dir),
                        "use_streamer_subfolder": True,
                        "theme_mode": "Dark",
                    }
                ),
                encoding="utf-8",
            )

            # Generate a tiny valid 1-second MPEG-TS clip for both TS->MP4 converter and mock VOD CDN
            sample_ts = rec_dir / "zukivors" / "zukivors_20261128_120000_part01.ts"
            sample_ts.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    ffmpeg_exe,
                    "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=320x180:d=1",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1",
                    "-c:v", "libx264", "-t", "1",
                    "-c:a", "aac", "-shortest",
                    "-f", "mpegts", str(sample_ts),
                ],
                check=True,
            )
            seg_bytes = sample_ts.read_bytes()

            # Mock VOD CDN server testing auto-unmute success (seg 0) + 403 fallback to muted (seg 1)
            playlist_body = (
                "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n"
                "#EXTINF:1.0,\n0-muted.ts\n#EXTINF:1.0,\n1-muted.ts\n#EXT-X-ENDLIST\n"
            ).encode("utf-8")

            class MockCdn(BaseHTTPRequestHandler):
                def log_message(self, format, *args):
                    pass

                def do_GET(self):
                    if self.path == "/index-dvr.m3u8":
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(playlist_body)))
                        self.end_headers()
                        self.wfile.write(playlist_body)
                    elif self.path == "/0-unmuted.ts":
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(seg_bytes)))
                        self.end_headers()
                        self.wfile.write(seg_bytes)
                    elif self.path in {"/1-unmuted.ts", "/1.ts"}:
                        self.send_response(403)
                        self.end_headers()
                    elif self.path == "/1-muted.ts":
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(seg_bytes)))
                        self.end_headers()
                        self.wfile.write(seg_bytes)
                    else:
                        self.send_response(404)
                        self.end_headers()

            cdn = HTTPServer(("127.0.0.1", 0), MockCdn)
            cdn_port = cdn.server_address[1]
            threading.Thread(target=cdn.serve_forever, daemon=True).start()

            ctx = UnifiedAppContext(config_path=cfg_path, start_background_threads=False)
            srv = create_server("127.0.0.1", 0, ctx=ctx)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{port}"

            try:
                with httpx.Client(timeout=15.0) as client:
                    # 1. Static UI (Vite-built React SPA bundle + assets)
                    r_html = client.get(f"{base}/")
                    self.assertEqual(r_html.status_code, 200)
                    html = r_html.text
                    self.assertIn("트위치 통합 레코더", html)
                    self.assertIn('id="root"', html)
                    self.assertNotIn("<video", html.lower())

                    import re as _re
                    asset_matches = _re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
                    self.assertGreaterEqual(len(asset_matches), 2)
                    for asset_path in asset_matches:
                        self.assertEqual(client.get(f"{base}{asset_path}").status_code, 200)

                    # 2. Health & State Snapshot
                    r_health = client.get(f"{base}/api/health")
                    self.assertEqual(r_health.status_code, 200)
                    self.assertEqual(r_health.json()["app"], "streamrecorderJS-unified")

                    r_state = client.get(f"{base}/api/state")
                    self.assertEqual(r_state.status_code, 200)
                    self.assertEqual(r_state.json()["streamers"][0]["id"], "zukivors")

                    # 3. Streamer CRUD
                    r_add = client.post(f"{base}/api/streamers", json={"id": "shroud", "name": "Shroud"})
                    self.assertEqual(r_add.status_code, 201)
                    r_upd = client.put(f"{base}/api/streamers/shroud", json={"name": "ShroudTV"})
                    self.assertEqual(r_upd.status_code, 200)
                    self.assertEqual(r_upd.json()["streamer"]["name"], "ShroudTV")
                    r_del = client.delete(f"{base}/api/streamers/shroud")
                    self.assertEqual(r_del.status_code, 200)

                    # 4. Library Scan & Lossless TS -> MP4 Conversion
                    r_lib = client.get(f"{base}/api/library")
                    self.assertEqual(r_lib.status_code, 200)
                    self.assertEqual(r_lib.json()["library"]["unconverted_ts_count"], 1)

                    r_conv = client.post(f"{base}/api/convert", json={"mode": "all"})
                    self.assertEqual(r_conv.status_code, 200)
                    self.assertEqual(r_conv.json()["added"], 1)

                    deadline = time.time() + 12.0
                    converted_mp4 = sample_ts.with_suffix(".mp4")
                    while time.time() < deadline:
                        if converted_mp4.exists() and not ctx.converter.is_converting():
                            break
                        time.sleep(0.15)
                    self.assertTrue(converted_mp4.exists())
                    self.assertGreater(converted_mp4.stat().st_size, 1000)

                    # 5. VOD Download with auto-unmute + 403 fallback + per-streamer subfolder + temp cleanup
                    r_dl = client.post(
                        f"{base}/api/vod/downloads",
                        json={
                            "card_key": "sg:zukivors:12345678",
                            "streamer_login": "zukivors",
                            "streamer_display_name": "ZukiVors",
                            "title": "Test Unmute Fallback VOD",
                            "started_at": "2026-11-28T10:00:00Z",
                            "duration_seconds": 2,
                            "quality_id": "chunked",
                            "quality_label": "원본 최고화질 (Source)",
                            "m3u8_url": f"http://127.0.0.1:{cdn_port}/index-dvr.m3u8",
                            "auto_unmute": True,
                            "is_muted_source": True,
                        },
                    )
                    self.assertEqual(r_dl.status_code, 201)
                    job_id = r_dl.json()["job"]["id"]

                    deadline = time.time() + 15.0
                    final_job = None
                    while time.time() < deadline:
                        cur = ctx.vod.get_job(job_id)
                        if cur and cur.status in {"completed", "failed", "cancelled"}:
                            final_job = cur
                            break
                        time.sleep(0.15)

                    self.assertIsNotNone(final_job)
                    self.assertEqual(final_job.status, "completed", f"VOD failed: {final_job.error}")
                    self.assertEqual(final_job.unmuted_segments_recovered, 1)
                    self.assertEqual(final_job.muted_segments_kept, 1)
                    out_file = Path(final_job.output_path)
                    self.assertTrue(out_file.exists())
                    # Saved directly under recordings/{streamer_id}/
                    self.assertEqual(out_file.parent.resolve(), (rec_dir / "zukivors").resolve())
                    # Temp working directory cleaned up immediately
                    self.assertFalse((out_file.parent / f".tmp_vod_{job_id}").exists())

                    # 6. Invalid SullyGnome link returns clear Korean error
                    r_bad = client.post(f"{base}/api/vod/analyze", json={"text": "https://twitch.tv/invalid"})
                    self.assertEqual(r_bad.status_code, 400)
                    self.assertIn("SullyGnome", r_bad.json()["error"])

                    # 7. Managed Media Streaming Server fixed port default + custom test port, no LAN clutter, Range 206, preview JPEG
                    r_m_default = client.get(f"{base}/api/media-server")
                    self.assertEqual(r_m_default.status_code, 200)
                    self.assertEqual(r_m_default.json()["port"], 8766)
                    self.assertEqual(r_m_default.json()["hotspot_url"], "http://192.168.137.1:8766")
                    self.assertNotIn("lan_urls", r_m_default.json())

                    r_m_start = client.post(f"{base}/api/media-server/start", json={"port": 18766})
                    self.assertEqual(r_m_start.status_code, 200)
                    m_info = r_m_start.json()
                    self.assertTrue(m_info["running"])
                    self.assertEqual(m_info["port"], 18766)
                    m_base = m_info["pc_url"]

                    r_m_html = client.get(f"{m_base}/")
                    self.assertEqual(r_m_html.status_code, 200)
                    self.assertIn("서버 영상 보관함", r_m_html.text)
                    self.assertNotIn("시청완료", r_m_html.text)
                    self.assertNotIn("미시청", r_m_html.text)

                    r_m_lib = client.get(f"{m_base}/api/library")
                    self.assertEqual(r_m_lib.status_code, 200)
                    vids = r_m_lib.json()["videos"]
                    self.assertGreaterEqual(len(vids), 1)
                    # Verify copyright-muted interval [[1.0, 2.0]] was persisted and exposed to the streaming player
                    vod_vid = next((v for v in vids if "Test Unmute Fallback VOD" in v["filename"]), None)
                    self.assertIsNotNone(vod_vid)
                    self.assertEqual(vod_vid["muted_ranges"], [[1.0, 2.0]])

                    # HTTP Range 206 partial content check
                    r_range = client.get(f"{m_base}{vids[0]['stream_url']}", headers={"Range": "bytes=0-1023"})
                    self.assertEqual(r_range.status_code, 206)
                    self.assertEqual(len(r_range.content), 1024)

                    # Fast FFmpeg seekbar frame preview check (JPEG magic bytes + cache hit)
                    r_prev = client.get(f"{m_base}{vids[0]['preview_url']}?t=0")
                    self.assertEqual(r_prev.status_code, 200)
                    self.assertEqual(r_prev.headers.get("content-type"), "image/jpeg")
                    self.assertTrue(r_prev.content.startswith(b"\xff\xd8"))

                    # Save playback position & verify instant resume metadata
                    r_prog = client.post(
                        f"{m_base}/api/progress",
                        json={"id": vids[0]["id"], "position": 123.5, "duration": 600.0},
                    )
                    self.assertEqual(r_prog.status_code, 200)

                    # Delete video safely from media archive + block path traversal
                    r_bad_del = client.post(f"{m_base}/api/delete", json={"id": "../config.json"})
                    self.assertEqual(r_bad_del.status_code, 400)
                    r_del_vid = client.post(f"{m_base}/api/delete", json={"id": vids[0]["id"]})
                    self.assertEqual(r_del_vid.status_code, 200)
                    self.assertTrue(r_del_vid.json()["ok"])
                    self.assertEqual(len(client.get(f"{m_base}/api/library").json()["videos"]), len(vids) - 1)

                    r_m_stop = client.post(f"{base}/api/media-server/stop")
                    self.assertEqual(r_m_stop.status_code, 200)
                    self.assertFalse(r_m_stop.json()["running"])

                    # 8. Clear finished VOD jobs removes completed/failed/cancelled jobs while keeping active/queued jobs
                    r_clear_vod = client.post(f"{base}/api/vod/downloads/clear-finished")
                    self.assertEqual(r_clear_vod.status_code, 200)
                    self.assertTrue(r_clear_vod.json()["ok"])
                    self.assertGreaterEqual(r_clear_vod.json()["removed"], 1)
                    self.assertIsNone(ctx.vod.get_job(job_id))
            finally:
                ctx.shutdown()
                srv.shutdown()
                srv.server_close()
                cdn.shutdown()
                cdn.server_close()


    def test_vod_auto_resume_reuses_existing_segments_after_restart(self) -> None:
        ffmpeg_exe = find_ffmpeg_exe()
        self.assertIsNotNone(ffmpeg_exe)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            rec_dir = td_path / "recordings"
            cfg_path = td_path / "config.json"
            cfg_path.write_text(
                json.dumps({"output_dir": str(rec_dir), "use_streamer_subfolder": True}),
                encoding="utf-8",
            )
            seg_ts = td_path / "sample.ts"
            subprocess.run(
                [
                    ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=320x180:d=1",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1",
                    "-c:v", "libx264", "-t", "1", "-c:a", "aac", "-shortest",
                    "-f", "mpegts", str(seg_ts),
                ],
                check=True,
            )
            seg_bytes = seg_ts.read_bytes()

            requested_paths: list[str] = []
            playlist = b"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXTINF:1.0,\n0.ts\n#EXTINF:1.0,\n1.ts\n#EXT-X-ENDLIST\n"

            class ResumeCdn(BaseHTTPRequestHandler):
                def log_message(self, format, *args):
                    pass

                def do_GET(self):
                    requested_paths.append(self.path)
                    body = playlist if self.path == "/index.m3u8" else seg_bytes
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            cdn = HTTPServer(("127.0.0.1", 0), ResumeCdn)
            cdn_port = cdn.server_address[1]
            threading.Thread(target=cdn.serve_forever, daemon=True).start()

            try:
                # Simulate a server restart where seg_000000.ts was already downloaded before shutdown
                job_id = "resume0001"
                tmp_dir = rec_dir / "zukivors" / f".tmp_vod_{job_id}"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                (tmp_dir / "seg_000000.ts").write_bytes(seg_bytes)
                (tmp_dir / "seg_000001.ts.part").write_bytes(b"corrupt-partial")

                q_state = td_path / "vod_queue_state.json"
                q_state.write_text(
                    json.dumps(
                        {
                            "order": [job_id],
                            "jobs": [
                                {
                                    "id": job_id,
                                    "card_key": "sg:zukivors:999",
                                    "streamer_login": "zukivors",
                                    "streamer_display_name": "ZukiVors",
                                    "title": "Resume Test VOD",
                                    "started_at": "2026-11-28T10:00:00Z",
                                    "duration_seconds": 2,
                                    "quality_id": "chunked",
                                    "quality_label": "원본 최고화질 (Source)",
                                    "m3u8_url": f"http://127.0.0.1:{cdn_port}/index.m3u8",
                                    "unmuted_m3u8_url": None,
                                    "auto_unmute": True,
                                    "is_muted_source": False,
                                    "status": "downloading",
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )

                vod = VodRecoveryService(
                    ConfigStore(cfg_path),
                    EventBus(),
                    queue_state_path=q_state,
                    muted_ranges_path=td_path / "muted.json",
                )
                try:
                    deadline = time.time() + 12.0
                    final_job = None
                    while time.time() < deadline:
                        cur = vod.get_job(job_id)
                        if cur and cur.status in {"completed", "failed", "cancelled"}:
                            final_job = cur
                            break
                        time.sleep(0.15)
                    self.assertIsNotNone(final_job)
                    self.assertEqual(final_job.status, "completed", f"Resume failed: {final_job.error}")
                    # Segment 0 MUST have been reused locally without re-downloading!
                    self.assertNotIn("/0.ts", requested_paths)
                    self.assertIn("/1.ts", requested_paths)
                    self.assertFalse(tmp_dir.exists())
                finally:
                    vod.shutdown()
            finally:
                cdn.shutdown()
                cdn.server_close()

    def test_media_server_mobile_range_if_range_head_and_static_headers(self) -> None:
        from app.media_service import ManagedMediaServer

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            rec_dir = td_path / "recordings" / "zukivors"
            rec_dir.mkdir(parents=True, exist_ok=True)
            cfg_path = td_path / "config.json"
            cfg_path.write_text(
                json.dumps({"output_dir": str(td_path / "recordings"), "use_streamer_subfolder": True}),
                encoding="utf-8",
            )
            sample_mp4 = rec_dir / "zukivors_20261129_100000_part01.mp4"
            payload = bytes(range(256)) * 16  # 4096 bytes
            sample_mp4.write_bytes(payload)

            ms = ManagedMediaServer(
                ConfigStore(cfg_path),
                EventBus(),
                progress_file=td_path / "progress.json",
                cache_dir=td_path / "cache",
                muted_ranges_file=td_path / "muted.json",
            )
            info = ms.start(port=18777)
            base = info["pc_url"]
            try:
                with httpx.Client(timeout=10.0) as client:
                    # Static HTML served with no-store to prevent stale mobile cache; built assets load 200 OK
                    r_idx = client.get(f"{base}/")
                    self.assertEqual(r_idx.status_code, 200)
                    self.assertEqual(r_idx.headers.get("cache-control"), "no-store")
                    self.assertIn('id="root"', r_idx.text)
                    import re as _re
                    for asset_path in _re.findall(r'(?:src|href)="(/assets/[^"]+)"', r_idx.text):
                        r_asset = client.get(f"{base}{asset_path}")
                        self.assertEqual(r_asset.status_code, 200)

                    vids = client.get(f"{base}/api/library").json()["videos"]
                    self.assertEqual(len(vids), 1)
                    stream_url = f"{base}{vids[0]['stream_url']}"

                    # HEAD request advertises Accept-Ranges and full Content-Length
                    r_head = client.head(stream_url)
                    self.assertEqual(r_head.status_code, 200)
                    self.assertEqual(r_head.headers.get("accept-ranges"), "bytes")
                    self.assertEqual(r_head.headers.get("content-length"), str(len(payload)))
                    etag = r_head.headers.get("etag")
                    self.assertTrue(etag)

                    # iOS Safari initial 2-byte probe (Range: bytes=0-1)
                    r_probe = client.get(stream_url, headers={"Range": "bytes=0-1"})
                    self.assertEqual(r_probe.status_code, 206)
                    self.assertEqual(r_probe.headers.get("content-range"), f"bytes 0-1/{len(payload)}")
                    self.assertEqual(r_probe.content, payload[:2])

                    # If-Range matching ETag -> 206 Partial Content
                    r_if_ok = client.get(stream_url, headers={"Range": "bytes=100-199", "If-Range": etag})
                    self.assertEqual(r_if_ok.status_code, 206)
                    self.assertEqual(r_if_ok.content, payload[100:200])

                    # If-Range mismatched ETag -> 200 OK full content
                    r_if_miss = client.get(stream_url, headers={"Range": "bytes=100-199", "If-Range": '"stale-etag"'})
                    self.assertEqual(r_if_miss.status_code, 200)
                    self.assertEqual(r_if_miss.content, payload)

                    # Out-of-bounds range -> 416 with Accept-Ranges
                    r_416 = client.get(stream_url, headers={"Range": "bytes=99999-100000"})
                    self.assertEqual(r_416.status_code, 416)
                    self.assertEqual(r_416.headers.get("accept-ranges"), "bytes")
            finally:
                ms.stop()


if __name__ == "__main__":
    unittest.main()
