# -*- coding: utf-8 -*-
"""
Twitch Stream TS -> MP4 Lossless Faststart Converter (Toss / Gemgemgen Design System)
- Layout: 2-Column Responsive Dashboard (Left Controls & Actions, Right Full-Height File List & Logs)
- Theme: Clean & Borderless Toss Design (Canvas, NeuCard, NeuInsetBed, Toss Signature Blue & Red)
- Typography: Pretendard / SUIT
- Engine: FFmpeg Remux (-c copy -movflags +faststart, 0% Quality Loss, ~200x Speed)
"""

import argparse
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
LOGS_DIR = os.path.join(BASE_DIR, "logs")

FFMPEG_CANDIDATES = [
    r"C:\Users\joajo\Downloads\ffmpeg-8.1-essentials_build\ffmpeg-8.1-essentials_build\bin\ffmpeg.exe",
    r"C:\Users\joajo\AppData\Local\ms-playwright\ffmpeg-1011\ffmpeg-win64.exe",
    os.path.join(BASE_DIR, "ffmpeg.exe"),
    "ffmpeg",
]

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# ==============================================================================
# Toss / Gemgemgen Design Tokens (Light / Dark Tuples) - Shared with recorder_gui.py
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

COLOR_RED = "#F04452"                          # Toss Red (Destructive / Cancel)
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


def seconds_to_hms(sec: float) -> str:
    sec = max(0, int(sec))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_bytes(size_bytes: int) -> str:
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def hms_to_seconds(hms: str) -> float:
    try:
        parts = hms.strip().split(":")
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        pass
    return 0.0


# ==============================================================================
# Main Converter GUI Application (Two-Column Responsive Dashboard)
# ==============================================================================
class TossTsToMp4ConverterApp(ctk.CTk):
    def __init__(self, cli_args: argparse.Namespace):
        super().__init__()
        self.cli_args = cli_args

        # Configure Window - Widescreen 2-column layout
        self.title("트위치 TS → MP4 무손실 고속 변환기 (Toss 2-Column)")
        self.geometry("1240x800")
        self.minsize(1060, 680)

        os.makedirs(DEFAULT_RECORDINGS_DIR, exist_ok=True)
        os.makedirs(LOGS_DIR, exist_ok=True)

        self.ffmpeg_exe = find_ffmpeg_exe()
        self.config = self.load_config()

        # Appearance mode setup (Shared with recorder_gui.py)
        theme_mode = self.config.get("theme_mode", "System")
        ctk.set_appearance_mode(theme_mode)
        ctk.set_default_color_theme("blue")
        self.configure(fg_color=COLOR_CANVAS)

        # Runtime State
        self.is_converting = False
        self.stop_requested = False
        self.current_process: subprocess.Popen | None = None
        self.convert_thread: threading.Thread | None = None
        self.log_queue: queue.Queue[str] = queue.Queue()

        # File item tracking: list of dicts
        self.ts_items: list[dict] = []
        self.checkbox_vars: dict[str, tk.BooleanVar] = {}

        self._init_variables()
        self._build_ui()
        self._refresh_file_list()

        self.log_message(f"[시스템] FFmpeg 리먹싱 엔진: {self.ffmpeg_exe}")
        self.log_message(f"[시스템] 스캔 대상 폴더: {self.var_scan_dir.get()}")
        self.log_message("[안내] 무손실 스트림 복사(-c copy -movflags +faststart)로 화질 저하 0%, 재생 시간/탐색(Seek) 문제를 완벽 해결합니다.")

        self.protocol("WM_DELETE_WINDOW", self.on_close_window)
        self.after(150, self._ui_tick)

        if self.cli_args.file and os.path.exists(self.cli_args.file):
            self.after(400, lambda: self.start_single_file_conversion(self.cli_args.file))

    # --------------------------------------------------------------------------
    # Configuration Management (Synchronized with config.json)
    # --------------------------------------------------------------------------
    def load_config(self) -> dict:
        defaults = {
            "output_dir": DEFAULT_RECORDINGS_DIR,
            "theme_mode": "System",
            "converter_delete_original": False,
            "converter_faststart": True,
            "converter_skip_existing": True,
        }
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                defaults.update(loaded)
            except Exception:
                pass
        return defaults

    def save_config(self):
        data = {}
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}

        data["output_dir"] = self.var_scan_dir.get().strip() or DEFAULT_RECORDINGS_DIR
        data["theme_mode"] = self.var_theme_mode.get()
        data["converter_delete_original"] = self.var_delete_ts.get()
        data["converter_faststart"] = self.var_faststart.get()
        data["converter_skip_existing"] = self.var_skip_existing.get()

        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.log_message(f"[경고] 설정 저장 실패: {e}")

    def _init_variables(self):
        self.var_scan_dir = tk.StringVar(value=self.config.get("output_dir", DEFAULT_RECORDINGS_DIR))
        self.var_theme_mode = tk.StringVar(value=self.config.get("theme_mode", "System"))
        self.var_delete_ts = tk.BooleanVar(value=self.config.get("converter_delete_original", False))
        self.var_faststart = tk.BooleanVar(value=self.config.get("converter_faststart", True))
        self.var_skip_existing = tk.BooleanVar(value=self.config.get("converter_skip_existing", True))
        self.var_filter_mode = tk.StringVar(value="전체 보기")

        # Hero Status & Metrics
        self.var_status_badge = tk.StringVar(value="대기 중 (READY)")
        self.var_current_file = tk.StringVar(value="변환 대기 중 (우측 목록에서 파일을 선택하거나 일괄 변환을 시작하세요)")
        self.var_metric_total = tk.StringVar(value="0개")
        self.var_metric_pending = tk.StringVar(value="0개")
        self.var_metric_done = tk.StringVar(value="0개")
        self.var_metric_speed = tk.StringVar(value="무손실 Copy")
        self.var_progress_text = tk.StringVar(value="진행률: 0% (00:00:00 / 00:00:00)")

    # --------------------------------------------------------------------------
    # UI Construction (2-Column Responsive Dashboard)
    # --------------------------------------------------------------------------
    def _build_ui(self):
        # 0. Fixed Top Navigation Bar
        nav_bar = ctk.CTkFrame(self, fg_color="transparent", height=46)
        nav_bar.pack(fill=tk.X, padx=20, pady=(12, 6))

        title_box = ctk.CTkFrame(nav_bar, fg_color="transparent")
        title_box.pack(side=tk.LEFT)

        lbl_app = ctk.CTkLabel(
            title_box,
            text="트위치 TS → MP4 무손실 변환기",
            font=ctk.CTkFont(family=FONT_FAMILY, size=20, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        )
        lbl_app.pack(anchor=tk.W)

        lbl_sub = ctk.CTkLabel(
            title_box,
            text="화질 저하 0% 고속 리먹싱 • 총 재생 시간(Duration) & 즉시 구간 탐색(Seek) 복원",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SECONDARY,
        )
        lbl_sub.pack(anchor=tk.W)

        right_nav = ctk.CTkFrame(nav_bar, fg_color="transparent")
        right_nav.pack(side=tk.RIGHT)

        btn_add_files = ctk.CTkButton(
            right_nav,
            text="➕ 개별 .ts 파일 직접 선택",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_PRIMARY_TINT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_PRIMARY,
            height=34,
            corner_radius=10,
            command=self.pick_and_convert_files,
        )
        btn_add_files.pack(side=tk.LEFT, padx=(0, 10))

        theme_map = {"라이트": "Light", "다크": "Dark", "시스템": "System"}
        inv_theme = {"Light": "라이트", "Dark": "다크", "System": "시스템"}
        init_val = inv_theme.get(self.var_theme_mode.get(), "시스템")

        self.seg_theme = ctk.CTkSegmentedButton(
            right_nav,
            values=["라이트", "다크", "시스템"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_INSET,
            selected_color=COLOR_PRIMARY,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_INSET,
            unselected_hover_color=COLOR_CARD_BORDER,
            height=34,
            corner_radius=10,
            command=lambda v: self.set_theme_mode(theme_map.get(v, "System")),
        )
        self.seg_theme.set(init_val)
        self.seg_theme.pack(side=tk.LEFT)

        # ----------------------------------------------------------------------
        # Main 2-Column Split Container
        # ----------------------------------------------------------------------
        main_split = ctk.CTkFrame(self, fg_color="transparent")
        main_split.pack(fill=tk.BOTH, expand=True, padx=16, pady=(4, 12))

        # ======================================================================
        # LEFT PANE: Controls, Actions, Status & Options (width ~ 430px)
        # ======================================================================
        self.left_scroll = ctk.CTkScrollableFrame(
            main_split,
            width=430,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=COLOR_INSET,
            scrollbar_button_hover_color=COLOR_CARD_BORDER,
        )
        self.left_scroll.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        # --- Left Card 1: Status & Live Conversion Progress ---
        card_status = self._create_card(self.left_scroll)
        card_status.pack(fill=tk.X, pady=(0, 10))

        c_status_head = ctk.CTkFrame(card_status, fg_color="transparent")
        c_status_head.pack(fill=tk.X, padx=14, pady=(12, 8))

        self.badge_status = ctk.CTkLabel(
            c_status_head,
            textvariable=self.var_status_badge,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_INSET,
            text_color=COLOR_TEXT_PRIMARY,
            corner_radius=10,
            padx=10,
            pady=4,
        )
        self.badge_status.pack(side=tk.LEFT)

        self.lbl_speed_badge = ctk.CTkLabel(
            c_status_head,
            textvariable=self.var_metric_speed,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_PRIMARY,
            fg_color=COLOR_PRIMARY_TINT,
            corner_radius=10,
            padx=10,
            pady=4,
        )
        self.lbl_speed_badge.pack(side=tk.RIGHT)

        # Current File Name Box
        file_box = ctk.CTkFrame(card_status, fg_color=COLOR_INSET, corner_radius=10)
        file_box.pack(fill=tk.X, padx=14, pady=(0, 8))

        lbl_f_icon = ctk.CTkLabel(file_box, text="🎞", font=ctk.CTkFont(family=FONT_FAMILY, size=13))
        lbl_f_icon.pack(side=tk.LEFT, padx=(10, 4), pady=6)

        lbl_f_name = ctk.CTkLabel(
            file_box,
            textvariable=self.var_current_file,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_PRIMARY,
            anchor=tk.W,
            wraplength=350,
            justify=tk.LEFT,
        )
        lbl_f_name.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4, pady=6)

        # Progress bar & text
        self.progress_bar = ctk.CTkProgressBar(
            card_status,
            height=8,
            corner_radius=4,
            fg_color=COLOR_INSET,
            progress_color=COLOR_PRIMARY,
        )
        self.progress_bar.set(0.0)
        self.progress_bar.pack(fill=tk.X, padx=14, pady=(0, 6))

        lbl_prog = ctk.CTkLabel(
            card_status,
            textvariable=self.var_progress_text,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_PRIMARY,
        )
        lbl_prog.pack(anchor=tk.E, padx=14, pady=(0, 10))

        # Metrics 2x2 Grid
        metrics_grid = ctk.CTkFrame(card_status, fg_color="transparent")
        metrics_grid.pack(fill=tk.X, padx=14, pady=(0, 12))
        metrics_grid.columnconfigure((0, 1), weight=1, uniform="m_col")

        self._create_metric_tile(metrics_grid, 0, 0, "스캔된 .ts", self.var_metric_total, COLOR_TEXT_PRIMARY)
        self._create_metric_tile(metrics_grid, 0, 1, "미변환 대기", self.var_metric_pending, COLOR_AMBER)
        self._create_metric_tile(metrics_grid, 1, 0, "MP4 변환완료", self.var_metric_done, COLOR_GREEN)
        self._create_metric_tile(metrics_grid, 1, 1, "변환 모드", tk.StringVar(value="무손실 Copy"), COLOR_PRIMARY)

        # --- Left Card 2: CTA Action Buttons ---
        card_cta = self._create_card(self.left_scroll)
        card_cta.pack(fill=tk.X, pady=(0, 10))

        ctk.CTkLabel(
            card_cta,
            text="⚡ 변환 실행 작업",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=14, pady=(12, 8))

        self.btn_convert_selected = ctk.CTkButton(
            card_cta,
            text="⚡ 체크된 항목 MP4 변환 시작",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            fg_color=COLOR_PRIMARY,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color="#FFFFFF",
            height=42,
            corner_radius=10,
            command=self.start_selected_conversion,
        )
        self.btn_convert_selected.pack(fill=tk.X, padx=14, pady=(0, 6))

        self.btn_convert_all = ctk.CTkButton(
            card_cta,
            text="🚀 미변환 파일 전체 일괄 변환",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=COLOR_GREEN,
            hover_color=COLOR_GREEN_HOVER,
            text_color="#FFFFFF",
            height=40,
            corner_radius=10,
            command=self.start_all_pending_conversion,
        )
        self.btn_convert_all.pack(fill=tk.X, padx=14, pady=(0, 6))

        self.btn_stop = ctk.CTkButton(
            card_cta,
            text="⏹ 변환 중단 (STOP)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_SECONDARY,
            height=34,
            corner_radius=10,
            state="disabled",
            command=self.stop_conversion,
        )
        self.btn_stop.pack(fill=tk.X, padx=14, pady=(0, 12))

        # --- Left Card 3: Storage Folder & Remux Options ---
        card_cfg = self._create_card(self.left_scroll)
        card_cfg.pack(fill=tk.X, pady=(0, 10))

        ctk.CTkLabel(
            card_cfg,
            text="📁 저장 폴더 및 리먹싱 옵션",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=14, pady=(12, 8))

        # Directory selector
        self.ent_dir = ctk.CTkEntry(
            card_cfg,
            textvariable=self.var_scan_dir,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=32,
            corner_radius=8,
        )
        self.ent_dir.pack(fill=tk.X, padx=14, pady=(0, 6))

        dir_btns = ctk.CTkFrame(card_cfg, fg_color="transparent")
        dir_btns.pack(fill=tk.X, padx=14, pady=(0, 10))

        ctk.CTkButton(
            dir_btns,
            text="폴더 변경",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=30,
            corner_radius=8,
            command=self.browse_scan_dir,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        ctk.CTkButton(
            dir_btns,
            text="📂 폴더 열기",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_PRIMARY_TINT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_PRIMARY,
            height=30,
            corner_radius=8,
            command=self.open_scan_dir,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        # Remux Switches
        sw_faststart = ctk.CTkSwitch(
            card_cfg,
            text="탐색 인덱스 앞단 배치 (+faststart)",
            variable=self.var_faststart,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            progress_color=COLOR_PRIMARY,
            command=self.save_config,
        )
        sw_faststart.pack(anchor=tk.W, padx=14, pady=(2, 6))

        sw_skip = ctk.CTkSwitch(
            card_cfg,
            text="이미 변환된 .mp4 건너뛰기",
            variable=self.var_skip_existing,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_PRIMARY,
            progress_color=COLOR_PRIMARY,
            command=self.save_config,
        )
        sw_skip.pack(anchor=tk.W, padx=14, pady=(0, 6))

        sw_del = ctk.CTkSwitch(
            card_cfg,
            text="변환 완료 후 원본 .ts 자동 삭제",
            variable=self.var_delete_ts,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_RED,
            progress_color=COLOR_RED,
            command=self.save_config,
        )
        sw_del.pack(anchor=tk.W, padx=14, pady=(0, 12))

        # --- Left Card 4: Principle Tip Box ---
        card_tip = self._create_card(self.left_scroll)
        card_tip.pack(fill=tk.X, pady=(0, 4))

        ctk.CTkLabel(
            card_tip,
            text="💡 총 재생 시간 & 탐색(Seek) 복원",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_PRIMARY,
        ).pack(anchor=tk.W, padx=14, pady=(10, 2))

        ctk.CTkLabel(
            card_tip,
            text="• 트위치 녹화 원본(.ts)은 인코딩 없이 컨테이너만 .mp4로 교체하므로 화질 저하가 0%입니다.\n"
                 "• 1시간(2.6GB) 기준 약 15~25초 만에 변환되며, 재생 시간과 마우스 탐색(Seek)이 즉각 동작합니다.",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SECONDARY,
            justify=tk.LEFT,
            wraplength=380,
        ).pack(anchor=tk.W, padx=14, pady=(0, 10))

        # ======================================================================
        # RIGHT PANE: Vertical Full-Height File List & Live Console
        # ======================================================================
        right_container = ctk.CTkFrame(main_split, fg_color="transparent")
        right_container.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        card_list = self._create_card(right_container)
        card_list.pack(fill=tk.BOTH, expand=True)

        # Card Top Toolbar: Tab Switcher & Filter Controls
        list_toolbar = ctk.CTkFrame(card_list, fg_color="transparent")
        list_toolbar.pack(fill=tk.X, padx=16, pady=(12, 8))

        self.seg_tab = ctk.CTkSegmentedButton(
            list_toolbar,
            values=["🎬 녹화 파일 변환 목록", "📡 실시간 FFmpeg 로그"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_INSET,
            selected_color=COLOR_PRIMARY,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_INSET,
            unselected_hover_color=COLOR_CARD_BORDER,
            height=32,
            corner_radius=8,
            command=self._switch_bottom_tab,
        )
        self.seg_tab.set("🎬 녹화 파일 변환 목록")
        self.seg_tab.pack(side=tk.LEFT)

        # Right-aligned list filter & batch selection
        self.ctrl_bar = ctk.CTkFrame(list_toolbar, fg_color="transparent")
        self.ctrl_bar.pack(side=tk.RIGHT)

        self.seg_filter = ctk.CTkSegmentedButton(
            self.ctrl_bar,
            values=["전체", "미변환만", "완료만"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            selected_color=COLOR_PRIMARY,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_INSET,
            unselected_hover_color=COLOR_CARD_BORDER,
            height=30,
            corner_radius=8,
            command=lambda _: self._refresh_file_list(),
        )
        self.seg_filter.set("전체")
        self.seg_filter.pack(side=tk.LEFT, padx=(0, 6))

        ctk.CTkButton(
            self.ctrl_bar,
            text="✔ 미변환 선택",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=30,
            width=90,
            corner_radius=8,
            command=self.select_all_pending,
        ).pack(side=tk.LEFT, padx=(0, 3))

        ctk.CTkButton(
            self.ctrl_bar,
            text="해제",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_SECONDARY,
            height=30,
            width=48,
            corner_radius=8,
            command=self.deselect_all,
        ).pack(side=tk.LEFT, padx=(0, 3))

        ctk.CTkButton(
            self.ctrl_bar,
            text="🔄 새로고침",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_PRIMARY_TINT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_PRIMARY,
            height=30,
            width=80,
            corner_radius=8,
            command=self._refresh_file_list,
        ).pack(side=tk.LEFT)

        # Tab Content Area (Full Stretch Height)
        self.tab_container = ctk.CTkFrame(card_list, fg_color="transparent")
        self.tab_container.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 14))

        # View 1: Scrollable Files List (Stretches vertically to window height)
        self.view_files = ctk.CTkFrame(self.tab_container, fg_color="transparent")
        self.files_scroll = ctk.CTkScrollableFrame(
            self.view_files,
            fg_color=COLOR_INSET,
            corner_radius=12,
            scrollbar_button_color=COLOR_CARD_BORDER,
            scrollbar_button_hover_color=COLOR_TEXT_TERTIARY,
        )
        self.files_scroll.pack(fill=tk.BOTH, expand=True)

        # View 2: Live Log Console
        self.view_log = ctk.CTkFrame(self.tab_container, fg_color="transparent")
        self.txt_log = ctk.CTkTextbox(
            self.view_log,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=("#F8F9FA", "#0F141C"),
            text_color=COLOR_TEXT_PRIMARY,
            corner_radius=12,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
        )
        self.txt_log.pack(fill=tk.BOTH, expand=True)

        # Initially show file list
        self.view_files.pack(fill=tk.BOTH, expand=True)

    # --------------------------------------------------------------------------
    # UI Component Helpers (Toss Style)
    # --------------------------------------------------------------------------
    def _create_card(self, parent) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent,
            fg_color=COLOR_CARD,
            corner_radius=16,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
        )

    def _create_metric_tile(self, parent, row_idx: int, col_idx: int, title: str, text_var: tk.StringVar, accent_color):
        tile = ctk.CTkFrame(parent, fg_color=COLOR_INSET, corner_radius=10)
        tile.grid(row=row_idx, column=col_idx, padx=3, pady=3, sticky="nsew")

        ctk.CTkLabel(
            tile,
            text=title,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_SECONDARY,
        ).pack(anchor=tk.W, padx=10, pady=(6, 1))

        ctk.CTkLabel(
            tile,
            textvariable=text_var,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=accent_color,
        ).pack(anchor=tk.W, padx=10, pady=(0, 6))

    def _switch_bottom_tab(self, selected_tab: str):
        if "목록" in selected_tab:
            self.view_log.pack_forget()
            self.view_files.pack(fill=tk.BOTH, expand=True)
            self.ctrl_bar.pack(side=tk.RIGHT)
            self._refresh_file_list()
        else:
            self.view_files.pack_forget()
            self.ctrl_bar.pack_forget()
            self.view_log.pack(fill=tk.BOTH, expand=True)

    def set_theme_mode(self, mode: str):
        self.var_theme_mode.set(mode)
        ctk.set_appearance_mode(mode)
        self.save_config()

    # --------------------------------------------------------------------------
    # Logging & Console Output
    # --------------------------------------------------------------------------
    def log_message(self, msg: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.log_queue.put(line)
        try:
            log_file = os.path.join(LOGS_DIR, f"converter_{datetime.datetime.now().strftime('%Y%m%d')}.log")
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def _flush_log_queue(self):
        while not self.log_queue.empty():
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self.txt_log.insert(tk.END, line + "\n")
            self.txt_log.see(tk.END)

    def _ui_tick(self):
        self._flush_log_queue()
        self.after(150, self._ui_tick)

    # --------------------------------------------------------------------------
    # File Discovery & List Rendering
    # --------------------------------------------------------------------------
    def browse_scan_dir(self):
        chosen = filedialog.askdirectory(initialdir=self.var_scan_dir.get() or DEFAULT_RECORDINGS_DIR)
        if chosen:
            self.var_scan_dir.set(os.path.normpath(chosen))
            self.save_config()
            self._refresh_file_list()

    def open_scan_dir(self):
        target = self.var_scan_dir.get().strip() or DEFAULT_RECORDINGS_DIR
        os.makedirs(target, exist_ok=True)
        os.startfile(target)

    def pick_and_convert_files(self):
        if self.is_converting:
            messagebox.showinfo("변환 진행 중", "현재 변환 작업이 진행 중입니다.")
            return
        files = filedialog.askopenfilenames(
            initialdir=self.var_scan_dir.get() or DEFAULT_RECORDINGS_DIR,
            title="MP4로 무손실 변환할 .ts 파일을 선택하세요",
            filetypes=[("MPEG-TS Video Files", "*.ts"), ("All Files", "*.*")],
        )
        if files:
            targets = [os.path.normpath(f) for f in files if f.lower().endswith(".ts")]
            if targets:
                self._start_batch_worker(targets)

    def _refresh_file_list(self):
        for widget in self.files_scroll.winfo_children():
            widget.destroy()

        base = self.var_scan_dir.get().strip() or DEFAULT_RECORDINGS_DIR
        if not os.path.exists(base):
            self.var_metric_total.set("0개")
            self.var_metric_pending.set("0개")
            self.var_metric_done.set("0개")
            return

        collected = []
        for root_dir, _, files in os.walk(base):
            for fname in files:
                if fname.lower().endswith(".ts"):
                    ts_path = os.path.join(root_dir, fname)
                    mp4_path = os.path.splitext(ts_path)[0] + ".mp4"
                    try:
                        st = os.stat(ts_path)
                        has_mp4 = os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 1024
                        mp4_size = os.path.getsize(mp4_path) if has_mp4 else 0
                        rel_folder = os.path.relpath(root_dir, base)
                        streamer_tag = rel_folder if rel_folder != "." else "기본폴더"
                        collected.append({
                            "mtime": st.st_mtime,
                            "fname": fname,
                            "size": st.st_size,
                            "ts_path": ts_path,
                            "mp4_path": mp4_path,
                            "has_mp4": has_mp4,
                            "mp4_size": mp4_size,
                            "streamer": streamer_tag,
                        })
                    except OSError:
                        pass

        collected.sort(key=lambda x: x["mtime"], reverse=True)
        self.ts_items = collected

        total_count = len(collected)
        done_count = sum(1 for item in collected if item["has_mp4"])
        pending_count = total_count - done_count

        self.var_metric_total.set(f"{total_count}개")
        self.var_metric_pending.set(f"{pending_count}개")
        self.var_metric_done.set(f"{done_count}개")

        filter_val = self.seg_filter.get()
        filtered = []
        for item in collected:
            if filter_val == "미변환만" and item["has_mp4"]:
                continue
            if filter_val == "완료만" and not item["has_mp4"]:
                continue
            filtered.append(item)

        if not filtered:
            ctk.CTkLabel(
                self.files_scroll,
                text="조건에 맞는 .ts 녹화 파일이 없습니다.",
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                text_color=COLOR_TEXT_TERTIARY,
            ).pack(pady=40)
            return

        new_checkbox_vars: dict[str, tk.BooleanVar] = {}

        for item in filtered:
            ts_path = item["ts_path"]
            mp4_path = item["mp4_path"]
            has_mp4 = item["has_mp4"]
            dt_str = datetime.datetime.fromtimestamp(item["mtime"]).strftime("%Y-%m-%d %H:%M")

            # Preserve selection or default to True if pending
            prev_var = self.checkbox_vars.get(ts_path)
            default_checked = prev_var.get() if prev_var is not None else (not has_mp4)
            chk_var = tk.BooleanVar(value=default_checked)
            new_checkbox_vars[ts_path] = chk_var

            row_card = ctk.CTkFrame(
                self.files_scroll,
                fg_color=COLOR_CARD,
                corner_radius=10,
                border_width=1,
                border_color=COLOR_CARD_BORDER,
            )
            row_card.pack(fill=tk.X, pady=3, padx=2)

            # Checkbox
            chk = ctk.CTkCheckBox(
                row_card,
                text="",
                variable=chk_var,
                width=22,
                checkbox_width=18,
                checkbox_height=18,
                corner_radius=5,
                fg_color=COLOR_PRIMARY,
                hover_color=COLOR_PRIMARY_HOVER,
            )
            chk.pack(side=tk.LEFT, padx=(10, 2), pady=8)

            # Badge Pill (Status)
            if has_mp4:
                badge_txt = "✔ MP4 완료"
                badge_fg = COLOR_GREEN_TINT
                badge_tc = COLOR_GREEN
            else:
                badge_txt = "⏳ 미변환"
                badge_fg = COLOR_AMBER_TINT
                badge_tc = COLOR_AMBER

            ctk.CTkLabel(
                row_card,
                text=badge_txt,
                font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
                fg_color=badge_fg,
                text_color=badge_tc,
                corner_radius=6,
                padx=7,
                pady=2,
            ).pack(side=tk.LEFT, padx=(2, 8))

            # File Info
            info_f = ctk.CTkFrame(row_card, fg_color="transparent")
            info_f.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=6)

            ctk.CTkLabel(
                info_f,
                text=item["fname"],
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                text_color=COLOR_TEXT_PRIMARY,
                anchor=tk.W,
            ).pack(anchor=tk.W)

            sub_text = f"@{item['streamer']}  •  {dt_str}  •  원본 TS: {format_bytes(item['size'])}"
            if has_mp4:
                sub_text += f"  →  MP4: {format_bytes(item['mp4_size'])}"

            ctk.CTkLabel(
                info_f,
                text=sub_text,
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                text_color=COLOR_TEXT_SECONDARY,
                anchor=tk.W,
            ).pack(anchor=tk.W)

            # Action Buttons on Right
            act_f = ctk.CTkFrame(row_card, fg_color="transparent")
            act_f.pack(side=tk.RIGHT, padx=10, pady=6)

            if has_mp4:
                ctk.CTkButton(
                    act_f,
                    text="▶ MP4 재생",
                    width=80,
                    height=28,
                    corner_radius=7,
                    fg_color=COLOR_GREEN_TINT,
                    hover_color=COLOR_CARD_BORDER,
                    text_color=COLOR_GREEN,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    command=lambda p=mp4_path: os.startfile(p),
                ).pack(side=tk.LEFT, padx=2)

                ctk.CTkButton(
                    act_f,
                    text="재변환",
                    width=54,
                    height=28,
                    corner_radius=7,
                    fg_color=COLOR_INSET,
                    hover_color=COLOR_CARD_BORDER,
                    text_color=COLOR_TEXT_SECONDARY,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    command=lambda p=ts_path: self.start_single_file_conversion(p, force=True),
                ).pack(side=tk.LEFT, padx=2)
            else:
                ctk.CTkButton(
                    act_f,
                    text="⚡ 즉시 MP4 변환",
                    width=100,
                    height=28,
                    corner_radius=7,
                    fg_color=COLOR_PRIMARY_TINT,
                    hover_color=COLOR_CARD_BORDER,
                    text_color=COLOR_PRIMARY,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    command=lambda p=ts_path: self.start_single_file_conversion(p, force=True),
                ).pack(side=tk.LEFT, padx=2)

            ctk.CTkButton(
                act_f,
                text="📂",
                width=34,
                height=28,
                corner_radius=7,
                fg_color=COLOR_INSET,
                hover_color=COLOR_CARD_BORDER,
                text_color=COLOR_TEXT_PRIMARY,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12),
                command=lambda p=(mp4_path if has_mp4 else ts_path): self._reveal_in_explorer(p),
            ).pack(side=tk.LEFT, padx=(2, 0))

        self.checkbox_vars = new_checkbox_vars

    def _reveal_in_explorer(self, fpath: str):
        if os.path.exists(fpath):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(fpath)])
        else:
            folder = os.path.dirname(fpath)
            if os.path.exists(folder):
                os.startfile(folder)

    def select_all_pending(self):
        for item in self.ts_items:
            ts_path = item["ts_path"]
            if ts_path in self.checkbox_vars:
                self.checkbox_vars[ts_path].set(not item["has_mp4"])

    def deselect_all(self):
        for var in self.checkbox_vars.values():
            var.set(False)

    # --------------------------------------------------------------------------
    # Conversion Engine (FFmpeg Lossless Remux + Faststart)
    # --------------------------------------------------------------------------
    def start_single_file_conversion(self, ts_path: str, force: bool = True):
        if self.is_converting:
            messagebox.showinfo("변환 진행 중", "현재 다른 파일 변환이 진행 중입니다.")
            return
        self._start_batch_worker([ts_path], force_overwrite=force)

    def start_selected_conversion(self):
        if self.is_converting:
            return
        selected = [p for p, var in self.checkbox_vars.items() if var.get() and os.path.exists(p)]
        if not selected:
            messagebox.showwarning("선택된 파일 없음", "변환할 .ts 파일을 하나 이상 체크해 주세요.")
            return
        self._start_batch_worker(selected, force_overwrite=not self.var_skip_existing.get())

    def start_all_pending_conversion(self):
        if self.is_converting:
            return
        self._refresh_file_list()
        pending = [item["ts_path"] for item in self.ts_items if not item["has_mp4"] and os.path.exists(item["ts_path"])]
        if not pending:
            messagebox.showinfo("변환 완료", "모든 .ts 파일이 이미 .mp4로 변환되어 있습니다!")
            return
        self._start_batch_worker(pending, force_overwrite=True)

    def _start_batch_worker(self, target_files: list[str], force_overwrite: bool = False):
        self.save_config()
        self.is_converting = True
        self.stop_requested = False

        self.btn_convert_selected.configure(state="disabled", fg_color=COLOR_INSET, text_color=COLOR_TEXT_SECONDARY)
        self.btn_convert_all.configure(state="disabled", fg_color=COLOR_INSET, text_color=COLOR_TEXT_SECONDARY)
        self.btn_stop.configure(state="normal", fg_color=COLOR_RED, hover_color=COLOR_RED_HOVER, text_color="#FFFFFF")

        self.badge_status.configure(fg_color=COLOR_PRIMARY_TINT, text_color=COLOR_PRIMARY)
        self.var_status_badge.set(f"⚡ 변환 중 ({len(target_files)}개)")

        self.convert_thread = threading.Thread(
            target=self._batch_convert_worker,
            args=(target_files, force_overwrite),
            daemon=True,
        )
        self.convert_thread.start()

    def stop_conversion(self):
        if not self.is_converting:
            return
        self.stop_requested = True
        self.log_message("[중단 요청] 현재 변환 작업을 안전하게 중단합니다...")
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.terminate()
            except Exception:
                pass

    def _batch_convert_worker(self, target_files: list[str], force_overwrite: bool):
        total = len(target_files)
        success_cnt = 0
        skip_cnt = 0
        fail_cnt = 0

        for idx, ts_path in enumerate(target_files, start=1):
            if self.stop_requested:
                break

            fname = os.path.basename(ts_path)
            mp4_path = os.path.splitext(ts_path)[0] + ".mp4"
            temp_mp4_path = os.path.splitext(ts_path)[0] + ".converting.mp4"

            if not force_overwrite and os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 1024:
                self.log_message(f"[{idx}/{total}] 건너뜀 (이미 MP4 존재): {fname}")
                skip_cnt += 1
                continue

            self.after(0, lambda i=idx, t=total, fn=fname: self._update_active_file_ui(i, t, fn))
            self.log_message("============================================================")
            self.log_message(f"[{idx}/{total}] MP4 무손실 리먹싱 시작: {fname}")

            cmd = [
                self.ffmpeg_exe,
                "-y",
                "-i", ts_path,
                "-c", "copy",
            ]
            if self.var_faststart.get():
                cmd.extend(["-movflags", "+faststart"])
            cmd.append(temp_mp4_path)

            start_t = time.time()
            duration_sec = 0.0
            last_speed = "계산 중..."

            try:
                self.current_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                )

                assert self.current_process.stdout is not None
                for raw_line in self.current_process.stdout:
                    if self.stop_requested:
                        break
                    line = raw_line.strip()
                    if not line:
                        continue

                    # Parse total duration
                    if "Duration:" in line and duration_sec <= 0:
                        m_dur = re.search(r"Duration:\s*(\d{2}:\d{2}:\d{2}\.\d+)", line)
                        if m_dur:
                            duration_sec = hms_to_seconds(m_dur.group(1))

                    # Parse live progress frame/time/speed
                    if "time=" in line:
                        m_time = re.search(r"time=(\d{2}:\d{2}:\d{2}\.\d+)", line)
                        m_spd = re.search(r"speed=\s*([\d\.]+x)", line)
                        if m_spd:
                            last_speed = m_spd.group(1)
                        if m_time:
                            cur_sec = hms_to_seconds(m_time.group(1))
                            ratio = min(0.99, cur_sec / duration_sec) if duration_sec > 0 else 0.5
                            pct = int(ratio * 100)
                            prog_str = (
                                f"진행률: {pct}% ({seconds_to_hms(cur_sec)} / {seconds_to_hms(duration_sec)})"
                                if duration_sec > 0
                                else f"처리 위치: {seconds_to_hms(cur_sec)}"
                            )
                            self.after(
                                0,
                                lambda r=ratio, ps=prog_str, sp=last_speed: self._update_live_progress(r, ps, sp),
                            )
                    elif "Starting second pass: moving the moov atom" in line:
                        self.log_message("  → [인덱스 최적화] MOOV 탐색 인덱스를 파일 선두(+faststart)로 배치 중...")
                        self.after(
                            0,
                            lambda: self._update_live_progress(0.99, "인덱스(MOOV) 선두 배치 중 (99%)...", last_speed),
                        )

                rc = self.current_process.wait()

                if self.stop_requested:
                    if os.path.exists(temp_mp4_path):
                        try:
                            os.remove(temp_mp4_path)
                        except OSError:
                            pass
                    self.log_message(f"  ✖ 사용자 요청으로 변환이 취소되었습니다: {fname}")
                    break

                if rc == 0 and os.path.exists(temp_mp4_path) and os.path.getsize(temp_mp4_path) > 1024:
                    if os.path.exists(mp4_path):
                        os.remove(mp4_path)
                    os.replace(temp_mp4_path, mp4_path)
                    elapsed = time.time() - start_t
                    out_size = os.path.getsize(mp4_path)
                    success_cnt += 1
                    self.log_message(
                        f"  ✔ 변환 완료! ({elapsed:.1f}초 소요, 크기: {format_bytes(out_size)}) -> {os.path.basename(mp4_path)}"
                    )

                    if self.var_delete_ts.get():
                        try:
                            os.remove(ts_path)
                            self.log_message(f"  🗑 원본 .ts 자동 삭제 완료: {fname}")
                        except OSError as e:
                            self.log_message(f"  [경고] 원본 .ts 삭제 실패: {e}")
                else:
                    fail_cnt += 1
                    if os.path.exists(temp_mp4_path):
                        try:
                            os.remove(temp_mp4_path)
                        except OSError:
                            pass
                    self.log_message(f"  ✖ 변환 실패 (종료 코드 {rc}): {fname}")

            except Exception as e:
                fail_cnt += 1
                self.log_message(f"  ✖ 변환 오류 ({fname}): {e}")

        self.after(0, lambda: self._on_batch_finished(success_cnt, skip_cnt, fail_cnt))

    def _update_active_file_ui(self, idx: int, total: int, fname: str):
        self.var_status_badge.set(f"⚡ 리먹싱 진행 중 ({idx}/{total})")
        self.var_current_file.set(f"[{idx}/{total}] {fname} → .mp4 변환 중...")
        self.progress_bar.set(0.02)

    def _update_live_progress(self, ratio: float, prog_str: str, speed_str: str):
        self.progress_bar.set(max(0.0, min(1.0, ratio)))
        self.var_progress_text.set(prog_str)
        self.var_metric_speed.set(f"⚡ {speed_str}")

    def _on_batch_finished(self, success_cnt: int, skip_cnt: int, fail_cnt: int):
        self.is_converting = False
        self.current_process = None

        self.btn_convert_selected.configure(state="normal", fg_color=COLOR_PRIMARY, text_color="#FFFFFF")
        self.btn_convert_all.configure(state="normal", fg_color=COLOR_GREEN, text_color="#FFFFFF")
        self.btn_stop.configure(state="disabled", fg_color=COLOR_INSET, text_color=COLOR_TEXT_SECONDARY)

        if self.stop_requested:
            self.badge_status.configure(fg_color=COLOR_AMBER_TINT, text_color=COLOR_AMBER)
            self.var_status_badge.set("⏹ 변환 중단됨")
            self.var_current_file.set("사용자에 의해 변환이 중단되었습니다.")
            self.progress_bar.set(0.0)
        elif fail_cnt == 0 and success_cnt > 0:
            self.badge_status.configure(fg_color=COLOR_GREEN_TINT, text_color=COLOR_GREEN)
            self.var_status_badge.set(f"✔ 변환 완료 ({success_cnt}개 성공)")
            self.var_current_file.set(f"총 {success_cnt}개 파일이 MP4로 완벽하게 무손실 변환되었습니다!")
            self.var_progress_text.set("진행률: 100% (완료)")
            self.progress_bar.set(1.0)
        else:
            self.badge_status.configure(fg_color=COLOR_INSET, text_color=COLOR_TEXT_PRIMARY)
            self.var_status_badge.set(f"완료 (성공 {success_cnt} / 건너뜀 {skip_cnt} / 실패 {fail_cnt})")

        self._refresh_file_list()

    def on_close_window(self):
        self.save_config()
        if self.is_converting:
            ans = messagebox.askyesno(
                "변환 진행 중",
                "현재 .ts → .mp4 변환이 진행 중입니다.\n변환을 중단하고 창을 닫으시겠습니까?",
            )
            if not ans:
                return
            self.stop_conversion()
            time.sleep(0.4)
        self.destroy()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Twitch TS to MP4 Lossless Converter GUI")
    parser.add_argument("--file", type=str, default="", help="Immediately convert a specific .ts file")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    app = TossTsToMp4ConverterApp(args)
    app.mainloop()
