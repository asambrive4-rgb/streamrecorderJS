# -*- coding: utf-8 -*-
"""
Main 2-Column Responsive Dashboard for Twitch Stream Integrated Recorder & MP4 Converter.
- Left Pane:
  1. Streamer Profile Cards (Add / Edit / Delete, 1-click Switch, All-Streamer LIVE/OFFLINE Status,
     Circular Twitch Avatar with Initial-Badge Fallback)
  2. Focused Hero Recording Controller (3 Live Metrics, START/STOP, Manual Split, Live DVR, Folder)
- Right Pane:
  - Recorded Files & MP4 Remuxer (Auto-filtered by selected streamer + '전체' toggle,
    Status filter, Auto-hiding Conversion Progress Bar)
  - Integrated Live Engine Logs
- Top Bar:
  - Clean header (no subtitle), Settings Popup (⚙), External .ts Picker, Light/Dark/System Theme
- Architecture:
  - Uses RecordingManager / RecordingSession (ready for future multi-streamer concurrent recording)
  - Full backward compatibility with all 4 .bat shortcuts and CLI arguments.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import queue
import re
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from recording_core import (
    CREATE_NO_WINDOW,
    RecordingManager,
    RecordingSession,
    format_bytes,
    normalize_root_output_dir,
    resolve_streamer_save_dir,
    seconds_to_hms,
)
from streamer_store import (
    AvatarCache,
    StreamerProfile,
    build_initial_profiles,
    check_live_via_streamlink,
    fetch_twitch_batch_metadata,
    parse_streamer_id,
)
from ui_modals import SettingsModal, StreamerEditModal


def hms_to_seconds(hms: str) -> float:
    try:
        parts = hms.strip().split(":")
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        pass
    return 0.0


class TossIntegratedStreamRecorderApp(ctk.CTk):
    def __init__(self, cli_args: argparse.Namespace):
        super().__init__()
        self.cli_args = cli_args

        # Import shared constants & DVR player from stream_recorder without circular init issues
        import stream_recorder as sr

        self._sr = sr
        self.BASE_DIR = sr.BASE_DIR
        self.CONFIG_PATH = sr.CONFIG_PATH
        self.DEFAULT_RECORDINGS_DIR = sr.DEFAULT_RECORDINGS_DIR
        self.PLUGINS_DIR = sr.PLUGINS_DIR
        self.LOGS_DIR = sr.LOGS_DIR
        self.STOP_SIGNAL_FILE = sr.STOP_SIGNAL_FILE
        self.AVATAR_CACHE_DIR = os.path.join(self.BASE_DIR, ".avatar_cache")

        self.FONT_FAMILY = sr.FONT_FAMILY
        self.COLOR_CANVAS = sr.COLOR_CANVAS
        self.COLOR_CARD = sr.COLOR_CARD
        self.COLOR_CARD_BORDER = sr.COLOR_CARD_BORDER
        self.COLOR_INSET = sr.COLOR_INSET
        self.COLOR_PRIMARY = sr.COLOR_PRIMARY
        self.COLOR_PRIMARY_HOVER = sr.COLOR_PRIMARY_HOVER
        self.COLOR_PRIMARY_TINT = sr.COLOR_PRIMARY_TINT
        self.COLOR_RED = sr.COLOR_RED
        self.COLOR_RED_HOVER = sr.COLOR_RED_HOVER
        self.COLOR_RED_TINT = sr.COLOR_RED_TINT
        self.COLOR_GREEN = sr.COLOR_GREEN
        self.COLOR_GREEN_HOVER = sr.COLOR_GREEN_HOVER
        self.COLOR_GREEN_TINT = sr.COLOR_GREEN_TINT
        self.COLOR_AMBER = sr.COLOR_AMBER
        self.COLOR_AMBER_TINT = sr.COLOR_AMBER_TINT
        self.COLOR_TEXT_PRIMARY = sr.COLOR_TEXT_PRIMARY
        self.COLOR_TEXT_SECONDARY = sr.COLOR_TEXT_SECONDARY
        self.COLOR_TEXT_TERTIARY = sr.COLOR_TEXT_TERTIARY

        # Configure Main Window
        self.title("트위치 무손실 통합 레코더 & MP4 변환기")
        self.geometry("1260x820")
        self.minsize(1060, 700)

        # Setup required directories
        os.makedirs(self.DEFAULT_RECORDINGS_DIR, exist_ok=True)
        os.makedirs(self.PLUGINS_DIR, exist_ok=True)
        os.makedirs(self.LOGS_DIR, exist_ok=True)
        os.makedirs(self.AVATAR_CACHE_DIR, exist_ok=True)
        if os.path.exists(self.STOP_SIGNAL_FILE):
            try:
                os.remove(self.STOP_SIGNAL_FILE)
            except OSError:
                pass

        self.streamlink_exe = sr.find_streamlink_exe()
        self.ffmpeg_exe = sr.find_ffmpeg_exe()
        self.ffplay_exe = sr.find_ffplay_exe()
        self.ffprobe_exe = sr.find_ffprobe_exe()

        self.dvr_player_window = None
        self.settings_modal: SettingsModal | None = None
        self.avatar_cache = AvatarCache(self.AVATAR_CACHE_DIR)
        self._ctk_avatar_refs: dict[tuple[str, int], ctk.CTkImage] = {}

        # Load config & profiles
        self.config = self.load_config()
        self.profiles: list[StreamerProfile] = []
        self.selected_streamer_id: str = ""
        self.streamer_live_map: dict[str, bool | None] = {}  # None = checking/unknown
        self._card_widgets: dict[str, dict] = {}
        self._last_profile_list_sig = None

        # Appearance mode setup
        theme_mode = self.config.get("theme_mode", "System")
        ctk.set_appearance_mode(theme_mode)
        ctk.set_default_color_theme("blue")
        self.configure(fg_color=self.COLOR_CANVAS)

        # Recording Manager (session-based, future concurrent-ready)
        self.recording_manager = RecordingManager(allow_concurrent=False)
        self.last_scheduled_trigger_date: str = ""
        ignore_sec = float(getattr(cli_args, "ignore_stop_signal_sec", 0.0) or 0.0)
        self._ignore_stop_signal_until = time.time() + max(0.0, ignore_sec)

        # Converting Runtime State
        self.is_converting = False
        self.convert_stop_requested = False
        self.current_convert_process: subprocess.Popen | None = None
        self.convert_thread: threading.Thread | None = None
        self.auto_convert_queue: queue.Queue[str] = queue.Queue()
        self._hide_progress_after_id: str | None = None
        self._progress_visible = False

        # File List State
        self.checkbox_vars: dict[str, tk.BooleanVar] = {}
        self.ts_items: list[dict] = []
        self._is_refreshing_files = False
        self._last_rendered_signature = None
        self.file_scan_result_queue: queue.Queue = queue.Queue()

        # Background Metadata / Live Status State
        self._destroying = False
        self.metadata_result_queue: queue.Queue = queue.Queue()
        self._is_polling_status = False
        self.log_queue: queue.Queue[str] = queue.Queue()

        self._init_variables_and_profiles()
        self._apply_cli_overrides()
        self._build_ui()
        self._render_streamer_cards(force=True)
        self._sync_selected_streamer_ui()
        self._update_settings_summary_pill()
        self._refresh_file_list(force_render=True)

        # Persist normalized config (e.g. migrated profiles & normalized root dir)
        self.save_config()

        self.log_message(f"[시스템] Streamlink 엔진: {self.streamlink_exe}")
        self.log_message(f"[시스템] FFmpeg 변환 엔진: {self.ffmpeg_exe}")
        self.log_message(f"[시스템] 녹화 저장 루트: {self.var_output_dir.get()}")
        self.log_message(f"[시스템] 등록된 스트리머 {len(self.profiles)}명 로드 완료")

        # Start periodic UI Tick & Background All-Streamer Online Poller
        self._tick_counter = 0
        self.protocol("WM_DELETE_WINDOW", self.on_close_window)
        self.after(200, self._ui_tick)

        self.online_thread = threading.Thread(target=self._auto_check_all_online_loop, daemon=True)
        self.online_thread.start()

        if getattr(self.cli_args, "auto_start", False):
            self.after(600, self._handle_cli_auto_start)

    # --------------------------------------------------------------------------
    # Compatibility Properties (Used by LiveTimeshiftPlayerWindow)
    # --------------------------------------------------------------------------
    @property
    def is_recording(self) -> bool:
        return self.recording_manager.is_any_recording()

    @property
    def current_file_path(self) -> str:
        sess = self.recording_manager.get_primary_active_session()
        return sess.current_file_path if sess else ""

    @property
    def part_start_time(self) -> float | None:
        sess = self.recording_manager.get_primary_active_session()
        return sess.part_start_time if sess else None

    # --------------------------------------------------------------------------
    # Configuration & Profile Store
    # --------------------------------------------------------------------------
    def load_config(self) -> dict:
        defaults = {
            "streamer_id": "",
            "streamers": [],
            "quality": "720p60,720p,best",
            "segment_duration": "01:00:00",
            "file_ext": "ts",
            "output_dir": self.DEFAULT_RECORDINGS_DIR,
            "use_streamer_subfolder": True,
            "use_adblock_proxy": True,
            "proxy_urls": "https://eu.luminous.dev,https://lb-as.cdn-perfprod.com,https://eu2.luminous.dev",
            "auto_convert_mp4": True,
            "converter_delete_original": False,
            "schedule_enabled": False,
            "schedule_repeat_daily": True,
            "schedule_start_time": "01:00",
            "schedule_end_time": "07:00",
            "theme_mode": "System",
        }
        if os.path.exists(self.CONFIG_PATH):
            try:
                with open(self.CONFIG_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    defaults.update(loaded)
            except Exception:
                pass
        return defaults

    def save_config(self):
        data = {
            "streamer_id": self.selected_streamer_id,
            "streamers": [p.to_dict() for p in self.profiles],
            "quality": self.var_quality.get().strip() or "720p60,720p,best",
            "segment_duration": self.var_segment_duration.get().strip() or "01:00:00",
            "file_ext": "ts",
            "output_dir": self.var_output_dir.get().strip() or self.DEFAULT_RECORDINGS_DIR,
            "use_streamer_subfolder": True,
            "use_adblock_proxy": self.var_use_proxy.get(),
            "proxy_urls": self.var_proxy_urls.get().strip(),
            "auto_convert_mp4": self.var_auto_convert_mp4.get(),
            "converter_delete_original": self.var_delete_ts.get(),
            "schedule_enabled": self.var_schedule_enabled.get(),
            "schedule_repeat_daily": self.var_schedule_repeat.get(),
            "schedule_start_time": self.var_sched_start.get().strip(),
            "schedule_end_time": self.var_sched_end.get().strip(),
            "theme_mode": self.var_theme_mode.get(),
        }
        try:
            with open(self.CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            self.log_message(f"[설정 저장 실패] {e}")

    def _init_variables_and_profiles(self):
        cfg = self.config

        # Build initial profiles & normalize root output directory (prevent zukivors/zukivors nesting)
        legacy_id = parse_streamer_id(cfg.get("streamer_id", ""))
        saved_streamers = cfg.get("streamers", [])
        known_ids = {legacy_id} if legacy_id else set()
        if isinstance(saved_streamers, list):
            for item in saved_streamers:
                if isinstance(item, dict) and item.get("id"):
                    known_ids.add(parse_streamer_id(str(item["id"])))

        normalized_root = normalize_root_output_dir(
            cfg.get("output_dir", self.DEFAULT_RECORDINGS_DIR),
            self.DEFAULT_RECORDINGS_DIR,
            known_streamer_ids=known_ids,
        )
        self.profiles = build_initial_profiles(saved_streamers, legacy_id, normalized_root)

        # Pick initial selected streamer
        profile_ids = [p.id for p in self.profiles]
        if legacy_id and legacy_id in profile_ids:
            self.selected_streamer_id = legacy_id
        elif profile_ids:
            self.selected_streamer_id = profile_ids[0]
        else:
            self.selected_streamer_id = ""

        for p in self.profiles:
            self.streamer_live_map.setdefault(p.id, None)

        # Shared Recording/Conversion Settings
        self.var_quality = tk.StringVar(value=cfg.get("quality", "720p60,720p,best"))
        self.var_segment_duration = tk.StringVar(value=cfg.get("segment_duration", "01:00:00"))
        self.var_output_dir = tk.StringVar(value=normalized_root)
        self.var_use_proxy = tk.BooleanVar(value=cfg.get("use_adblock_proxy", True))
        self.var_proxy_urls = tk.StringVar(
            value=cfg.get("proxy_urls", "https://eu.luminous.dev,https://lb-as.cdn-perfprod.com,https://eu2.luminous.dev")
        )
        self.var_auto_convert_mp4 = tk.BooleanVar(value=cfg.get("auto_convert_mp4", True))
        self.var_delete_ts = tk.BooleanVar(value=cfg.get("converter_delete_original", False))

        # Daily Scheduler (preserved in Settings Modal)
        self.var_schedule_enabled = tk.BooleanVar(value=cfg.get("schedule_enabled", False))
        self.var_schedule_repeat = tk.BooleanVar(value=cfg.get("schedule_repeat_daily", True))
        self.var_sched_start = tk.StringVar(value=cfg.get("schedule_start_time", "01:00"))
        self.var_sched_end = tk.StringVar(value=cfg.get("schedule_end_time", "07:00"))
        self.var_theme_mode = tk.StringVar(value=cfg.get("theme_mode", "System"))

        # Hero Live Metrics & Status
        self.var_status_badge = tk.StringVar(value="⚪ 대기 중")
        self.var_online_badge = tk.StringVar(value="⏳ 확인 중...")
        self.var_current_file = tk.StringVar(value="녹화 대기 중 (시작 버튼을 누르면 자동 감지)")
        self.var_current_size = tk.StringVar(value="0 MB")
        self.var_elapsed_part = tk.StringVar(value="00:00:00")
        self.var_elapsed_total = tk.StringVar(value="00:00:00")
        self.var_settings_summary = tk.StringVar(value="")

        # Conversion Metrics
        self.var_convert_file = tk.StringVar(value="변환 작업 대기 중")
        self.var_convert_speed = tk.StringVar(value="대기")
        self.var_convert_progress = tk.StringVar(value="0%")
        self.var_metric_total = tk.StringVar(value="0개")
        self.var_metric_pending = tk.StringVar(value="0개")
        self.var_metric_done = tk.StringVar(value="0개")

    def _apply_cli_overrides(self):
        cli_streamer = parse_streamer_id(getattr(self.cli_args, "streamer", "") or "")
        if cli_streamer:
            if not self._get_profile(cli_streamer):
                self.profiles.insert(0, StreamerProfile(id=cli_streamer, name=cli_streamer))
                self.streamer_live_map[cli_streamer] = None
            self.selected_streamer_id = cli_streamer

    def _get_profile(self, streamer_id: str) -> StreamerProfile | None:
        sid = (streamer_id or "").strip().lower()
        for p in self.profiles:
            if p.id == sid:
                return p
        return None

    def _get_avatar_ctk_image(self, profile: StreamerProfile, size: int = 36) -> ctk.CTkImage:
        pil_img = self.avatar_cache.get_pil_avatar(profile, size=size)
        cimg = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(size, size))
        self._ctk_avatar_refs[(profile.id, size)] = cimg
        return cimg

    # --------------------------------------------------------------------------
    # UI Construction (Clean 2-Column Dashboard)
    # --------------------------------------------------------------------------
    def _build_ui(self):
        # 0. Compact Top Navigation Bar (Subtitle removed for cleaner visual hierarchy)
        nav_bar = ctk.CTkFrame(self, fg_color="transparent", height=44)
        nav_bar.pack(fill=tk.X, padx=18, pady=(12, 6))

        ctk.CTkLabel(
            nav_bar,
            text="트위치 무손실 통합 레코더",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=20, weight="bold"),
            text_color=self.COLOR_TEXT_PRIMARY,
        ).pack(side=tk.LEFT)

        right_box = ctk.CTkFrame(nav_bar, fg_color="transparent")
        right_box.pack(side=tk.RIGHT)

        ctk.CTkButton(
            right_box,
            text="⚙ 설정",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
            fg_color=self.COLOR_CARD,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_PRIMARY,
            border_width=1,
            border_color=self.COLOR_CARD_BORDER,
            width=76,
            height=34,
            corner_radius=10,
            command=self.open_settings_modal,
        ).pack(side=tk.LEFT, padx=(0, 8))

        ctk.CTkButton(
            right_box,
            text="➕ 개별 .ts 변환",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
            fg_color=self.COLOR_PRIMARY_TINT,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_PRIMARY,
            height=34,
            corner_radius=10,
            command=self.pick_and_convert_files,
        ).pack(side=tk.LEFT, padx=(0, 8))

        theme_map = {"라이트": "Light", "다크": "Dark", "시스템": "System"}
        inv_theme = {"Light": "라이트", "Dark": "다크", "System": "시스템"}
        init_val = inv_theme.get(self.var_theme_mode.get(), "시스템")

        self.seg_theme = ctk.CTkSegmentedButton(
            right_box,
            values=["라이트", "다크", "시스템"],
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12),
            fg_color=self.COLOR_INSET,
            selected_color=self.COLOR_PRIMARY,
            selected_hover_color=self.COLOR_PRIMARY_HOVER,
            unselected_color=self.COLOR_INSET,
            unselected_hover_color=self.COLOR_CARD_BORDER,
            height=34,
            corner_radius=10,
            command=lambda v: self.set_theme_mode(theme_map.get(v, "System")),
        )
        self.seg_theme.set(init_val)
        self.seg_theme.pack(side=tk.LEFT)

        # Main 2-Column Container
        main_split = ctk.CTkFrame(self, fg_color="transparent")
        main_split.pack(fill=tk.BOTH, expand=True, padx=16, pady=(4, 14))

        # ======================================================================
        # LEFT PANE: Streamer Profiles (Top) + Focused Hero Controls (Bottom)
        # ======================================================================
        left_col = ctk.CTkFrame(main_split, width=435, fg_color="transparent")
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 10))
        left_col.pack_propagate(False)

        # --- Left Card 1: Streamer Profile List ---
        card_profiles = self._create_card(left_col)
        card_profiles.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        prof_header = ctk.CTkFrame(card_profiles, fg_color="transparent")
        prof_header.pack(fill=tk.X, padx=14, pady=(12, 8))

        self.lbl_profiles_title = ctk.CTkLabel(
            prof_header,
            text="👤 추적 스트리머",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=14, weight="bold"),
            text_color=self.COLOR_TEXT_PRIMARY,
        )
        self.lbl_profiles_title.pack(side=tk.LEFT)

        ctk.CTkButton(
            prof_header,
            text="➕ 추가",
            width=66,
            height=28,
            corner_radius=8,
            fg_color=self.COLOR_PRIMARY,
            hover_color=self.COLOR_PRIMARY_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            command=self.open_add_streamer_modal,
        ).pack(side=tk.RIGHT)

        ctk.CTkButton(
            prof_header,
            text="🔄 상태",
            width=60,
            height=28,
            corner_radius=8,
            fg_color=self.COLOR_INSET,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_SECONDARY,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            command=self.trigger_all_online_check_async,
        ).pack(side=tk.RIGHT, padx=(0, 6))

        self.profiles_scroll = ctk.CTkScrollableFrame(
            card_profiles,
            fg_color=self.COLOR_INSET,
            corner_radius=12,
            scrollbar_button_color=self.COLOR_CARD_BORDER,
            scrollbar_button_hover_color=self.COLOR_TEXT_TERTIARY,
        )
        self.profiles_scroll.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

        # --- Left Card 2: Selected Streamer Hero Recording Panel ---
        card_hero = self._create_card(left_col)
        card_hero.pack(fill=tk.X, expand=False)

        # Selected Streamer Header Row
        hero_top = ctk.CTkFrame(card_hero, fg_color="transparent")
        hero_top.pack(fill=tk.X, padx=14, pady=(12, 6))

        self.lbl_hero_avatar = ctk.CTkLabel(hero_top, text="", width=34, height=34)
        self.lbl_hero_avatar.pack(side=tk.LEFT, padx=(0, 8))

        hero_name_box = ctk.CTkFrame(hero_top, fg_color="transparent")
        hero_name_box.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.lbl_hero_name = ctk.CTkLabel(
            hero_name_box,
            text="스트리머 선택",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=14, weight="bold"),
            text_color=self.COLOR_TEXT_PRIMARY,
            anchor=tk.W,
        )
        self.lbl_hero_name.pack(anchor=tk.W)

        self.lbl_hero_id = ctk.CTkLabel(
            hero_name_box,
            text="@미지정",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
            text_color=self.COLOR_TEXT_SECONDARY,
            anchor=tk.W,
        )
        self.lbl_hero_id.pack(anchor=tk.W)

        # Right side badges (LIVE + Recording Status)
        hero_badges = ctk.CTkFrame(hero_top, fg_color="transparent")
        hero_badges.pack(side=tk.RIGHT)

        self.badge_online = ctk.CTkLabel(
            hero_badges,
            textvariable=self.var_online_badge,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            fg_color=self.COLOR_INSET,
            text_color=self.COLOR_TEXT_SECONDARY,
            corner_radius=8,
            padx=8,
            pady=4,
        )
        self.badge_online.pack(side=tk.RIGHT)

        self.badge_status = ctk.CTkLabel(
            hero_badges,
            textvariable=self.var_status_badge,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            fg_color=self.COLOR_INSET,
            text_color=self.COLOR_TEXT_PRIMARY,
            corner_radius=8,
            padx=8,
            pady=4,
        )
        self.badge_status.pack(side=tk.RIGHT, padx=(0, 5))

        # Compact Settings Summary Row + Open Folder Shortcut
        meta_row = ctk.CTkFrame(card_hero, fg_color="transparent")
        meta_row.pack(fill=tk.X, padx=14, pady=(0, 8))

        self.btn_settings_summary = ctk.CTkButton(
            meta_row,
            textvariable=self.var_settings_summary,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=10),
            fg_color=self.COLOR_INSET,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_SECONDARY,
            height=24,
            corner_radius=7,
            anchor="w",
            command=self.open_settings_modal,
        )
        self.btn_settings_summary.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        ctk.CTkButton(
            meta_row,
            text="📂 폴더",
            width=60,
            height=24,
            corner_radius=7,
            fg_color=self.COLOR_PRIMARY_TINT,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_PRIMARY,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=10, weight="bold"),
            command=self.open_selected_streamer_dir,
        ).pack(side=tk.RIGHT)

        # Current Recording File Name Row
        file_box = ctk.CTkFrame(card_hero, fg_color=self.COLOR_INSET, corner_radius=9)
        file_box.pack(fill=tk.X, padx=14, pady=(0, 8))

        ctk.CTkLabel(file_box, text="🎬", font=ctk.CTkFont(family=self.FONT_FAMILY, size=12)).pack(
            side=tk.LEFT, padx=(9, 4), pady=5
        )
        ctk.CTkLabel(
            file_box,
            textvariable=self.var_current_file,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
            text_color=self.COLOR_TEXT_PRIMARY,
            anchor=tk.W,
            justify=tk.LEFT,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(2, 8), pady=5)

        # 3 Real-time Metric Tiles (Static '분할 단위' tile removed)
        metrics_grid = ctk.CTkFrame(card_hero, fg_color="transparent")
        metrics_grid.pack(fill=tk.X, padx=14, pady=(0, 10))
        metrics_grid.columnconfigure((0, 1, 2), weight=1, uniform="m_col")

        self._create_metric_tile(metrics_grid, 0, "현재 파일 크기", self.var_current_size, self.COLOR_GREEN)
        self._create_metric_tile(metrics_grid, 1, "현재 파트 경과", self.var_elapsed_part, self.COLOR_TEXT_PRIMARY)
        self._create_metric_tile(metrics_grid, 2, "총 누적 녹화", self.var_elapsed_total, self.COLOR_TEXT_PRIMARY)

        # Primary CTA Buttons (START & STOP)
        cta_row = ctk.CTkFrame(card_hero, fg_color="transparent")
        cta_row.pack(fill=tk.X, padx=14, pady=(0, 6))

        self.btn_start = ctk.CTkButton(
            cta_row,
            text="🔴 즉시 녹화 시작",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=13, weight="bold"),
            fg_color=self.COLOR_RED,
            hover_color=self.COLOR_RED_HOVER,
            text_color="#FFFFFF",
            height=40,
            corner_radius=11,
            command=self.start_manual_recording,
        )
        self.btn_start.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        self.btn_stop = ctk.CTkButton(
            cta_row,
            text="⏹ 녹화 안전 종료",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=13, weight="bold"),
            fg_color=self.COLOR_INSET,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_TERTIARY,
            height=40,
            corner_radius=11,
            state="disabled",
            command=self.stop_recording,
        )
        self.btn_stop.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))

        # Manual Part Split Button
        self.btn_split_next = ctk.CTkButton(
            card_hero,
            text="✂️ 현재 파트 저장 & 다음 번호로 넘기기 (Part 분할)",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
            fg_color=self.COLOR_INSET,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_TERTIARY,
            height=34,
            corner_radius=10,
            state="disabled",
            command=self.split_to_next_part,
        )
        self.btn_split_next.pack(fill=tk.X, padx=14, pady=(0, 6))

        # Live DVR Timeshift Player Button
        self.btn_live_dvr = ctk.CTkButton(
            card_hero,
            text="📺 실시간 DVR 타임머신 시청",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
            fg_color=self.COLOR_PRIMARY_TINT,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_PRIMARY,
            height=34,
            corner_radius=10,
            command=self.open_live_dvr_player,
        )
        self.btn_live_dvr.pack(fill=tk.X, padx=14, pady=(0, 12))

        # ======================================================================
        # RIGHT PANE: Recorded Files & MP4 Converter + Live Logs
        # ======================================================================
        right_container = ctk.CTkFrame(main_split, fg_color="transparent")
        right_container.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        card_right = self._create_card(right_container)
        card_right.pack(fill=tk.BOTH, expand=True)

        # Right Header Toolbar
        right_toolbar = ctk.CTkFrame(card_right, fg_color="transparent")
        right_toolbar.pack(fill=tk.X, padx=14, pady=(12, 8))

        self.seg_tab = ctk.CTkSegmentedButton(
            right_toolbar,
            values=["🎬 녹화 파일 & 변환", "📡 실시간 로그"],
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
            fg_color=self.COLOR_INSET,
            selected_color=self.COLOR_PRIMARY,
            selected_hover_color=self.COLOR_PRIMARY_HOVER,
            unselected_color=self.COLOR_INSET,
            unselected_hover_color=self.COLOR_CARD_BORDER,
            height=32,
            corner_radius=9,
            command=self._switch_right_tab,
        )
        self.seg_tab.set("🎬 녹화 파일 & 변환")
        self.seg_tab.pack(side=tk.LEFT)

        # Filter Bar (Streamer Scope Toggle + Conversion Status Filter + Refresh)
        self.ctrl_filter_bar = ctk.CTkFrame(right_toolbar, fg_color="transparent")
        self.ctrl_filter_bar.pack(side=tk.RIGHT)

        self.seg_scope = ctk.CTkSegmentedButton(
            self.ctrl_filter_bar,
            values=["선택 스트리머", "전체"],
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            fg_color=self.COLOR_INSET,
            selected_color=self.COLOR_PRIMARY,
            selected_hover_color=self.COLOR_PRIMARY_HOVER,
            unselected_color=self.COLOR_INSET,
            unselected_hover_color=self.COLOR_CARD_BORDER,
            height=28,
            corner_radius=8,
            command=lambda _: self._refresh_file_list(force_render=True),
        )
        self.seg_scope.set("선택 스트리머")
        self.seg_scope.pack(side=tk.LEFT, padx=(0, 6))

        self.seg_filter = ctk.CTkSegmentedButton(
            self.ctrl_filter_bar,
            values=["전체", "미변환만", "완료만"],
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
            fg_color=self.COLOR_INSET,
            selected_color=self.COLOR_PRIMARY,
            selected_hover_color=self.COLOR_PRIMARY_HOVER,
            unselected_color=self.COLOR_INSET,
            unselected_hover_color=self.COLOR_CARD_BORDER,
            height=28,
            corner_radius=8,
            command=lambda _: self._refresh_file_list(force_render=True),
        )
        self.seg_filter.set("전체")
        self.seg_filter.pack(side=tk.LEFT, padx=(0, 6))

        ctk.CTkButton(
            self.ctrl_filter_bar,
            text="🔄",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
            fg_color=self.COLOR_PRIMARY_TINT,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_PRIMARY,
            height=28,
            width=34,
            corner_radius=8,
            command=lambda: self._refresh_file_list(force_render=True),
        ).pack(side=tk.LEFT)

        # Tab Content Container
        self.tab_container = ctk.CTkFrame(card_right, fg_color="transparent")
        self.tab_container.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 14))

        # --- View A: Files & Converter Dashboard ---
        self.view_files = ctk.CTkFrame(self.tab_container, fg_color="transparent")

        summary_card = ctk.CTkFrame(self.view_files, fg_color=self.COLOR_INSET, corner_radius=10)
        summary_card.pack(fill=tk.X, pady=(0, 8))

        sum_grid = ctk.CTkFrame(summary_card, fg_color="transparent")
        sum_grid.pack(side=tk.LEFT, padx=10, pady=8)

        ctk.CTkLabel(sum_grid, text="전체:", font=ctk.CTkFont(family=self.FONT_FAMILY, size=11), text_color=self.COLOR_TEXT_SECONDARY).pack(side=tk.LEFT, padx=(0, 2))
        ctk.CTkLabel(sum_grid, textvariable=self.var_metric_total, font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"), text_color=self.COLOR_TEXT_PRIMARY).pack(side=tk.LEFT, padx=(0, 10))

        ctk.CTkLabel(sum_grid, text="미변환:", font=ctk.CTkFont(family=self.FONT_FAMILY, size=11), text_color=self.COLOR_TEXT_SECONDARY).pack(side=tk.LEFT, padx=(0, 2))
        ctk.CTkLabel(sum_grid, textvariable=self.var_metric_pending, font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"), text_color=self.COLOR_AMBER).pack(side=tk.LEFT, padx=(0, 10))

        ctk.CTkLabel(sum_grid, text="MP4 완료:", font=ctk.CTkFont(family=self.FONT_FAMILY, size=11), text_color=self.COLOR_TEXT_SECONDARY).pack(side=tk.LEFT, padx=(0, 2))
        ctk.CTkLabel(sum_grid, textvariable=self.var_metric_done, font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"), text_color=self.COLOR_GREEN).pack(side=tk.LEFT)

        act_box = ctk.CTkFrame(summary_card, fg_color="transparent")
        act_box.pack(side=tk.RIGHT, padx=10, pady=6)

        ctk.CTkButton(
            act_box,
            text="✔ 미변환 선택",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
            fg_color=self.COLOR_CARD,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_PRIMARY,
            height=28,
            width=82,
            corner_radius=7,
            command=self.select_all_pending,
        ).pack(side=tk.LEFT, padx=2)

        ctk.CTkButton(
            act_box,
            text="해제",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
            fg_color=self.COLOR_CARD,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_SECONDARY,
            height=28,
            width=44,
            corner_radius=7,
            command=self.deselect_all,
        ).pack(side=tk.LEFT, padx=2)

        self.btn_convert_selected = ctk.CTkButton(
            act_box,
            text="⚡ 체크 변환",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            fg_color=self.COLOR_PRIMARY,
            hover_color=self.COLOR_PRIMARY_HOVER,
            text_color="#FFFFFF",
            height=28,
            corner_radius=7,
            command=self.start_selected_conversion,
        )
        self.btn_convert_selected.pack(side=tk.LEFT, padx=2)

        self.btn_convert_all = ctk.CTkButton(
            act_box,
            text="🚀 미변환 전체",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            fg_color=self.COLOR_GREEN,
            hover_color=self.COLOR_GREEN_HOVER,
            text_color="#FFFFFF",
            height=28,
            corner_radius=7,
            command=self.start_all_pending_conversion,
        )
        self.btn_convert_all.pack(side=tk.LEFT, padx=2)

        self.btn_convert_stop = ctk.CTkButton(
            act_box,
            text="⏹ 중단",
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
            fg_color=self.COLOR_INSET,
            hover_color=self.COLOR_CARD_BORDER,
            text_color=self.COLOR_TEXT_TERTIARY,
            height=28,
            width=50,
            corner_radius=7,
            state="disabled",
            command=self.stop_conversion,
        )
        self.btn_convert_stop.pack(side=tk.LEFT, padx=2)

        # Real-time Conversion Progress Bar (Hidden when idle!)
        self.progress_frame = ctk.CTkFrame(self.view_files, fg_color=self.COLOR_INSET, corner_radius=10)

        prog_top = ctk.CTkFrame(self.progress_frame, fg_color="transparent")
        prog_top.pack(fill=tk.X, padx=12, pady=(6, 2))

        ctk.CTkLabel(prog_top, text="⚡", font=ctk.CTkFont(family=self.FONT_FAMILY, size=12)).pack(side=tk.LEFT, padx=(0, 4))
        ctk.CTkLabel(
            prog_top,
            textvariable=self.var_convert_file,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            text_color=self.COLOR_TEXT_PRIMARY,
            anchor=tk.W,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        ctk.CTkLabel(
            prog_top,
            textvariable=self.var_convert_speed,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
            text_color=self.COLOR_PRIMARY,
        ).pack(side=tk.RIGHT)

        self.progress_bar = ctk.CTkProgressBar(
            self.progress_frame,
            height=6,
            corner_radius=3,
            fg_color=self.COLOR_CARD_BORDER,
            progress_color=self.COLOR_PRIMARY,
        )
        self.progress_bar.set(0.0)
        self.progress_bar.pack(fill=tk.X, padx=12, pady=(2, 4))

        ctk.CTkLabel(
            self.progress_frame,
            textvariable=self.var_convert_progress,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=10),
            text_color=self.COLOR_TEXT_SECONDARY,
        ).pack(anchor=tk.E, padx=12, pady=(0, 6))

        # Scrollable Files List
        self.files_scroll = ctk.CTkScrollableFrame(
            self.view_files,
            fg_color=self.COLOR_INSET,
            corner_radius=12,
            scrollbar_button_color=self.COLOR_CARD_BORDER,
            scrollbar_button_hover_color=self.COLOR_TEXT_TERTIARY,
        )
        self.files_scroll.pack(fill=tk.BOTH, expand=True)

        # --- View B: Live Engine Log Console ---
        self.view_log = ctk.CTkFrame(self.tab_container, fg_color="transparent")
        self.txt_log = ctk.CTkTextbox(
            self.view_log,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=("#F8F9FA", "#0F141C"),
            text_color=self.COLOR_TEXT_PRIMARY,
            corner_radius=12,
            border_width=1,
            border_color=self.COLOR_CARD_BORDER,
        )
        self.txt_log.pack(fill=tk.BOTH, expand=True)

        self.view_files.pack(fill=tk.BOTH, expand=True)

    # --------------------------------------------------------------------------
    # UI Helpers
    # --------------------------------------------------------------------------
    def _create_card(self, parent) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent,
            fg_color=self.COLOR_CARD,
            corner_radius=16,
            border_width=1,
            border_color=self.COLOR_CARD_BORDER,
        )

    def _create_metric_tile(self, parent, col_idx: int, title: str, text_var: tk.StringVar, accent_color):
        tile = ctk.CTkFrame(parent, fg_color=self.COLOR_INSET, corner_radius=10)
        tile.grid(row=0, column=col_idx, padx=3, sticky="nsew")

        ctk.CTkLabel(
            tile,
            text=title,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=10),
            text_color=self.COLOR_TEXT_SECONDARY,
        ).pack(anchor=tk.W, padx=10, pady=(7, 1))

        ctk.CTkLabel(
            tile,
            textvariable=text_var,
            font=ctk.CTkFont(family=self.FONT_FAMILY, size=14, weight="bold"),
            text_color=accent_color,
        ).pack(anchor=tk.W, padx=10, pady=(0, 7))

    def _show_progress_bar(self):
        if self._hide_progress_after_id:
            try:
                self.after_cancel(self._hide_progress_after_id)
            except Exception:
                pass
            self._hide_progress_after_id = None
        if not self._progress_visible:
            self.progress_frame.pack(fill=tk.X, pady=(0, 8), before=self.files_scroll)
            self._progress_visible = True

    def _hide_progress_bar_later(self, delay_ms: int = 2500):
        if self._hide_progress_after_id:
            try:
                self.after_cancel(self._hide_progress_after_id)
            except Exception:
                pass

        def _do_hide():
            self._hide_progress_after_id = None
            if not self.is_converting and self._progress_visible:
                self.progress_frame.pack_forget()
                self._progress_visible = False

        self._hide_progress_after_id = self.after(delay_ms, _do_hide)

    def _switch_right_tab(self, selected_tab: str):
        if "녹화 파일" in selected_tab:
            self.view_log.pack_forget()
            self.view_files.pack(fill=tk.BOTH, expand=True)
            self.ctrl_filter_bar.pack(side=tk.RIGHT)
            self._refresh_file_list()
        else:
            self.view_files.pack_forget()
            self.ctrl_filter_bar.pack_forget()
            self.view_log.pack(fill=tk.BOTH, expand=True)

    def set_theme_mode(self, mode: str):
        self.var_theme_mode.set(mode)
        ctk.set_appearance_mode(mode)
        self.save_config()

    def _update_settings_summary_pill(self):
        q = self.var_quality.get().strip()
        q_label = "720p60" if "720p60" in q else (q or "best")
        d = self.var_segment_duration.get().strip()
        d_label = "30분" if "00:30" in d else ("2시간" if "02:00" in d else "1시간")
        mp4_label = "자동MP4 ON" if self.var_auto_convert_mp4.get() else "자동MP4 OFF"
        sched_label = f" • 예약 {self.var_sched_start.get()}~{self.var_sched_end.get()}" if self.var_schedule_enabled.get() else ""
        self.var_settings_summary.set(f"⚙ {q_label} • {d_label} 분할 • {mp4_label}{sched_label}")

    # --------------------------------------------------------------------------
    # Streamer Profile Cards Rendering & CRUD
    # --------------------------------------------------------------------------
    def _render_streamer_cards(self, force: bool = False):
        self.lbl_profiles_title.configure(text=f"👤 추적 스트리머 ({len(self.profiles)})")

        sig = (
            self.selected_streamer_id,
            tuple(
                (
                    p.id,
                    p.name,
                    p.color,
                    self.streamer_live_map.get(p.id),
                    self.recording_manager.is_recording(p.id),
                    self.avatar_cache.has_cached_avatar(p.id),
                )
                for p in self.profiles
            ),
        )
        if not force and self._last_profile_list_sig == sig:
            return
        self._last_profile_list_sig = sig

        for w in self.profiles_scroll.winfo_children():
            w.destroy()
        self._card_widgets.clear()

        if not self.profiles:
            empty_box = ctk.CTkFrame(self.profiles_scroll, fg_color="transparent")
            empty_box.pack(fill=tk.BOTH, expand=True, pady=40)
            ctk.CTkLabel(
                empty_box,
                text="등록된 스트리머가 없습니다.",
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=13, weight="bold"),
                text_color=self.COLOR_TEXT_SECONDARY,
            ).pack(pady=(0, 6))
            ctk.CTkButton(
                empty_box,
                text="➕ 첫 스트리머 추가하기",
                height=34,
                corner_radius=10,
                fg_color=self.COLOR_PRIMARY,
                hover_color=self.COLOR_PRIMARY_HOVER,
                text_color="#FFFFFF",
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
                command=self.open_add_streamer_modal,
            ).pack()
            return

        for prof in self.profiles:
            is_sel = prof.id == self.selected_streamer_id
            is_rec = self.recording_manager.is_recording(prof.id)
            live_state = self.streamer_live_map.get(prof.id)

            card_fg = self.COLOR_PRIMARY_TINT if is_sel else self.COLOR_CARD
            card_border = self.COLOR_RED if is_rec else (self.COLOR_PRIMARY if is_sel else self.COLOR_CARD_BORDER)
            border_w = 2 if (is_sel or is_rec) else 1

            card = ctk.CTkFrame(
                self.profiles_scroll,
                fg_color=card_fg,
                corner_radius=12,
                border_width=border_w,
                border_color=card_border,
                cursor="hand2",
            )
            card.pack(fill=tk.X, pady=3, padx=2)

            # Avatar
            av_img = self._get_avatar_ctk_image(prof, size=36)
            lbl_av = ctk.CTkLabel(card, text="", image=av_img, width=36, height=36, cursor="hand2")
            lbl_av.pack(side=tk.LEFT, padx=(10, 8), pady=8)

            # Info Column
            info_f = ctk.CTkFrame(card, fg_color="transparent", cursor="hand2")
            info_f.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=6)

            name_row = ctk.CTkFrame(info_f, fg_color="transparent", cursor="hand2")
            name_row.pack(fill=tk.X)

            lbl_name = ctk.CTkLabel(
                name_row,
                text=prof.name,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=12, weight="bold"),
                text_color=self.COLOR_TEXT_PRIMARY,
                anchor=tk.W,
                cursor="hand2",
            )
            lbl_name.pack(side=tk.LEFT)

            if is_rec:
                lbl_rec = ctk.CTkLabel(
                    name_row,
                    text="● REC",
                    font=ctk.CTkFont(family=self.FONT_FAMILY, size=9, weight="bold"),
                    fg_color=self.COLOR_RED,
                    text_color="#FFFFFF",
                    corner_radius=5,
                    padx=5,
                    pady=1,
                    cursor="hand2",
                )
                lbl_rec.pack(side=tk.LEFT, padx=(6, 0))
            else:
                lbl_rec = None

            lbl_sub = ctk.CTkLabel(
                info_f,
                text=f"@{prof.id}",
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=10),
                text_color=self.COLOR_TEXT_SECONDARY,
                anchor=tk.W,
                cursor="hand2",
            )
            lbl_sub.pack(anchor=tk.W)

            # Right Controls: Delete, Edit, LIVE/OFF Badge
            btn_del = ctk.CTkButton(
                card,
                text="✕",
                width=24,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=self.COLOR_RED_TINT,
                text_color=self.COLOR_TEXT_TERTIARY,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
                command=lambda sid=prof.id: self.delete_streamer(sid),
            )
            btn_del.pack(side=tk.RIGHT, padx=(2, 8))

            btn_edit = ctk.CTkButton(
                card,
                text="✎",
                width=24,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=self.COLOR_CARD_BORDER,
                text_color=self.COLOR_TEXT_SECONDARY,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=11),
                command=lambda sid=prof.id: self.open_edit_streamer_modal(sid),
            )
            btn_edit.pack(side=tk.RIGHT, padx=1)

            if live_state is True:
                st_txt, st_fg, st_tc = "🔴 LIVE", self.COLOR_RED_TINT, self.COLOR_RED
            elif live_state is False:
                st_txt, st_fg, st_tc = "⚪ OFF", self.COLOR_INSET, self.COLOR_TEXT_TERTIARY
            else:
                st_txt, st_fg, st_tc = "⏳", self.COLOR_INSET, self.COLOR_TEXT_TERTIARY

            lbl_live = ctk.CTkLabel(
                card,
                text=st_txt,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=10, weight="bold"),
                fg_color=st_fg,
                text_color=st_tc,
                corner_radius=7,
                padx=7,
                pady=3,
                cursor="hand2",
            )
            lbl_live.pack(side=tk.RIGHT, padx=(4, 4))

            # Click anywhere on the card (except edit/delete buttons) to select
            click_targets = [card, lbl_av, info_f, name_row, lbl_name, lbl_sub, lbl_live]
            if lbl_rec is not None:
                click_targets.append(lbl_rec)
            for target in click_targets:
                target.bind("<Button-1>", lambda _e, sid=prof.id: self.select_streamer(sid))

            self._card_widgets[prof.id] = {"card": card, "lbl_av": lbl_av, "lbl_live": lbl_live}

    def select_streamer(self, streamer_id: str):
        sid = (streamer_id or "").strip().lower()
        if not sid or sid == self.selected_streamer_id:
            return

        # Recording Safety Guard: prevent accidentally disrupting or mixing active recording
        active_sess = self.recording_manager.get_primary_active_session()
        if active_sess and active_sess.streamer_id != sid:
            messagebox.showwarning(
                "녹화 진행 중 보호",
                f"현재 @{active_sess.streamer_id}의 생방송 녹화가 진행 중입니다.\n\n"
                "녹화가 끊기거나 파일이 섞이는 것을 방지하기 위해, "
                "진행 중인 녹화를 안전 종료한 뒤 다른 스트리머로 전환해 주세요.",
            )
            return

        self.selected_streamer_id = sid
        self.save_config()
        self._render_streamer_cards()
        self._sync_selected_streamer_ui()
        self._refresh_file_list(force_render=True)

    def _sync_selected_streamer_ui(self):
        prof = self._get_profile(self.selected_streamer_id)
        if not prof:
            self.lbl_hero_avatar.configure(image=None, text="👤")
            self.lbl_hero_name.configure(text="스트리머를 추가해 주세요")
            self.lbl_hero_id.configure(text="우측 상단 '+ 추가' 버튼으로 등록")
            self.var_online_badge.set("⚪ 미선택")
            self.badge_online.configure(fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)
            return

        av_img = self._get_avatar_ctk_image(prof, size=34)
        self.lbl_hero_avatar.configure(image=av_img, text="")
        self.lbl_hero_name.configure(text=prof.name)
        self.lbl_hero_id.configure(text=f"@{prof.id}")
        self._update_hero_online_badge()

    def _update_hero_online_badge(self):
        sid = self.selected_streamer_id
        if not sid:
            return
        state = self.streamer_live_map.get(sid)
        if state is True:
            self.var_online_badge.set("🔴 LIVE")
            self.badge_online.configure(fg_color=self.COLOR_RED_TINT, text_color=self.COLOR_RED)
        elif state is False:
            self.var_online_badge.set("⚪ OFFLINE")
            self.badge_online.configure(fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)
        else:
            self.var_online_badge.set("⏳ 확인 중")
            self.badge_online.configure(fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_SECONDARY)

    def open_add_streamer_modal(self):
        existing = {p.id for p in self.profiles}
        StreamerEditModal(self, existing_ids=existing, on_save=self._on_streamer_saved, profile=None)

    def open_edit_streamer_modal(self, streamer_id: str):
        prof = self._get_profile(streamer_id)
        if not prof:
            return
        if self.recording_manager.is_recording(prof.id):
            messagebox.showwarning(
                "녹화 진행 중 보호",
                f"현재 @{prof.id}의 녹화가 진행 중입니다.\n녹화를 먼저 안전 종료한 뒤 프로필을 수정해 주세요.",
            )
            return
        existing = {p.id for p in self.profiles}
        StreamerEditModal(self, existing_ids=existing, on_save=self._on_streamer_saved, profile=prof)

    def _on_streamer_saved(self, new_profile: StreamerProfile, original_id: str | None):
        if original_id is None:
            # Add new
            self.profiles.append(new_profile)
            self.streamer_live_map[new_profile.id] = None
            self.log_message(f"[스트리머 추가] {new_profile.name} (@{new_profile.id})")
            if not self.recording_manager.is_any_recording():
                self.selected_streamer_id = new_profile.id
        else:
            # Edit existing
            for idx, p in enumerate(self.profiles):
                if p.id == original_id:
                    self.profiles[idx] = new_profile
                    break
            if original_id != new_profile.id:
                self.streamer_live_map.pop(original_id, None)
                self.streamer_live_map[new_profile.id] = None
                if self.selected_streamer_id == original_id:
                    self.selected_streamer_id = new_profile.id
            self.avatar_cache.invalidate(new_profile.id)
            self.log_message(f"[스트리머 수정] {new_profile.name} (@{new_profile.id})")

        self.save_config()
        self._render_streamer_cards(force=True)
        self._sync_selected_streamer_ui()
        self._refresh_file_list(force_render=True)
        self.trigger_all_online_check_async()

    def delete_streamer(self, streamer_id: str):
        prof = self._get_profile(streamer_id)
        if not prof:
            return
        if self.recording_manager.is_recording(prof.id):
            messagebox.showwarning(
                "녹화 진행 중 보호",
                f"현재 @{prof.id}의 녹화가 진행 중입니다.\n녹화를 먼저 안전 종료한 뒤 삭제해 주세요.",
            )
            return

        ok = messagebox.askyesno(
            "스트리머 목록에서 삭제",
            f"'{prof.name} (@{prof.id})' 프로필을 목록에서 삭제하시겠습니까?\n\n"
            "※ 컴퓨터에 이미 저장된 녹화 파일(.ts / .mp4)은 절대 삭제되지 않습니다.",
        )
        if not ok:
            return

        self.profiles = [p for p in self.profiles if p.id != prof.id]
        self.streamer_live_map.pop(prof.id, None)
        if self.selected_streamer_id == prof.id:
            self.selected_streamer_id = self.profiles[0].id if self.profiles else ""

        self.save_config()
        self.log_message(f"[스트리머 삭제] {prof.name} (@{prof.id}) 목록에서 제거됨 (녹화 파일 보존)")
        self._render_streamer_cards(force=True)
        self._sync_selected_streamer_ui()
        self._refresh_file_list(force_render=True)

    # --------------------------------------------------------------------------
    # Settings Modal & Folder Helpers
    # --------------------------------------------------------------------------
    def open_settings_modal(self):
        if self.settings_modal is not None and self.settings_modal.winfo_exists():
            self.settings_modal.lift()
            self.settings_modal.focus_force()
            return
        self.settings_modal = SettingsModal(self)

    def browse_output_dir(self):
        chosen = filedialog.askdirectory(initialdir=self.var_output_dir.get() or self.DEFAULT_RECORDINGS_DIR)
        if chosen:
            known = [p.id for p in self.profiles]
            norm = normalize_root_output_dir(chosen, self.DEFAULT_RECORDINGS_DIR, known_streamer_ids=known)
            self.var_output_dir.set(norm)
            self.save_config()
            self._refresh_file_list(force_render=True)

    def open_root_output_dir(self):
        target = self.var_output_dir.get().strip() or self.DEFAULT_RECORDINGS_DIR
        os.makedirs(target, exist_ok=True)
        os.startfile(target)

    def open_selected_streamer_dir(self):
        root = self.var_output_dir.get().strip() or self.DEFAULT_RECORDINGS_DIR
        if self.selected_streamer_id:
            target = resolve_streamer_save_dir(root, self.selected_streamer_id, self.DEFAULT_RECORDINGS_DIR)
        else:
            target = root
        os.makedirs(target, exist_ok=True)
        os.startfile(target)

    # --------------------------------------------------------------------------
    # All-Streamer Online Status & Avatar Background Poller
    # --------------------------------------------------------------------------
    def trigger_all_online_check_async(self):
        if self._is_polling_status or self._destroying:
            return
        threading.Thread(target=self._poll_all_streamers_once, daemon=True).start()

    def _auto_check_all_online_loop(self):
        time.sleep(0.8)
        while not self._destroying:
            self._poll_all_streamers_once()
            for _ in range(45):
                if self._destroying:
                    break
                time.sleep(1.0)

    def _poll_all_streamers_once(self):
        if self._is_polling_status or self._destroying:
            return
        self._is_polling_status = True
        try:
            ids = [p.id for p in list(self.profiles)]
            if not ids:
                return

            batch = fetch_twitch_batch_metadata(ids, timeout=6.0)
            if batch is not None:
                # Download missing/updated avatars in background
                for sid, info in batch.items():
                    av_url = info.get("avatar_url", "")
                    prof = self._get_profile(sid)
                    need_dl = bool(
                        av_url
                        and (
                            not self.avatar_cache.has_cached_avatar(sid)
                            or (prof and prof.avatar_url != av_url)
                        )
                    )
                    if need_dl:
                        self.avatar_cache.download_avatar(sid, av_url)
                if not self._destroying:
                    self.metadata_result_queue.put(batch)
            else:
                # Fallback to streamlink for each registered streamer
                fallback_res = {}
                for sid in ids:
                    if self._destroying:
                        break
                    if self.recording_manager.is_recording(sid):
                        fallback_res[sid] = {"is_live": True, "display_name": "", "avatar_url": ""}
                    else:
                        live = check_live_via_streamlink(self.streamlink_exe, self.PLUGINS_DIR, sid)
                        fallback_res[sid] = {"is_live": live, "display_name": "", "avatar_url": ""}
                if not self._destroying and fallback_res:
                    self.metadata_result_queue.put(fallback_res)
        finally:
            self._is_polling_status = False

    def _apply_metadata_batch(self, batch: dict):
        config_dirty = False
        for sid, info in batch.items():
            self.streamer_live_map[sid] = bool(info.get("is_live", False))
            prof = self._get_profile(sid)
            if prof:
                av_url = info.get("avatar_url", "")
                if av_url and prof.avatar_url != av_url:
                    prof.avatar_url = av_url
                    config_dirty = True
                # Auto-fill display name only if user left it identical to id
                disp = info.get("display_name", "")
                if disp and prof.name.lower() == prof.id.lower() and prof.name != disp:
                    prof.name = disp
                    config_dirty = True
        if config_dirty:
            self.save_config()
        self._render_streamer_cards()
        self._sync_selected_streamer_ui()

    # --------------------------------------------------------------------------
    # Logging
    # --------------------------------------------------------------------------
    def log_message(self, msg: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.log_queue.put(line)
        try:
            log_file = os.path.join(self.LOGS_DIR, f"recorder_{datetime.datetime.now().strftime('%Y%m%d')}.log")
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

    # --------------------------------------------------------------------------
    # File Discovery & Right Pane Rendering (Auto-Filtered by Selected Streamer)
    # --------------------------------------------------------------------------
    def _refresh_file_list(self, force_render: bool = False):
        if self._is_refreshing_files:
            return
        self._is_refreshing_files = True

        base = self.var_output_dir.get().strip() or self.DEFAULT_RECORDINGS_DIR
        filter_val = self.seg_filter.get()
        scope_val = self.seg_scope.get()
        selected_sid = self.selected_streamer_id

        def scan_worker():
            collected = []
            if os.path.exists(base):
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
                                if rel_folder == ".":
                                    # Infer streamer from filename prefix if stored directly in root
                                    streamer_tag = fname.split("_")[0].lower() if "_" in fname else "기본폴더"
                                else:
                                    # Always use top-level streamer folder (handles legacy zukivors/zukivors cleanly)
                                    streamer_tag = rel_folder.split(os.sep)[0].lower()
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

            if not self._destroying:
                self.file_scan_result_queue.put((collected, scope_val, selected_sid, filter_val, force_render, 35))

        threading.Thread(target=scan_worker, daemon=True).start()

    def _apply_refreshed_files(
        self,
        collected: list[dict],
        scope_val: str,
        selected_sid: str,
        filter_val: str,
        force_render: bool = False,
        page_size: int = 35,
    ):
        self._is_refreshing_files = False

        # Apply streamer scope filter first so metrics reflect the current view
        if scope_val == "선택 스트리머" and selected_sid:
            scoped = [item for item in collected if item["streamer"].lower() == selected_sid.lower()]
        else:
            scoped = collected

        self.ts_items = scoped

        total_count = len(scoped)
        done_count = sum(1 for item in scoped if item["has_mp4"])
        pending_count = total_count - done_count

        self.var_metric_total.set(f"{total_count}개")
        self.var_metric_pending.set(f"{pending_count}개")
        self.var_metric_done.set(f"{done_count}개")

        filtered = []
        for item in scoped:
            if filter_val == "미변환만" and item["has_mp4"]:
                continue
            if filter_val == "완료만" and not item["has_mp4"]:
                continue
            filtered.append(item)

        render_slice = filtered[:page_size]
        current_sig = (
            scope_val,
            selected_sid,
            filter_val,
            page_size,
            len(filtered),
            tuple((x["ts_path"], x["size"], int(x["mtime"]), x["has_mp4"]) for x in render_slice),
        )
        if not force_render and self._last_rendered_signature == current_sig:
            return
        self._last_rendered_signature = current_sig

        for widget in self.files_scroll.winfo_children():
            widget.destroy()

        if not filtered:
            empty_msg = (
                f"@{selected_sid}의 녹화 파일(.ts)이 아직 없습니다."
                if (scope_val == "선택 스트리머" and selected_sid and filter_val == "전체")
                else "조건에 맞는 .ts 녹화 파일이 없습니다."
            )
            ctk.CTkLabel(
                self.files_scroll,
                text=empty_msg,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=13),
                text_color=self.COLOR_TEXT_TERTIARY,
            ).pack(pady=40)
            return

        new_checkbox_vars: dict[str, tk.BooleanVar] = {}

        for item in render_slice:
            ts_path = item["ts_path"]
            mp4_path = item["mp4_path"]
            has_mp4 = item["has_mp4"]
            dt_str = datetime.datetime.fromtimestamp(item["mtime"]).strftime("%Y-%m-%d %H:%M")

            prev_var = self.checkbox_vars.get(ts_path)
            default_checked = prev_var.get() if prev_var is not None else (not has_mp4)
            chk_var = tk.BooleanVar(value=default_checked)
            new_checkbox_vars[ts_path] = chk_var

            row_card = ctk.CTkFrame(
                self.files_scroll,
                fg_color=self.COLOR_CARD,
                corner_radius=8,
                border_width=1,
                border_color=self.COLOR_CARD_BORDER,
            )
            row_card.pack(fill=tk.X, pady=2, padx=2)

            ctk.CTkCheckBox(
                row_card,
                text="",
                variable=chk_var,
                width=20,
                checkbox_width=18,
                checkbox_height=18,
                corner_radius=5,
                fg_color=self.COLOR_PRIMARY,
                hover_color=self.COLOR_PRIMARY_HOVER,
            ).pack(side=tk.LEFT, padx=(10, 2), pady=6)

            if has_mp4:
                badge_txt, badge_fg, badge_tc = "✔ MP4 완료", self.COLOR_GREEN_TINT, self.COLOR_GREEN
            else:
                badge_txt, badge_fg, badge_tc = "⏳ 미변환", self.COLOR_AMBER_TINT, self.COLOR_AMBER

            ctk.CTkLabel(
                row_card,
                text=badge_txt,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=10, weight="bold"),
                fg_color=badge_fg,
                text_color=badge_tc,
                corner_radius=6,
                padx=6,
                pady=2,
            ).pack(side=tk.LEFT, padx=(2, 6))

            info_f = ctk.CTkFrame(row_card, fg_color="transparent")
            info_f.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=4)

            ctk.CTkLabel(
                info_f,
                text=item["fname"],
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
                text_color=self.COLOR_TEXT_PRIMARY,
                anchor=tk.W,
            ).pack(anchor=tk.W)

            sub_text = f"@{item['streamer']}  •  {dt_str}  •  TS: {format_bytes(item['size'])}"
            if has_mp4:
                sub_text += f"  →  MP4: {format_bytes(item['mp4_size'])}"

            ctk.CTkLabel(
                info_f,
                text=sub_text,
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=10),
                text_color=self.COLOR_TEXT_SECONDARY,
                anchor=tk.W,
            ).pack(anchor=tk.W)

            ctk.CTkButton(
                row_card,
                text="📂",
                width=30,
                height=26,
                corner_radius=6,
                fg_color=self.COLOR_INSET,
                hover_color=self.COLOR_CARD_BORDER,
                text_color=self.COLOR_TEXT_PRIMARY,
                command=lambda p=ts_path: subprocess.run(["explorer", f"/select,{p}"], creationflags=CREATE_NO_WINDOW),
            ).pack(side=tk.RIGHT, padx=(2, 8), pady=6)

            if has_mp4:
                ctk.CTkButton(
                    row_card,
                    text="재변환",
                    width=50,
                    height=26,
                    corner_radius=6,
                    fg_color=self.COLOR_INSET,
                    hover_color=self.COLOR_CARD_BORDER,
                    text_color=self.COLOR_TEXT_SECONDARY,
                    font=ctk.CTkFont(family=self.FONT_FAMILY, size=10),
                    command=lambda p=ts_path: self.start_single_file_conversion(p, force=True),
                ).pack(side=tk.RIGHT, padx=2, pady=6)

                ctk.CTkButton(
                    row_card,
                    text="▶ MP4 재생",
                    width=76,
                    height=26,
                    corner_radius=6,
                    fg_color=self.COLOR_GREEN_TINT,
                    hover_color=self.COLOR_CARD_BORDER,
                    text_color=self.COLOR_GREEN,
                    font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
                    command=lambda p=mp4_path: os.startfile(p),
                ).pack(side=tk.RIGHT, padx=2, pady=6)

                ctk.CTkButton(
                    row_card,
                    text="📺 내장DVR",
                    width=68,
                    height=26,
                    corner_radius=6,
                    fg_color=self.COLOR_PRIMARY_TINT,
                    hover_color=self.COLOR_CARD_BORDER,
                    text_color=self.COLOR_PRIMARY,
                    font=ctk.CTkFont(family=self.FONT_FAMILY, size=10, weight="bold"),
                    command=lambda p=mp4_path: self.open_dvr_player_for_file(p, start_near_live=False),
                ).pack(side=tk.RIGHT, padx=2, pady=6)
            else:
                ctk.CTkButton(
                    row_card,
                    text="⚡ MP4 변환",
                    width=82,
                    height=26,
                    corner_radius=6,
                    fg_color=self.COLOR_PRIMARY_TINT,
                    hover_color=self.COLOR_CARD_BORDER,
                    text_color=self.COLOR_PRIMARY,
                    font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
                    command=lambda p=ts_path: self.start_single_file_conversion(p, force=False),
                ).pack(side=tk.RIGHT, padx=2, pady=6)

                ctk.CTkButton(
                    row_card,
                    text="📺 DVR 재생",
                    width=76,
                    height=26,
                    corner_radius=6,
                    fg_color=self.COLOR_RED_TINT,
                    hover_color=self.COLOR_CARD_BORDER,
                    text_color=self.COLOR_RED,
                    font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
                    command=lambda p=ts_path: self.open_dvr_player_for_file(
                        p,
                        start_near_live=bool(
                            self.is_recording
                            and self.current_file_path
                            and os.path.abspath(p) == os.path.abspath(self.current_file_path)
                        ),
                    ),
                ).pack(side=tk.RIGHT, padx=2, pady=6)

        if len(filtered) > page_size:
            rem_count = len(filtered) - page_size
            ctk.CTkButton(
                self.files_scroll,
                text=f"📂 이전 녹화 파일 더 불러오기 (+{rem_count}개 남음)",
                font=ctk.CTkFont(family=self.FONT_FAMILY, size=11, weight="bold"),
                fg_color=self.COLOR_INSET,
                hover_color=self.COLOR_CARD_BORDER,
                text_color=self.COLOR_TEXT_PRIMARY,
                height=32,
                corner_radius=8,
                command=lambda: self._apply_refreshed_files(
                    collected, scope_val, selected_sid, filter_val, force_render=True, page_size=page_size + 30
                ),
            ).pack(fill=tk.X, pady=6, padx=10)

        self.checkbox_vars = new_checkbox_vars

    def select_all_pending(self):
        for item in self.ts_items:
            if not item["has_mp4"] and item["ts_path"] in self.checkbox_vars:
                self.checkbox_vars[item["ts_path"]].set(True)

    def deselect_all(self):
        for var in self.checkbox_vars.values():
            var.set(False)

    def pick_and_convert_files(self):
        if self.is_converting:
            messagebox.showinfo("변환 진행 중", "현재 변환 작업이 진행 중입니다.")
            return
        files = filedialog.askopenfilenames(
            initialdir=self.var_output_dir.get() or self.DEFAULT_RECORDINGS_DIR,
            title="MP4로 무손실 변환할 .ts 파일을 선택하세요",
            filetypes=[("MPEG-TS Video Files", "*.ts"), ("All Files", "*.*")],
        )
        if files:
            targets = [os.path.normpath(f) for f in files if f.lower().endswith(".ts")]
            if targets:
                self._start_batch_worker(targets, force_overwrite=True)

    # --------------------------------------------------------------------------
    # Conversion Engine (Lossless FFmpeg Remux + Faststart)
    # --------------------------------------------------------------------------
    def start_single_file_conversion(self, ts_path: str, force: bool = False):
        if self.is_converting:
            messagebox.showinfo("변환 진행 중", "현재 다른 변환 작업이 실행 중입니다.")
            return
        self._start_batch_worker([ts_path], force_overwrite=force)

    def start_selected_conversion(self):
        if self.is_converting:
            return
        selected = [p for p, var in self.checkbox_vars.items() if var.get() and os.path.exists(p)]
        if not selected:
            messagebox.showwarning("선택된 파일 없음", "변환할 .ts 파일을 하나 이상 체크해 주세요.")
            return
        self._start_batch_worker(selected, force_overwrite=False)

    def start_all_pending_conversion(self):
        if self.is_converting:
            return
        pending = [item["ts_path"] for item in self.ts_items if not item["has_mp4"] and os.path.exists(item["ts_path"])]
        if not pending:
            messagebox.showinfo("변환 완료", "현재 목록의 모든 .ts 파일이 이미 .mp4로 변환되어 있습니다!")
            return
        self._start_batch_worker(pending, force_overwrite=True)

    def _start_batch_worker(self, target_files: list[str], force_overwrite: bool = False):
        self.save_config()
        self.is_converting = True
        self.convert_stop_requested = False

        self._show_progress_bar()
        self.btn_convert_selected.configure(state="disabled", fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)
        self.btn_convert_all.configure(state="disabled", fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)
        self.btn_convert_stop.configure(state="normal", fg_color=self.COLOR_RED, hover_color=self.COLOR_RED_HOVER, text_color="#FFFFFF")

        self.convert_thread = threading.Thread(
            target=self._batch_convert_worker,
            args=(target_files, force_overwrite),
            daemon=True,
        )
        self.convert_thread.start()

    def stop_conversion(self):
        if not self.is_converting:
            return
        self.convert_stop_requested = True
        self.log_message("[변환 중단] 현재 진행 중인 MP4 변환 작업을 안전하게 중단합니다...")
        if self.current_convert_process and self.current_convert_process.poll() is None:
            try:
                self.current_convert_process.terminate()
            except Exception:
                pass

    def _batch_convert_worker(self, target_files: list[str], force_overwrite: bool):
        total = len(target_files)
        success_cnt = 0
        skip_cnt = 0
        fail_cnt = 0

        for idx, ts_path in enumerate(target_files, start=1):
            if self.convert_stop_requested:
                break

            fname = os.path.basename(ts_path)
            mp4_path = os.path.splitext(ts_path)[0] + ".mp4"
            temp_mp4_path = os.path.splitext(ts_path)[0] + ".converting.mp4"

            if not force_overwrite and os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 1024:
                self.log_message(f"[{idx}/{total}] 건너뜀 (이미 MP4 존재): {fname}")
                skip_cnt += 1
                continue

            self.after(0, lambda i=idx, t=total, fn=fname: self._update_active_convert_ui(i, t, fn))
            self.log_message("=" * 60)
            self.log_message(f"[{idx}/{total}] MP4 무손실 리먹싱 시작: {fname}")

            cmd = [
                self.ffmpeg_exe,
                "-y",
                "-i", ts_path,
                "-c", "copy",
                "-movflags", "+faststart",
                temp_mp4_path,
            ]

            start_t = time.time()
            duration_sec = 0.0
            last_speed = "계산 중..."

            try:
                self.current_convert_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                )

                assert self.current_convert_process.stdout is not None
                for raw_line in self.current_convert_process.stdout:
                    if self.convert_stop_requested:
                        break
                    line = raw_line.strip()
                    if not line:
                        continue

                    if "Duration:" in line and duration_sec <= 0:
                        m_dur = re.search(r"Duration:\s*(\d{2}:\d{2}:\d{2}\.\d+)", line)
                        if m_dur:
                            duration_sec = hms_to_seconds(m_dur.group(1))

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
                                else f"처리: {seconds_to_hms(cur_sec)}"
                            )
                            self.after(
                                0,
                                lambda r=ratio, ps=prog_str, sp=last_speed: self._update_convert_progress(r, ps, sp),
                            )
                    elif "Starting second pass: moving the moov atom" in line:
                        self.log_message("  → [인덱스 최적화] MOOV 탐색 인덱스를 선두(+faststart)로 배치 중...")
                        self.after(
                            0,
                            lambda: self._update_convert_progress(0.99, "인덱스(MOOV) 선두 배치 중 (99%)...", last_speed),
                        )

                rc = self.current_convert_process.wait()

                if self.convert_stop_requested:
                    if os.path.exists(temp_mp4_path):
                        try:
                            os.remove(temp_mp4_path)
                        except OSError:
                            pass
                    self.log_message(f"  ✖ 변환이 취소되었습니다: {fname}")
                    break

                if rc == 0 and os.path.exists(temp_mp4_path) and os.path.getsize(temp_mp4_path) > 1024:
                    if os.path.exists(mp4_path):
                        os.remove(mp4_path)
                    os.replace(temp_mp4_path, mp4_path)
                    elapsed = time.time() - start_t
                    out_size = os.path.getsize(mp4_path)

                    self.log_message(f"  ✔ [변환 완료] {fname} -> {os.path.basename(mp4_path)}")
                    self.log_message(f"    - 변환 소요: {elapsed:.1f}초 | 용량: {format_bytes(out_size)} | 속도: {last_speed}")
                    success_cnt += 1

                    if self.var_delete_ts.get():
                        try:
                            os.remove(ts_path)
                            self.log_message(f"    - [원본 삭제] 원본 .ts 삭제 완료: {fname}")
                        except OSError as de:
                            self.log_message(f"    - [원본 삭제 실패] {de}")
                else:
                    self.log_message(f"  ✖ [변환 실패] FFmpeg 오류 코드: {rc} ({fname})")
                    fail_cnt += 1
                    if os.path.exists(temp_mp4_path):
                        try:
                            os.remove(temp_mp4_path)
                        except OSError:
                            pass

            except Exception as ex:
                self.log_message(f"  ✖ [예외 발생] {fname}: {ex}")
                fail_cnt += 1
            finally:
                self.current_convert_process = None

        self.is_converting = False
        self.convert_stop_requested = False
        self.after(0, lambda: self._on_batch_convert_finished(success_cnt, skip_cnt, fail_cnt))

    def _update_active_convert_ui(self, idx: int, total: int, fname: str):
        self._show_progress_bar()
        self.var_convert_file.set(f"[{idx}/{total}] {fname}")
        self.progress_bar.set(0.0)
        self.var_convert_progress.set("0% (준비 중...)")
        self.var_convert_speed.set("속도: 계산 중...")

    def _update_convert_progress(self, ratio: float, prog_text: str, speed: str):
        self.progress_bar.set(ratio)
        self.var_convert_progress.set(prog_text)
        self.var_convert_speed.set(f"속도: {speed}")

    def _on_batch_convert_finished(self, success: int, skipped: int, failed: int):
        self.btn_convert_selected.configure(state="normal", fg_color=self.COLOR_PRIMARY, text_color="#FFFFFF")
        self.btn_convert_all.configure(state="normal", fg_color=self.COLOR_GREEN, text_color="#FFFFFF")
        self.btn_convert_stop.configure(state="disabled", fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)

        self.var_convert_file.set("변환 작업 완료")
        self.progress_bar.set(1.0)
        self.var_convert_progress.set("100% 완료")
        self.var_convert_speed.set("완료")

        self.log_message("=" * 60)
        self.log_message(f"[변환 일괄 작업 마감] 성공: {success}건 | 건너뜀: {skipped}건 | 실패: {failed}건")
        self._refresh_file_list()

        queued_next = []
        while not self.auto_convert_queue.empty():
            try:
                p = self.auto_convert_queue.get_nowait()
                if p and os.path.exists(p) and p not in queued_next:
                    queued_next.append(p)
            except queue.Empty:
                break
        if queued_next and not self._destroying:
            self.after(300, lambda q=queued_next: self._start_batch_worker(q, force_overwrite=False))
        else:
            self._hide_progress_bar_later(2500)

    def _enqueue_auto_conversion(self, filepath: str):
        if not self.is_converting:
            self._start_batch_worker([filepath], force_overwrite=False)
        else:
            self.auto_convert_queue.put(filepath)
            self.log_message(f"  ⏳ [변환 대기열 추가] 현재 변환 완료 후 자동 변환됩니다: {os.path.basename(filepath)}")

    # --------------------------------------------------------------------------
    # Built-in DVR / Timeshift Player Launchers
    # --------------------------------------------------------------------------
    def open_live_dvr_player(self):
        if self.is_recording and self.current_file_path and os.path.exists(self.current_file_path) and os.path.getsize(self.current_file_path) > 0:
            self.open_dvr_player_for_file(self.current_file_path, start_near_live=True)
            return

        if self.ts_items:
            latest = self.ts_items[0]
            target_path = latest["mp4_path"] if latest["has_mp4"] and os.path.exists(latest["mp4_path"]) else latest["ts_path"]
            if os.path.exists(target_path):
                self.open_dvr_player_for_file(target_path, start_near_live=False)
                return

        messagebox.showinfo(
            "실시간 DVR 타임머신 플레이어",
            "현재 생방송 녹화 중인 파일이나 재생 가능한 녹화본이 없습니다.\n\n"
            "• 생방송 녹화가 시작되어 데이터가 수신되면 즉시 뒤로/앞으로 감으며 실시간 시청이 가능합니다.",
        )

    def open_dvr_player_for_file(self, filepath: str, start_near_live: bool = False):
        if not filepath or not os.path.exists(filepath):
            messagebox.showwarning("파일 없음", f"재생할 파일을 찾을 수 없습니다:\n{filepath}")
            return
        if self.dvr_player_window is not None and self.dvr_player_window.winfo_exists():
            self.dvr_player_window.lift()
            self.dvr_player_window.focus_force()
            self.dvr_player_window.load_and_play(filepath, start_near_live=start_near_live)
        else:
            self.dvr_player_window = self._sr.LiveTimeshiftPlayerWindow(self, filepath, start_near_live=start_near_live)

    # --------------------------------------------------------------------------
    # Recording Controls (Delegated to RecordingManager / RecordingSession)
    # --------------------------------------------------------------------------
    def _set_split_button_state(self, mode: str, curr_part: int = 1):
        if mode == "ready":
            next_part = curr_part + 1
            self.btn_split_next.configure(
                state="normal",
                fg_color=self.COLOR_AMBER_TINT,
                hover_color=self.COLOR_CARD_BORDER,
                text_color=self.COLOR_AMBER,
                text=f"✂️ Part #{curr_part:02d} 저장 후 Part #{next_part:02d}로 바로 넘기기",
            )
        elif mode == "splitting":
            self.btn_split_next.configure(
                state="disabled",
                fg_color=self.COLOR_INSET,
                hover_color=self.COLOR_CARD_BORDER,
                text_color=self.COLOR_TEXT_TERTIARY,
                text="⏳ 현재 파트 저장 & 다음 번호 전환 중...",
            )
        else:
            self.btn_split_next.configure(
                state="disabled",
                fg_color=self.COLOR_INSET,
                hover_color=self.COLOR_CARD_BORDER,
                text_color=self.COLOR_TEXT_TERTIARY,
                text="✂️ 현재 파트 저장 & 다음 번호로 넘기기 (Part 분할)",
            )

    def start_manual_recording(self, start_part: int = 1):
        if self.is_recording:
            return
        streamer = parse_streamer_id(self.selected_streamer_id)
        if not streamer:
            messagebox.showwarning("스트리머 선택 필요", "먼저 좌측 목록에서 녹화할 스트리머를 추가·선택해 주세요.")
            self.open_add_streamer_modal()
            return

        self.save_config()
        root_dir = self.var_output_dir.get().strip() or self.DEFAULT_RECORDINGS_DIR
        save_dir = resolve_streamer_save_dir(root_dir, streamer, self.DEFAULT_RECORDINGS_DIR)

        def _on_part_saved(_sid: str, filepath: str, part_idx: int):
            if self.var_auto_convert_mp4.get():
                self.log_message(f"  ⚡ [자동 MP4 변환] Part #{part_idx:02d} 백그라운드 변환을 시작합니다...")
                self.after(400, lambda p=filepath: self._enqueue_auto_conversion(p))

        def _on_finished(sess: RecordingSession):
            self.recording_manager.remove_finished_session(sess)
            self.after(0, self._on_recording_finished_ui)

        session = RecordingSession(
            streamer_id=streamer,
            save_dir=save_dir,
            streamlink_exe=self.streamlink_exe,
            plugins_dir=self.PLUGINS_DIR,
            quality=self.var_quality.get().strip() or "720p60,720p,best",
            segment_duration=self.var_segment_duration.get().strip() or "01:00:00",
            use_proxy=self.var_use_proxy.get(),
            proxy_urls=self.var_proxy_urls.get().strip(),
            auto_convert_mp4=self.var_auto_convert_mp4.get(),
            start_part=start_part,
            on_log=self.log_message,
            on_part_saved=_on_part_saved,
            on_files_changed=lambda: self.after(0, self._refresh_file_list),
            on_finished=_on_finished,
        )

        ok, err_msg = self.recording_manager.start_session(session)
        if not ok:
            messagebox.showwarning("녹화 시작 불가", err_msg)
            return

        self.btn_start.configure(state="disabled", fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)
        self.btn_stop.configure(state="normal", fg_color=self.COLOR_RED, hover_color=self.COLOR_RED_HOVER, text_color="#FFFFFF")
        self._set_split_button_state("disabled")

        self.badge_status.configure(fg_color=self.COLOR_RED_TINT, text_color=self.COLOR_RED)
        self.var_status_badge.set("🔴 녹화/대기")
        self._render_streamer_cards(force=True)

    def split_to_next_part(self):
        sess = self.recording_manager.get_primary_active_session()
        if not sess:
            return
        if sess.request_split():
            self._set_split_button_state("splitting")

    def stop_recording(self):
        if not self.is_recording:
            return
        self._set_split_button_state("disabled")
        self.recording_manager.stop_all()

    def _on_recording_finished_ui(self):
        self.btn_start.configure(state="normal", fg_color=self.COLOR_RED, hover_color=self.COLOR_RED_HOVER, text_color="#FFFFFF")
        self.btn_stop.configure(state="disabled", fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_TERTIARY)
        self._set_split_button_state("disabled")
        self.badge_status.configure(fg_color=self.COLOR_INSET, text_color=self.COLOR_TEXT_PRIMARY)
        self.var_status_badge.set("⚪ 준비 완료")
        self._render_streamer_cards(force=True)
        self._refresh_file_list()

    # --------------------------------------------------------------------------
    # Periodic UI Tick, Stop Signal & In-App Daily Scheduler
    # --------------------------------------------------------------------------
    def _ui_tick(self):
        self._flush_log_queue()

        while not self.metadata_result_queue.empty():
            try:
                batch = self.metadata_result_queue.get_nowait()
                self._apply_metadata_batch(batch)
            except queue.Empty:
                break

        while not self.file_scan_result_queue.empty():
            try:
                collected, scope_val, selected_sid, filter_val, force_render, page_size = self.file_scan_result_queue.get_nowait()
                self._apply_refreshed_files(collected, scope_val, selected_sid, filter_val, force_render, page_size)
            except queue.Empty:
                break

        self._tick_counter += 1
        if self._tick_counter >= 2:
            self._tick_counter = 0
            self._update_status_banner()
            if self.is_recording:
                self._check_stop_signal_file()
            self._check_inapp_scheduler()

        self.after(500, self._ui_tick)

    def _update_status_banner(self):
        sess = self.recording_manager.get_primary_active_session()
        if sess is not None:
            now_ts = time.time()
            fp = sess.current_file_path
            file_exists = bool(fp and os.path.exists(fp))
            sz = os.path.getsize(fp) if file_exists else 0

            if file_exists and sz > 0:
                if sess.part_start_time is None:
                    sess.part_start_time = now_ts
                if sess.session_start_time is None:
                    sess.session_start_time = now_ts

                curr_part = max(1, sess.current_part_index + 1)
                status_txt = f"🔴 녹화중 #{curr_part:02d}"
                if self.var_status_badge.get() != status_txt:
                    self.var_status_badge.set(status_txt)
                    self.badge_status.configure(fg_color=self.COLOR_RED_TINT, text_color=self.COLOR_RED)

                sz_str = format_bytes(sz)
                if self.var_current_size.get() != sz_str:
                    self.var_current_size.set(sz_str)
                fn_str = os.path.basename(fp)
                if self.var_current_file.get() != fn_str:
                    self.var_current_file.set(fn_str)

                self.var_elapsed_part.set(seconds_to_hms(max(0.0, now_ts - sess.part_start_time)))
                if sess.session_start_time:
                    self.var_elapsed_total.set(seconds_to_hms(max(0.0, now_ts - sess.session_start_time)))

                if sess.stop_requested:
                    self._set_split_button_state("disabled")
                elif sess.split_requested:
                    self._set_split_button_state("splitting")
                else:
                    self._set_split_button_state("ready", curr_part)
            else:
                self._set_split_button_state("splitting" if sess.split_requested else "disabled")
                if self.var_current_size.get() != "0 MB":
                    self.var_current_size.set("0 MB")
                if self.var_current_file.get() != "생방송 스트림 수신 대기 중...":
                    self.var_current_file.set("생방송 스트림 수신 대기 중...")
                if self.var_elapsed_part.get() != "00:00:00":
                    self.var_elapsed_part.set("00:00:00")
                if sess.session_start_time:
                    self.var_elapsed_total.set(seconds_to_hms(max(0.0, now_ts - sess.session_start_time)))
                else:
                    self.var_elapsed_total.set("00:00:00")
        else:
            self._set_split_button_state("disabled")
            if self.var_current_file.get() != "녹화 대기 중 (시작 버튼을 누르면 자동 감지)":
                self.var_current_file.set("녹화 대기 중 (시작 버튼을 누르면 자동 감지)")
                self.var_current_size.set("0 MB")
                self.var_elapsed_part.set("00:00:00")
                self.var_elapsed_total.set("00:00:00")

    def _check_stop_signal_file(self):
        if not self.is_recording:
            return
        if time.time() < self._ignore_stop_signal_until:
            return
        if os.path.exists(self.STOP_SIGNAL_FILE):
            try:
                os.remove(self.STOP_SIGNAL_FILE)
            except OSError:
                pass
            self.log_message("[외부 중단 신호 감지] .stop_signal 파일이 감지되어 녹화를 마감합니다.")
            self.stop_recording()

    def _check_inapp_scheduler(self):
        if not self.var_schedule_enabled.get():
            return
        now = datetime.datetime.now()
        cur_hm = now.strftime("%H:%M")
        today_str = now.strftime("%Y-%m-%d")

        start_hm = self.var_sched_start.get().strip()
        end_hm = self.var_sched_end.get().strip()

        if cur_hm == start_hm and not self.is_recording:
            if self.last_scheduled_trigger_date != today_str:
                self.last_scheduled_trigger_date = today_str
                self.log_message(f"[예약 시작] 설정된 시작 시각({start_hm})에 도달하여 녹화를 시작합니다.")
                self.start_manual_recording()

        if cur_hm == end_hm and self.is_recording:
            self.log_message(f"[예약 종료] 설정된 종료 시각({end_hm})에 도달하여 녹화를 마감합니다.")
            self.stop_recording()
            if not self.var_schedule_repeat.get():
                self.var_schedule_enabled.set(False)
                self.save_config()
                self._update_settings_summary_pill()

    def _handle_cli_auto_start(self):
        start_part = max(1, int(getattr(self.cli_args, "start_part", 1) or 1))
        self.log_message(f"[CLI 파라미터] --auto-start 인자가 감지되어 Part #{start_part:02d}부터 즉시 녹화를 개시합니다.")
        self.start_manual_recording(start_part=start_part)

    def on_close_window(self):
        self._destroying = True
        if self.dvr_player_window is not None and self.dvr_player_window.winfo_exists():
            try:
                self.dvr_player_window.close_player()
            except Exception:
                pass
        if self.is_recording:
            if messagebox.askyesno("녹화 진행 중", "현재 생방송 녹화가 진행 중입니다.\n안전하게 마감하고 종료하시겠습니까?"):
                self.stop_recording()
                self.after(800, self.destroy)
                return
            self._destroying = False
            return
        if self.is_converting:
            if messagebox.askyesno("변환 진행 중", "현재 MP4 변환 작업이 진행 중입니다.\n정말 중단하고 프로그램을 닫으시겠습니까?"):
                self.stop_conversion()
                self.after(500, self.destroy)
                return
            self._destroying = False
            return
        self.destroy()
