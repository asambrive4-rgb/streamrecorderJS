# -*- coding: utf-8 -*-
"""Unit & integration tests for Patreon Video-Only Downloader integration."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from app.config import ConfigStore
from app.events import EventBus
from app.patreon_auth import parse_netscape_cookies_to_dict, write_netscape_cookies
from app.patreon_parser import classify_yt_dlp_error, parse_patreon_urls
from app.patreon_service import PatreonDownloadService
from app.server import UnifiedAppContext, create_server


class TestPatreonParsingAndHelpers(unittest.TestCase):
    def test_parse_patreon_urls_mixed_valid_and_invalid(self) -> None:
        raw = """
        https://www.patreon.com/posts/my-cool-video-12345678
        patreon.com/c/creator_one/posts
        https://www.patreon.com/creator_two
        https://www.patreon.com/user?u=998877
        https://www.patreon.com/login
        https://example.com/watch?v=123
        not-a-url
        https://www.patreon.com/posts/my-cool-video-12345678
        """
        valid, invalid = parse_patreon_urls(raw)
        self.assertEqual(len(valid), 4)
        self.assertEqual(valid[0]["kind"], "post")
        self.assertEqual(valid[1]["kind"], "creator")
        self.assertEqual(valid[1]["creator_hint"], "creator_one")
        self.assertEqual(valid[2]["creator_hint"], "creator_two")
        self.assertEqual(valid[3]["creator_hint"], "user_998877")
        self.assertEqual(len(invalid), 3)

    def test_parse_youtube_urls(self) -> None:
        raw = """
        https://www.youtube.com/watch?v=dQw4w9WgXcQ
        https://youtu.be/dQw4w9WgXcQ
        youtube.com/shorts/abcdefghijk
        https://www.youtube.com/playlist?list=PLabc12345
        https://www.youtube.com/@somechannel/videos
        https://www.youtube.com/results?search_query=x
        https://www.youtube.com/watch
        https://www.youtube.com/playlist
        """
        valid, invalid = parse_patreon_urls(raw)
        self.assertEqual(len(valid), 4)
        self.assertEqual(len(invalid), 3)
        self.assertTrue(all(v["source"] == "youtube" for v in valid))
        self.assertEqual(valid[0]["kind"], "video")
        self.assertEqual(valid[0]["url"], "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(valid[1]["url"], "https://www.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(valid[2]["kind"], "playlist")
        self.assertEqual(valid[3]["kind"], "channel")
        self.assertEqual(valid[3]["creator_hint"], "@somechannel")

    def test_youtube_error_classification(self) -> None:
        code, msg = classify_yt_dlp_error("ERROR: Sign in to confirm your age", source="youtube")
        self.assertEqual(code, "auth_required")
        self.assertIn("YouTube", msg)

    def test_youtube_command_and_no_cookie_requirement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = ConfigStore(config_path=tmp_path / "config.json")
            svc = PatreonDownloadService(cfg, EventBus(), state_base_dir=tmp_path, start_worker=False)
            (tmp_path / ".patreon_cookies.txt").write_text("x", encoding="utf-8")
            svc.enqueue_urls(
                "https://youtu.be/dQw4w9WgXcQ\nhttps://www.youtube.com/playlist?list=PLabc12345",
                include_embeds=False,
            )
            jobs = svc.list_jobs()
            vid = svc.get_job(next(j["id"] for j in jobs if j["kind"] == "video"))
            pl = svc.get_job(next(j["id"] for j in jobs if j["kind"] == "playlist"))
            assert vid is not None and pl is not None
            self.assertEqual(vid.source, "youtube")
            tmpd = tmp_path / "t"
            c1 = svc._build_yt_dlp_command(vid, tmp_path, tmpd)
            self.assertNotIn("--cookies", c1)
            self.assertNotIn("--match-filter", c1)
            self.assertIn("--no-playlist", c1)
            c2 = svc._build_yt_dlp_command(pl, tmp_path, tmpd)
            self.assertIn("--ignore-errors", c2)
            self.assertNotIn("--no-playlist", c2)

    def test_classify_yt_dlp_errors(self) -> None:
        code, _ = classify_yt_dlp_error("ERROR: HTTP Error 401: Unauthorized")
        self.assertEqual(code, "auth_required")

        code, _ = classify_yt_dlp_error("ERROR: This post is for patrons only (HTTP Error 403)")
        self.assertEqual(code, "access_denied")

        code, _ = classify_yt_dlp_error("ERROR: HTTP Error 404: Not Found")
        self.assertEqual(code, "not_found")

        code, _ = classify_yt_dlp_error("ERROR: No video formats found!")
        self.assertEqual(code, "no_video")

    def test_netscape_cookie_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".patreon_cookies.txt"
            write_netscape_cookies(
                [
                    {
                        "domain": ".patreon.com",
                        "name": "session_id",
                        "value": "abc1234567890xyz",
                        "path": "/",
                        "secure": True,
                        "expires": 1999999999,
                    }
                ],
                p,
            )
            jar = parse_netscape_cookies_to_dict(p)
            self.assertEqual(jar.get("session_id"), "abc1234567890xyz")


class TestPatreonServiceAndServerIntegration(unittest.TestCase):
    def test_video_only_command_flags_and_embed_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = ConfigStore(config_path=tmp_path / "config.json")
            bus = EventBus()
            svc = PatreonDownloadService(cfg, bus, state_base_dir=tmp_path, start_worker=False)

            res = svc.enqueue_urls(
                "https://www.patreon.com/posts/test-video-12345\nhttps://invalid.example.com/foo",
                skip_duplicates=True,
                include_embeds=False,
            )
            self.assertEqual(res["added"], 1)
            self.assertEqual(res["invalid"], 1)

            jobs = svc.list_jobs()
            self.assertEqual(len(jobs), 2)
            bad_job = next(j for j in jobs if j["kind"] == "invalid")
            good_job = next(j for j in jobs if j["kind"] == "post")
            self.assertEqual(bad_job["status"], "failed")
            self.assertEqual(bad_job["error_code"], "invalid_url")
            self.assertEqual(good_job["status"], "queued")

            job_obj = svc.get_job(good_job["id"])
            assert job_obj is not None
            cmd = svc._build_yt_dlp_command(job_obj, tmp_path / "recordings", tmp_path / "recordings" / ".tmp_patreon_test")
            self.assertIn("--merge-output-format", cmd)
            self.assertIn("mp4", cmd)
            self.assertIn("--concurrent-fragments", cmd)
            self.assertIn("8", cmd)
            self.assertIn("--no-write-thumbnail", cmd)
            self.assertIn("--no-write-description", cmd)
            self.assertIn("--download-archive", cmd)
            self.assertIn("--match-filter", cmd)
            self.assertTrue(any(arg.startswith("temp:") and ".tmp_patreon_test" in arg for arg in cmd))

            # With include_embeds=True, no extractor match-filter
            job_obj.include_embeds = True
            cmd_embeds = svc._build_yt_dlp_command(job_obj, tmp_path / "recordings", tmp_path / "recordings" / ".tmp_patreon_test")
            self.assertNotIn("--match-filter", cmd_embeds)

    def test_server_routes_shutdown_guard_and_twitch_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rec_dir = tmp_path / "recordings"
            rec_dir.mkdir(parents=True, exist_ok=True)
            cfg_path = tmp_path / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "output_dir": str(rec_dir),
                        "streamers": [{"id": "zukivors", "name": "ZukiVors", "color": "#3182F6"}],
                    }
                ),
                encoding="utf-8",
            )

            ctx = UnifiedAppContext(config_path=cfg_path, start_background_threads=False)
            srv = create_server(host="127.0.0.1", port=0, ctx=ctx)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Snapshot includes patreon fields & preserves twitch streamers untouched
                snap = requests.get(f"{base}/api/state", timeout=5).json()
                self.assertIn("patreon_auth", snap)
                self.assertIn("patreon_jobs", snap)
                self.assertIn("patreon_creators", snap)
                self.assertEqual([s["id"] for s in snap["streamers"]], ["zukivors"])

                # 2. Enqueue mixed valid + invalid URLs
                r = requests.post(
                    f"{base}/api/patreon/downloads",
                    json={"text": "https://www.patreon.com/c/somecreator\nnot-patreon.com/abc"},
                    timeout=5,
                )
                self.assertEqual(r.status_code, 201)
                data = r.json()
                self.assertEqual(data["added"], 1)
                self.assertEqual(data["invalid"], 1)

                # 3. Twitch streamer list is STILL untouched (no Patreon creator mixed in)
                snap2 = requests.get(f"{base}/api/state", timeout=5).json()
                self.assertEqual([s["id"] for s in snap2["streamers"]], ["zukivors"])

                # 4. Safe shutdown returns 409 Conflict while Patreon job is queued
                r_shut = requests.post(f"{base}/api/system/shutdown", json={"force": False}, timeout=5)
                self.assertEqual(r_shut.status_code, 409)
                self.assertEqual(r_shut.json()["active"]["patreon_active_count"], 1)

                # 5. Cancel queued job -> shutdown guard clears
                good_id = next(j["id"] for j in data["jobs"] if j["kind"] == "creator")
                r_cancel = requests.post(f"{base}/api/patreon/downloads/{good_id}/cancel", json={}, timeout=5)
                self.assertEqual(r_cancel.status_code, 200)
                self.assertEqual(r_cancel.json()["job"]["status"], "cancelled")

                health = requests.get(f"{base}/api/health", timeout=5).json()
                self.assertEqual(health["patreon_active_count"], 0)
                self.assertFalse(health["has_active_work"])

                # 6. Clear finished removes both failed & cancelled
                r_clr = requests.post(f"{base}/api/patreon/downloads/clear-finished", json={}, timeout=5)
                self.assertEqual(r_clr.status_code, 200)
                self.assertEqual(r_clr.json()["removed"], 2)

                # 7. Manual cookie fallback validation (mocking Patreon API)
                with patch("app.patreon_service.requests.get") as mock_get:
                    mock_get.return_value.status_code = 200
                    mock_get.return_value.json.return_value = {
                        "data": {"id": "42", "attributes": {"full_name": "Test Patron", "email": "test@example.com"}}
                    }
                    r_ck = requests.post(
                        f"{base}/api/patreon/auth/cookie",
                        json={"cookie": "session_id=valid_mock_session_value_123456"},
                        timeout=5,
                    )
                    self.assertEqual(r_ck.status_code, 200)
                    self.assertTrue(r_ck.json()["auth"]["authenticated"])
                    self.assertEqual(r_ck.json()["auth"]["user_name"], "Test Patron")

                # 8. Logout clears auth
                r_out = requests.post(f"{base}/api/patreon/auth/logout", json={}, timeout=5)
                self.assertEqual(r_out.status_code, 200)
                self.assertFalse(r_out.json()["auth"]["authenticated"])

                # 9. Frontend SPA bundle includes Patreon tab & API integration
                html = requests.get(f"{base}/", timeout=5).text
                self.assertIn('id="root"', html)
                import re as _re
                js_match = _re.search(r'src="(/assets/[^"]+\.js)"', html)
                self.assertIsNotNone(js_match)
                js_body = requests.get(f"{base}{js_match.group(1)}", timeout=5).text
                self.assertIn("Patreon", js_body)
                self.assertIn("/api/patreon/auth/login", js_body)

                # 10. Direct Patreaction stream enqueue + validation
                r_bad = requests.post(
                    f"{base}/api/patreon/downloads/direct",
                    json={"url": "javascript:alert(1)"},
                    timeout=5,
                )
                self.assertEqual(r_bad.status_code, 400)

                r_direct = requests.post(
                    f"{base}/api/patreon/downloads/direct",
                    json={
                        "url": "https://stream.mux.com/abc123.m3u8",
                        "referer": "https://www.patreon.com/",
                        "title": "My Reaction Video",
                        "creator_name": "CreatorA",
                        "page_url": "https://www.patreaction.com/post/1",
                    },
                    timeout=5,
                )
                self.assertEqual(r_direct.status_code, 201)
                d_job = r_direct.json()["job"]
                self.assertEqual(d_job["source"], "patreaction")
                self.assertEqual(d_job["kind"], "stream")
                self.assertEqual(d_job["referer"], "https://www.patreon.com/")
                self.assertEqual(d_job["title"], "My Reaction Video")
                self.assertEqual(d_job["creator_name"], "CreatorA")
                self.assertEqual(d_job["page_url"], "https://www.patreaction.com/post/1")

                # Cancel before shutdown
                requests.post(f"{base}/api/patreon/downloads/{d_job['id']}/cancel", json={}, timeout=5)
            finally:
                srv.shutdown()
                srv.server_close()
                ctx.shutdown()


class TestPatreactionDirectStream(unittest.TestCase):
    def test_patreaction_error_classification(self) -> None:
        code, msg = classify_yt_dlp_error("ERROR: HTTP Error 401: Unauthorized", source="patreaction")
        self.assertEqual(code, "auth_required")
        self.assertIn("Patreaction", msg)

        code, msg = classify_yt_dlp_error("ERROR: HTTP Error 403: Forbidden", source="patreaction")
        self.assertEqual(code, "access_denied")
        self.assertIn("Referer", msg)

        code, msg = classify_yt_dlp_error("ERROR: HTTP Error 404: Not Found", source="patreaction")
        self.assertEqual(code, "not_found")
        self.assertIn("만료", msg)

    def test_patreaction_command_sanitization_and_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = ConfigStore(config_path=tmp_path / "config.json")
            svc = PatreonDownloadService(cfg, EventBus(), state_base_dir=tmp_path, start_worker=False)
            res = svc.enqueue_direct_stream(
                "https://stream.mux.com/playback99.m3u8",
                referer="https://www.patreon.com/",
                title='Ep 100% Reaction: "Part 1"?',
                creator_name="Creator/One:100%",
                page_url="https://www.patreaction.com/watch/99",
            )
            job = svc.get_job(res["job"]["id"])
            assert job is not None
            cmd = svc._build_yt_dlp_command(job, tmp_path / "rec", tmp_path / "tmp")
            self.assertIn("--referer", cmd)
            ref_idx = cmd.index("--referer")
            self.assertEqual(cmd[ref_idx + 1], "https://www.patreon.com/")
            self.assertIn("--no-playlist", cmd)
            self.assertNotIn("--cookies", cmd)
            self.assertNotIn("--match-filter", cmd)
            self.assertNotIn("--download-archive", cmd)
            self.assertIn("--no-overwrites", cmd)

            out_idx = cmd.index("-o")
            out_tpl = cmd[out_idx + 1]
            self.assertIn("Creator_One_100%%", out_tpl)
            self.assertIn("Ep 100%% Reaction_ _Part 1__", out_tpl)

    def test_patreaction_run_job_without_cookies_and_auth_isolation(self) -> None:
        class _FakeProc:
            def __init__(self, lines: list[str], rc: int = 0) -> None:
                self.pid = 99999
                self.stdout = iter(lines)
                self._rc = rc

            def poll(self):
                return self._rc

            def wait(self, timeout=None):
                return self._rc

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = ConfigStore(config_path=tmp_path / "config.json")
            cfg.update({"output_dir": str(tmp_path / "rec")})
            svc = PatreonDownloadService(cfg, EventBus(), state_base_dir=tmp_path, start_worker=False)
            # Simulate authenticated Patreon state to ensure Patreaction failure does not expire it
            svc._auth_state["status"] = "authenticated"
            svc._auth_state["authenticated"] = True

            res_ok = svc.enqueue_direct_stream(
                "https://stream.mux.com/xyz.m3u8",
                title="Test Title",
                creator_name="TestCreator",
            )
            job_ok = svc.get_job(res_ok["job"]["id"])
            assert job_ok is not None

            saved_file = tmp_path / "rec" / "TestCreator" / "[2026-12-07] Test Title [xyz].mp4"
            with patch(
                "app.patreon_runner.subprocess.Popen",
                return_value=_FakeProc(
                    [f"PATREON_SAVED_FILE::{saved_file}::TestCreator::Test Title\n"],
                    rc=0,
                ),
            ):
                svc._run_job(job_ok)

            self.assertEqual(job_ok.status, "completed")
            self.assertEqual(job_ok.output_path, str(saved_file))
            self.assertEqual(job_ok.downloaded_count, 1)

            # Failure with 401 should NOT flip Patreon auth_state to expired
            res_fail = svc.enqueue_direct_stream("https://stream.mux.com/expired.m3u8")
            job_fail = svc.get_job(res_fail["job"]["id"])
            assert job_fail is not None
            with patch(
                "app.patreon_runner.subprocess.Popen",
                return_value=_FakeProc(["ERROR: HTTP Error 401: Unauthorized\n"], rc=1),
            ):
                svc._run_job(job_fail)

            self.assertEqual(job_fail.status, "failed")
            self.assertEqual(job_fail.error_code, "auth_required")
            self.assertTrue(svc.get_auth_status()["authenticated"])
            self.assertEqual(svc.get_auth_status()["status"], "authenticated")

            # SQLite reload preserves referer, page_url, source
            svc2 = PatreonDownloadService(cfg, EventBus(), state_base_dir=tmp_path, start_worker=False)
            reloaded = svc2.get_job(job_ok.id)
            assert reloaded is not None
            self.assertEqual(reloaded.source, "patreaction")
            self.assertEqual(reloaded.referer, "https://www.patreon.com/")


if __name__ == "__main__":
    unittest.main()
