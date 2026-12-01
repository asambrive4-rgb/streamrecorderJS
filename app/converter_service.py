# -*- coding: utf-8 -*-
"""Unified Library Scanner & Lossless TS -> MP4 Converter (+faststart)."""

from __future__ import annotations

import datetime
import hashlib
import os
import re
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import CREATE_NO_WINDOW, PROJECT_ROOT, ConfigStore, find_ffmpeg_exe
from .events import EventBus
from .recording_service import format_bytes, seconds_to_hms
from .utils import FILENAME_REC_RE, FILENAME_VOD_RE

DURATION_RE = re.compile(r"Duration:\s*(\d{2}:\d{2}:\d{2}\.\d+)")
TIME_RE = re.compile(r"time=(\d{2}:\d{2}:\d{2}\.\d+)")
SPEED_RE = re.compile(r"speed=\s*([\d\.]+x)")


def hms_to_seconds(hms: str) -> float:
    try:
        parts = hms.strip().split(":")
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        pass
    return 0.0


class ConverterLibraryService:
    """Scans recordings/ and runs queued lossless FFmpeg TS->MP4 remuxing."""

    def __init__(
        self,
        config_store: ConfigStore,
        event_bus: EventBus,
        *,
        is_file_recording_cb: Optional[Callable[[str], bool]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._config = config_store
        self._bus = event_bus
        self._is_file_recording_cb = is_file_recording_cb
        self._on_log = on_log
        self.ffmpeg_exe = find_ffmpeg_exe()

        self._lock = threading.Lock()
        self._queue: List[str] = []
        self._is_converting = False
        self._stop_requested = False
        self._current_proc: Optional[subprocess.Popen] = None
        self._worker_thread: Optional[threading.Thread] = None

        self._state: Dict[str, Any] = {
            "is_converting": False,
            "current_file": "",
            "current_path": "",
            "queue_total": 0,
            "queue_done": 0,
            "progress": 0.0,
            "progress_text": "",
            "speed": "",
            "last_summary": "",
            "last_error": "",
        }

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _emit_state(self) -> None:
        with self._lock:
            snap = dict(self._state)
            snap["queue_pending"] = len(self._queue)
        self._bus.emit("converter_update", snap)

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            snap = dict(self._state)
            snap["queue_pending"] = len(self._queue)
            return snap

    def is_converting(self) -> bool:
        with self._lock:
            return self._is_converting

    def resolve_safe_path(self, rel_path: str) -> Optional[Path]:
        clean = (rel_path or "").strip().lstrip("/\\").replace("\\", "/")
        if not clean or ".." in clean.split("/"):
            return None
        root = self._config.get_output_dir().resolve()
        target = (root / clean).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return None
        if not target.exists():
            return None
        return target

    def scan_library(self) -> Dict[str, Any]:
        root = self._config.get_output_dir().resolve()
        cfg = self._config.get_all()
        streamer_map: Dict[str, Dict[str, Any]] = {}
        for s in cfg.get("streamers") or []:
            if isinstance(s, dict) and s.get("id"):
                sid = str(s["id"]).strip().lower()
                streamer_map[sid] = s

        mp4_stems: set[str] = set()
        raw_entries: List[tuple[Path, os.stat_result]] = []

        if root.exists():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for fname in filenames:
                    if fname.startswith(".") or fname.endswith(".converting.mp4"):
                        continue
                    ext = Path(fname).suffix.lower()
                    if ext not in (".ts", ".mp4"):
                        continue
                    full = Path(dirpath) / fname
                    try:
                        st = full.stat()
                    except OSError:
                        continue
                    if st.st_size <= 0:
                        continue
                    raw_entries.append((full, st))
                    if ext == ".mp4":
                        mp4_stems.add(os.path.normcase(str(full.with_suffix(""))))

        files: List[Dict[str, Any]] = []
        streamer_counts: Dict[str, Dict[str, Any]] = {}
        unconverted_ts_count = 0
        mp4_count = 0
        total_bytes = 0

        for full, st in raw_entries:
            rel_path = full.relative_to(root).as_posix()
            parts = rel_path.split("/")
            folder_streamer = parts[0].lower() if len(parts) > 1 else ""
            ext = full.suffix.lower()
            stem = full.stem

            m_rec = FILENAME_REC_RE.match(stem)
            m_vod = None if m_rec else FILENAME_VOD_RE.match(stem)

            parsed_prefix = ""
            kind = "mp4" if ext == ".mp4" else "ts"
            display_date = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")

            if m_rec:
                parsed_prefix = m_rec.group("prefix").strip().lower()
                try:
                    dt = datetime.datetime.strptime(f"{m_rec.group('date')}{m_rec.group('time')}", "%Y%m%d%H%M%S")
                    display_date = dt.strftime("%Y-%m-%d %H:%M")
                except ValueError:
                    pass
            elif m_vod:
                parsed_prefix = m_vod.group("prefix").strip().lower()
                display_date = m_vod.group("date")
                if ext == ".mp4":
                    kind = "vod"

            sid = folder_streamer or parsed_prefix or "기타"
            s_info = streamer_map.get(sid) or {}
            sname = str(s_info.get("name") or sid)

            is_rec = bool(self._is_file_recording_cb and self._is_file_recording_cb(str(full)))
            has_mp4 = os.path.normcase(str(full.with_suffix(""))) in mp4_stems if ext == ".ts" else True

            if ext == ".ts" and not has_mp4 and not is_rec:
                unconverted_ts_count += 1
            if ext == ".mp4":
                mp4_count += 1
            total_bytes += st.st_size

            entry = streamer_counts.setdefault(
                sid,
                {"id": sid, "name": sname, "count": 0, "ts_pending": 0, "total_bytes": 0},
            )
            entry["count"] += 1
            entry["total_bytes"] += st.st_size
            if ext == ".ts" and not has_mp4 and not is_rec:
                entry["ts_pending"] += 1

            files.append(
                {
                    "rel_path": rel_path,
                    "filename": full.name,
                    "ext": ext.lstrip("."),
                    "kind": kind,  # "ts" | "mp4" | "vod"
                    "streamer_id": sid,
                    "streamer_name": sname,
                    "date_label": display_date,
                    "mtime": st.st_mtime,
                    "size_bytes": st.st_size,
                    "size_label": format_bytes(st.st_size),
                    "is_recording": is_rec,
                    "has_mp4": has_mp4,
                    "can_convert": ext == ".ts" and not is_rec,
                    "can_delete": not is_rec,
                    "thumb_url": (
                        f"/api/library/thumb?p={urllib.parse.quote(rel_path, safe='')}&v={st.st_mtime_ns}"
                        if ext == ".mp4" else ""
                    ),
                }
            )

        files.sort(key=lambda x: -x["mtime"])
        streamers_summary = sorted(streamer_counts.values(), key=lambda x: (-x["count"], x["name"].lower()))
        for s in streamers_summary:
            s["total_size_label"] = format_bytes(s["total_bytes"])

        return {
            "root_dir": str(root),
            "total_files": len(files),
            "mp4_count": mp4_count,
            "unconverted_ts_count": unconverted_ts_count,
            "total_bytes": total_bytes,
            "total_size_label": format_bytes(total_bytes),
            "streamers": streamers_summary,
            "files": files,
        }

    def delete_file(self, rel_path: str) -> tuple[bool, str]:
        target = self.resolve_safe_path(rel_path)
        if not target or not target.is_file() or target.suffix.lower() not in (".ts", ".mp4"):
            return False, "삭제할 파일을 찾을 수 없습니다."
        if self._is_file_recording_cb and self._is_file_recording_cb(str(target)):
            return False, "녹화 중인 파일은 삭제할 수 없습니다."
        with self._lock:
            cur = os.path.normcase(self._state.get("current_path") or "")
            queued = {os.path.normcase(x) for x in self._queue}
        norm = os.path.normcase(str(target))
        if norm in queued or norm == cur:
            return False, "변환 대기/진행 중인 파일은 삭제할 수 없습니다."
        last_err: Optional[Exception] = None
        for attempt in range(5):
            try:
                target.unlink()
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.15 * (attempt + 1))
            except OSError as exc:
                return False, f"파일 삭제 실패: {exc}"
        if last_err is not None:
            return False, "파일이 다른 프로그램에서 사용 중이어서 삭제할 수 없습니다."
        self._bus.emit("library_changed", {})
        return True, target.name

    _thumb_sem = threading.Semaphore(2)

    def get_thumbnail(self, rel_path: str) -> Optional[Path]:
        target = self.resolve_safe_path(rel_path)
        exe = self.ffmpeg_exe or find_ffmpeg_exe()
        if not exe or not target or not target.is_file() or target.suffix.lower() != ".mp4":
            return None
        try:
            st = target.stat()
        except OSError:
            return None
        tdir = PROJECT_ROOT / ".media_cache" / "lib_thumbs"
        tdir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(f"{rel_path}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:20]
        out = tdir / f"{key}.jpg"
        if out.is_file() and out.stat().st_size > 0:
            return out
        tmp = out.with_suffix(".tmp.jpg")
        with self._thumb_sem:
            if out.is_file() and out.stat().st_size > 0:
                return out
            for ss in (5.0, 1.0, 0.0):
                try:
                    res = subprocess.run(
                        [exe, "-hide_banner", "-loglevel", "error", "-ss", f"{ss:.1f}", "-i", str(target),
                         "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5", "-y", str(tmp)],
                        capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW,
                    )
                    if res.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                        os.replace(tmp, out)
                        return out
                except Exception:
                    pass
            tmp.unlink(missing_ok=True)
        return None

    def enqueue_files(self, abs_paths: List[str], *, force_overwrite: bool = False) -> tuple[int, str]:
        exe = self.ffmpeg_exe or find_ffmpeg_exe()
        if not exe:
            raise RuntimeError("FFmpeg 실행 파일을 찾을 수 없어 MP4 변환을 시작할 수 없습니다.")
        self.ffmpeg_exe = exe

        valid_paths: List[str] = []
        for raw in abs_paths:
            p = os.path.abspath(raw)
            if not p.lower().endswith(".ts") or not os.path.isfile(p):
                continue
            if self._is_file_recording_cb and self._is_file_recording_cb(p):
                continue
            mp4 = os.path.splitext(p)[0] + ".mp4"
            if not force_overwrite and os.path.exists(mp4) and os.path.getsize(mp4) > 1024:
                continue
            valid_paths.append(p)

        if not valid_paths:
            return 0, "변환할 미변환 .ts 파일이 없습니다."

        added = 0
        with self._lock:
            existing_set = {os.path.normcase(x) for x in self._queue}
            cur_norm = os.path.normcase(self._state["current_path"]) if self._state["current_path"] else ""
            for p in valid_paths:
                norm = os.path.normcase(p)
                if norm not in existing_set and norm != cur_norm:
                    self._queue.append(p)
                    existing_set.add(norm)
                    added += 1

            if added > 0:
                self._state["queue_total"] += added
                if not self._is_converting:
                    self._is_converting = True
                    self._stop_requested = False
                    self._state["is_converting"] = True
                    self._state["queue_done"] = 0
                    self._state["queue_total"] = len(self._queue)
                    self._state["last_error"] = ""
                    self._worker_thread = threading.Thread(target=self._run_worker, daemon=True, name="mp4-converter")
                    self._worker_thread.start()

        self._emit_state()
        return added, f"{added}개 파일의 MP4 무손실 변환을 시작합니다."

    def enqueue_by_rel_paths(self, rel_paths: List[str], *, force_overwrite: bool = False) -> tuple[int, str]:
        abs_list: List[str] = []
        for rp in rel_paths:
            resolved = self.resolve_safe_path(rp)
            if resolved and resolved.is_file():
                abs_list.append(str(resolved))
        return self.enqueue_files(abs_list, force_overwrite=force_overwrite)

    def enqueue_all_unconverted(self, streamer_id: str = "") -> tuple[int, str]:
        lib = self.scan_library()
        clean_sid = (streamer_id or "").strip().lower()
        root = Path(lib["root_dir"])
        targets: List[str] = []
        for f in lib["files"]:
            if f["ext"] != "ts" or f["has_mp4"] or f["is_recording"]:
                continue
            if clean_sid and clean_sid != "all" and f["streamer_id"] != clean_sid:
                continue
            targets.append(str(root / f["rel_path"]))
        return self.enqueue_files(targets, force_overwrite=False)

    def cancel(self) -> None:
        with self._lock:
            self._stop_requested = True
            self._queue.clear()
            proc = self._current_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
            except Exception:
                pass
        self._emit_state()

    def _run_worker(self) -> None:
        success_cnt = 0
        fail_cnt = 0
        was_stopped = False

        try:
            while True:
                with self._lock:
                    if self._stop_requested or not self._queue:
                        was_stopped = self._stop_requested
                        break
                    ts_path = self._queue.pop(0)
                    fname = os.path.basename(ts_path)
                    self._state["current_file"] = fname
                    self._state["current_path"] = ts_path
                    self._state["progress"] = 0.0
                    self._state["progress_text"] = "변환 준비 중..."
                    self._state["speed"] = ""
                self._emit_state()

                ok = self._convert_one(ts_path)
                if ok:
                    success_cnt += 1
                else:
                    if self._stop_requested:
                        was_stopped = True
                        break
                    fail_cnt += 1

                with self._lock:
                    self._state["queue_done"] += 1
                self._emit_state()
                self._bus.emit("library_changed", {})
        finally:
            summary = (
                f"변환 취소됨 (완료 {success_cnt}개)"
                if was_stopped
                else f"MP4 변환 완료: 성공 {success_cnt}개" + (f", 실패 {fail_cnt}개" if fail_cnt else "")
            )
            with self._lock:
                self._is_converting = False
                self._stop_requested = False
                self._current_proc = None
                self._state["is_converting"] = False
                self._state["current_file"] = ""
                self._state["current_path"] = ""
                self._state["progress"] = 100.0 if (success_cnt and not was_stopped) else 0.0
                self._state["progress_text"] = summary
                self._state["speed"] = ""
                self._state["last_summary"] = summary
            self._emit_state()
            self._bus.emit("library_changed", {})

    def _convert_one(self, ts_path: str) -> bool:
        fname = os.path.basename(ts_path)
        mp4_path = os.path.splitext(ts_path)[0] + ".mp4"
        temp_mp4_path = os.path.splitext(ts_path)[0] + ".converting.mp4"
        delete_orig = bool(self._config.get("converter_delete_original", False))

        if not os.path.exists(ts_path):
            self._log(f"[MP4 변환 실패] 원본 없음: {fname}")
            return False

        self._log(f"[MP4 변환 시작] {fname} → {os.path.basename(mp4_path)}")
        cmd = [
            self.ffmpeg_exe or "ffmpeg",
            "-y",
            "-i", ts_path,
            "-c", "copy",
            "-movflags", "+faststart",
            temp_mp4_path,
        ]

        start_t = time.time()
        duration_sec = 0.0
        last_speed = ""
        last_push = 0.0
        error_tail: List[str] = []
        proc: Optional[subprocess.Popen] = None

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            with self._lock:
                self._current_proc = proc

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._stop_requested:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                if "Duration:" in line and duration_sec <= 0:
                    m_dur = DURATION_RE.search(line)
                    if m_dur:
                        duration_sec = hms_to_seconds(m_dur.group(1))
                if "time=" in line:
                    m_time = TIME_RE.search(line)
                    m_spd = SPEED_RE.search(line)
                    if m_spd:
                        last_speed = m_spd.group(1)
                    now_m = time.monotonic()
                    if m_time and (now_m - last_push >= 0.25):
                        last_push = now_m
                        cur_sec = hms_to_seconds(m_time.group(1))
                        pct = min(99.0, (cur_sec / duration_sec) * 100.0) if duration_sec > 0 else 50.0
                        ptxt = (
                            f"{int(pct)}% ({seconds_to_hms(cur_sec)} / {seconds_to_hms(duration_sec)})"
                            if duration_sec > 0
                            else f"처리 중 ({seconds_to_hms(cur_sec)})"
                        )
                        with self._lock:
                            self._state["progress"] = round(pct, 1)
                            self._state["progress_text"] = ptxt
                            self._state["speed"] = last_speed
                        self._emit_state()
                elif "moving the moov atom" in line:
                    with self._lock:
                        self._state["progress"] = 99.0
                        self._state["progress_text"] = "인덱스(+faststart) 최적화 중 (99%)"
                    self._emit_state()
                elif not line.startswith(("frame=", "size=", "configuration:", "lib", "built with", "ffmpeg version")):
                    error_tail.append(line)
                    if len(error_tail) > 8:
                        error_tail.pop(0)

            try:
                rc = proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    rc = proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    rc = -1
            if proc.stdout:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            if self._stop_requested:
                if os.path.exists(temp_mp4_path):
                    try:
                        os.remove(temp_mp4_path)
                    except OSError:
                        pass
                self._log(f"[MP4 변환 취소] {fname}")
                return False

            if rc == 0 and os.path.exists(temp_mp4_path) and os.path.getsize(temp_mp4_path) > 1024:
                os.replace(temp_mp4_path, mp4_path)
                elapsed = time.time() - start_t
                out_size = os.path.getsize(mp4_path)
                self._log(f"[MP4 변환 완료] {os.path.basename(mp4_path)} ({format_bytes(out_size)}, {elapsed:.1f}초)")
                if delete_orig:
                    try:
                        os.remove(ts_path)
                        self._log(f"  - 원본 .ts 삭제 완료: {fname}")
                    except OSError as exc:
                        self._log(f"  - 원본 .ts 삭제 실패: {exc}")
                return True

            reason = error_tail[-1] if error_tail else f"FFmpeg 종료 코드 {rc}"
            with self._lock:
                self._state["last_error"] = f"{fname}: {reason}"
            self._log(f"[MP4 변환 실패] {fname} - {reason}")
            if os.path.exists(temp_mp4_path):
                try:
                    os.remove(temp_mp4_path)
                except OSError:
                    pass
            return False
        except Exception as exc:
            with self._lock:
                self._state["last_error"] = f"{fname}: {exc}"
            self._log(f"[MP4 변환 예외] {fname}: {exc}")
            if os.path.exists(temp_mp4_path):
                try:
                    os.remove(temp_mp4_path)
                except OSError:
                    pass
            return False
        finally:
            if proc is not None:
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        try:
                            proc.kill()
                            proc.wait(timeout=2)
                        except Exception:
                            pass
                    except Exception:
                        pass
                if proc.stdout:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
            with self._lock:
                self._current_proc = None

    def shutdown(self) -> None:
        self.cancel()
        t = self._worker_thread
        if t and t.is_alive():
            t.join(timeout=3.0)
        with self._lock:
            proc = self._current_proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
