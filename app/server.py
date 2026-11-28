# -*- coding: utf-8 -*-
"""Unified Local HTTP + SSE Server for Twitch Integrated Recorder & VOD Recovery WebApp."""

from __future__ import annotations

import json
import mimetypes
import queue
import sys
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .config import (
    CONFIG_PATH,
    DEFAULT_HOST,
    DEFAULT_PORT,
    PROJECT_ROOT,
    WEBAPP_DIR,
    ConfigStore,
    find_ffmpeg_exe,
    find_ffprobe_exe,
    find_streamlink_exe,
    get_disk_space_info,
    open_in_windows_explorer,
    open_with_default_app,
    resolve_streamer_save_dir,
)
from .converter_service import ConverterLibraryService
from .events import EventBus
from .media_service import ManagedMediaServer
from .recording_service import LiveRecordingService
from .vod_service import VodRecoveryService


def _pick_folder_dialog(initial_dir: str) -> Optional[str]:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(
            title="녹화 · VOD 기본 저장 폴더 선택",
            initialdir=initial_dir if Path(initial_dir).exists() else str(PROJECT_ROOT),
        )
        root.destroy()
        return selected or None
    except Exception:
        return None


class UnifiedAppContext:
    """Shared single-server application state holding all 3 core services."""

    def __init__(
        self,
        config_path: Path = CONFIG_PATH,
        *,
        start_background_threads: bool = True,
        on_request_shutdown: Optional[Callable[[], None]] = None,
        recorder_url: str = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}",
    ) -> None:
        self.config = ConfigStore(config_path=config_path)
        self.events = EventBus()
        self._on_request_shutdown = on_request_shutdown
        self.recorder_url = recorder_url

        self.recorder = LiveRecordingService(
            self.config,
            self.events,
            on_segment_ready=self._handle_recording_segment_ready,
            on_library_changed=self._notify_library_changed,
            start_background_threads=start_background_threads,
        )
        self.converter = ConverterLibraryService(
            self.config,
            self.events,
            is_file_recording_cb=self.recorder.is_file_currently_recording,
            on_log=self.recorder.log,
        )
        self.vod = VodRecoveryService(
            self.config,
            self.events,
            on_library_changed=self._notify_library_changed,
            on_log=self.recorder.log,
        )
        self.media = ManagedMediaServer(
            self.config,
            self.events,
            on_log=self.recorder.log,
            progress_file=config_path.parent / "media_progress.json" if config_path != CONFIG_PATH else None or Path(PROJECT_ROOT / "media_progress.json"),
            cache_dir=config_path.parent / ".media_cache" if config_path != CONFIG_PATH else Path(PROJECT_ROOT / ".media_cache"),
        )
        if start_background_threads and self.config.get("media_server_autostart", False):
            try:
                self.media.start()
            except Exception as exc:
                self.recorder.log(f"[영상 스트리밍 서버 자동 시작 실패] {exc}")

    def _handle_recording_segment_ready(self, ts_filepath: str) -> None:
        try:
            self.converter.enqueue_files([ts_filepath], force_overwrite=False)
        except Exception as exc:
            self.recorder.log(f"[자동 MP4 변환 대기열 등록 실패] {exc}")

    def _notify_library_changed(self) -> None:
        self.events.emit("library_changed", {})

    def get_active_work_summary(self) -> Dict[str, Any]:
        rec_cnt = self.recorder.get_active_count()
        vod_cnt = self.vod.get_active_download_count()
        conv_active = self.converter.is_converting()
        return {
            "recording_count": rec_cnt,
            "vod_active_count": vod_cnt,
            "is_converting": conv_active,
            "has_active_work": (rec_cnt > 0 or vod_cnt > 0 or conv_active),
        }

    def build_snapshot(self) -> Dict[str, Any]:
        cfg = self.config.get_all()
        out_dir = self.config.get_output_dir()
        return {
            "app": "streamrecorderJS-unified",
            "config": cfg,
            "selected_streamer_id": self.recorder.get_selected_streamer_id(),
            "streamers": self.recorder.list_streamers(),
            "recordings": self.recorder.list_active_sessions(),
            "logs": self.recorder.get_logs(),
            "converter": self.converter.get_status(),
            "vod_cards": self.vod.list_cards(),
            "vod_jobs": self.vod.list_jobs(),
            "media_server": self.media.get_status(),
            "recorder_server": {"url": self.recorder_url},
            "disk": get_disk_space_info(out_dir),
            "tools": {
                "streamlink": find_streamlink_exe(),
                "ffmpeg": find_ffmpeg_exe(),
                "ffprobe": find_ffprobe_exe(),
            },
        }

    def trigger_shutdown(self) -> None:
        if self._on_request_shutdown:
            threading.Thread(target=self._on_request_shutdown, daemon=True).start()

    def shutdown(self) -> None:
        self.media.shutdown()
        self.recorder.shutdown()
        self.converter.shutdown()
        self.vod.shutdown()


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_handler(ctx: UnifiedAppContext, webapp_dir: Path = WEBAPP_DIR):
    class UnifiedHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            if args and len(args) >= 2 and str(args[1]).startswith(("4", "5")):
                sys.stderr.write(f"[HTTP] {self.address_string()} - {format % args}\n")

        def _send_bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass

        def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(
                status,
                raw,
                "application/json; charset=utf-8",
                {"Cache-Control": "no-store"},
            )

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > 2 * 1024 * 1024:
                raise ValueError("요청 본문이 너무 큽니다.")
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON 객체 형식이 필요합니다.")
            return data

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            root = webapp_dir.resolve()
            target = (root / clean).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "접근할 수 없는 경로입니다."})
                return
            if not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "파일을 찾을 수 없습니다."})
                return
            ext = target.suffix.lower()
            mime_map = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".ico": "image/x-icon",
            }
            ctype = mime_map.get(ext) or (mimetypes.guess_type(str(target))[0] or "application/octet-stream")
            self._send_bytes(
                HTTPStatus.OK,
                target.read_bytes(),
                ctype,
                {"Cache-Control": "no-cache"},
            )

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            sub = ctx.events.subscribe()
            try:
                snap = json.dumps(ctx.build_snapshot(), ensure_ascii=False)
                self.wfile.write(f"event: snapshot\ndata: {snap}\n\n".encode("utf-8"))
                self.wfile.flush()

                while True:
                    try:
                        evt = sub.get(timeout=15.0)
                        etype = evt.get("type", "message")
                        edata = json.dumps(evt.get("data", {}), ensure_ascii=False)
                        self.wfile.write(f"event: {etype}\ndata: {edata}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                ctx.events.unsubscribe(sub)

        # ------------------------------------------------------------------
        # GET Routes
        # ------------------------------------------------------------------
        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/events":
                self._handle_sse()
                return

            if path == "/api/health":
                summary = ctx.get_active_work_summary()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "app": "streamrecorderJS-unified",
                        "ffmpeg_ready": bool(find_ffmpeg_exe()),
                        "streamlink_ready": bool(find_streamlink_exe()),
                        **summary,
                    },
                )
                return

            if path == "/api/state":
                self._send_json(HTTPStatus.OK, ctx.build_snapshot())
                return

            if path == "/api/library":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "library": ctx.converter.scan_library(),
                        "converter": ctx.converter.get_status(),
                        "disk": get_disk_space_info(ctx.config.get_output_dir()),
                    },
                )
                return

            if path == "/api/settings":
                out_dir = ctx.config.get_output_dir()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "config": ctx.config.get_all(),
                        "media_server": ctx.media.get_status(),
                        "recorder_server": {"url": ctx.recorder_url},
                        "disk": get_disk_space_info(out_dir),
                        "tools": {
                            "streamlink": find_streamlink_exe(),
                            "ffmpeg": find_ffmpeg_exe(),
                            "ffprobe": find_ffprobe_exe(),
                        },
                    },
                )
                return

            if path == "/api/media-server":
                self._send_json(HTTPStatus.OK, ctx.media.get_status())
                return

            if path.startswith("/api/avatar/"):
                sid = urllib.parse.unquote(path[len("/api/avatar/"):]).strip()
                png = ctx.recorder.get_avatar_png(sid)
                self._send_bytes(
                    HTTPStatus.OK,
                    png,
                    "image/png",
                    {"Cache-Control": "public, max-age=3600"},
                )
                return

            if path.startswith("/api/"):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 API 경로입니다."})
                return

            self._serve_static("index.html" if path == "/" else path)

        # ------------------------------------------------------------------
        # POST Routes
        # ------------------------------------------------------------------
        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"요청 형식 오류: {exc}"})
                return

            # --- Streamers ---
            if path == "/api/streamers":
                try:
                    profile = ctx.recorder.add_streamer(
                        str(body.get("id") or ""),
                        str(body.get("name") or ""),
                        str(body.get("color") or ""),
                    )
                    self._send_json(HTTPStatus.CREATED, {"streamer": profile})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/streamers/select":
                try:
                    sid = ctx.recorder.select_streamer(str(body.get("id") or ""))
                    self._send_json(HTTPStatus.OK, {"selected_streamer_id": sid})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/streamers/refresh-live":
                threading.Thread(target=ctx.recorder.refresh_live_statuses, daemon=True).start()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            # --- Live Recording ---
            if path == "/api/recording/start":
                try:
                    status = ctx.recorder.start_recording(body.get("streamer_id"))
                    self._send_json(HTTPStatus.OK, {"session": status})
                except (ValueError, RuntimeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/recording/stop":
                ctx.recorder.stop_recording(body.get("streamer_id"))
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/recording/split":
                sid = str(body.get("streamer_id") or ctx.recorder.get_selected_streamer_id())
                ok, msg = ctx.recorder.split_recording(sid)
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "message": msg})
                return

            if path == "/api/logs/clear":
                ctx.recorder.clear_logs()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            # --- VOD Recovery (SullyGnome) ---
            if path == "/api/vod/analyze":
                raw_text = str(body.get("text") or "")
                auto_enqueue = bool(body.get("auto_enqueue", True))
                try:
                    res = ctx.vod.analyze_links_async(raw_text, auto_enqueue=auto_enqueue)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/vod/cards/clear":
                ctx.vod.clear_cards()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/vod/downloads":
                try:
                    job = ctx.vod.enqueue_download(body)
                    self._send_json(HTTPStatus.CREATED, {"job": job.to_dict()})
                except (ValueError, RuntimeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            parts = [p for p in path.split("/") if p]
            if len(parts) == 5 and parts[0] == "api" and parts[1] == "vod" and parts[2] == "downloads":
                job_id, action = parts[3], parts[4]
                if action == "cancel":
                    job = ctx.vod.cancel_job(job_id)
                    if not job:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "작업을 찾을 수 없습니다."})
                        return
                    self._send_json(HTTPStatus.OK, {"job": job.to_dict()})
                    return
                if action == "retry":
                    job = ctx.vod.retry_job(job_id)
                    if not job:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "작업을 찾을 수 없습니다."})
                        return
                    self._send_json(HTTPStatus.OK, {"job": job.to_dict()})
                    return
                if action == "open-folder":
                    job = ctx.vod.get_job(job_id)
                    if job and job.output_path and Path(job.output_path).exists():
                        ok, info = open_in_windows_explorer(job.output_path, select_file=True)
                    else:
                        sid = job.streamer_login if job else ""
                        folder = resolve_streamer_save_dir(
                            str(ctx.config.get_output_dir()),
                            sid,
                            use_subfolder=bool(ctx.config.get("use_streamer_subfolder", True)),
                        )
                        ok, info = open_in_windows_explorer(folder, select_file=False)
                    self._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "path": info})
                    return

            # --- Library & MP4 Converter ---
            if path == "/api/convert":
                mode = str(body.get("mode") or "selected")
                try:
                    if mode == "all":
                        added, msg = ctx.converter.enqueue_all_unconverted(str(body.get("streamer_id") or ""))
                    else:
                        rel_paths = body.get("rel_paths") or []
                        if not isinstance(rel_paths, list):
                            raise ValueError("파일 목록 형식이 올바르지 않습니다.")
                        added, msg = ctx.converter.enqueue_by_rel_paths(
                            [str(x) for x in rel_paths],
                            force_overwrite=bool(body.get("force_overwrite", False)),
                        )
                    self._send_json(HTTPStatus.OK, {"added": added, "message": msg})
                except (ValueError, RuntimeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/convert/cancel":
                ctx.converter.cancel()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/files/open-folder":
                rel_path = str(body.get("rel_path") or "").strip()
                streamer_id = str(body.get("streamer_id") or "").strip().lower()
                if rel_path:
                    resolved = ctx.converter.resolve_safe_path(rel_path)
                    if not resolved:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "파일을 찾을 수 없습니다."})
                        return
                    ok, info = open_in_windows_explorer(resolved, select_file=True)
                elif streamer_id and streamer_id != "all":
                    folder = resolve_streamer_save_dir(
                        str(ctx.config.get_output_dir()),
                        streamer_id,
                        use_subfolder=bool(ctx.config.get("use_streamer_subfolder", True)),
                    )
                    ok, info = open_in_windows_explorer(folder, select_file=False)
                else:
                    ok, info = open_in_windows_explorer(ctx.config.get_output_dir(), select_file=False)
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "path": info})
                return

            if path == "/api/files/open-external":
                rel_path = str(body.get("rel_path") or "").strip()
                resolved = ctx.converter.resolve_safe_path(rel_path)
                if not resolved:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "파일을 찾을 수 없습니다."})
                    return
                ok, info = open_with_default_app(resolved)
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "path": info})
                return

            # --- Settings ---
            if path == "/api/settings":
                try:
                    updated = ctx.config.update(body)
                    ctx.vod.notify_settings_changed()
                    ctx.events.emit(
                        "settings_update",
                        {
                            "config": updated,
                            "disk": get_disk_space_info(ctx.config.get_output_dir()),
                        },
                    )
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "config": updated,
                            "disk": get_disk_space_info(ctx.config.get_output_dir()),
                        },
                    )
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"설정 저장 실패: {exc}"})
                return

            if path == "/api/settings/browse-folder":
                current = str(ctx.config.get_output_dir())
                chosen = _pick_folder_dialog(current)
                if chosen:
                    updated = ctx.config.update({"output_dir": chosen})
                    ctx.events.emit(
                        "settings_update",
                        {"config": updated, "disk": get_disk_space_info(ctx.config.get_output_dir())},
                    )
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "selected": True,
                            "output_dir": updated["output_dir"],
                            "disk": get_disk_space_info(ctx.config.get_output_dir()),
                        },
                    )
                else:
                    self._send_json(HTTPStatus.OK, {"selected": False, "output_dir": current})
                return

            if path == "/api/media-server/start":
                try:
                    st = ctx.media.start()
                    self._send_json(HTTPStatus.OK, st)
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"영상 스트리밍 서버 시작 실패: {exc}"})
                return

            if path == "/api/media-server/stop":
                st = ctx.media.stop()
                self._send_json(HTTPStatus.OK, st)
                return

            if path == "/api/media-server/autostart":
                enabled = bool(body.get("enabled", False))
                ctx.config.update({"media_server_autostart": enabled})
                st = ctx.media.get_status()
                ctx.events.emit("media_server_update", st)
                self._send_json(HTTPStatus.OK, st)
                return

            if path == "/api/system/shutdown":
                summary = ctx.get_active_work_summary()
                force = bool(body.get("force", False))
                if summary["has_active_work"] and not force:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {
                            "error": "진행 중인 녹화, VOD 다운로드 또는 MP4 변환 작업이 있습니다.",
                            "active": summary,
                        },
                    )
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "message": "통합 서버를 안전하게 종료합니다."})
                ctx.trigger_shutdown()
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 API 경로입니다."})

        # ------------------------------------------------------------------
        # PUT / DELETE Routes
        # ------------------------------------------------------------------
        def do_PUT(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"요청 형식 오류: {exc}"})
                return

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "streamers":
                sid = urllib.parse.unquote(parts[2])
                try:
                    updated = ctx.recorder.update_streamer(
                        sid,
                        name=body.get("name"),
                        color=body.get("color"),
                    )
                    self._send_json(HTTPStatus.OK, {"streamer": updated})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 API 경로입니다."})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "streamers":
                sid = urllib.parse.unquote(parts[2])
                try:
                    ctx.recorder.delete_streamer(sid)
                    self._send_json(HTTPStatus.OK, {"ok": True})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if len(parts) == 4 and parts[0] == "api" and parts[1] == "vod" and parts[2] == "downloads":
                ok = ctx.vod.remove_job(parts[3])
                if not ok:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "진행 중인 작업은 취소 후 삭제할 수 있습니다."})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if len(parts) == 4 and parts[0] == "api" and parts[1] == "vod" and parts[2] == "cards":
                key = urllib.parse.unquote(parts[3])
                ok = ctx.vod.remove_card(key)
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND, {"ok": ok})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 API 경로입니다."})

    return UnifiedHandler


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    ctx: Optional[UnifiedAppContext] = None,
) -> ReusableThreadingHTTPServer:
    app_ctx = ctx or UnifiedAppContext()
    return ReusableThreadingHTTPServer((host, port), make_handler(app_ctx))
