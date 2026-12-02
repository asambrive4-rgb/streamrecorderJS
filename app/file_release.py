"""Delete-priority helpers: free file handles held by our own ffmpeg/ffprobe, then delete."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

_pending: set[str] = set()
_bg_active: set[str] = set()
_lock = threading.Lock()
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _norm(p: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def is_pending_delete(p: Path | str) -> bool:
    with _lock:
        return _norm(p) in _pending


def _kill_tool_holders(path: Path) -> None:
    """Kill ffmpeg/ffprobe processes whose command line references the file (Windows)."""
    if sys.platform != "win32":
        return
    needle = str(path).replace("'", "''")
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name like 'ffmpeg%' or Name like 'ffprobe%'\" | "
        f"Where-Object {{ $_.CommandLine -and $_.CommandLine.Contains('{needle}') }} | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=8, creationflags=_NO_WINDOW,
        )
    except Exception:
        pass


def _try_unlink(path: Path) -> Optional[Exception]:
    try:
        path.unlink(missing_ok=True)
        return None
    except OSError as exc:
        return exc


def _background_delete(path: Path) -> None:
    key = _norm(path)
    try:
        for delay in (0.15, 0.25):
            time.sleep(delay)
            if _try_unlink(path) is None:
                return
        _kill_tool_holders(path)
        for i in range(120):  # up to ~2 min
            time.sleep(0.3 if i < 2 else (0.5 if i < 4 else 1.0))
            if i and i % 5 == 0:
                _kill_tool_holders(path)
            if _try_unlink(path) is None:
                return
    finally:
        with _lock:
            _pending.discard(key)
            _bg_active.discard(key)


def force_delete(path: Path) -> tuple[bool, Optional[str]]:
    """Delete with priority, never blocking on locks.

    (True, None): deleted now. (False, None): locked; deletion continues in background
    (caller should treat as accepted). (False, msg): non-lock error.
    """
    key = _norm(path)
    with _lock:
        _pending.add(key)
    err = _try_unlink(path)
    if err is None:
        with _lock:
            _pending.discard(key)
        return True, None
    if not isinstance(err, PermissionError):
        with _lock:
            _pending.discard(key)
        return False, f"파일 삭제 실패: {err}"
    with _lock:
        start = key not in _bg_active
        if start:
            _bg_active.add(key)
    if start:
        threading.Thread(target=_background_delete, args=(path,), daemon=True).start()
    return False, None
