# -*- coding: utf-8 -*-
"""
Modal Dialogs for Streamer Profile Add/Edit and App Settings.
Follows the Toss Design System tokens from the main dashboard.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

import customtkinter as ctk

from streamer_store import (
    PROFILE_COLORS,
    StreamerProfile,
    pick_color_for_id,
    validate_streamer_input,
)

FONT_FAMILY = "Pretendard"

COLOR_CANVAS = ("#F2F4F6", "#0D1117")
COLOR_CARD = ("#FFFFFF", "#1C222D")
COLOR_CARD_BORDER = ("#E5E8EB", "#262E3D")
COLOR_INSET = ("#F2F5F8", "#131720")

COLOR_PRIMARY = "#3182F6"
COLOR_PRIMARY_HOVER = "#1B64DA"
COLOR_PRIMARY_TINT = ("#E8F3FF", "#182845")

COLOR_RED = "#F04452"
COLOR_RED_TINT = ("#FEECEE", "#38171E")

COLOR_TEXT_PRIMARY = ("#191F28", "#EDEDF0")
COLOR_TEXT_SECONDARY = ("#8B95A1", "#9EA6B2")
COLOR_TEXT_TERTIARY = ("#B0B8C1", "#6B7684")


def _center_over_parent(win: ctk.CTkToplevel, parent: tk.Misc, width: int, height: int):
    win.update_idletasks()
    try:
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        x = px + max(0, (pw - width) // 2)
        y = py + max(0, (ph - height) // 2)
        win.geometry(f"{width}x{height}+{x}+{y}")
    except Exception:
        win.geometry(f"{width}x{height}")


class StreamerEditModal(ctk.CTkToplevel):
    """Add or Edit a Streamer Profile with friendly inline validation."""

    def __init__(
        self,
        parent: ctk.CTk,
        existing_ids: set[str],
        on_save: Callable[[StreamerProfile, str | None], None],
        profile: StreamerProfile | None = None,
    ):
        super().__init__(parent)
        self.parent_app = parent
        self.existing_ids = {s.lower() for s in existing_ids}
        self.on_save = on_save
        self.editing_profile = profile
        self.original_id = profile.id.lower() if profile else None

        is_edit = profile is not None
        self.title("스트리머 프로필 수정" if is_edit else "새 스트리머 추가")
        self.configure(fg_color=COLOR_CANVAS)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.var_input = tk.StringVar(value=profile.id if profile else "")
        self.var_name = tk.StringVar(value=(profile.name if profile and profile.name != profile.id else ""))
        self.selected_color = profile.color if profile else PROFILE_COLORS[0]
        self._color_manually_picked = is_edit
        self.var_error = tk.StringVar(value="")
        self._color_buttons: dict[str, ctk.CTkButton] = {}

        self._build_ui(is_edit)
        _center_over_parent(self, parent, 440, 390)

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._handle_save())
        self.after(80, lambda: self.ent_input.focus_set())

    def _build_ui(self, is_edit: bool):
        card = ctk.CTkFrame(
            self,
            fg_color=COLOR_CARD,
            corner_radius=16,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
        )
        card.pack(fill=tk.BOTH, expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            card,
            text="✏ 스트리머 프로필 수정" if is_edit else "➕ 새 스트리머 추가",
            font=ctk.CTkFont(family=FONT_FAMILY, size=16, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=18, pady=(16, 4))

        ctk.CTkLabel(
            card,
            text="트위치 ID 또는 채널 주소(URL)를 입력하면 프로필 카드로 등록됩니다.",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SECONDARY,
        ).pack(anchor=tk.W, padx=18, pady=(0, 14))

        # Field 1: Streamer ID or URL
        ctk.CTkLabel(
            card,
            text="스트리머 ID 또는 트위치 채널 주소 *",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=18, pady=(0, 4))

        self.ent_input = ctk.CTkEntry(
            card,
            textvariable=self.var_input,
            placeholder_text="예: zukivors 또는 https://www.twitch.tv/zukivors",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=36,
            corner_radius=8,
        )
        self.ent_input.pack(fill=tk.X, padx=18, pady=(0, 10))
        self.ent_input.bind("<KeyRelease>", self._on_input_change)

        # Field 2: Display Name / Nickname
        ctk.CTkLabel(
            card,
            text="표시 이름 / 별명 (선택)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=18, pady=(0, 4))

        self.ent_name = ctk.CTkEntry(
            card,
            textvariable=self.var_name,
            placeholder_text="비워두면 채널 ID(또는 트위치 닉네임)로 자동 표시",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=36,
            corner_radius=8,
        )
        self.ent_name.pack(fill=tk.X, padx=18, pady=(0, 12))

        # Field 3: Accent Color Palette (Fallback / Badge)
        ctk.CTkLabel(
            card,
            text="구분 색상 (프로필 이미지 미로드 시 배지 색상)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=18, pady=(0, 6))

        color_row = ctk.CTkFrame(card, fg_color="transparent")
        color_row.pack(fill=tk.X, padx=18, pady=(0, 8))

        for hex_c in PROFILE_COLORS:
            btn = ctk.CTkButton(
                color_row,
                text="✓" if hex_c == self.selected_color else "",
                width=32,
                height=32,
                corner_radius=16,
                fg_color=hex_c,
                hover_color=hex_c,
                text_color="#FFFFFF",
                font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
                command=lambda c=hex_c: self._pick_color(c),
            )
            btn.pack(side=tk.LEFT, padx=(0, 8))
            self._color_buttons[hex_c] = btn

        # Inline Error Message
        self.lbl_error = ctk.CTkLabel(
            card,
            textvariable=self.var_error,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_RED,
            anchor=tk.W,
            justify=tk.LEFT,
            wraplength=370,
        )
        self.lbl_error.pack(fill=tk.X, padx=18, pady=(4, 6))

        # Action Buttons
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill=tk.X, side=tk.BOTTOM, padx=18, pady=(4, 16))

        ctk.CTkButton(
            btn_row,
            text="취소",
            width=84,
            height=36,
            corner_radius=10,
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self.destroy,
        ).pack(side=tk.RIGHT, padx=(8, 0))

        ctk.CTkButton(
            btn_row,
            text="저장" if is_edit else "목록에 추가",
            width=120,
            height=36,
            corner_radius=10,
            fg_color=COLOR_PRIMARY,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self._handle_save,
        ).pack(side=tk.RIGHT)

    def _on_input_change(self, _event=None):
        self.var_error.set("")
        if not self._color_manually_picked:
            clean, err = validate_streamer_input(self.var_input.get())
            if clean and not err:
                auto_c = pick_color_for_id(clean)
                self._select_color_visual(auto_c)

    def _pick_color(self, hex_color: str):
        self._color_manually_picked = True
        self._select_color_visual(hex_color)

    def _select_color_visual(self, hex_color: str):
        self.selected_color = hex_color
        for c, btn in self._color_buttons.items():
            btn.configure(text="✓" if c == hex_color else "")

    def _handle_save(self):
        clean_id, err = validate_streamer_input(self.var_input.get())
        if err or not clean_id:
            self.var_error.set(err or "올바른 스트리머 ID를 입력해 주세요.")
            self.ent_input.focus_set()
            return

        if clean_id in self.existing_ids and clean_id != self.original_id:
            self.var_error.set(f"@{clean_id} 스트리머는 이미 목록에 등록되어 있습니다.")
            self.ent_input.focus_set()
            return

        display_name = self.var_name.get().strip() or clean_id
        avatar_url = ""
        if self.editing_profile and clean_id == self.original_id:
            avatar_url = self.editing_profile.avatar_url

        new_profile = StreamerProfile(
            id=clean_id,
            name=display_name,
            color=self.selected_color,
            avatar_url=avatar_url,
        )
        self.on_save(new_profile, self.original_id)
        self.destroy()


class SettingsModal(ctk.CTkToplevel):
    """
    Dedicated Settings Popup Window.
    Keeps all existing options (Quality, Segment Duration, Root Folder,
    Adblock Proxy + URLs, Auto MP4 Convert, Auto Delete .ts, Daily Scheduler)
    cleanly organized off the main dashboard.
    """

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("⚙ 녹화 및 변환 세부 설정")
        self.configure(fg_color=COLOR_CANVAS)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()

        self._build_ui()
        _center_over_parent(self, app, 540, 620)

        self.bind("<Escape>", lambda _e: self._close())
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _build_ui(self):
        scroll = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            scrollbar_button_color=COLOR_CARD_BORDER,
            scrollbar_button_hover_color=COLOR_TEXT_TERTIARY,
        )
        scroll.pack(fill=tk.BOTH, expand=True, padx=12, pady=(12, 6))

        # --- Section 1: Recording Options ---
        card1 = self._card(scroll)
        card1.pack(fill=tk.X, pady=(0, 10))

        self._section_title(card1, "🎬 녹화 기본 설정 (모든 스트리머 공통)")

        # Quality
        row_q = ctk.CTkFrame(card1, fg_color="transparent")
        row_q.pack(fill=tk.X, padx=16, pady=(0, 8))

        ctk.CTkLabel(
            row_q,
            text="목표 화질",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            width=72,
            anchor=tk.W,
        ).pack(side=tk.LEFT)

        self.seg_quality = ctk.CTkSegmentedButton(
            row_q,
            values=["720p60 (권장)", "best", "720p", "480p"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            selected_color=COLOR_PRIMARY,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_INSET,
            unselected_hover_color=COLOR_CARD_BORDER,
            height=32,
            corner_radius=8,
            command=self._on_quality_change,
        )
        self._sync_quality_seg()
        self.seg_quality.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Segment Duration
        row_d = ctk.CTkFrame(card1, fg_color="transparent")
        row_d.pack(fill=tk.X, padx=16, pady=(0, 10))

        ctk.CTkLabel(
            row_d,
            text="분할 단위",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            width=72,
            anchor=tk.W,
        ).pack(side=tk.LEFT)

        self.seg_duration = ctk.CTkSegmentedButton(
            row_d,
            values=["30분", "1시간", "2시간"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            selected_color=COLOR_PRIMARY,
            selected_hover_color=COLOR_PRIMARY_HOVER,
            unselected_color=COLOR_INSET,
            unselected_hover_color=COLOR_CARD_BORDER,
            height=32,
            corner_radius=8,
            command=self._on_duration_change,
        )
        self._sync_duration_seg()
        self.seg_duration.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Root Output Folder
        row_dir = ctk.CTkFrame(card1, fg_color="transparent")
        row_dir.pack(fill=tk.X, padx=16, pady=(0, 4))

        ctk.CTkLabel(
            row_dir,
            text="저장 루트",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            width=72,
            anchor=tk.W,
        ).pack(side=tk.LEFT)

        ctk.CTkEntry(
            row_dir,
            textvariable=self.app.var_output_dir,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=32,
            corner_radius=8,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        ctk.CTkButton(
            row_dir,
            text="변경",
            width=50,
            height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            corner_radius=8,
            command=self.app.browse_output_dir,
        ).pack(side=tk.LEFT, padx=(0, 4))

        ctk.CTkButton(
            row_dir,
            text="📂 열기",
            width=60,
            height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_PRIMARY_TINT,
            hover_color=COLOR_CARD_BORDER,
            text_color=COLOR_PRIMARY,
            corner_radius=8,
            command=self.app.open_root_output_dir,
        ).pack(side=tk.LEFT)

        ctk.CTkLabel(
            card1,
            text="각 스트리머의 녹화본은 '<저장 루트>/<스트리머ID>/' 폴더에 자동 정리됩니다.",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_SECONDARY,
        ).pack(anchor=tk.W, padx=16, pady=(2, 12))

        # --- Section 2: MP4 Conversion & Adblock Proxy ---
        card2 = self._card(scroll)
        card2.pack(fill=tk.X, pady=(0, 10))

        self._section_title(card2, "⚡ MP4 자동 변환 & 광고 우회 프록시")

        sw_box = ctk.CTkFrame(card2, fg_color=COLOR_INSET, corner_radius=10)
        sw_box.pack(fill=tk.X, padx=16, pady=(0, 10))

        ctk.CTkSwitch(
            sw_box,
            text="녹화 분할 완료 시 자동으로 MP4 무손실 변환",
            variable=self.app.var_auto_convert_mp4,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_PRIMARY,
            progress_color=COLOR_PRIMARY,
            command=self._save_and_sync,
        ).pack(anchor=tk.W, padx=12, pady=(10, 4))

        ctk.CTkSwitch(
            sw_box,
            text="MP4 변환 완료 후 원본 .ts 자동 삭제 (용량 절약)",
            variable=self.app.var_delete_ts,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_RED,
            progress_color=COLOR_RED,
            command=self._save_and_sync,
        ).pack(anchor=tk.W, padx=12, pady=4)

        ctk.CTkSwitch(
            sw_box,
            text="광고 우회 프록시 적용",
            variable=self.app.var_use_proxy,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_PRIMARY,
            progress_color=COLOR_PRIMARY,
            command=self._save_and_sync,
        ).pack(anchor=tk.W, padx=12, pady=(4, 10))

        ctk.CTkLabel(
            card2,
            text="프록시 서버 목록 (쉼표 구분)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SECONDARY,
        ).pack(anchor=tk.W, padx=16, pady=(0, 4))

        ent_proxy = ctk.CTkEntry(
            card2,
            textvariable=self.app.var_proxy_urls,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=32,
            corner_radius=8,
        )
        ent_proxy.pack(fill=tk.X, padx=16, pady=(0, 14))
        ent_proxy.bind("<FocusOut>", lambda _e: self._save_and_sync())

        # --- Section 3: Daily Scheduler ---
        card3 = self._card(scroll)
        card3.pack(fill=tk.X, pady=(0, 6))

        self._section_title(card3, "⏰ 매일 자동 예약 녹화")

        row_sched = ctk.CTkFrame(card3, fg_color="transparent")
        row_sched.pack(fill=tk.X, padx=16, pady=(0, 8))

        ctk.CTkSwitch(
            row_sched,
            text="예약 녹화 활성화",
            variable=self.app.var_schedule_enabled,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            progress_color=COLOR_PRIMARY,
            command=self._save_and_sync,
        ).pack(side=tk.LEFT)

        ctk.CTkLabel(
            row_sched,
            text="시작",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SECONDARY,
        ).pack(side=tk.LEFT, padx=(16, 4))

        ent_start = ctk.CTkEntry(
            row_sched,
            textvariable=self.app.var_sched_start,
            width=60,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=30,
            corner_radius=6,
        )
        ent_start.pack(side=tk.LEFT)
        ent_start.bind("<FocusOut>", lambda _e: self._save_and_sync())

        ctk.CTkLabel(
            row_sched,
            text="종료",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SECONDARY,
        ).pack(side=tk.LEFT, padx=(10, 4))

        ent_end = ctk.CTkEntry(
            row_sched,
            textvariable=self.app.var_sched_end,
            width=60,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_INSET,
            border_color=COLOR_CARD_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            height=30,
            corner_radius=6,
        )
        ent_end.pack(side=tk.LEFT)
        ent_end.bind("<FocusOut>", lambda _e: self._save_and_sync())

        ctk.CTkCheckBox(
            card3,
            text="매일 같은 시간대에 반복 실행 (현재 선택된 스트리머 대상)",
            variable=self.app.var_schedule_repeat,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SECONDARY,
            fg_color=COLOR_PRIMARY,
            hover_color=COLOR_PRIMARY_HOVER,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=5,
            command=self._save_and_sync,
        ).pack(anchor=tk.W, padx=16, pady=(0, 14))

        # Footer Close Button
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill=tk.X, padx=16, pady=(4, 14))

        ctk.CTkLabel(
            footer,
            text="모든 설정은 변경 즉시 자동 저장됩니다.",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_TERTIARY,
        ).pack(side=tk.LEFT)

        ctk.CTkButton(
            footer,
            text="완료",
            width=96,
            height=36,
            corner_radius=10,
            fg_color=COLOR_PRIMARY,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self._close,
        ).pack(side=tk.RIGHT)

    def _card(self, parent) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent,
            fg_color=COLOR_CARD,
            corner_radius=14,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
        )

    def _section_title(self, parent, text: str):
        ctk.CTkLabel(
            parent,
            text=text,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(anchor=tk.W, padx=16, pady=(14, 10))

    def _on_quality_change(self, val: str):
        mapping = {
            "720p60 (권장)": "720p60,720p,best",
            "best": "best",
            "720p": "720p",
            "480p": "480p",
        }
        self.app.var_quality.set(mapping.get(val, "720p60,720p,best"))
        self._save_and_sync()

    def _sync_quality_seg(self):
        val = self.app.var_quality.get()
        if "720p60" in val:
            self.seg_quality.set("720p60 (권장)")
        elif val == "best":
            self.seg_quality.set("best")
        elif val == "720p":
            self.seg_quality.set("720p")
        elif val == "480p":
            self.seg_quality.set("480p")
        else:
            self.seg_quality.set("720p60 (권장)")

    def _on_duration_change(self, val: str):
        mapping = {"30분": "00:30:00", "1시간": "01:00:00", "2시간": "02:00:00"}
        self.app.var_segment_duration.set(mapping.get(val, "01:00:00"))
        self._save_and_sync()

    def _sync_duration_seg(self):
        val = self.app.var_segment_duration.get().strip()
        if "00:30" in val:
            self.seg_duration.set("30분")
        elif "02:00" in val:
            self.seg_duration.set("2시간")
        else:
            self.seg_duration.set("1시간")

    def _save_and_sync(self):
        self.app.save_config()
        self.app._update_settings_summary_pill()

    def _close(self):
        self._save_and_sync()
        self.destroy()
