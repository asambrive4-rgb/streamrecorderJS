from __future__ import annotations

import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx

from app.events import EventBus
from app.media_service import (
    ManagedMediaServer,
    MediaLibraryProvider,
    _FFMPEG_DURATION_RE,
    _FFMPEG_VIDEO_RES_RE,
)
from app.media_http import ManagedMediaServer as HttpManagedMediaServer
from app.media_library import MediaLibraryProvider as LibraryProvider
from app.media_state import _FFMPEG_DURATION_RE as StateDurationRegex
from app.media_state import _FFMPEG_VIDEO_RES_RE as StateResolutionRegex
from app.server import UnifiedAppContext, create_server
from app.vod_service import VodRecoveryService
from app.vod_store import FINISHED_JOB_STATUSES


class TestMediaModuleBoundaries(unittest.TestCase):
    def test_legacy_media_service_imports_are_compatibility_exports(self) -> None:
        self.assertIs(ManagedMediaServer, HttpManagedMediaServer)
        self.assertIs(MediaLibraryProvider, LibraryProvider)
        self.assertIs(_FFMPEG_DURATION_RE, StateDurationRegex)
        self.assertIs(_FFMPEG_VIDEO_RES_RE, StateResolutionRegex)

    def test_library_file_routes_protect_paths_and_serve_cached_thumbnails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            recordings = root / "recordings"
            recordings.mkdir()
            media_file = recordings / "sample.mp4"
            media_file.write_bytes(b"video data")
            queued_file = recordings / "queued.ts"
            queued_file.write_bytes(b"transport stream")
            outside_file = root / "outside.mp4"
            outside_file.write_bytes(b"outside")

            context = UnifiedAppContext(config_path=root / "config.json", start_background_threads=False)
            context.config.update({"output_dir": str(recordings)})
            context.converter.ffmpeg_exe = "mock-ffmpeg"
            with context.converter._lock:
                context.converter._queue.append(str(queued_file))

            server = create_server("127.0.0.1", 0, ctx=context)
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"

            def fake_ffmpeg(command: list[str], **_kwargs: object) -> SimpleNamespace:
                Path(command[-1]).write_bytes(b"\xff\xd8mock-jpeg")
                return SimpleNamespace(returncode=0)

            try:
                rel_path = "sample.mp4"
                with patch("app.converter_service.PROJECT_ROOT", root), patch(
                    "app.converter_service.subprocess.run", side_effect=fake_ffmpeg
                ) as ffmpeg_run, httpx.Client(timeout=5.0) as client:
                    thumb_url = f"/api/library/thumb?p={urllib.parse.quote(rel_path, safe='')}"
                    thumb = client.get(f"{base_url}{thumb_url}")
                    self.assertEqual(thumb.status_code, 200)
                    self.assertEqual(thumb.headers.get("content-type"), "image/jpeg")
                    self.assertEqual(thumb.content, b"\xff\xd8mock-jpeg")
                    self.assertEqual(client.get(f"{base_url}{thumb_url}").content, thumb.content)
                    ffmpeg_run.assert_called_once()

                    traversal = client.delete(
                        f"{base_url}/api/library/file", params={"p": "../outside.mp4"}
                    )
                    self.assertEqual(traversal.status_code, 400)
                    self.assertTrue(outside_file.exists())

                    queued = client.delete(
                        f"{base_url}/api/library/file", params={"p": "queued.ts"}
                    )
                    self.assertEqual(queued.status_code, 400)
                    self.assertTrue(queued_file.exists())

                    deleted = client.delete(
                        f"{base_url}/api/library/file", params={"p": rel_path}
                    )
                    self.assertEqual(deleted.status_code, 200)
                    self.assertTrue(deleted.json()["ok"])
                    self.assertFalse(media_file.exists())
            finally:
                context.shutdown()
                server.shutdown()
                server.server_close()
                server_thread.join(timeout=2.0)


class TestFinishedVodJobCleanup(unittest.TestCase):
    def test_clear_finished_jobs_keeps_queued_and_active_work(self) -> None:
        service = VodRecoveryService.__new__(VodRecoveryService)
        service._lock = threading.Lock()
        service._job_order = ["completed", "failed", "cancelled", "queued", "active"]
        service._jobs = {
            "completed": SimpleNamespace(status="completed"),
            "failed": SimpleNamespace(status="failed"),
            "cancelled": SimpleNamespace(status="cancelled"),
            "queued": SimpleNamespace(status="queued"),
            "active": SimpleNamespace(status="downloading"),
        }
        service._cancel_flags = {job_id: threading.Event() for job_id in service._job_order}
        service._persist_jobs_locked = Mock()
        service._bus = EventBus()

        self.assertEqual(service.clear_finished_jobs(), len(FINISHED_JOB_STATUSES))
        self.assertEqual(service._job_order, ["queued", "active"])
        self.assertEqual(set(service._jobs), {"queued", "active"})
        self.assertEqual(set(service._cancel_flags), {"queued", "active"})
        service._persist_jobs_locked.assert_called_once_with()
        service._bus.close()


if __name__ == "__main__":
    unittest.main()
