# -*- coding: utf-8 -*-
"""Native Windows System Tray Icon (Win32 Shell_NotifyIconW via ctypes, zero extra deps)."""

from __future__ import annotations

import ctypes
import sys
import threading
import webbrowser
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Dict, Any, Optional

from PIL import Image, ImageDraw

from .config import AVATAR_CACHE_DIR, open_in_windows_explorer

# Win32 Constants
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040

MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

MB_YESNO = 0x00000004
MB_ICONWARNING = 0x00000030
MB_TOPMOST = 0x00040000
IDYES = 6

MENU_ID_OPEN = 1001
MENU_ID_FOLDER = 1002
MENU_ID_EXIT = 1003

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

_WIN32_API_LOCK = threading.Lock()
_WIN32_API_CONFIGURED = False


def _configure_win32_api() -> tuple[Any, Any, Any]:
    """Declare explicit 64-bit-safe argtypes/restype for all Win32 ctypes calls."""
    global _WIN32_API_CONFIGURED
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    shell32 = ctypes.windll.shell32

    with _WIN32_API_LOCK:
        if not _WIN32_API_CONFIGURED:
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE

            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = LRESULT
            user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
            user32.RegisterClassW.restype = wintypes.ATOM
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.DestroyWindow.argtypes = [wintypes.HWND]
            user32.DestroyWindow.restype = wintypes.BOOL

            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.DestroyIcon.argtypes = [wintypes.HICON]
            user32.DestroyIcon.restype = wintypes.BOOL

            user32.CreatePopupMenu.argtypes = []
            user32.CreatePopupMenu.restype = wintypes.HMENU
            user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
            user32.AppendMenuW.restype = wintypes.BOOL
            user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            user32.GetCursorPos.restype = wintypes.BOOL
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            user32.SetForegroundWindow.restype = wintypes.BOOL
            user32.TrackPopupMenu.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.HWND, wintypes.LPVOID,
            ]
            user32.TrackPopupMenu.restype = wintypes.BOOL
            user32.DestroyMenu.argtypes = [wintypes.HMENU]
            user32.DestroyMenu.restype = wintypes.BOOL

            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostMessageW.restype = wintypes.BOOL
            user32.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
            ]
            user32.GetMessageW.restype = wintypes.BOOL
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.TranslateMessage.restype = wintypes.BOOL
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.restype = LRESULT
            user32.PostQuitMessage.argtypes = [ctypes.c_int]
            user32.PostQuitMessage.restype = None

            user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
            user32.MessageBoxW.restype = ctypes.c_int

            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL

            _WIN32_API_CONFIGURED = True

    return user32, kernel32, shell32


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
    ]


def ensure_tray_icon_file(ico_path: Optional[Path] = None) -> Path:
    """Generate a clean Toss-blue + REC-red multi-size .ico file via Pillow."""
    target = ico_path or (AVATAR_CACHE_DIR / "app_tray.ico")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size > 200:
        return target

    size = 128
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Rounded Toss Blue background
    draw.rounded_rectangle((6, 6, size - 6, size - 6), radius=30, fill="#3182F6")
    # White play/stream triangle
    draw.polygon([(46, 36), (46, 92), (94, 64)], fill="#FFFFFF")
    # Live red recording dot in top-right
    draw.ellipse((84, 18, 112, 46), fill="#F04452", outline="#FFFFFF", width=4)

    img.save(str(target), format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    return target


class WindowsTrayController:
    """Hosts the Windows system tray icon and runs the native Win32 message loop."""

    def __init__(
        self,
        *,
        dashboard_url: str,
        get_status_cb: Callable[[], Dict[str, Any]],
        get_recordings_dir_cb: Callable[[], Path],
        on_exit_cb: Callable[[], None],
    ) -> None:
        self._url = dashboard_url
        self._get_status = get_status_cb
        self._get_rec_dir = get_recordings_dir_cb
        self._on_exit = on_exit_cb
        self._hwnd: Optional[int] = None
        self._hicon: Optional[int] = None
        self._stop_event = threading.Event()
        self._wndproc_ref = None

    def _build_status_text(self) -> str:
        st = self._get_status()
        parts = []
        if st.get("recording_count", 0) > 0:
            parts.append(f"라이브 녹화 {st['recording_count']}건")
        if st.get("vod_active_count", 0) > 0:
            parts.append(f"VOD 다운로드 {st['vod_active_count']}건")
        if st.get("patreon_active_count", 0) > 0:
            parts.append(f"Patreon 다운로드 {st['patreon_active_count']}건")
        if st.get("is_converting"):
            parts.append("MP4 변환 중")
        if parts:
            return "트위치 통합 레코더 · " + ", ".join(parts)
        return "트위치 통합 레코더 · 대기 중 (클릭하여 열기)"

    def request_quit(self) -> None:
        self._stop_event.set()
        if self._hwnd and sys.platform == "win32":
            try:
                user32, _, _ = _configure_win32_api()
                user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _confirm_exit_if_busy(self) -> bool:
        st = self._get_status()
        if not st.get("has_active_work"):
            return True
        details = []
        if st.get("recording_count", 0) > 0:
            details.append(f"• 실시간 라이브 녹화 {st['recording_count']}건")
        if st.get("vod_active_count", 0) > 0:
            details.append(f"• VOD 다운로드 {st['vod_active_count']}건")
        if st.get("patreon_active_count", 0) > 0:
            details.append(f"• Patreon 다운로드 {st['patreon_active_count']}건")
        if st.get("is_converting"):
            details.append("• MP4 무손실 변환 작업")
        body = (
            "현재 백그라운드에서 아래 작업이 진행 중입니다:\n\n"
            + "\n".join(details)
            + "\n\n• VOD 다운로드는 일시정지되어 다음 실행 시 남은 구간부터 자동 이어받기 됩니다.\n"
            + "• 실시간 라이브 녹화와 MP4 변환은 안전하게 마감됩니다.\n\n통합 서버를 종료할까요?"
        )
        user32, _, _ = _configure_win32_api()
        res = user32.MessageBoxW(
            None,
            body,
            "트위치 통합 레코더 — 안전 종료 확인",
            MB_YESNO | MB_ICONWARNING | MB_TOPMOST,
        )
        return res == IDYES

    def run_blocking(self) -> None:
        if sys.platform != "win32":
            while not self._stop_event.wait(0.5):
                pass
            return

        user32, kernel32, shell32 = _configure_win32_api()

        hinstance = kernel32.GetModuleHandleW(None)
        ico_path = ensure_tray_icon_file()
        self._hicon = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)

        def _show_context_menu(hwnd: int) -> None:
            menu = user32.CreatePopupMenu()
            try:
                status_line = self._build_status_text()[:100]
                user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, status_line)
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, MF_STRING, MENU_ID_OPEN, "대시보드 열기 (브라우저)")
                user32.AppendMenuW(menu, MF_STRING, MENU_ID_FOLDER, "녹화 저장 폴더 열기")
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, MF_STRING, MENU_ID_EXIT, "서버 안전 종료")

                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(hwnd)
                cmd = user32.TrackPopupMenu(
                    menu,
                    TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                    pt.x,
                    pt.y,
                    0,
                    hwnd,
                    None,
                )
                user32.PostMessageW(hwnd, 0, 0, 0)

                if cmd == MENU_ID_OPEN:
                    webbrowser.open(self._url)
                elif cmd == MENU_ID_FOLDER:
                    open_in_windows_explorer(self._get_rec_dir(), select_file=False)
                elif cmd == MENU_ID_EXIT:
                    if self._confirm_exit_if_busy():
                        self._stop_event.set()
                        user32.DestroyWindow(hwnd)
            finally:
                user32.DestroyMenu(menu)

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == WM_TRAYICON:
                event_id = lparam & 0xFFFF
                if event_id in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    webbrowser.open(self._url)
                    return 0
                if event_id == WM_RBUTTONUP:
                    _show_context_menu(hwnd)
                    return 0
            elif msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wndproc)
        class_name = "StreamRecorderJSUnifiedTrayClass"
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinstance
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0, class_name, "streamrecorderJS Tray", 0, 0, 0, 0, 0, None, None, hinstance, None
        )
        self._hwnd = hwnd

        initial_tip = self._build_status_text()[:127]
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon or 0
        nid.szTip = initial_tip
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        # Periodic tooltip updater (only notifies shell when tooltip text changes)
        def _tip_updater() -> None:
            last_tip = initial_tip
            while not self._stop_event.wait(3.0):
                if not self._hwnd:
                    break
                try:
                    new_tip = self._build_status_text()[:127]
                    if new_tip == last_tip:
                        continue
                    last_tip = new_tip
                    upd = NOTIFYICONDATAW()
                    upd.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
                    upd.hWnd = self._hwnd
                    upd.uID = 1
                    upd.uFlags = NIF_TIP
                    upd.szTip = new_tip
                    shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(upd))
                except Exception:
                    break

        threading.Thread(target=_tip_updater, daemon=True, name="tray-tip").start()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._stop_event.set()
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            if self._hicon:
                try:
                    user32.DestroyIcon(self._hicon)
                except Exception:
                    pass
            self._on_exit()
