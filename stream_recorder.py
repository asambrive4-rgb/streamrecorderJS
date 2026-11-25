# -*- coding: utf-8 -*-
"""
Twitch Stream Integrated Recorder & MP4 Converter (Toss Design System)
- Theme: Clean & Borderless Toss Design (Canvas, NeuCard, NeuInsetBed, Toss Signature Blue/Red/Green)
- Typography: Pretendard / SUIT
- Architecture: 2-Column Responsive Dashboard
  - Left Pane: Live Stream Recording, Metrics, Streamer Config, Auto-timer, Scheduler
  - Right Pane: Recorded Files Management & Fast MP4 Remuxer + Integrated Live Engine Logs
- Features:
  - Streamlink 8.6.2 lossless 1-hour split recording (.ts)
  - 30-sec automatic streamer live status detection (LIVE / OFFLINE)
  - Automatic background MP4 remuxing on segment completion (+faststart, 0% quality loss)
  - Batch / selected / single TS -> MP4 conversion
  - External .ts file picker & conversion
"""

import argparse
import ctypes
import datetime
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

# ==============================================================================
# Paths & System Constants
# ==============================================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DEFAULT_RECORDINGS_DIR = os.path.join(BASE_DIR, "recordings")
PLUGINS_DIR = os.path.join(BASE_DIR, "plugins")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
STOP_SIGNAL_FILE = os.path.join(BASE_DIR, ".stop_signal")

PYTHON_DIR = os.path.dirname(sys.executable)
PYTHONW_EXE = os.path.join(PYTHON_DIR, "pythonw.exe")
if not os.path.exists(PYTHONW_EXE):
    PYTHONW_EXE = sys.executable

STREAMLINK_CANDIDATES = [
    os.path.join(PYTHON_DIR, "Scripts", "streamlink.exe"),
    r"C:\Users\joajo\AppData\Local\Programs\Python\Python312\Scripts\streamlink.exe",
    r"C:\Users\joajo\AppData\Local\Programs\Python\Python38\Scripts\streamlink.exe",
    "streamlink",
]

FFMPEG_CANDIDATES = [
    r"C:\Users\joajo\Downloads\ffmpeg-8.1-essentials_build\ffmpeg-8.1-essentials_build\bin\ffmpeg.exe",
    r"C:\Users\joajo\AppData\Local\ms-playwright\ffmpeg-1011\ffmpeg-win64.exe",
    os.path.join(BASE_DIR, "ffmpeg.exe"),
    "ffmpeg",
]

FFPLAY_CANDIDATES = [
    r"C:\Users\joajo\Downloads\ffmpeg-8.1-essentials_build\ffmpeg-8.1-essentials_build\bin\ffplay.exe",
    os.path.join(BASE_DIR, "ffplay.exe"),
    "ffplay",
]

FFPROBE_CANDIDATES = [
    r"C:\Users\joajo\Downloads\ffmpeg-8.1-essentials_build\ffmpeg-8.1-essentials_build\bin\ffprobe.exe",
    os.path.join(BASE_DIR, "ffprobe.exe"),
    "ffprobe",
]

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# ==============================================================================
# Design Tokens (Toss Design System - Light / Dark Tuples)
# ==============================================================================
FONT_FAMILY = "Pretendard"

COLOR_CANVAS = ("#F2F4F6", "#0D1117")          # Toss light canvas / mild dark canvas
COLOR_CARD = ("#FFFFFF", "#1C222D")            # Toss clean floating card
COLOR_CARD_BORDER = ("#E5E8EB", "#262E3D")     # Subtle borderless divider
COLOR_INSET = ("#F2F5F8", "#131720")           # Toss inset bed
COLOR_INSET_BORDER = ("#E2E8F0", "#1E2532")

# Toss Signature Semantic Colors
COLOR_PRIMARY = "#3182F6"                      # Toss Signature Blue
COLOR_PRIMARY_HOVER = "#1B64DA"
COLOR_PRIMARY_TINT = ("#E8F3FF", "#182845")

COLOR_RED = "#F04452"                          # Toss Red (Recording / Live)
COLOR_RED_HOVER = "#D93644"
COLOR_RED_TINT = ("#FEECEE", "#38171E")

COLOR_GREEN = "#00C471"                        # Toss Mint Green (Success / Complete)
COLOR_GREEN_HOVER = "#00A35E"
COLOR_GREEN_TINT = ("#E6F9F1", "#123023")

COLOR_AMBER = "#FF9800"                        # Toss Amber (Pending / Warning)
COLOR_AMBER_TINT = ("#FFF6E5", "#382914")

COLOR_TEXT_PRIMARY = ("#191F28", "#EDEDF0")    # High contrast primary text
COLOR_TEXT_SECONDARY = ("#8B95A1", "#9EA6B2")  # Medium secondary text
COLOR_TEXT_TERTIARY = ("#B0B8C1", "#6B7684")   # Subdued metadata text


# ==============================================================================
# Helper Functions
# ==============================================================================
def find_streamlink_exe() -> str:
    for path in STREAMLINK_CANDIDATES:
        if path == "streamlink" or os.path.exists(path):
            return path
    return "streamlink"


def find_ffmpeg_exe() -> str:
    for path in FFMPEG_CANDIDATES:
        if path == "ffmpeg":
            try:
                r = subprocess.run(
                    ["ffmpeg", "-version"],
                    capture_output=True,
                    creationflags=CREATE_NO_WINDOW,
                )
                if r.returncode == 0:
                    return "ffmpeg"
            except Exception:
                continue
        elif os.path.exists(path):
            return path
    return "ffmpeg"


def find_ffplay_exe() -> str:
    for path in FFPLAY_CANDIDATES:
        if path == "ffplay":
            try:
                r = subprocess.run(
                    ["ffplay", "-version"],
                    capture_output=True,
                    creationflags=CREATE_NO_WINDOW,
                )
                if r.returncode == 0:
                    return "ffplay"
            except Exception:
                continue
        elif os.path.exists(path):
            return path
    return "ffplay"


def find_ffprobe_exe() -> str:
    for path in FFPROBE_CANDIDATES:
        if path == "ffprobe":
            try:
                r = subprocess.run(
                    ["ffprobe", "-version"],
                    capture_output=True,
                    creationflags=CREATE_NO_WINDOW,
                )
                if r.returncode == 0:
                    return "ffprobe"
            except Exception:
                continue
        elif os.path.exists(path):
            return path
    return "ffprobe"


def probe_media_duration(ffprobe_exe: str, filepath: str) -> float:
    """Probes accurate duration (in seconds) of a .ts or .mp4 file using ffprobe."""
    if not filepath or not os.path.exists(filepath):
        return 0.0
    try:
        r = subprocess.run(
            [
                ffprobe_exe,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                filepath,
            ],
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=CREATE_NO_WINDOW,
        )
        if r.returncode == 0 and r.stdout.strip():
            val = float(r.stdout.strip().splitlines()[0])
            if val > 0:
                return val
    except Exception:
        pass
    try:
        # Fallback estimation (~2.6GB per hour -> ~750KB/s)
        sz = os.path.getsize(filepath)
        return max(1.0, sz / (750 * 1024))
    except Exception:
        return 0.0


# ==============================================================================
# Built-in Live Timeshift / DVR Player Window (Growing .ts & .mp4 Instant Seek)
# ==============================================================================
class LiveTimeshiftPlayerWindow(ctk.CTkToplevel):
    """
    Embedded DVR / Timeshift Video Player Window for growing .ts and .mp4 files.
    - Plays growing .ts files in real-time without waiting for MP4 conversion.
    - Supports instant backward/forward seeking (-60s, -30s, -5s, +5s, +30s, +60s, slider drag).
    - Rich Keyboard & Mouse UX:
      * Left / Right Arrow: -5s / +5s
      * Shift + Left / Right: -30s / +30s
      * Ctrl + Left / Right: -60s / +60s
      * Up / Down Arrow or Mouse Wheel: Volume +5% / -5%
      * Space / K: Play / Pause
      * F / F11 / Enter / Double-Click: Toggle Fullscreen
      * Esc: Exit Fullscreen
      * M: Mute / Unmute
      * L / End: Jump to LIVE edge
      * Home / 0: Jump to Beginning (00:00:00)
      * T: Toggle Always-on-Top (PIP)
    - Embeds FFplay video surface directly inside the Tkinter canvas via Win32 SetParent + WS_DISABLED
      so all mouse clicks, double-clicks, wheel, and keyboard shortcuts are handled cleanly.
    """

    def __init__(self, app: "TossIntegratedStreamRecorderApp", filepath: str, start_near_live: bool = False):
        super().__init__(app)
        self.app = app
        self.filepath = filepath
        self.ffplay_exe = app.ffplay_exe
        self.ffprobe_exe = app.ffprobe_exe

        self.title(f"📺 실시간 DVR 타임머신 플레이어 - {os.path.basename(filepath)}")
        self.geometry("1020x660")
        self.minsize(760, 480)
        self.configure(fg_color=COLOR_CANVAS)

        # Playback & Window state
        self.proc: subprocess.Popen | None = None
        self.embedded_hwnd: int = 0
        self.is_paused = False
        self.is_dragging_slider = False
        self.is_fullscreen = False
        self.is_topmost = False
        self._normal_geometry = "1020x660"
        self.current_pos_sec = 0.0
        self.total_dur_sec = 0.0
        self.volume = 80
        self.is_muted = False
        self._closing = False
        self._play_Start_walltime = 0.0
        self._play_start_offset = 0.0
        self._session_id = 0
        self._osd_timer_id: str | None = None
        self._vol_debounce_id: str | None = None
        self._key_seek_debounce_id: str | None = None
        self._pending_seek_target: float | None = None

        self._build_player_ui()
        self.protocol("WM_DELETE_WINDOW", self.close_player)
        self._bind_shortcuts()

        # Initial probe and start
        self.after(150, lambda: self.load_and_play(filepath, start_near_live=start_near_live))
        self.after(400, self._player_ui_tick)

    def _bind_shortcuts(self):
        # 5-second default arrow key seeking + modifier keys for larger jumps
        self.bind("<Left>", lambda _e: self._keyboard_seek_step(-5))
        self.bind("<Right>", lambda _e: self._keyboard_seek_step(5))
        self.bind("<Shift-Left>", lambda _e: self._keyboard_seek_step(-30))
        self.bind("<Shift-Right>", lambda _e: self._keyboard_seek_step(30))
        self.bind("<Control-Left>", lambda _e: self._keyboard_seek_step(-60))
        self.bind("<Control-Right>", lambda _e: self._keyboard_seek_step(60))

        # Play / Pause
        self.bind("<space>", lambda _e: self.toggle_pause())
        self.bind("<KeyPress-k>", lambda _e: self.toggle_pause())
        self.bind("<KeyPress-K>", lambda _e: self.toggle_pause())

        # Fullscreen toggle & Escape exit
        self.bind("<Escape>", self._on_escape_key)
        self.bind("<F11>", lambda _e: self.toggle_fullscreen())
        self.bind("<Return>", lambda _e: self.toggle_fullscreen())
        self.bind("<KeyPress-f>", lambda _e: self.toggle_fullscreen())
        self.bind("<KeyPress-F>", lambda _e: self.toggle_fullscreen())

        # Volume & Mute
        self.bind("<Up>", lambda _e: self.adjust_volume(5))
        self.bind("<Down>", lambda _e: self.adjust_volume(-5))
        self.bind("<MouseWheel>", self._on_mouse_wheel)
        self.bind("<KeyPress-m>", lambda _e: self.toggle_mute())
        self.bind("<KeyPress-M>", lambda _e: self.toggle_mute())

        # Jump to Live / Start / Topmost
        self.bind("<KeyPress-l>", lambda _e: self.jump_to_live_edge())
        self.bind("<KeyPress-L>", lambda _e: self.jump_to_live_edge())
        self.bind("<End>", lambda _e: self.jump_to_live_edge())
        self.bind("<Home>", lambda _e: self.seek_to(0.0, osd_msg="⏮ 처음부터 재생 (00:00:00)"))
        self.bind("<KeyPress-0>", lambda _e: self.seek_to(0.0, osd_msg="⏮ 처음부터 재생 (00:00:00)"))
        self.bind("<KeyPress-t>", lambda _e: self.toggle_topmost())
        self.bind("<KeyPress-T>", lambda _e: self.toggle_topmost())

        # Mouse interactions on video area (Double-click = Fullscreen)
        self.video_container.bind("<Double-Button-1>", lambda _e: self.toggle_fullscreen())
        self.video_container.bind("<Button-1>", lambda _e: self.focus_set())

    def _build_player_ui(self):
        # Top Header Bar
        self.top_bar = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=12, height=44)
        self.top_bar.pack(fill=tk.X, padx=12, pady=(10, 6))

        self.lbl_mode_badge = ctk.CTkLabel(
            self.top_bar,
            text="🔴 실시간 DVR 타임시프트",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_RED_TINT,
            text_color=COLOR_RED,
            corner_radius=8,
            padx=10,
            pady=4,
        )
        self.lbl_mode_badge.pack(side=tk.LEFT, padx=(10, 8), pady=6)

        self.lbl_filename = ctk.CTkLabel(
            self.top_bar,
            text=os.path.basename(self.filepath),
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            anchor=tk.W,
        )
        self.lbl_filename.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=6)

        self.btn_topmost = ctk.CTkButton(
            self.top_bar,
            text="📌 항상 위 OFF",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_SECONDARY,
            width=92,
            height=30,
            corner_radius=8,
            command=self.toggle_topmost,
        )
        self.btn_topmost.pack(side=tk.RIGHT, padx=(4, 10), pady=6)

        self.btn_catchup_live = ctk.CTkButton(
            self.top_bar,
            text="🔴 LIVE 최신 시점 따라잡기",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_RED,
            hover_color=COLOR_RED_HOVER,
            text_color="#FFFFFF",
            height=30,
            corner_radius=8,
            command=self.jump_to_live_edge,
        )
        self.btn_catchup_live.pack(side=tk.RIGHT, padx=4, pady=6)

        # Video Surface Container
        self.video_container = tk.Frame(self, bg="#000000", highlightthickness=0, cursor="hand2")
        self.video_container.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))
        self.video_container.bind("<Configure>", self._on_video_container_resize)

        self.lbl_video_overlay = tk.Label(
            self.video_container,
            text="🎬 스트림 버퍼를 불러오는 중...",
            bg="#000000",
            fg="#FFFFFF",
            font=(FONT_FAMILY, 13, "bold"),
        )
        self.lbl_video_overlay.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        # Floating OSD Toast Badge (Top-Left inside video area)
        self.lbl_osd = tk.Label(
            self.video_container,
            text="",
            bg="#191F28",
            fg="#FFFFFF",
            font=(FONT_FAMILY, 12, "bold"),
            padx=14,
            pady=6,
        )

        # Bottom Control Deck
        self.ctrl_card = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=12)
        self.ctrl_card.pack(fill=tk.X, padx=12, pady=(0, 10))

        # Row 1: Timeline Seek Slider & Time Readout
        seek_row = ctk.CTkFrame(self.ctrl_card, fg_color="transparent")
        seek_row.pack(fill=tk.X, padx=14, pady=(10, 4))

        self.var_time_cur = tk.StringVar(value="00:00:00")
        self.var_time_tot = tk.StringVar(value="00:00:00")

        ctk.CTkLabel(
            seek_row,
            textvariable=self.var_time_cur,
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=COLOR_PRIMARY,
            width=70,
        ).pack(side=tk.LEFT)

        self.slider_seek = ctk.CTkSlider(
            seek_row,
            from_=0.0,
            to=100.0,
            number_of_steps=1000,
            fg_color=COLOR_INSET,
            progress_color=COLOR_PRIMARY,
            button_color=COLOR_PRIMARY,
            button_hover_color=COLOR_PRIMARY_HOVER,
            command=self._on_slider_move,
        )
        self.slider_seek.set(0.0)
        self.slider_seek.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10)
        self.slider_seek.bind("<ButtonPress-1>", self._on_slider_press)
        self.slider_seek.bind("<ButtonRelease-1>", self._on_slider_release)

        ctk.CTkLabel(
            seek_row,
            textvariable=self.var_time_tot,
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=COLOR_TEXT_SECONDARY,
            width=70,
        ).pack(side=tk.RIGHT)

        # Row 2: DVR Transport Buttons, Volume & Fullscreen
        btn_row = ctk.CTkFrame(self.ctrl_card, fg_color="transparent")
        btn_row.pack(fill=tk.X, padx=14, pady=(4, 4))

        # Left: Quick jump to start
        ctk.CTkButton(
            btn_row,
            text="⏮ 처음",
            width=64,
            height=32,
            corner_radius=8,
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            command=lambda: self.seek_to(0.0, osd_msg="⏮ 처음부터 재생"),
        ).pack(side=tk.LEFT, padx=(0, 4))

        # Center transport buttons (-1m, -30s, -5s, Play/Pause, +5s, +30s, +1m)
        for label, delta in [("⏪ -1분", -60), ("⏪ -30초", -30), ("⏪ -5초", -5)]:
            ctk.CTkButton(
                btn_row,
                text=label,
                width=68,
                height=32,
                corner_radius=8,
                fg_color=COLOR_INSET,
                hover_color=COLOR_PRIMARY_TINT,
                text_color=COLOR_TEXT_PRIMARY,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                command=lambda d=delta: self.seek_relative(d),
            ).pack(side=tk.LEFT, padx=2)

        self.btn_play_pause = ctk.CTkButton(
            btn_row,
            text="⏸ 일시정지",
            width=92,
            height=34,
            corner_radius=8,
            fg_color=COLOR_PRIMARY,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self.toggle_pause,
        )
        self.btn_play_pause.pack(side=tk.LEFT, padx=6)

        for label, delta in [("⏩ +5초", 5), ("⏩ +30초", 30), ("⏩ +1분", 60)]:
            ctk.CTkButton(
                btn_row,
                text=label,
                width=68,
                height=32,
                corner_radius=8,
                fg_color=COLOR_INSET,
                hover_color=COLOR_PRIMARY_TINT,
                text_color=COLOR_TEXT_PRIMARY,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                command=lambda d=delta: self.seek_relative(d),
            ).pack(side=tk.LEFT, padx=2)

        # Right: Fullscreen & Volume controls
        right_ctrl = ctk.CTkFrame(btn_row, fg_color="transparent")
        right_ctrl.pack(side=tk.RIGHT)

        self.btn_fullscreen = ctk.CTkButton(
            right_ctrl,
            text="⛶ 전체화면",
            width=82,
            height=32,
            corner_radius=8,
            fg_color=COLOR_PRIMARY_TINT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_PRIMARY,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            command=self.toggle_fullscreen,
        )
        self.btn_fullscreen.pack(side=tk.RIGHT, padx=(8, 0))

        self.lbl_vol_pct = ctk.CTkLabel(
            right_ctrl,
            text=f"{self.volume}%",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color=COLOR_TEXT_SECONDARY,
            width=36,
        )
        self.lbl_vol_pct.pack(side=tk.RIGHT, padx=(2, 0))

        self.slider_vol = ctk.CTkSlider(
            right_ctrl,
            from_=0,
            to=100,
            width=80,
            fg_color=COLOR_INSET,
            progress_color=COLOR_GREEN,
            button_color=COLOR_GREEN,
            command=self._on_volume_change,
        )
        self.slider_vol.set(self.volume)
        self.slider_vol.pack(side=tk.RIGHT, padx=2)

        self.btn_mute = ctk.CTkButton(
            right_ctrl,
            text="🔊",
            width=32,
            height=30,
            corner_radius=8,
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            command=self.toggle_mute,
        )
        self.btn_mute.pack(side=tk.RIGHT, padx=(0, 2))

        # Row 3: Subtle Shortcut Guide Bar
        hint_lbl = ctk.CTkLabel(
            self.ctrl_card,
            text="💡 단축키: [←/→] ±5초  •  [Shift+←/→] ±30초  •  [Space] 일시정지  •  [↑/↓/휠] 볼륨  •  [F/더블클릭] 전체화면  •  [ESC] 전체화면 해제  •  [L] 실시간 따라잡기",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_TERTIARY,
        )
        hint_lbl.pack(pady=(0, 8))

    # --------------------------------------------------------------------------
    # OSD Toast & Window State UX (Fullscreen, ESC, Topmost, Volume)
    # --------------------------------------------------------------------------
    def show_osd(self, msg: str, duration_ms: int = 1300):
        if self._closing:
            return
        try:
            self.lbl_osd.configure(text=msg)
            self.lbl_osd.place(x=18, y=18)
            self.lbl_osd.lift()
            if self._osd_timer_id:
                self.after_cancel(self._osd_timer_id)
            self._osd_timer_id = self.after(duration_ms, lambda: self.lbl_osd.place_forget())
        except Exception:
            pass

    def toggle_fullscreen(self):
        self.set_fullscreen(not self.is_fullscreen)

    def set_fullscreen(self, enable: bool):
        if self.is_fullscreen == enable:
            return
        self.is_fullscreen = enable

        if enable:
            self._normal_geometry = self.geometry()
            self.top_bar.pack_forget()
            self.video_container.pack_configure(padx=0, pady=0)
            self.ctrl_card.pack_configure(padx=0, pady=0)
            self.attributes("-fullscreen", True)
            self.btn_fullscreen.configure(text="🗗 창모드(ESC)", fg_color=COLOR_AMBER_TINT, text_color=COLOR_AMBER)
            self.show_osd("⛶ 전체화면 모드 (ESC 키로 해제)")
        else:
            self.attributes("-fullscreen", False)
            if self._normal_geometry:
                self.geometry(self._normal_geometry)
            self.video_container.pack_forget()
            self.ctrl_card.pack_forget()
            self.top_bar.pack(fill=tk.X, padx=12, pady=(10, 6))
            self.video_container.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))
            self.ctrl_card.pack(fill=tk.X, padx=12, pady=(0, 10))
            self.btn_fullscreen.configure(text="⛶ 전체화면", fg_color=COLOR_PRIMARY_TINT, text_color=COLOR_PRIMARY)
            self.show_osd("🗗 일반 창모드 복귀")

        self.focus_set()

    def _on_escape_key(self, _event=None):
        if self.is_fullscreen:
            self.set_fullscreen(False)

    def toggle_topmost(self):
        self.is_topmost = not self.is_topmost
        self.attributes("-topmost", self.is_topmost)
        if self.is_topmost:
            self.btn_topmost.configure(
                text="📌 항상 위 ON",
                fg_color=COLOR_PRIMARY_TINT,
                text_color=COLOR_PRIMARY,
            )
            self.show_osd("📌 항상 위(PIP) 고정 켜짐")
        else:
            self.btn_topmost.configure(
                text="📌 항상 위 OFF",
                fg_color=COLOR_INSET,
                text_color=COLOR_TEXT_SECONDARY,
            )
            self.show_osd("📌 항상 위(PIP) 고정 해제")

    def adjust_volume(self, delta: int):
        new_vol = max(0, min(100, self.volume + delta))
        self.volume = new_vol
        self.slider_vol.set(new_vol)
        self.lbl_vol_pct.configure(text=f"{new_vol}%")
        if new_vol > 0 and self.is_muted:
            self.is_muted = False
            self.btn_mute.configure(text="🔊")
        elif new_vol == 0:
            self.btn_mute.configure(text="🔇")
        self.show_osd(f"🔊 볼륨: {new_vol}%")
        self._schedule_volume_restart()

    def _on_mouse_wheel(self, event):
        delta = 5 if event.delta > 0 else -5
        self.adjust_volume(delta)

    def _schedule_volume_restart(self):
        if self._vol_debounce_id:
            self.after_cancel(self._vol_debounce_id)
        self._vol_debounce_id = self.after(280, lambda: self.seek_to(self.current_pos_sec))

    # --------------------------------------------------------------------------
    # Playback & Instant Timeshift Seeking
    # --------------------------------------------------------------------------
    def load_and_play(self, filepath: str, start_near_live: bool = False):
        self.filepath = filepath
        self.lbl_filename.configure(text=os.path.basename(filepath))
        dur = self._compute_current_duration()
        self.total_dur_sec = max(1.0, dur)
        self.slider_seek.configure(to=max(10.0, self.total_dur_sec))
        self.var_time_tot.set(seconds_to_hms(self.total_dur_sec))

        if start_near_live and dur > 6.0:
            target_sec = max(0.0, dur - 4.0)
        else:
            target_sec = 0.0

        self.seek_to(target_sec)

    def _compute_current_duration(self) -> float:
        # If playing the currently active recording file, combine part_start_time & ffprobe
        if (
            self.app.is_recording
            and self.app.current_file_path
            and os.path.abspath(self.filepath) == os.path.abspath(self.app.current_file_path)
            and self.app.part_start_time
        ):
            live_elapsed = max(1.0, time.time() - self.app.part_start_time)
            return live_elapsed
        probed = probe_media_duration(self.ffprobe_exe, self.filepath)
        return max(1.0, probed)

    def _keyboard_seek_step(self, delta_sec: float):
        """Accumulates rapid arrow key presses smoothly before firing FFplay seek."""
        dur = self._compute_current_duration()
        self.total_dur_sec = max(self.total_dur_sec, dur)
        base_pos = self._pending_seek_target if self._pending_seek_target is not None else self.current_pos_sec
        target = max(0.0, min(max(0.0, self.total_dur_sec - 1.0), base_pos + delta_sec))
        self._pending_seek_target = target
        self.current_pos_sec = target
        self.var_time_cur.set(seconds_to_hms(target))
        if not self.is_dragging_slider:
            self.slider_seek.set(min(target, self.slider_seek.cget("to")))

        sign = "+" if delta_sec > 0 else ""
        icon = "⏩" if delta_sec > 0 else "⏪"
        self.show_osd(f"{icon} {sign}{int(delta_sec)}초 이동 → {seconds_to_hms(target)}")

        if self._key_seek_debounce_id:
            self.after_cancel(self._key_seek_debounce_id)
        self._key_seek_debounce_id = self.after(140, self._commit_pending_keyboard_seek)

    def _commit_pending_keyboard_seek(self):
        self._key_seek_debounce_id = None
        if self._pending_seek_target is not None:
            t = self._pending_seek_target
            self._pending_seek_target = None
            self.seek_to(t)

    def seek_relative(self, delta_sec: float):
        dur = self._compute_current_duration()
        self.total_dur_sec = max(self.total_dur_sec, dur)
        target = max(0.0, min(max(0.0, self.total_dur_sec - 1.0), self.current_pos_sec + delta_sec))
        sign = "+" if delta_sec > 0 else ""
        icon = "⏩" if delta_sec > 0 else "⏪"
        self.seek_to(target, osd_msg=f"{icon} {sign}{int(delta_sec)}초 ({seconds_to_hms(target)})")

    def jump_to_live_edge(self):
        # If a newer part was created during live recording, switch to the latest recording file automatically
        if (
            self.app.is_recording
            and self.app.current_file_path
            and os.path.exists(self.app.current_file_path)
            and os.path.getsize(self.app.current_file_path) > 0
        ):
            if os.path.abspath(self.filepath) != os.path.abspath(self.app.current_file_path):
                self.filepath = self.app.current_file_path
                self.lbl_filename.configure(text=os.path.basename(self.filepath))

        dur = self._compute_current_duration()
        self.total_dur_sec = max(1.0, dur)
        target = max(0.0, self.total_dur_sec - 3.5)
        self.seek_to(target, osd_msg=f"🔴 LIVE 최신 시점 ({seconds_to_hms(target)})")

    def seek_to(self, target_sec: float, osd_msg: str | None = None):
        if self._closing:
            return
        if osd_msg:
            self.show_osd(osd_msg)
        if not os.path.exists(self.filepath) or os.path.getsize(self.filepath) == 0:
            self.lbl_video_overlay.configure(text="⏳ 아직 녹화된 스트림 데이터가 없습니다. 방송 시작 후 자동 재생됩니다.")
            self.lbl_video_overlay.lift()
            return

        self._session_id += 1
        cur_session = self._session_id

        target_sec = max(0.0, target_sec)
        self.current_pos_sec = target_sec
        self._play_start_offset = target_sec
        self._play_Start_walltime = time.time()
        self.is_paused = False
        self.btn_play_pause.configure(text="⏸ 일시정지", fg_color=COLOR_PRIMARY)
        self.var_time_cur.set(seconds_to_hms(target_sec))
        if not self.is_dragging_slider:
            self.slider_seek.set(min(target_sec, self.slider_seek.cget("to")))

        old_proc = self.proc
        self.proc = None
        self.embedded_hwnd = 0

        self.update_idletasks()
        vw = max(320, self.video_container.winfo_width())
        vh = max(180, self.video_container.winfo_height())
        parent_hwnd = self.video_container.winfo_id()
        win_title = f"DVR_EMBED_{os.getpid()}_{cur_session}"

        vol = 0 if self.is_muted else int(self.volume)
        cmd = [
            self.ffplay_exe,
            "-window_title", win_title,
            "-noborder",
            "-x", str(vw),
            "-y", str(vh),
            "-volume", str(vol),
            "-ss", f"{target_sec:.2f}",
            self.filepath,
        ]

        def launch_and_embed():
            try:
                new_proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception as e:
                if old_proc and old_proc.poll() is None:
                    try:
                        old_proc.terminate()
                    except Exception:
                        pass
                self.app.log_message(f"[플레이어 오류] FFplay 실행 실패: {e}")
                return

            user32 = ctypes.windll.user32
            hwnd = 0
            for _ in range(60):
                if self._closing or cur_session != self._session_id:
                    try:
                        new_proc.terminate()
                    except Exception:
                        pass
                hwnd = user32.FindWindowW(None, win_title)
                if hwnd:
                    break
                time.sleep(0.025)

            if hwnd and not self._closing and cur_session == self._session_id:
                GWL_STYLE = -16
                WS_CHILD = 0x40000000
                WS_VISIBLE = 0x10000000
                WS_DISABLED = 0x08000000  # Pass mouse/keyboard focus cleanly to Tkinter parent
                user32.SetParent(hwnd, parent_hwnd)
                user32.SetWindowLongW(hwnd, GWL_STYLE, WS_CHILD | WS_VISIBLE | WS_DISABLED)
                user32.MoveWindow(hwnd, 0, 0, vw, vh, True)
                self.embedded_hwnd = hwnd
                self.proc = new_proc
                self.after(0, self._on_embed_ready)

            if old_proc and old_proc.poll() is None:
                try:
                    ctypes.windll.ntdll.NtResumeProcess(int(old_proc._handle))
                except Exception:
                    pass
                try:
                    old_proc.terminate()
                except Exception:
                    pass

        threading.Thread(target=launch_and_embed, daemon=True).start()

    def _on_embed_ready(self):
        if self._closing:
            return
        self.lbl_video_overlay.lower()
        self.focus_set()

    def toggle_pause(self):
        if not self.proc or self.proc.poll() is not None:
            return
        try:
            handle = int(self.proc._handle)
            if not self.is_paused:
                ctypes.windll.ntdll.NtSuspendProcess(handle)
                self.is_paused = True
                self._play_start_offset = self.current_pos_sec
                self.btn_play_pause.configure(text="▶ 계속 재생", fg_color=COLOR_GREEN)
                self.show_osd("⏸ 일시정지")
            else:
                ctypes.windll.ntdll.NtResumeProcess(handle)
                self.is_paused = False
                self._play_Start_walltime = time.time()
                self.btn_play_pause.configure(text="⏸ 일시정지", fg_color=COLOR_PRIMARY)
                self.show_osd("▶ 재생 재개")
        except Exception as e:
            self.app.log_message(f"[플레이어 일시정지 오류] {e}")

    def toggle_mute(self):
        self.is_muted = not self.is_muted
        self.btn_mute.configure(text="🔇" if self.is_muted else "🔊")
        self.show_osd("🔇 음소거 켜짐" if self.is_muted else f"🔊 음소거 해제 ({self.volume}%)")
        self.seek_to(self.current_pos_sec)

    def _on_volume_change(self, val: float):
        self.volume = int(val)
        self.lbl_vol_pct.configure(text=f"{self.volume}%")
        if self.volume > 0 and self.is_muted:
            self.is_muted = False
            self.btn_mute.configure(text="🔊")
        self._schedule_volume_restart()

    def _on_slider_press(self, _event=None):
        self.is_dragging_slider = True

    def _on_slider_move(self, val: float):
        if self.is_dragging_slider:
            self.var_time_cur.set(seconds_to_hms(val))
            self.show_osd(f"🎯 탐색 이동: {seconds_to_hms(val)}")

    def _on_slider_release(self, _event=None):
        if not self.is_dragging_slider:
            return
        self.is_dragging_slider = False
        target = float(self.slider_seek.get())
        self.seek_to(target, osd_msg=f"🎯 {seconds_to_hms(target)} 시점으로 이동")

    def _on_video_container_resize(self, event):
        if self.embedded_hwnd:
            try:
                ctypes.windll.user32.MoveWindow(
                    self.embedded_hwnd, 0, 0, max(100, event.width), max(100, event.height), True
                )
            except Exception:
                pass

    def _player_ui_tick(self):
        if self._closing:
            return

        is_live_file = bool(
            self.app.is_recording
            and self.app.current_file_path
            and os.path.abspath(self.filepath) == os.path.abspath(self.app.current_file_path)
        )

        # Update total duration dynamically if file is growing
        if is_live_file and self.app.part_start_time:
            self.total_dur_sec = max(self.total_dur_sec, time.time() - self.app.part_start_time)
            self.lbl_mode_badge.configure(
                text="🔴 실시간 녹화 중 (DVR 타임시프트)",
                fg_color=COLOR_RED_TINT,
                text_color=COLOR_RED,
            )
        else:
            self.lbl_mode_badge.configure(
                text="🎬 녹화본 탐색 재생",
                fg_color=COLOR_PRIMARY_TINT,
                text_color=COLOR_PRIMARY,
            )

        self.slider_seek.configure(to=max(10.0, self.total_dur_sec))
        self.var_time_tot.set(seconds_to_hms(self.total_dur_sec))

        if self.proc and self.proc.poll() is None and not self.is_paused and self._pending_seek_target is None:
            elapsed = time.time() - self._play_Start_walltime
            self.current_pos_sec = min(self.total_dur_sec, self._play_start_offset + elapsed)
            if not self.is_dragging_slider:
                self.var_time_cur.set(seconds_to_hms(self.current_pos_sec))
                self.slider_seek.set(self.current_pos_sec)

            # Update LIVE button badge with lag behind live edge
            if is_live_file:
                behind = max(0.0, self.total_dur_sec - self.current_pos_sec)
                if behind <= 6.0:
                    self.btn_catchup_live.configure(
                        text=f"🔴 LIVE 실시간 (-{behind:.0f}초)",
                        fg_color=COLOR_RED,
                    )
                else:
                    self.btn_catchup_live.configure(
                        text=f"⏩ LIVE 따라잡기 (-{seconds_to_hms(behind)})",
                        fg_color=COLOR_AMBER,
                    )

        self.after(400, self._player_ui_tick)

    def _terminate_proc(self):
        p = self.proc
        self.proc = None
        self.embedded_hwnd = 0
        if p and p.poll() is None:
            try:
                if self.is_paused:
                    ctypes.windll.ntdll.NtResumeProcess(int(p._handle))
                p.terminate()
            except Exception:
                pass

    def close_player(self):
        self._closing = True
        self._terminate_proc()
        self.destroy()


def parse_streamer_id(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if not text:
        return ""
    text = re.sub(r"^https?://(www\.|m\.)?twitch\.tv/", "", text, flags=re.IGNORECASE)
    text = text.split("/")[0].split("?")[0].strip().lower()
    return text


def duration_str_to_seconds(dur_str: str) -> int:
    try:
        parts = [int(p) for p in dur_str.strip().split(":")]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 1:
            return parts[0]
    except Exception:
        pass
    return 3600


def seconds_to_hms(sec: float) -> str:
    sec = max(0, int(sec))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def hms_to_seconds(hms: str) -> float:
    try:
        parts = hms.strip().split(":")
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        pass
    return 0.0


def format_bytes(size_bytes: int) -> str:
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"




# ==============================================================================
# Main Application Entrypoint (Refactored Multi-Streamer Dashboard)
# ==============================================================================
from app_dashboard import TossIntegratedStreamRecorderApp  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Twitch Stream Integrated Recorder & MP4 Remuxer")
    parser.add_argument("--streamer", type=str, default="", help="Twitch streamer ID or channel URL")
    parser.add_argument("--auto-start", action="store_true", help="Start recording immediately upon launch")
    parser.add_argument("--start-part", type=int, default=1, help="Initial part number to start recording from (default: 1)")
    parser.add_argument(
        "--ignore-stop-signal-sec",
        type=float,
        default=0.0,
        help="Ignore .stop_signal file for N seconds after startup",
    )
    args = parser.parse_args()

    app = TossIntegratedStreamRecorderApp(args)
    app.mainloop()


if __name__ == "__main__":
    main()
