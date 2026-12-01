# -*- coding: utf-8 -*-
"""Tests for SQLite (WAL) unified persistence and automatic legacy JSON migration."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.config import ConfigStore
from app.db import AppStateDB
from app.events import EventBus
from app.media_state import ProgressStore
from app.patreon_service import PatreonDownloadService
from app.server import UnifiedAppContext
from app.utils import MutedRangesStore
from app.vod_service import VodRecoveryService
from app.watchlist_service import WatchlistService


class TestSqliteUnifiedPersistenceAndMigration(unittest.TestCase):
    def test_auto_migrates_all_six_legacy_json_files_and_preserves_data(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)

            # 1. Seed all 6 legacy JSON files with representative + edge-case data
            (base / "config.json").write_text(
                json.dumps(
                    {
                        "streamer_id": "zukivors",
                        "streamers": [{"id": "zukivors", "name": "주키", "color": "#6B8EF2"}],
                        "quality": "1080p60",
                        "theme_mode": "Light",
                        "schedule_enabled": False,
                        "schedule_start_time": "01:00",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (base / "watchlist_state.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "w1",
                                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                "title": "테스트 영상",
                                "platform": "youtube",
                                "channel": "zukivors",
                                "folderId": "f1",
                                "memo": "메모",
                                "thumbnail": "",
                                "isLocal": False,
                                "isPlaylist": False,
                                "order": -3,
                                "createdAt": 1700000000000,
                            }
                        ],
                        "folders": [{"id": "f1", "name": "즐겨찾기", "color": "#ff0000"}],
                        "streamers": ["zukivors"],
                        "settings": {"view": "grid", "sort": "newest"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (base / "media_progress.json").write_text(
                json.dumps(
                    {
                        "videos": {
                            "zukivors/a.mp4": {
                                "position": 123.45,
                                "duration": 600.0,
                                "updated_at": 1700000001.0,
                                "watched": False,
                            }
                        },
                        "prefs": {"playbackRate": 1.5, "volume": 0.7, "fitMode": "contain"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (base / "media_muted_ranges.json").write_text(
                json.dumps({"zukivors/a.mp4": [[10.0, 42.5]]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (base / "vod_queue_state.json").write_text(
                json.dumps(
                    {
                        "order": ["vod1"],
                        "jobs": [
                            {
                                "id": "vod1",
                                "card_key": "zukivors:123",
                                "streamer_login": "zukivors",
                                "streamer_display_name": "주키",
                                "title": "지난 방송",
                                "started_at": "2026-11-01T10:00:00Z",
                                "duration_seconds": 3600,
                                "quality_id": "chunked",
                                "quality_label": "1080p60",
                                "m3u8_url": "https://cdn.example.com/123.m3u8",
                                "unmuted_m3u8_url": None,
                                "auto_unmute": True,
                                "is_muted_source": False,
                                "status": "completed",
                                "phase_message": "MP4 저장 완료",
                                "progress": 100.0,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (base / "patreon_queue_state.json").write_text(
                json.dumps(
                    {
                        "jobs": [
                            {
                                "id": "pat1",
                                "url": "https://www.patreon.com/posts/123",
                                "kind": "post",
                                "title": "포스트",
                                "creator_name": "creatorA",
                                "creator_folder": "creatorA",
                                "status": "completed",
                                "phase_message": "완료",
                                "progress": 100.0,
                            }
                        ],
                        "recent_creators": {
                            "creatora": {
                                "key": "creatora",
                                "name": "creatorA",
                                "folder": "creatorA",
                                "video_count": 3,
                                "last_title": "포스트",
                                "last_downloaded_at": 1700000002.0,
                            }
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # Instantiate context (triggers migration for config, vod, patreon, watchlist)
            ctx = UnifiedAppContext(config_path=base / "config.json", start_background_threads=False)
            try:
                # Trigger media_progress & media_muted_ranges migration via stores
                prog = ProgressStore(path=base / "media_progress.json", db_path=ctx.db.db_path)
                muted = MutedRangesStore(base / "media_muted_ranges.json", db_path=ctx.db.db_path)
                self.assertEqual(muted.load_all(), {"zukivors/a.mp4": [[10.0, 42.5]]})
                prog_all = prog.get_all()
                self.assertEqual(prog_all["videos"]["zukivors/a.mp4"]["position"], 123.45)
                self.assertFalse(prog_all["videos"]["zukivors/a.mp4"]["watched"])
                self.assertEqual(prog_all["prefs"]["playbackRate"], 1.5)
                self.assertEqual(prog_all["prefs"]["fitMode"], "contain")

                # Verify config + legacy keys
                cfg = ctx.config.get_all()
                self.assertEqual(cfg["quality"], "1080p60")
                self.assertEqual(cfg["theme_mode"], "Light")
                self.assertEqual(cfg["schedule_start_time"], "01:00")

                # Verify watchlist (including negative order)
                wl = ctx.watchlist.get_state()
                self.assertEqual(len(wl["items"]), 1)
                self.assertEqual(wl["items"][0]["order"], -3)
                self.assertEqual(wl["folders"][0]["name"], "즐겨찾기")
                self.assertEqual(wl["settings"]["view"], "grid")

                # Verify VOD & Patreon jobs + creators
                self.assertEqual(len(ctx.vod.list_jobs()), 1)
                self.assertEqual(ctx.vod.list_jobs()[0]["id"], "vod1")
                self.assertEqual(len(ctx.patreon.list_jobs()), 1)
                self.assertEqual(ctx.patreon.list_jobs()[0]["id"], "pat1")
                self.assertEqual(ctx.patreon.list_recent_creators()[0]["video_count"], 3)

                # Verify all 6 legacy JSON files moved to .legacy_json_backup/
                backup_dir = base / ".legacy_json_backup"
                for fname in (
                    "config.json",
                    "watchlist_state.json",
                    "media_progress.json",
                    "media_muted_ranges.json",
                    "vod_queue_state.json",
                    "patreon_queue_state.json",
                ):
                    self.assertFalse((base / fname).exists(), f"{fname} should be moved out of root")
                    self.assertTrue((backup_dir / fname).is_file(), f"{fname} should exist in backup")

                # Verify WAL mode is active
                db = AppStateDB(base / "app_state.db")
                with db.read() as conn:
                    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                self.assertEqual(str(mode).lower(), "wal")
            finally:
                ctx.shutdown()

            # Re-open standalone stores against the migrated SQLite DB without JSON files
            cfg2 = ConfigStore(config_path=base / "config.json")
            self.assertEqual(cfg2.get("quality"), "1080p60")
            bus2 = EventBus()
            try:
                wl2 = WatchlistService(cfg2, bus2, state_path=base / "watchlist_state.json")
                self.assertEqual(wl2.get_state()["items"][0]["id"], "w1")
                vod2 = VodRecoveryService(cfg2, bus2, queue_state_path=base / "vod_queue_state.json")
                self.assertEqual(vod2.list_jobs()[0]["id"], "vod1")
                vod2.shutdown()
                pat2 = PatreonDownloadService(cfg2, bus2, state_base_dir=base, start_worker=False)
                self.assertEqual(pat2.list_jobs()[0]["id"], "pat1")
                pat2.shutdown()
            finally:
                bus2.close()
