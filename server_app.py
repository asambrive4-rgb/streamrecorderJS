# -*- coding: utf-8 -*-
"""Single Unified Entry Point for Twitch Integrated Recorder & VOD Recovery WebApp."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from app.config import DEFAULT_HOST, DEFAULT_PORT, find_ffmpeg_exe, find_streamlink_exe
from app.server import UnifiedAppContext, create_server
from app.tray import WindowsTrayController


def _check_existing_instance(host: str, port: int) -> bool:
    """Return True if our unified server is already running on host:port."""
    try:
        url = f"http://{host}:{port}/api/health"
        with urllib.request.urlopen(url, timeout=0.8) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if data.get("app") == "streamrecorderJS-unified":
                    return True
    except Exception:
        pass
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="개인용 트위치 통합 레코더 & VOD 복구 웹앱")
    parser.add_argument("--host", default=DEFAULT_HOST, help="바인딩 호스트 (기본: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="고정 포트 번호 (기본: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 열기 비활성화")
    parser.add_argument("--no-tray", action="store_true", help="시스템 트레이 없이 콘솔 모드로 실행")
    args = parser.parse_args()

    port = int(args.port)
    url = f"http://{args.host}:{port}"

    # Single-instance check: if already running on fixed port 8765, simply reopen browser!
    if _check_existing_instance(args.host, port):
        if not args.no_browser:
            webbrowser.open(url)
        return

    shutdown_done = threading.Event()
    tray_ref: dict[str, WindowsTrayController | None] = {"tray": None}
    server_ref: dict[str, object] = {"server": None}
    ctx_ref: dict[str, UnifiedAppContext | None] = {"ctx": None}

    def _safe_shutdown() -> None:
        if shutdown_done.is_set():
            return
        shutdown_done.set()
        ctx_obj = ctx_ref.get("ctx")
        srv_obj = server_ref.get("server")
        tray_obj = tray_ref.get("tray")
        if ctx_obj is not None:
            try:
                ctx_obj.shutdown()
            except Exception:
                pass
        if srv_obj is not None:
            try:
                srv_obj.shutdown()  # type: ignore[attr-defined]
                srv_obj.server_close()  # type: ignore[attr-defined]
            except Exception:
                pass
        if tray_obj is not None:
            tray_obj.request_quit()

    ctx = UnifiedAppContext(on_request_shutdown=_safe_shutdown, recorder_url=url)
    ctx_ref["ctx"] = ctx
    server = create_server(args.host, port, ctx=ctx)
    server_ref["server"] = server

    server_thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.4},
        daemon=True,
        name="unified-http-server",
    )
    server_thread.start()

    if not args.no_browser:
        def _open_browser() -> None:
            time.sleep(0.35)
            webbrowser.open(url)

        threading.Thread(target=_open_browser, daemon=True).start()

    if args.no_tray or sys.platform != "win32":
        print("=" * 64)
        print("  트위치 통합 레코더 & VOD 복구 웹앱")
        print("=" * 64)
        print(f"  접속 주소  : {url}")
        print(f"  Streamlink : {find_streamlink_exe() or '미감지'}")
        print(f"  FFmpeg     : {find_ffmpeg_exe() or '미감지'}")
        print("  종료 방법  : Ctrl+C 또는 설정 탭의 안전 종료 버튼")
        print("=" * 64)
        try:
            while not shutdown_done.is_set() and server_thread.is_alive():
                time.sleep(0.4)
        except KeyboardInterrupt:
            print("\n통합 서버를 안전하게 종료합니다...")
        finally:
            _safe_shutdown()
    else:
        tray = WindowsTrayController(
            dashboard_url=url,
            get_status_cb=ctx.get_active_work_summary,
            get_recordings_dir_cb=ctx.config.get_output_dir,
            on_exit_cb=_safe_shutdown,
        )
        tray_ref["tray"] = tray
        tray.run_blocking()


if __name__ == "__main__":
    main()
