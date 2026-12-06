# -*- coding: utf-8 -*-
"""Unit tests for RecordingSession broadcast boundary and part-reset behavior."""

from __future__ import annotations

import os
import re
import tempfile
import threading
import unittest
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import patch

from app.recording_service import RecordingSession


class _FakeStdout:
    def __init__(self, lines: List[str]) -> None:
        self._lines = list(lines)

    def __iter__(self):
        for line in self._lines:
            yield line

    def close(self) -> None:
        return None


class _FakePopen:
    def __init__(self, lines: List[str], on_terminate: Optional[Callable[[], None]] = None) -> None:
        self.stdout = _FakeStdout(lines)
        self._terminated = False
        self._on_terminate = on_terminate

    def poll(self) -> Optional[int]:
        return 0 if self._terminated else None

    def wait(self, timeout: Optional[float] = None) -> int:
        _ = timeout
        self._terminated = True
        return 0

    def terminate(self) -> None:
        self._terminated = True
        if self._on_terminate:
            self._on_terminate()

    def kill(self) -> None:
        self._terminated = True


def _extract_output_path(cmd: List[str]) -> str:
    idx = cmd.index("-o")
    return cmd[idx + 1]


class TestRecordingSessionBroadcastBoundaries(unittest.TestCase):
    def _make_session(
        self,
        save_dir: str,
        *,
        check_live_info=None,
        get_cached_live_info=None,
        on_part_saved=None,
        on_state_changed=None,
        on_log=None,
    ) -> RecordingSession:
        return RecordingSession(
            streamer_id="zukivors",
            save_dir=save_dir,
            streamlink_exe="streamlink.exe",
            plugins_dir="plugins",
            quality="best",
            segment_duration="01:00:00",
            use_proxy=False,
            proxy_urls="",
            auto_convert_mp4=False,
            check_live_info=check_live_info,
            get_cached_live_info=get_cached_live_info,
            on_state_changed=on_state_changed,
            standby_poll_interval=0.01,
            segment_retry_wait=0.01,
            on_log=on_log,
            on_part_saved=on_part_saved,
        )

    def test_broadcast_end_resets_to_part01_for_new_broadcast(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            saved_parts: List[tuple[str, str, int]] = []
            logs: List[str] = []
            done_evt = threading.Event()
            popen_calls: List[str] = []
            reset_snapshot: Dict[str, Any] = {}

            live_checks = iter([
                {"is_live": False, "stream_id": ""},
                {"is_live": True, "stream_id": "2002"},
            ])

            cached_state: Dict[str, Any] = {"is_live": True, "stream_id": "1001"}

            def fake_check_live() -> Optional[Dict[str, Any]]:
                # Capture the reset state right when standby polling begins after Broadcast #1 ends.
                if not reset_snapshot:
                    reset_snapshot.update({
                        "part_number": session.current_part_index + 1,
                        "saved_parts_count": session.saved_parts_count,
                        "total_saved_bytes": session.total_saved_bytes,
                        "session_start_time": session.session_start_time,
                    })
                try:
                    val = next(live_checks)
                    cached_state.update(val)
                    return val
                except StopIteration:
                    return {"is_live": True, "stream_id": "2002"}

            def fake_popen(cmd, **_kwargs):
                out_path = _extract_output_path(cmd)
                popen_calls.append(os.path.basename(out_path))
                call_num = len(popen_calls)
                if call_num == 1:
                    # Broadcast #1 Part 1
                    with open(out_path, "wb") as fh:
                        fh.write(b"x" * 128)
                    return _FakePopen(["[cli][info] Opening stream: 1080p60\n", "[cli][info] Stream ended\n"])
                if call_num == 2:
                    # Broadcast #1 ended -> Streamlink gets no playable streams (0 bytes)
                    cached_state.update({"is_live": False, "stream_id": ""})
                    return _FakePopen(["error: No playable streams found on this URL\n"])
                # Broadcast #2 Part 1
                with open(out_path, "wb") as fh:
                    fh.write(b"y" * 256)
                return _FakePopen(["[cli][info] Opening stream: 1080p60\n"])

            def on_part_saved(sid: str, path: str, part: int) -> None:
                saved_parts.append((sid, os.path.basename(path), part))
                if len(saved_parts) == 2:
                    session.request_stop()
                    done_evt.set()

            session = self._make_session(
                td,
                check_live_info=fake_check_live,
                get_cached_live_info=lambda: dict(cached_state),
                on_part_saved=on_part_saved,
                on_log=logs.append,
            )

            with patch("app.recording_service.subprocess.Popen", side_effect=fake_popen):
                session.start()
                self.assertTrue(done_evt.wait(timeout=5.0), "Session did not complete Broadcast #2")
                assert session.thread is not None
                session.thread.join(timeout=5.0)

            self.assertEqual(len(popen_calls), 3)
            self.assertRegex(popen_calls[0], r"_part01(?:_\d+)?\.ts$")
            self.assertRegex(popen_calls[2], r"_part01(?:_\d+)?\.ts$")
            self.assertEqual([p[2] for p in saved_parts], [1, 1])
            self.assertEqual(reset_snapshot, {
                "part_number": 1,
                "saved_parts_count": 0,
                "total_saved_bytes": 0,
                "session_start_time": None,
            })
            self.assertTrue(any("[방송 종료]" in m and "Part #01" in m for m in logs))

    def test_segment_rollover_continues_part_numbers_for_same_broadcast(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            saved_parts: List[tuple[str, int]] = []
            done_evt = threading.Event()
            call_count = 0

            def fake_popen(cmd, **_kwargs):
                nonlocal call_count
                call_count += 1
                out_path = _extract_output_path(cmd)
                with open(out_path, "wb") as fh:
                    fh.write(b"seg" * 64)
                return _FakePopen(["[cli][info] Opening stream: 1080p60\n"])

            def on_part_saved(_sid: str, path: str, part: int) -> None:
                saved_parts.append((os.path.basename(path), part))
                if len(saved_parts) == 2:
                    session.request_stop()
                    done_evt.set()

            session = self._make_session(
                td,
                check_live_info=lambda: {"is_live": True, "stream_id": "1001"},
                get_cached_live_info=lambda: {"is_live": True, "stream_id": "1001"},
                on_part_saved=on_part_saved,
            )

            with patch("app.recording_service.subprocess.Popen", side_effect=fake_popen):
                session.start()
                self.assertTrue(done_evt.wait(timeout=5.0))
                assert session.thread is not None
                session.thread.join(timeout=5.0)

            self.assertEqual(call_count, 2)
            self.assertTrue(saved_parts[0][0].endswith("_part01.ts"))
            self.assertTrue(saved_parts[1][0].endswith("_part02.ts"))
            self.assertEqual([p[1] for p in saved_parts], [1, 2])

    def test_new_stream_id_between_segments_resets_to_part01(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            saved_parts: List[tuple[str, int]] = []
            logs: List[str] = []
            done_evt = threading.Event()
            cached_state = {"is_live": True, "stream_id": "1001"}
            call_count = 0

            def fake_popen(cmd, **_kwargs):
                nonlocal call_count
                call_count += 1
                out_path = _extract_output_path(cmd)
                with open(out_path, "wb") as fh:
                    fh.write(b"data" * 32)
                if call_count == 1:
                    # Simulate Twitch switching immediately to a brand-new stream_id between segments.
                    cached_state["stream_id"] = "2002"
                return _FakePopen(["[cli][info] Opening stream: 1080p60\n"])

            def on_part_saved(_sid: str, path: str, part: int) -> None:
                saved_parts.append((os.path.basename(path), part))
                if len(saved_parts) == 2:
                    session.request_stop()
                    done_evt.set()

            session = self._make_session(
                td,
                check_live_info=lambda: dict(cached_state),
                get_cached_live_info=lambda: dict(cached_state),
                on_part_saved=on_part_saved,
                on_log=logs.append,
            )

            with patch("app.recording_service.subprocess.Popen", side_effect=fake_popen):
                session.start()
                self.assertTrue(done_evt.wait(timeout=5.0))
                assert session.thread is not None
                session.thread.join(timeout=5.0)

            self.assertRegex(saved_parts[0][0], r"_part01(?:_\d+)?\.ts$")
            self.assertRegex(saved_parts[1][0], r"_part01(?:_\d+)?\.ts$")
            self.assertEqual([p[1] for p in saved_parts], [1, 1])
            self.assertTrue(any("[새 방송 감지]" in m for m in logs))

    def test_stale_gql_cache_does_not_trigger_false_restart(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            done_evt = threading.Event()
            popen_calls: List[str] = []
            check_results: List[Dict[str, Any]] = [
                # Stale GQL cache still returns stream_id="1001" right after broadcast #1 ends.
                {"is_live": True, "stream_id": "1001"},
                {"is_live": False, "stream_id": ""},
                {"is_live": True, "stream_id": "2002"},
            ]
            check_idx = 0
            cached_state = {"is_live": True, "stream_id": "1001"}

            def fake_check_live() -> Optional[Dict[str, Any]]:
                nonlocal check_idx
                val = check_results[min(check_idx, len(check_results) - 1)]
                check_idx += 1
                cached_state.update(val)
                return dict(val)

            def fake_popen(cmd, **_kwargs):
                out_path = _extract_output_path(cmd)
                popen_calls.append(os.path.basename(out_path))
                if len(popen_calls) == 1:
                    with open(out_path, "wb") as fh:
                        fh.write(b"a" * 64)
                    return _FakePopen(["[cli][info] Opening stream: best\n"])
                if len(popen_calls) == 2:
                    # Broadcast #1 ended
                    return _FakePopen(["error: No playable streams found on this URL\n"])
                # Broadcast #2 started after stale "1001" was skipped
                with open(out_path, "wb") as fh:
                    fh.write(b"b" * 64)
                return _FakePopen(["[cli][info] Opening stream: best\n"])

            saved_count = 0

            def on_part_saved(_sid: str, _path: str, _part: int) -> None:
                nonlocal saved_count
                saved_count += 1
                if saved_count == 2:
                    session.request_stop()
                    done_evt.set()

            session = self._make_session(
                td,
                check_live_info=fake_check_live,
                get_cached_live_info=lambda: dict(cached_state),
                on_part_saved=on_part_saved,
            )

            with patch("app.recording_service.subprocess.Popen", side_effect=fake_popen):
                session.start()
                self.assertTrue(done_evt.wait(timeout=5.0))
                assert session.thread is not None
                session.thread.join(timeout=5.0)

            # Should NOT spawn Streamlink on stale "1001"; only 3 calls total (B1, B1-end, B2).
            self.assertEqual(len(popen_calls), 3)
            self.assertGreaterEqual(check_idx, 3)
            self.assertRegex(popen_calls[2], r"_part01(?:_\d+)?\.ts$")

    def test_offline_start_waits_before_spawning_streamlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            done_evt = threading.Event()
            popen_calls: List[str] = []
            poll_count = 0

            def fake_check_live() -> Optional[Dict[str, Any]]:
                nonlocal poll_count
                poll_count += 1
                if poll_count < 3:
                    return {"is_live": False, "stream_id": ""}
                return {"is_live": True, "stream_id": "3003"}

            def fake_popen(cmd, **_kwargs):
                out_path = _extract_output_path(cmd)
                popen_calls.append(os.path.basename(out_path))
                with open(out_path, "wb") as fh:
                    fh.write(b"live" * 16)
                return _FakePopen(["[cli][info] Opening stream: best\n"])

            def on_part_saved(_sid: str, _path: str, part: int) -> None:
                self.assertEqual(part, 1)
                session.request_stop()
                done_evt.set()

            session = self._make_session(
                td,
                check_live_info=fake_check_live,
                get_cached_live_info=lambda: {"is_live": False, "stream_id": ""},
                on_part_saved=on_part_saved,
            )

            with patch("app.recording_service.subprocess.Popen", side_effect=fake_popen):
                session.start()
                self.assertTrue(done_evt.wait(timeout=5.0))
                assert session.thread is not None
                session.thread.join(timeout=5.0)

            self.assertGreaterEqual(poll_count, 3)
            self.assertEqual(len(popen_calls), 1)
            self.assertTrue(popen_calls[0].endswith("_part01.ts"))


if __name__ == "__main__":
    unittest.main()
