from __future__ import annotations

import csv
import errno
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from queue import Empty
from threading import Event
from tkinter import TclError, messagebox

import customtkinter as ctk

from browser_session import BrowserWorker
from core import (
    DATA,
    PROJECT_NAME,
    ROOT,
    atomic_write,
    get_account_profile_path,
    is_profile_authenticated,
    is_runner_active,
    load_daily_state,
    normalize,
    plan_queries,
    save_daily_state,
    send_telegram_report,
    unique_queries,
)
from keywords import DEFAULT_POOL, CATEGORIES
from query_provider import fetch_trending_queries
from schedule_runner import load_schedule_state, next_slot, parse_times, pending_slot, read_schedules

# User-Specified Color Palette Tokens:
# #ce8b49 #8c552c #044f7a #4c3622 #012751 #07101a
C_AMBER = "#ce8b49"          # Warm golden amber (Primary highlight & CTA)
C_TERRACOTTA = "#8c552c"     # Warm terracotta brown (Secondary accent & hover)
C_OCEAN = "#044f7a"          # Oceanic steel blue (Borders, buttons & secondary deck)
C_UMBER = "#4c3622"          # Deep umber / warm dark (Dividers & subtle borders)
C_NAVY = "#012751"           # Deep rich royal navy (Surface panels & cards)
C_MIDNIGHT = "#07101a"       # Deep black-navy (Canvas background & recessed insets)

WINDOW_BG = ("#eef3f8", C_MIDNIGHT)
SURFACE_BG = ("#ffffff", C_NAVY)
SURFACE_BORDER = ("#cbd5e1", C_OCEAN)
INSET_BG = ("#f8fafc", C_MIDNIGHT)
INSET_BORDER = ("#cbd5e1", C_OCEAN)
DIVIDER_COLOR = ("#cbd5e1", C_UMBER)

C_GREEN = "#4ade80"
C_RED = "#f87171"
C_MUTED = "#94a3b8"

# Universal cross-platform font family
APP_FONT_FAMILY = "Segoe UI" if os.name == "nt" else ("Helvetica" if sys.platform == "darwin" else "DejaVu Sans")
SYSTEMD_TIMER = "happyjollibee.timer"


def apply_windows_dark_titlebar(root: ctk.CTk):
    """Enable dark titlebar on Windows 10/11."""
    if os.name == "nt":
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            dark_mode = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode)
            )
        except Exception:
            pass


class App:
    def __init__(self, root: ctk.CTk):
        self.root = root
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "profiles").mkdir(parents=True, exist_ok=True)

        self.log_file = ROOT / "logs" / "runner.log"
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.log_file.exists():
            self.log_file.write_text("", encoding="utf-8")
        self.last_log_size = 0

        # Subprocess tracking for manual V2 runs
        self.manual_process: subprocess.Popen | None = None
        self.browser_worker: BrowserWorker | None = None
        self.worker_busy = False

        # Load Settings
        self.settings_file = DATA / "settings.json"
        self.last_settings_mtime = self.settings_file.stat().st_mtime if self.settings_file.exists() else 0
        self.settings = json.loads(self.settings_file.read_text(encoding="utf-8")) if self.settings_file.exists() else {}
        if not isinstance(self.settings, dict):
            self.settings = {}

        # Accounts setup
        loaded_accounts = self.settings.get("accounts", [])
        if not isinstance(loaded_accounts, list) or not loaded_accounts:
            loaded_accounts = ["Account 1", "Account 2"]
        self.accounts = [str(acc).strip() for acc in loaded_accounts if str(acc).strip()]
        if not self.accounts:
            self.accounts = ["Account 1"]

        saved_selected = self.settings.get("selected_account", self.accounts[0])
        if saved_selected not in self.accounts:
            saved_selected = self.accounts[0]
        self.selected_account = saved_selected
        self.schedule_rows = {}
        self.schedule_active = False

        # Configure Window
        self.root.title(f"{PROJECT_NAME} Control Center")
        self.root.geometry("1100x780")
        self.root.minsize(1040, 700)
        self.root.configure(fg_color=WINDOW_BG)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.build_ui()
        self.load_initial_logs()
        self.update_account_view()
        self.check_service_status()

        # Start periodic pollers
        self.root.after(800, self.tail_log_file)
        self.root.after(1000, self.periodic_settings_sync)
        self.root.after(1500, self.periodic_metrics_update)
        self.root.after(3000, self.periodic_service_poll)
        self.root.after(200, lambda: apply_windows_dark_titlebar(self.root))
        self.root.after(100, self.poll_browser_worker)

    def build_ui(self):
        # 1. HEADER BAR
        header = ctk.CTkFrame(
            self.root,
            corner_radius=12,
            fg_color=SURFACE_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
        )
        header.pack(fill="x", padx=16, pady=(16, 12))

        header_inner = ctk.CTkFrame(header, fg_color="transparent")
        header_inner.pack(fill="x", padx=16, pady=10)

        # Title Left
        title_left = ctk.CTkFrame(header_inner, fg_color="transparent")
        title_left.pack(side="left")

        title_badge_row = ctk.CTkFrame(title_left, fg_color="transparent")
        title_badge_row.pack(anchor="w")

        ctk.CTkLabel(
            title_badge_row,
            text="●",
            font=ctk.CTkFont(size=14),
            text_color=C_AMBER,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(
            title_badge_row,
            text=f"{PROJECT_NAME} Control Center",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=16, weight="bold"),
            text_color=C_AMBER,
        ).pack(side="left")

        ctk.CTkLabel(
            title_left,
            text="Trung tâm điều khiển & Vận hành cày điểm V2.0 (Zero-Touch Edition)",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12),
            text_color=("gray45", C_MUTED),
        ).pack(anchor="w", pady=(1, 0))

        # Header Right: Background Service Pill
        header_right = ctk.CTkFrame(header_inner, fg_color="transparent")
        header_right.pack(side="right")

        self.service_pill = ctk.CTkFrame(
            header_right,
            corner_radius=8,
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
        )
        self.service_pill.pack(side="left")

        self.service_pill_label = ctk.CTkLabel(
            self.service_pill,
            text="○ LỊCH NGẦM: ĐANG KIỂM TRA...",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            text_color=C_MUTED,
        )
        self.service_pill_label.pack(padx=12, pady=6)

        # 2. MAIN 2-COLUMN CONTAINER
        main_container = ctk.CTkFrame(self.root, fg_color="transparent")
        main_container.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        main_container.grid_columnconfigure(0, weight=0, minsize=330)
        main_container.grid_columnconfigure(1, weight=1)
        main_container.grid_rowconfigure(0, weight=1)

        # ==========================================
        # LEFT COLUMN - QUẢN TRỊ TÀI KHOẢN & HÀNH ĐỘNG
        # ==========================================
        self.sidebar = ctk.CTkFrame(
            main_container,
            width=330,
            corner_radius=12,
            fg_color=SURFACE_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
        )
        self.sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.sidebar.grid_propagate(False)

        sidebar_inner = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        sidebar_inner.pack(fill="both", expand=True, padx=14, pady=12)

        # --- KHỐI 1: TÀI KHOẢN ---
        ctk.CTkLabel(
            sidebar_inner,
            text="TÀI KHOẢN QUẢN TRỊ",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            text_color=C_AMBER,
        ).pack(anchor="w", pady=(0, 4))

        self.account_menu = ctk.CTkOptionMenu(
            sidebar_inner,
            values=self.accounts,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12),
            dynamic_resizing=False,
            height=32,
            fg_color=INSET_BG,
            button_color=C_OCEAN,
            button_hover_color=C_NAVY,
            corner_radius=6,
            command=self.on_account_change,
        )
        self.account_menu.set(self.selected_account)
        self.account_menu.pack(fill="x", pady=(0, 6))

        acc_btn_row = ctk.CTkFrame(sidebar_inner, fg_color="transparent")
        acc_btn_row.pack(fill="x", pady=(0, 6))

        self.add_acc_button = ctk.CTkButton(
            acc_btn_row,
            text="+ Thêm nick",
            height=26,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
            hover_color=C_OCEAN,
            text_color="#ffffff",
            corner_radius=6,
            command=self.add_account,
        )
        self.add_acc_button.pack(side="left", fill="x", expand=True, padx=(0, 3))

        self.del_acc_button = ctk.CTkButton(
            acc_btn_row,
            text="- Xóa nick",
            height=26,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            fg_color=INSET_BG,
            border_width=1,
            border_color=C_TERRACOTTA,
            hover_color=C_UMBER,
            text_color="#f87171",
            corner_radius=6,
            command=self.delete_account,
        )
        self.del_acc_button.pack(side="left", fill="x", expand=True, padx=(3, 0))

        # Auth Badge & Login Action
        self.auth_badge_frame = ctk.CTkFrame(
            sidebar_inner,
            corner_radius=6,
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
        )
        self.auth_badge_frame.pack(fill="x", pady=(0, 6))

        self.auth_badge_label = ctk.CTkLabel(
            self.auth_badge_frame,
            text="Đang kiểm tra phiên...",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            text_color=C_MUTED,
        )
        self.auth_badge_label.pack(padx=8, pady=4)

        self.login_button = ctk.CTkButton(
            sidebar_inner,
            text="Đăng nhập / Làm mới Cookie",
            height=32,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12, weight="bold"),
            fg_color=C_OCEAN,
            hover_color=C_NAVY,
            border_width=1,
            border_color=C_AMBER,
            text_color="#ffffff",
            corner_radius=6,
            command=self.open_login_browser,
        )
        self.login_button.pack(fill="x", pady=(0, 10))

        # Divider
        ctk.CTkFrame(sidebar_inner, height=1, fg_color=DIVIDER_COLOR).pack(fill="x", pady=(0, 8))

        # --- KHỐI 2: CẤU HÌNH V2 ENGINE ---
        ctk.CTkLabel(
            sidebar_inner,
            text="CẤU HÌNH V2 ENGINE",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            text_color=C_AMBER,
        ).pack(anchor="w", pady=(0, 4))

        # Batch Targets
        ctk.CTkLabel(
            sidebar_inner,
            text="Số lượt tìm kiếm / đợt chạy:",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            text_color=("gray20", "#e2e8f0"),
        ).pack(anchor="w", pady=(0, 2))

        batch_grid = ctk.CTkFrame(sidebar_inner, fg_color="transparent")
        batch_grid.pack(fill="x", pady=(0, 2))
        batch_grid.grid_columnconfigure((0, 1), weight=1)

        pc_box = ctk.CTkFrame(batch_grid, fg_color="transparent")
        pc_box.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        ctk.CTkLabel(pc_box, text="PC (lượt):", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11), text_color=C_MUTED).pack(anchor="w")
        self.pc_entry = ctk.CTkEntry(
            pc_box, height=28, justify="center",
            fg_color=INSET_BG, border_color=C_OCEAN, border_width=1, corner_radius=6, text_color=C_AMBER
        )
        self.pc_entry.insert(0, str(self.settings.get("desktop_count", 15)))
        self.pc_entry.pack(fill="x")

        mob_box = ctk.CTkFrame(batch_grid, fg_color="transparent")
        mob_box.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        ctk.CTkLabel(mob_box, text="Mobile (lượt):", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11), text_color=C_MUTED).pack(anchor="w")
        self.mobile_entry = ctk.CTkEntry(
            mob_box, height=28, justify="center",
            fg_color=INSET_BG, border_color=C_OCEAN, border_width=1, corner_radius=6, text_color=C_AMBER
        )
        self.mobile_entry.insert(0, str(self.settings.get("mobile_count", 10)))
        self.mobile_entry.pack(fill="x")

        ctk.CTkLabel(
            sidebar_inner,
            text="ℹ 1 lượt = 3 điểm • Trần ngày: 30 PC (90đ) | 20 Mob (60đ)",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10),
            text_color=C_MUTED,
            wraplength=290,
            justify="left",
        ).pack(anchor="w", pady=(2, 6))

        # Anti-Bot Settings
        ctk.CTkLabel(
            sidebar_inner,
            text="Hành vi Anti-Bot & Sinh học:",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            text_color=("gray20", "#e2e8f0"),
        ).pack(anchor="w", pady=(4, 2))

        antibot_grid = ctk.CTkFrame(sidebar_inner, fg_color="transparent")
        antibot_grid.pack(fill="x", pady=(0, 6))
        antibot_grid.grid_columnconfigure((0, 1), weight=1)

        jitter_box = ctk.CTkFrame(antibot_grid, fg_color="transparent")
        jitter_box.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        ctk.CTkLabel(jitter_box, text="Start Jitter (s):", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11), text_color=C_MUTED).pack(anchor="w")
        self.jitter_entry = ctk.CTkEntry(
            jitter_box, height=28, justify="center",
            fg_color=INSET_BG, border_color=C_OCEAN, border_width=1, corner_radius=6, text_color=C_AMBER
        )
        self.jitter_entry.insert(0, str(self.settings.get("jitter", 300)))
        self.jitter_entry.pack(fill="x")

        serp_box = ctk.CTkFrame(antibot_grid, fg_color="transparent")
        serp_box.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        ctk.CTkLabel(serp_box, text="SERP Click (%):", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11), text_color=C_MUTED).pack(anchor="w")
        self.serp_entry = ctk.CTkEntry(
            serp_box, height=28, justify="center",
            fg_color=INSET_BG, border_color=C_OCEAN, border_width=1, corner_radius=6, text_color=C_AMBER
        )
        prob = int(float(self.settings.get("serp_click_probability", 0.35)) * 100)
        self.serp_entry.insert(0, str(prob))
        self.serp_entry.pack(fill="x")

        # Switches
        self.daily_set_switch = ctk.CTkSwitch(
            sidebar_inner,
            text="Tự động làm Daily Set",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12),
            progress_color=C_AMBER,
            button_color=C_OCEAN,
        )
        if self.settings.get("auto_daily_set", True):
            self.daily_set_switch.select()
        else:
            self.daily_set_switch.deselect()
        self.daily_set_switch.pack(anchor="w", pady=(4, 4))

        self.rss_switch = ctk.CTkSwitch(
            sidebar_inner,
            text="Nạp từ khóa RSS xu hướng",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12),
            progress_color=C_AMBER,
            button_color=C_OCEAN,
        )
        if self.settings.get("enable_trending_rss", True):
            self.rss_switch.select()
        else:
            self.rss_switch.deselect()
        self.rss_switch.pack(anchor="w", pady=(0, 10))

        # Divider
        ctk.CTkFrame(sidebar_inner, height=1, fg_color=DIVIDER_COLOR).pack(fill="x", pady=(0, 8))

        # --- KHỐI 3: NÚT ĐIỀU KHIỂN CHÍNH THỨC ---
        self.service_toggle_btn = ctk.CTkButton(
            sidebar_inner,
            text="⚡  KÍCH HOẠT CHẠY NGẦM",
            height=40,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=13, weight="bold"),
            fg_color=C_AMBER,
            hover_color=C_TERRACOTTA,
            text_color=C_MIDNIGHT,
            corner_radius=8,
            command=self.toggle_background_service,
        )
        self.service_toggle_btn.pack(fill="x", pady=(0, 8))

        self.manual_run_btn = ctk.CTkButton(
            sidebar_inner,
            text="▶  CHẠY NGAY 1 PHIÊN (V2)",
            height=34,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12, weight="bold"),
            fg_color=C_OCEAN,
            hover_color=C_NAVY,
            border_width=1,
            border_color=C_AMBER,
            text_color="#ffffff",
            corner_radius=8,
            command=self.toggle_manual_run,
        )
        self.manual_run_btn.pack(fill="x", pady=(0, 8))

        extra_row = ctk.CTkFrame(sidebar_inner, fg_color="transparent")
        extra_row.pack(fill="x")

        self.save_btn = ctk.CTkButton(
            extra_row,
            text="Lưu cấu hình",
            height=26,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
            hover_color=C_OCEAN,
            text_color="#ffffff",
            corner_radius=6,
            command=lambda: self.save_settings(show_msg=True),
        )
        self.save_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))

        self.rewards_btn = ctk.CTkButton(
            extra_row,
            text="Rewards ↗",
            height=26,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
            hover_color=C_OCEAN,
            text_color="#ffffff",
            corner_radius=6,
            command=lambda: webbrowser.open("https://rewards.bing.com/"),
        )
        self.rewards_btn.pack(side="left", fill="x", expand=True, padx=(3, 0))

        # ==========================================
        # RIGHT PANEL: 4 METRICS & 3 WORKSPACE TABS
        # ==========================================
        right_panel = ctk.CTkFrame(main_container, fg_color="transparent")
        right_panel.grid(row=0, column=1, sticky="nsew")
        right_panel.grid_rowconfigure(0, weight=0)
        right_panel.grid_rowconfigure(1, weight=1)
        right_panel.grid_columnconfigure(0, weight=1)

        # 3. METRIC STRIP (4 CARDS)
        metric_strip = ctk.CTkFrame(right_panel, fg_color="transparent")
        metric_strip.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        for i in range(4):
            metric_strip.grid_columnconfigure(i, weight=1)

        # Card 1: Node Account & Running Status
        card_acc = ctk.CTkFrame(metric_strip, corner_radius=10, fg_color=SURFACE_BG, border_width=1, border_color=SURFACE_BORDER)
        card_acc.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkLabel(card_acc, text="TÀI KHOẢN NODE", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10, weight="bold"), text_color=C_AMBER).pack(anchor="w", padx=10, pady=(6, 0))
        self.metric_acc_val = ctk.CTkLabel(card_acc, text=self.selected_account, font=ctk.CTkFont(family=APP_FONT_FAMILY, size=14, weight="bold"), text_color="#ffffff")
        self.metric_acc_val.pack(anchor="w", padx=10, pady=(0, 0))
        self.metric_acc_status = ctk.CTkLabel(card_acc, text="○ Nghỉ (Idle)", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10), text_color=C_MUTED)
        self.metric_acc_status.pack(anchor="w", padx=10, pady=(0, 6))

        # Card 2: PC Searches
        card_pc = ctk.CTkFrame(metric_strip, corner_radius=10, fg_color=SURFACE_BG, border_width=1, border_color=SURFACE_BORDER)
        card_pc.grid(row=0, column=1, sticky="ew", padx=2)
        ctk.CTkLabel(card_pc, text="ĐIỂM PC HÔM NAY", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10, weight="bold"), text_color=C_AMBER).pack(anchor="w", padx=10, pady=(6, 0))
        self.metric_pc_val = ctk.CTkLabel(card_pc, text="0 / 90 đ", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=14, weight="bold"), text_color="#ffffff")
        self.metric_pc_val.pack(anchor="w", padx=10, pady=(0, 0))
        self.metric_pc_status = ctk.CTkLabel(card_pc, text="Mục tiêu: 90 điểm", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10), text_color=C_MUTED)
        self.metric_pc_status.pack(anchor="w", padx=10, pady=(0, 6))

        # Card 3: Mobile Searches
        card_mob = ctk.CTkFrame(metric_strip, corner_radius=10, fg_color=SURFACE_BG, border_width=1, border_color=SURFACE_BORDER)
        card_mob.grid(row=0, column=2, sticky="ew", padx=2)
        ctk.CTkLabel(card_mob, text="ĐIỂM MOBILE HÔM NAY", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10, weight="bold"), text_color=C_AMBER).pack(anchor="w", padx=10, pady=(6, 0))
        self.metric_mob_val = ctk.CTkLabel(card_mob, text="0 / 60 đ", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=14, weight="bold"), text_color="#ffffff")
        self.metric_mob_val.pack(anchor="w", padx=10, pady=(0, 0))
        self.metric_mob_status = ctk.CTkLabel(card_mob, text="Mục tiêu: 60 điểm", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10), text_color=C_MUTED)
        self.metric_mob_status.pack(anchor="w", padx=10, pady=(0, 6))

        # Card 4: Cooldown & Total Status
        card_cool = ctk.CTkFrame(metric_strip, corner_radius=10, fg_color=SURFACE_BG, border_width=1, border_color=SURFACE_BORDER)
        card_cool.grid(row=0, column=3, sticky="ew", padx=(4, 0))
        ctk.CTkLabel(card_cool, text="TRẠNG THÁI COOLDOWN", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10, weight="bold"), text_color=C_AMBER).pack(anchor="w", padx=10, pady=(6, 0))
        self.metric_cool_val = ctk.CTkLabel(card_cool, text="Bình thường", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=14, weight="bold"), text_color=C_GREEN)
        self.metric_cool_val.pack(anchor="w", padx=10, pady=(0, 0))
        self.metric_cool_status = ctk.CTkLabel(card_cool, text="Không bị giới hạn", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10), text_color=C_MUTED)
        self.metric_cool_status.pack(anchor="w", padx=10, pady=(0, 6))

        # 4. TABVIEW (3 TABS)
        self.tabview = ctk.CTkTabview(
            right_panel,
            corner_radius=12,
            border_width=1,
            border_color=SURFACE_BORDER,
            fg_color=SURFACE_BG,
            segmented_button_fg_color=INSET_BG,
            segmented_button_selected_color=C_AMBER,
            segmented_button_selected_hover_color=C_TERRACOTTA,
        )
        self.tabview.grid(row=1, column=0, sticky="nsew")

        # ----------------------------------------------------
        # TAB 1: Live Logs (tailing runner.log)
        # ----------------------------------------------------
        tab_log = self.tabview.add("Nhật ký hoạt động (Live Logs)")
        log_header = ctk.CTkFrame(tab_log, fg_color="transparent")
        log_header.pack(fill="x", padx=10, pady=(6, 8))

        ctk.CTkLabel(
            log_header,
            text="Console Output (Đồng bộ thời gian thực từ logs/runner.log)",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=13, weight="bold"),
            text_color="#ffffff",
        ).pack(side="left")

        log_btn_row = ctk.CTkFrame(log_header, fg_color="transparent")
        log_btn_row.pack(side="right")

        ctk.CTkButton(
            log_btn_row,
            text="Tải lại log",
            width=70,
            height=26,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
            hover_color=C_OCEAN,
            text_color="#ffffff",
            corner_radius=6,
            command=self.reload_logs,
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            log_btn_row,
            text="Xóa log",
            width=70,
            height=26,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
            hover_color=C_OCEAN,
            text_color="#ffffff",
            corner_radius=6,
            command=self.clear_log,
        ).pack(side="left")

        self.log_box = ctk.CTkTextbox(
            tab_log,
            wrap="word",
            font=ctk.CTkFont(family="Consolas" if os.name == "nt" else "Monospace", size=11),
            corner_radius=8,
            border_width=1,
            border_color=INSET_BORDER,
            fg_color=INSET_BG,
            text_color="#e2e8f0",
        )
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.log_box.configure(state="disabled")

        # ----------------------------------------------------
        # TAB 2: Telegram & Lịch trình
        # ----------------------------------------------------
        tab_sched = self.tabview.add("Telegram & Lịch trình")
        sched_scroll = ctk.CTkScrollableFrame(tab_sched, fg_color="transparent")
        sched_scroll.pack(fill="both", expand=True, padx=12, pady=10)

        # Telegram Section
        tg_frame = ctk.CTkFrame(sched_scroll, corner_radius=10, fg_color=INSET_BG, border_width=1, border_color=SURFACE_BORDER)
        tg_frame.pack(fill="x", pady=(0, 14))

        tg_inner = ctk.CTkFrame(tg_frame, fg_color="transparent")
        tg_inner.pack(fill="x", padx=16, pady=14)

        ctk.CTkLabel(
            tg_inner,
            text="TELEGRAM DÙNG CHUNG",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12, weight="bold"),
            text_color=C_AMBER,
        ).pack(anchor="w", pady=(0, 4))

        ctk.CTkLabel(
            tg_inner,
            text="Một bot nhận báo cáo và cảnh báo từ tất cả tài khoản.",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            text_color=C_MUTED,
        ).pack(anchor="w", pady=(0, 10))

        # Token input
        ctk.CTkLabel(tg_inner, text="Telegram Bot Token:", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"), text_color="#ffffff").pack(anchor="w")
        self.tg_token_entry = ctk.CTkEntry(
            tg_inner, height=32, placeholder_text="Ví dụ: 123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ",
            fg_color=SURFACE_BG, border_color=C_OCEAN, border_width=1, corner_radius=6, text_color="#ffffff"
        )
        self.tg_token_entry.insert(0, self.settings.get("telegram_bot_token", ""))
        self.tg_token_entry.pack(fill="x", pady=(2, 8))

        # Chat ID input
        ctk.CTkLabel(tg_inner, text="Telegram Chat ID:", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"), text_color="#ffffff").pack(anchor="w")
        self.tg_chat_entry = ctk.CTkEntry(
            tg_inner, height=32, placeholder_text="Ví dụ: 987654321",
            fg_color=SURFACE_BG, border_color=C_OCEAN, border_width=1, corner_radius=6, text_color="#ffffff"
        )
        self.tg_chat_entry.insert(0, self.settings.get("telegram_chat_id", ""))
        self.tg_chat_entry.pack(fill="x", pady=(2, 10))

        tg_action_row = ctk.CTkFrame(tg_inner, fg_color="transparent")
        tg_action_row.pack(fill="x")

        self.tg_test_btn = ctk.CTkButton(
            tg_action_row,
            text="✉  Gửi tin nhắn Test kết nối",
            height=30,
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"),
            fg_color=C_OCEAN,
            hover_color=C_NAVY,
            border_width=1,
            border_color=C_AMBER,
            text_color="#ffffff",
            corner_radius=6,
            command=self.test_telegram_connection,
        )
        self.tg_test_btn.pack(side="left")

        self.tg_result_label = ctk.CTkLabel(tg_action_row, text="", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11))
        self.tg_result_label.pack(side="left", padx=(10, 0))

        # Schedule Section
        sched_frame = ctk.CTkFrame(sched_scroll, corner_radius=10, fg_color=INSET_BG, border_width=1, border_color=SURFACE_BORDER)
        sched_frame.pack(fill="x", before=tg_frame, pady=(0, 12))

        sched_inner = ctk.CTkFrame(sched_frame, fg_color="transparent")
        sched_inner.pack(fill="x", padx=12, pady=10)

        ctk.CTkLabel(
            sched_inner, text="Lịch chạy theo tài khoản",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=15, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            sched_inner, text="Bật các hồ sơ cần chạy và nhập giờ theo dạng HH:MM, cách nhau bằng dấu phẩy.",
            text_color=C_MUTED, wraplength=460, justify="left",
        ).pack(anchor="w", pady=(0, 8))

        self.schedule_table = ctk.CTkFrame(sched_inner, fg_color="transparent")
        self.schedule_table.pack(fill="x")
        self.schedule_table.grid_columnconfigure(1, weight=1)
        for column, title in enumerate(("Tài khoản", "Giờ chạy", "Lượt tới", "Kết quả gần nhất")):
            ctk.CTkLabel(self.schedule_table, text=title, text_color=C_MUTED).grid(
                row=0, column=column, padx=(0, 6), sticky="w",
            )

        saved_schedules = read_schedules(self.settings)
        for name in self.accounts:
            self.add_schedule_row(name, saved_schedules.get(name, {}))

        actions = ctk.CTkFrame(sched_inner, fg_color="transparent")
        actions.pack(fill="x", pady=(10, 0))
        self.shared_schedule_entry = ctk.CTkEntry(actions, placeholder_text="Giờ chung cho hồ sơ đã bật")
        self.shared_schedule_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(actions, text="Áp dụng", width=72, command=self.apply_shared_schedule).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            actions, text="Lưu cấu hình", width=104,
            command=lambda: self.save_settings(show_msg=True),
        ).pack(side="right")

        # ----------------------------------------------------
        # TAB 3: Kho từ khóa & RSS
        # ----------------------------------------------------
        tab_kw = self.tabview.add("Kho từ khóa & RSS")
        kw_container = ctk.CTkFrame(tab_kw, fg_color="transparent")
        kw_container.pack(fill="both", expand=True, padx=10, pady=8)
        kw_container.grid_columnconfigure(0, weight=1)
        kw_container.grid_columnconfigure(1, weight=1)
        kw_container.grid_rowconfigure(0, weight=1)

        # Left Sub-column: Static Keywords Pool
        kw_left = ctk.CTkFrame(kw_container, corner_radius=10, fg_color=INSET_BG, border_width=1, border_color=SURFACE_BORDER)
        kw_left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        kw_left_header = ctk.CTkFrame(kw_left, fg_color="transparent")
        kw_left_header.pack(fill="x", padx=10, pady=(8, 4))
        ctk.CTkLabel(kw_left_header, text="KHO TỪ KHÓA TĨNH (QUERIES.TXT)", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"), text_color=C_AMBER).pack(side="left")
        ctk.CTkButton(
            kw_left_header, text="Nạp từ keywords.py", height=24, font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10),
            fg_color=SURFACE_BG, border_width=1, border_color=SURFACE_BORDER, hover_color=C_OCEAN, text_color="#ffffff",
            corner_radius=6, command=self.reset_default_keywords
        ).pack(side="right")

        self.editor = ctk.CTkTextbox(
            kw_left, wrap="word", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            corner_radius=6, border_width=1, border_color=INSET_BORDER, fg_color=SURFACE_BG, text_color="#e2e8f0", undo=True
        )
        self.editor.pack(fill="both", expand=True, padx=10, pady=(0, 4))

        queries_path = DATA / "queries.txt"
        if queries_path.exists():
            saved_kw = queries_path.read_text(encoding="utf-8")
        else:
            saved_kw = DEFAULT_POOL
            atomic_write(queries_path, saved_kw)
        self.editor.insert("1.0", saved_kw)
        self.editor.bind("<KeyRelease>", self.update_keyword_count)

        self.kw_status_label = ctk.CTkLabel(kw_left, text="", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10), text_color=C_MUTED)
        self.kw_status_label.pack(anchor="w", padx=10, pady=(0, 6))
        self.update_keyword_count()

        # Right Sub-column: Trending RSS Cache
        kw_right = ctk.CTkFrame(kw_container, corner_radius=10, fg_color=INSET_BG, border_width=1, border_color=SURFACE_BORDER)
        kw_right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        kw_right_header = ctk.CTkFrame(kw_right, fg_color="transparent")
        kw_right_header.pack(fill="x", padx=10, pady=(8, 4))
        ctk.CTkLabel(kw_right_header, text="TỪ KHÓA XU HƯỚNG RSS THỜI GIAN THỰC", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11, weight="bold"), text_color=C_AMBER).pack(side="left")
        ctk.CTkButton(
            kw_right_header, text="↻ Cào tin mới", height=24, font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10),
            fg_color=SURFACE_BG, border_width=1, border_color=SURFACE_BORDER, hover_color=C_OCEAN, text_color="#ffffff",
            corner_radius=6, command=self.refresh_trending_rss
        ).pack(side="right")

        self.trending_box = ctk.CTkTextbox(
            kw_right, wrap="word", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            corner_radius=6, border_width=1, border_color=INSET_BORDER, fg_color=SURFACE_BG, text_color="#e2e8f0"
        )
        self.trending_box.pack(fill="both", expand=True, padx=10, pady=(0, 4))

        self.trending_status_label = ctk.CTkLabel(kw_right, text="", font=ctk.CTkFont(family=APP_FONT_FAMILY, size=10), text_color=C_MUTED)
        self.trending_status_label.pack(anchor="w", padx=10, pady=(0, 6))
        self.load_cached_trending()

        # 5. STATUS FOOTER (Tăng chiều cao và padding để không bị cắt chữ)
        footer = ctk.CTkFrame(
            self.root,
            height=64,
            corner_radius=12,
            fg_color=SURFACE_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
        )
        footer.pack(fill="x", padx=16, pady=(0, 14))

        footer_content = ctk.CTkFrame(footer, fg_color="transparent")
        footer_content.pack(fill="x", padx=16, pady=10)

        status_row = ctk.CTkFrame(footer_content, fg_color="transparent")
        status_row.pack(fill="x", pady=(0, 4))

        self.status_label = ctk.CTkLabel(
            status_row,
            text="Sẵn sàng hoạt động",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=12, weight="bold"),
            text_color=C_AMBER,
        )
        self.status_label.pack(side="left")

        self.stats_label = ctk.CTkLabel(
            status_row,
            text="Tiến độ hôm nay: 0 / 150 đ (0%)",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            text_color=C_MUTED,
        )
        self.stats_label.pack(side="right")

        self.progress_bar = ctk.CTkProgressBar(
            footer_content,
            height=7,
            corner_radius=4,
            progress_color=C_AMBER,
            fg_color=INSET_BG,
            border_width=1,
            border_color=SURFACE_BORDER,
        )
        self.progress_bar.pack(fill="x", pady=(0, 5))
        self.progress_bar.set(0.0)

        self.note_label = ctk.CTkLabel(
            footer_content,
            text="Mẹo: Bấm '⚡ KÍCH HOẠT CHẠY NGẦM' để tự động hoàn toàn. Cấu hình Telegram ở Tab 2 để nhận báo cáo về điện thoại.",
            font=ctk.CTkFont(family=APP_FONT_FAMILY, size=11),
            text_color=("gray45", C_MUTED),
        )
        self.note_label.pack(anchor="w")

    # ==========================================
    # LOG TAILING & DISPLAY
    # ==========================================
    def load_initial_logs(self):
        if not self.log_file.exists():
            return
        try:
            size = self.log_file.stat().st_size
            read_size = min(size, 65536)  # Read up to 64KB history
            with open(self.log_file, "r", encoding="utf-8", errors="replace") as f:
                if size > read_size:
                    f.seek(size - read_size)
                    # Discard first partial line
                    f.readline()
                content = f.read()
                self.last_log_size = size

            if content:
                self.log_box.configure(state="normal")
                self.log_box.insert("end", content)
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
        except Exception:
            pass

    def tail_log_file(self):
        if self.log_file.exists():
            try:
                current_size = self.log_file.stat().st_size
                if current_size < self.last_log_size:
                    self.last_log_size = 0
                    self.log_box.configure(state="normal")
                    self.log_box.delete("1.0", "end")
                    self.log_box.configure(state="disabled")

                if current_size > self.last_log_size:
                    with open(self.log_file, "r", encoding="utf-8", errors="replace") as f:
                        f.seek(self.last_log_size)
                        new_content = f.read()
                        self.last_log_size = current_size

                    if new_content:
                        self.log_box.configure(state="normal")
                        self.log_box.insert("end", new_content)
                        self.log_box.see("end")
                        self.log_box.configure(state="disabled")
            except Exception:
                pass

        self.root.after(800, self.tail_log_file)

    def reload_logs(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self.last_log_size = 0
        self.load_initial_logs()

    def clear_log(self):
        try:
            self.log_file.write_text("", encoding="utf-8")
            self.last_log_size = 0
            self.log_box.configure(state="normal")
            self.log_box.delete("1.0", "end")
            self.log_box.configure(state="disabled")
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không xóa được log: {e}")

    # ==========================================
    # ACCOUNT & AUTH STATUS
    # ==========================================
    def add_schedule_row(self, name: str, config: dict) -> None:
        toggle = ctk.CTkSwitch(self.schedule_table, text=name, width=120)
        entry = ctk.CTkEntry(self.schedule_table, width=120, placeholder_text="09:00, 14:30")
        next_label = ctk.CTkLabel(self.schedule_table, text="–", width=70, anchor="w")
        result_label = ctk.CTkLabel(self.schedule_table, text="–", width=94, anchor="w")
        self.schedule_rows[name] = (toggle, entry, next_label, result_label)
        if config.get("enabled"):
            toggle.select()
        entry.insert(0, ", ".join(config.get("times", [])))
        self.layout_schedule_rows()

    def layout_schedule_rows(self) -> None:
        for row, widgets in enumerate(self.schedule_rows.values(), 1):
            for column, widget in enumerate(widgets):
                widget.grid(row=row, column=column, sticky="ew" if column == 1 else "w", padx=(0, 6), pady=3)

    def apply_shared_schedule(self) -> None:
        try:
            times = parse_times(self.shared_schedule_entry.get())
            if not times:
                raise ValueError("Hãy nhập giờ dùng chung.")
            selected = [entry for toggle, entry, _, _ in self.schedule_rows.values() if toggle.get()]
            if not selected:
                raise ValueError("Hãy bật các hồ sơ muốn áp dụng giờ chung.")
        except ValueError as exc:
            messagebox.showerror("Lịch chạy", str(exc))
            return
        for entry in selected:
            entry.delete(0, "end")
            entry.insert(0, ", ".join(times))

    def refresh_schedule_rows(self) -> None:
        state = load_schedule_state(DATA / "schedule_state.json")
        schedules = read_schedules(self.settings)
        now = datetime.now()
        results = {
            "running": "Đang chạy",
            "ok": "Hoàn tất",
            "failed": "Lỗi",
            "timeout": "Hết thời gian",
            "interrupted": "Đã gián đoạn",
            "waiting": "Chờ hồ sơ",
        }
        for name, (_, _, next_label, result_label) in self.schedule_rows.items():
            row, entry = schedules.get(name, {}), state.get(name, {})
            next_text = "–"
            if self.schedule_active and row.get("enabled"):
                upcoming = next_slot(row, now)
                if pending_slot(row, entry, now):
                    next_text = "Đang chờ"
                elif upcoming:
                    next_text = upcoming.strftime("%H:%M" if upcoming.date() == now.date() else "%d/%m %H:%M")
            next_label.configure(text=next_text)
            result_text = results.get(entry.get("result"), "–")
            finished = entry.get("finished_at")
            if finished and entry.get("result") not in ("running", "waiting"):
                result_text = f"{result_text} · {finished[11:16]}"
            result_label.configure(text=result_text)

    def on_account_change(self, choice: str):
        self.selected_account = choice
        self.update_account_view()
        self.save_settings(show_msg=False)

    def update_account_view(self):
        self.metric_acc_val.configure(text=self.selected_account)
        # Check auth
        is_auth = is_profile_authenticated(self.selected_account)
        if is_auth:
            self.auth_badge_label.configure(text="✓ Sẵn sàng (Phiên hợp lệ)", text_color=C_GREEN)
            self.auth_badge_frame.configure(border_color=C_GREEN)
        else:
            self.auth_badge_label.configure(text="⚠ Cần đăng nhập lại", text_color=C_RED)
            self.auth_badge_frame.configure(border_color=C_RED)

        # Update metrics for this account
        self.refresh_metrics_display()

    def add_account(self):
        dialog = ctk.CTkInputDialog(text="Nhập tên tài khoản mới (ví dụ Account 3):", title="Thêm tài khoản")
        name = dialog.get_input()
        if not name or not name.strip():
            return
        name = name.strip()
        if any(get_account_profile_path(name) == get_account_profile_path(existing) for existing in self.accounts):
            messagebox.showwarning("Trùng tên", "Tài khoản này đã có trong danh sách.")
            return

        self.accounts.append(name)
        self.add_schedule_row(name, {})
        get_account_profile_path(name).mkdir(parents=True, exist_ok=True)
        self.account_menu.configure(values=self.accounts)
        self.account_menu.set(name)
        self.selected_account = name
        self.update_account_view()
        self.save_settings(show_msg=False)
        messagebox.showinfo("Đã thêm", f"Đã thêm '{name}'. Hãy bấm 'Đăng nhập / Làm mới Cookie' để lưu phiên duyệt web.")

    def delete_account(self):
        if len(self.accounts) <= 1:
            messagebox.showwarning("Không thể xóa", "Cần giữ lại ít nhất một tài khoản.")
            return

        curr = self.selected_account
        if not messagebox.askyesno("Xác nhận xóa", f"Bạn có chắc muốn xóa '{curr}' khỏi danh sách?"):
            return

        self.accounts.remove(curr)
        for widget in self.schedule_rows.pop(curr):
            widget.destroy()
        self.layout_schedule_rows()
        self.selected_account = self.accounts[0]
        self.account_menu.configure(values=self.accounts)
        self.account_menu.set(self.selected_account)
        self.update_account_view()
        self.save_settings(show_msg=False)

    def get_browser_worker(self) -> BrowserWorker:
        if self.browser_worker is None:
            p = get_account_profile_path(self.selected_account)
            self.browser_worker = BrowserWorker(p)
        return self.browser_worker

    def open_login_browser(self):
        if self.worker_busy:
            return
        if is_runner_active(self.selected_account):
            messagebox.showwarning("Tiến trình đang chạy", f"Tài khoản '{self.selected_account}' đang có tiến trình chạy ngầm. Vui lòng đợi hoàn tất trước khi mở đăng nhập.")
            return

        profile_path = get_account_profile_path(self.selected_account)
        profile_path.mkdir(parents=True, exist_ok=True)

        self.worker_busy = True
        self.login_button.configure(state="disabled", text="Đang mở Edge...")
        self.status_label.configure(text=f"Đang mở Edge cho '{self.selected_account}'. Hãy đăng nhập rồi đóng trình duyệt...")
        try:
            self.get_browser_worker().submit("prepare", device_type="desktop", profile=profile_path)
        except Exception as exc:
            self.worker_busy = False
            self.login_button.configure(state="normal", text="Đăng nhập / Làm mới Cookie")
            messagebox.showerror("Lỗi mở Edge", str(exc))

    def poll_browser_worker(self):
        if self.browser_worker is not None:
            while True:
                try:
                    res = self.browser_worker.results.get_nowait()
                except Empty:
                    break

                kind = res.get("kind")
                if kind == "prepare":
                    self.worker_busy = False
                    self.login_button.configure(state="normal", text="Đăng nhập / Làm mới Cookie")
                    if res.get("error"):
                        self.auth_badge_label.configure(text="⚠ Lỗi mở trình duyệt", text_color=C_RED)
                        messagebox.showerror("Lỗi trình duyệt", res["error"])
                    else:
                        is_auth = res.get("is_logged_in", False)
                        # Save state
                        safe = re.sub(r"[^\w\-]", "_", self.selected_account)
                        state_file = DATA / f"daily_state_{safe}.json"
                        st = load_daily_state(self.selected_account, state_file=state_file)
                        st["auth_valid"] = is_auth
                        save_daily_state(st, state_file=state_file)

                        if is_auth:
                            self.auth_badge_label.configure(text="✓ Sẵn sàng (Phiên hợp lệ)", text_color=C_GREEN)
                            self.auth_badge_frame.configure(border_color=C_GREEN)
                            self.status_label.configure(text=f"Phiên Microsoft Rewards của '{self.selected_account}' đã hợp lệ!")
                        else:
                            self.auth_badge_label.configure(text="⚠ Cần đăng nhập tài khoản", text_color=C_RED)
                            self.auth_badge_frame.configure(border_color=C_RED)
                            self.status_label.configure(text=f"Vui lòng đăng nhập tài khoản Microsoft trên cửa sổ Edge đang mở...")

                elif kind == "shutdown":
                    self.root.destroy()
                    return

        self.root.after(200, self.poll_browser_worker)

    # ==========================================
    # BACKGROUND SERVICE MANAGEMENT
    # ==========================================
    def check_service_status(self) -> tuple[bool, str]:
        count = sum(bool(row.get("enabled")) for row in read_schedules(self.settings).values())
        schedules = f"{count} tài khoản"
        if sys.platform.startswith("linux"):
            try:
                res = subprocess.run(
                    ["systemctl", "--user", "is-active", SYSTEMD_TIMER],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if res.stdout.strip() == "active":
                    self.set_service_ui_active(True, schedules)
                    return True, schedules
            except Exception:
                pass
        elif sys.platform.startswith("win"):
            try:
                res = subprocess.run(
                    ["schtasks", "/query", "/fo", "CSV", "/nh"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if res.returncode == 0 and any(
                    row and row[0].lstrip("\\").startswith(f"{PROJECT_NAME}_")
                    for row in csv.reader(res.stdout.splitlines())
                ):
                    self.set_service_ui_active(True, schedules)
                    return True, schedules
            except Exception:
                pass

        self.set_service_ui_active(False, "")
        return False, ""

    def set_service_ui_active(self, is_active: bool, schedules: str):
        self.schedule_active = is_active
        self.refresh_schedule_rows()
        if is_active:
            self.service_pill_label.configure(
                text=f"● LỊCH NGẦM: ĐANG BẬT ({schedules})",
                text_color=C_GREEN,
            )
            self.service_pill.configure(border_color=C_GREEN)
            self.service_toggle_btn.configure(
                text="■  TẮT LỊCH CHẠY NGẦM",
                fg_color=INSET_BG,
                hover_color=C_UMBER,
                border_width=1,
                border_color=C_RED,
                text_color=C_RED,
            )
        else:
            self.service_pill_label.configure(
                text="○ LỊCH NGẦM: CHƯA KÍCH HOẠT",
                text_color=C_MUTED,
            )
            self.service_pill.configure(border_color=SURFACE_BORDER)
            self.service_toggle_btn.configure(
                text="⚡  KÍCH HOẠT CHẠY NGẦM",
                fg_color=C_AMBER,
                hover_color=C_TERRACOTTA,
                border_width=0,
                text_color=C_MIDNIGHT,
            )

    def periodic_service_poll(self):
        self.check_service_status()
        self.root.after(4000, self.periodic_service_poll)

    def toggle_background_service(self):
        is_active, _ = self.check_service_status()
        if is_active:
            # Turn OFF
            self.deactivate_background_service()
        else:
            # Turn ON
            self.activate_background_service()

    def activate_background_service(self):
        if not any(toggle.get() for toggle, *_ in self.schedule_rows.values()):
            self.tabview.set("Telegram & Lịch trình")
            messagebox.showinfo("Lịch chạy", "Hãy bật và nhập giờ chạy cho ít nhất một tài khoản.")
            return
        if not self.save_settings(show_msg=True, confirm=False, reset_schedule_start=True):
            return
        if sys.platform.startswith("linux"):
            command = ["bash", str(ROOT / "scripts/linux/setup_autostart.sh")]
        elif sys.platform.startswith("win"):
            command = [str(ROOT / "scripts/windows/setup_task.bat")]
        else:
            messagebox.showinfo("Lịch chạy", "Bộ lập lịch trong giao diện hỗ trợ Linux, WSL và Windows.")
            return

        try:
            subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20, check=True)
            self.check_service_status()
            messagebox.showinfo("Lịch chạy", "Đã kích hoạt lịch cho các tài khoản đã bật.")
        except subprocess.CalledProcessError as exc:
            messagebox.showerror("Lỗi đăng ký lịch", exc.stderr or exc.stdout or str(exc))
        except (OSError, subprocess.TimeoutExpired) as exc:
            messagebox.showerror("Lỗi đăng ký lịch", str(exc))

    def deactivate_background_service(self):
        if sys.platform.startswith("linux"):
            try:
                disable_sh = ROOT / "scripts" / "linux" / "disable_autostart.sh"
                if disable_sh.exists():
                    subprocess.run(["bash", str(disable_sh)], capture_output=True, timeout=10, check=True)
                else:
                    subprocess.run(["systemctl", "--user", "disable", "--now", SYSTEMD_TIMER], capture_output=True, timeout=10, check=True)
                self.set_service_ui_active(False, "")
                messagebox.showinfo("Đã tắt", f"Đã hủy kích hoạt {SYSTEMD_TIMER} thành công.")
            except Exception as e:
                messagebox.showerror("Lỗi", str(e))
        elif sys.platform.startswith("win"):
            try:
                bat_path = ROOT / "scripts" / "windows" / "uninstall_task.bat"
                subprocess.run([str(bat_path)], capture_output=True, timeout=10, check=True)
                self.set_service_ui_active(False, "")
                messagebox.showinfo("Đã tắt", f"Đã hủy kích hoạt các tác vụ {PROJECT_NAME} trong Windows Task Scheduler.")
            except (OSError, subprocess.SubprocessError) as exc:
                messagebox.showerror("Lỗi thực thi", str(exc))

    # ==========================================
    # MANUAL RUN V2 (Synchronous / Subprocess)
    # ==========================================
    def toggle_manual_run(self):
        if self.manual_process is not None and self.manual_process.poll() is None:
            # Stop it
            try:
                self.manual_process.terminate()
            except Exception:
                pass
            self.manual_process = None
            self.manual_run_btn.configure(
                text="▶  CHẠY NGAY 1 PHIÊN (V2)",
                fg_color=C_OCEAN,
                text_color="#ffffff",
            )
            self.status_label.configure(text="Đã gửi lệnh dừng phiên chạy.")
            return

        curr_acc = self.selected_account
        if is_runner_active(curr_acc):
            messagebox.showwarning(
                "Tiến trình đang chạy",
                f"Tài khoản '{curr_acc}' đang có một tiến trình chạy ngầm bảo vệ hồ sơ. Hãy đợi phiên đó hoàn thành hoặc kiểm tra tab Live Logs."
            )
            return

        if not self.save_settings(show_msg=True, confirm=False):
            return

        python_bin = sys.executable
        venv_py = ROOT / ".venv" / "bin" / "python"
        if venv_py.exists():
            python_bin = str(venv_py)
        elif (ROOT / ".venv" / "Scripts" / "python.exe").exists():
            python_bin = str(ROOT / ".venv" / "Scripts" / "python.exe")

        pc = self.pc_entry.get().strip() or "15"
        mob = self.mobile_entry.get().strip() or "10"

        cmd = [
            python_bin,
            str(ROOT / "cli_runner.py"),
            "--profile", curr_acc,
            "--max-pc", str(pc),
            "--max-mobile", str(mob),
            "--jitter", "0",
        ]
        if not self.daily_set_switch.get():
            cmd.append("--skip-daily-set")

        # Open log file to append output
        try:
            log_fp = open(self.log_file, "a", encoding="utf-8")
            log_fp.write(f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [GUI] Khởi chạy phiên thủ công V2 cho '{curr_acc}'...\n")
            log_fp.flush()

            self.manual_process = subprocess.Popen(
                cmd,
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                cwd=str(ROOT),
            )
            self.manual_run_btn.configure(
                text="■  DỪNG PHIÊN CHẠY",
                fg_color=C_TERRACOTTA,
                text_color="#ffffff",
            )
            self.status_label.configure(text=f"Đang chạy phiên V2 cho '{curr_acc}'...")
            self.tabview.set("Nhật ký hoạt động (Live Logs)")
        except Exception as exc:
            messagebox.showerror("Lỗi khởi chạy", str(exc))

    # ==========================================
    # METRICS DISPLAY & PERIODIC UPDATE
    # ==========================================
    def periodic_metrics_update(self):
        # Check manual process status
        if self.manual_process is not None:
            returncode = self.manual_process.poll()
            if returncode is not None:
                self.manual_process = None
                self.manual_run_btn.configure(
                    text="▶  CHẠY NGAY 1 PHIÊN (V2)",
                    fg_color=C_OCEAN,
                    text_color="#ffffff",
                )
                result_text = "Phiên V2 đã hoàn thành." if returncode == 0 else "Phiên V2 gặp lỗi. Xem Nhật ký hoạt động."
                self.status_label.configure(text=result_text)

        self.refresh_metrics_display()
        self.refresh_schedule_rows()
        self.root.after(1500, self.periodic_metrics_update)

    def refresh_metrics_display(self):
        safe = re.sub(r"[^\w\-]", "_", self.selected_account)
        state_file = DATA / f"daily_state_{safe}.json"
        daily_state = load_daily_state(self.selected_account, state_file=state_file)

        # Card 1: Node Account & Running
        is_active = is_runner_active(self.selected_account)
        if is_active:
            self.metric_acc_status.configure(text="● Đang chạy", text_color=C_GREEN)
        else:
            self.metric_acc_status.configure(text="○ Nghỉ (Idle)", text_color=C_MUTED)

        # Card 2: PC Points
        pc_pts = daily_state.get("pc_points", 0)
        pc_tgt = daily_state.get("pc_target", 90)
        self.metric_pc_val.configure(text=f"{pc_pts} / {pc_tgt} đ")

        # Card 3: Mobile Points
        mob_pts = daily_state.get("mobile_points", 0)
        mob_tgt = daily_state.get("mobile_target", 60)
        self.metric_mob_val.configure(text=f"{mob_pts} / {mob_tgt} đ")

        # Card 4: Cooldown Status
        cooldown_until = daily_state.get("cooldown_until", 0)
        in_cooldown = daily_state.get("in_cooldown", False)
        cool_count = daily_state.get("cooldown_count", 0)

        now = time.time()
        if in_cooldown and cooldown_until > now:
            remaining = int(cooldown_until - now)
            mins, secs = divmod(remaining, 60)
            self.metric_cool_val.configure(text=f"Nghỉ {mins:02d}:{secs:02d}", text_color=C_AMBER)
            self.metric_cool_status.configure(text=f"Hạ nhiệt (Lần {cool_count})", text_color=C_AMBER)
        else:
            self.metric_cool_val.configure(text="Bình thường", text_color=C_GREEN)
            self.metric_cool_status.configure(text=f"Đã hạ nhiệt: {cool_count} lần", text_color=C_MUTED)

        # Total Progress & Footer Stats
        total_pts = daily_state.get("total_points", 0)
        earned_today = pc_pts + mob_pts
        target_today = pc_tgt + mob_tgt
        ratio = earned_today / max(1, target_today)
        pct = int(ratio * 100)
        self.progress_bar.set(ratio)

        pts_info = f"Tổng khả dụng: {total_pts:,} đ | " if total_pts > 0 else ""
        self.stats_label.configure(text=f"{pts_info}Hôm nay: {earned_today}/{target_today} đ ({pct}%)")

    def periodic_settings_sync(self):
        """Auto-detect if data/settings.json was modified externally (e.g. edited in VS Code) and sync UI."""
        if self.settings_file.exists():
            try:
                mtime = self.settings_file.stat().st_mtime
                if mtime > self.last_settings_mtime:
                    self.last_settings_mtime = mtime
                    disk_data = json.loads(self.settings_file.read_text(encoding="utf-8"))
                    if isinstance(disk_data, dict):
                        self.settings.update(disk_data)
                        # Sync Telegram Bot Token if updated on disk
                        disk_token = disk_data.get("telegram_bot_token", "")
                        if disk_token and disk_token != self.tg_token_entry.get().strip():
                            self.tg_token_entry.delete(0, "end")
                            self.tg_token_entry.insert(0, disk_token)

                        # Sync Telegram Chat ID if updated on disk
                        disk_chat = str(disk_data.get("telegram_chat_id", ""))
                        if disk_chat and disk_chat != self.tg_chat_entry.get().strip():
                            self.tg_chat_entry.delete(0, "end")
                            self.tg_chat_entry.insert(0, disk_chat)

                        # Sync Batch & Jitter if updated on disk
                        if "desktop_count" in disk_data and str(disk_data["desktop_count"]) != self.pc_entry.get().strip():
                            self.pc_entry.delete(0, "end")
                            self.pc_entry.insert(0, str(disk_data["desktop_count"]))

                        if "mobile_count" in disk_data and str(disk_data["mobile_count"]) != self.mobile_entry.get().strip():
                            self.mobile_entry.delete(0, "end")
                            self.mobile_entry.insert(0, str(disk_data["mobile_count"]))

                        if "jitter" in disk_data and str(disk_data["jitter"]) != self.jitter_entry.get().strip():
                            self.jitter_entry.delete(0, "end")
                            self.jitter_entry.insert(0, str(disk_data["jitter"]))
            except Exception:
                pass
        self.root.after(1000, self.periodic_settings_sync)

    # ==========================================
    # TELEGRAM TEST & RSS HELPERS
    # ==========================================
    def test_telegram_connection(self):
        # Auto-sync with disk first if entry is blank
        if self.settings_file.exists():
            try:
                disk_data = json.loads(self.settings_file.read_text(encoding="utf-8"))
                if not self.tg_token_entry.get().strip() and disk_data.get("telegram_bot_token"):
                    self.tg_token_entry.delete(0, "end")
                    self.tg_token_entry.insert(0, disk_data.get("telegram_bot_token"))
                if not self.tg_chat_entry.get().strip() and disk_data.get("telegram_chat_id"):
                    self.tg_chat_entry.delete(0, "end")
                    self.tg_chat_entry.insert(0, str(disk_data.get("telegram_chat_id")))
            except Exception:
                pass

        token = self.tg_token_entry.get().strip()
        chat_id = self.tg_chat_entry.get().strip()
        if not token or not chat_id:
            messagebox.showwarning(
                "Thiếu thông tin Telegram",
                "Vui lòng nhập đầy đủ Telegram Bot Token và Chat ID trước khi kiểm tra.\n\n"
                "ℹ Cách lấy:\n"
                "- Bot Token: Nhận từ @BotFather khi bạn tạo bot Telegram.\n"
                "- Chat ID: Nhắn tin cho bot @userinfobot trên Telegram để biết số ID của bạn."
            )
            return

        self.tg_test_btn.configure(state="disabled", text="Đang gửi...")
        self.tg_result_label.configure(text="Đang kết nối API...", text_color=C_MUTED)
        self.root.update_idletasks()

        msg = (
            f"🤖 <b>[{PROJECT_NAME}]</b> Kiểm tra kết nối Telegram thành công!\n"
            f"👤 Tài khoản quản trị: <code>{self.selected_account}</code>\n"
            f"⏱️ Thời gian: {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}\n"
            f"🌟 Sẵn sàng nhận thông báo tự động!"
        )
        ok, detail = send_telegram_report(token, chat_id, msg)
        self.tg_test_btn.configure(state="normal", text="✉  Gửi tin nhắn Test kết nối")

        if ok:
            self.tg_result_label.configure(text="✓ Kết nối thành công!", text_color=C_GREEN)
            self.save_settings(show_msg=False)
            messagebox.showinfo("Thành công", f"Đã gửi tin nhắn kiểm tra thành công về Telegram của bạn!\n\nChi tiết: {detail}")
        else:
            self.tg_result_label.configure(text="✕ Gửi thất bại.", text_color=C_RED)
            messagebox.showerror(
                "Thất bại kết nối Telegram",
                f"Không thể gửi tin nhắn qua Telegram Bot.\n\n"
                f"Nguyên nhân: {detail}\n\n"
                f"ℹ Hướng dẫn xử lý:\n"
                f"1. Nếu lỗi 'chat not found': Bạn cần mở ứng dụng Telegram, tìm đến tên bot của bạn và bấm 'START' (Bắt đầu chat với bot trước thì bot mới nhắn cho bạn được).\n"
                f"2. Nếu lỗi 'Unauthorized': Bot Token không đúng, hãy copy lại chính xác từ @BotFather.\n"
                f"3. Đảm bảo Chat ID là dãy số nguyên (ví dụ: 123456789)."
            )

    def update_keyword_count(self, event=None):
        text = self.editor.get("1.0", "end-1c")
        queries = unique_queries(text)
        self.kw_status_label.configure(text=f"Tổng số từ khóa trong pool: {len(queries)} từ khóa")

    def reset_default_keywords(self):
        if messagebox.askyesno("Khôi phục", f"Đặt lại kho từ khóa về mẫu mặc định ({len(unique_queries(DEFAULT_POOL))} từ khóa)?"):
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", DEFAULT_POOL)
            self.update_keyword_count()

    def load_cached_trending(self):
        cache_file = DATA / "trending_cache.json"
        if cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                queries = data.get("queries", [])
                ts = data.get("timestamp", 0)
                time_str = datetime.fromtimestamp(ts).strftime("%H:%M %d/%m") if ts else "Hôm nay"
                self.trending_box.delete("1.0", "end")
                self.trending_box.insert("1.0", "\n".join(queries))
                self.trending_status_label.configure(text=f"Đã nạp {len(queries)} tin tức xu hướng (Cập nhật: {time_str})")
                return
            except Exception:
                pass
        self.trending_status_label.configure(text="Chưa có dữ liệu cache. Bấm '↻ Cào tin mới' để tải.")

    def refresh_trending_rss(self):
        self.trending_status_label.configure(text="Đang cào tin tức từ Google Trends & RSS...", text_color=C_AMBER)
        self.root.update_idletasks()
        try:
            items = fetch_trending_queries(force_refresh=True)
            self.trending_box.delete("1.0", "end")
            self.trending_box.insert("1.0", "\n".join(items))
            self.trending_status_label.configure(text=f"Đã cào thành công {len(items)} tin tức xu hướng nóng trong ngày!", text_color=C_GREEN)
        except Exception as e:
            self.trending_status_label.configure(text=f"Lỗi cào tin: {e}", text_color=C_RED)

    # ==========================================
    # SAVE & CLEANUP
    # ==========================================
    def save_settings(
        self, show_msg: bool = False, *, confirm: bool = True, reset_schedule_start: bool = False,
    ) -> bool:
        try:
            # 1. Đọc dữ liệu mới nhất từ đĩa để không bao giờ ghi đè làm mất dữ liệu người dùng sửa tay
            disk_settings = {}
            if self.settings_file.exists():
                try:
                    disk_settings = json.loads(self.settings_file.read_text(encoding="utf-8"))
                    if not isinstance(disk_settings, dict):
                        disk_settings = {}
                except Exception:
                    disk_settings = {}

            # 2. Lấy giá trị từ UI
            ui_token = self.tg_token_entry.get().strip()
            ui_chat = self.tg_chat_entry.get().strip()

            # BẢO VỆ DỮ LIỆU: Nếu UI đang trống nhưng trên đĩa đã có token/chat_id hợp lệ,
            # TUYỆT ĐỐI KHÔNG ghi đè rỗng! Giữ lại giá trị trên đĩa và đồng bộ ngược lên UI.
            if not ui_token and disk_settings.get("telegram_bot_token"):
                ui_token = disk_settings.get("telegram_bot_token")
                self.tg_token_entry.delete(0, "end")
                self.tg_token_entry.insert(0, ui_token)

            if not ui_chat and disk_settings.get("telegram_chat_id"):
                ui_chat = str(disk_settings.get("telegram_chat_id"))
                self.tg_chat_entry.delete(0, "end")
                self.tg_chat_entry.insert(0, ui_chat)

            pc_val = int(self.pc_entry.get().strip() or "15")
            mob_val = int(self.mobile_entry.get().strip() or "10")
            jitter_val = int(self.jitter_entry.get().strip() or "300")
            serp_val = max(5, min(95, int(self.serp_entry.get().strip() or "35"))) / 100.0
            saved_schedules = read_schedules(disk_settings)
            account_schedules = {}
            now = datetime.now().isoformat(timespec="seconds")
            for name, (toggle, entry, _, _) in self.schedule_rows.items():
                enabled = bool(toggle.get())
                try:
                    times = parse_times(entry.get())
                    if enabled and not times:
                        raise ValueError("Hãy nhập ít nhất một giờ chạy.")
                except ValueError as exc:
                    raise ValueError(f"{name}: {exc}") from exc
                old = saved_schedules.get(name, {})
                unchanged = old.get("enabled") == enabled and old.get("times") == times
                enabled_from = (old.get("enabled_from") or now) if unchanged and not reset_schedule_start else now
                account_schedules[name] = {
                    "enabled": enabled,
                    "times": times,
                    "enabled_from": enabled_from if enabled else None,
                }
            if min(pc_val, mob_val, jitter_val) < 0:
                raise ValueError("Số lượt tìm kiếm và độ trễ phải từ 0 trở lên.")

            disk_settings.update({
                "selected_account": self.selected_account,
                "accounts": self.accounts,
                "desktop_count": pc_val,
                "mobile_count": mob_val,
                "jitter": jitter_val,
                "serp_click_probability": serp_val,
                "auto_daily_set": bool(self.daily_set_switch.get()),
                "enable_trending_rss": bool(self.rss_switch.get()),
                "telegram_bot_token": ui_token,
                "telegram_chat_id": ui_chat,
                "account_schedules": account_schedules,
            })

            disk_settings.pop("schedule_times", None)
            self.settings.update(disk_settings)
            DATA.mkdir(parents=True, exist_ok=True)
            atomic_write(self.settings_file, json.dumps(disk_settings, ensure_ascii=False, indent=2))
            if self.settings_file.exists():
                self.last_settings_mtime = self.settings_file.stat().st_mtime

            atomic_write(DATA / "queries.txt", self.editor.get("1.0", "end-1c"))

            if show_msg and confirm:
                messagebox.showinfo("Đã lưu", "Đã lưu toàn bộ cấu hình V2 và kho từ khóa thành công!")
            return True
        except Exception as e:
            if show_msg:
                messagebox.showerror("Lỗi lưu cấu hình", str(e))
            return False

    def on_close(self):
        self.save_settings(show_msg=False)
        if self.manual_process is not None and self.manual_process.poll() is None:
            if messagebox.askyesno("Phiên đang chạy", "Có một phiên chạy V2 đang diễn ra. Bạn có chắc muốn dừng và thoát?"):
                try:
                    self.manual_process.terminate()
                except Exception:
                    pass
            else:
                return

        if self.browser_worker is not None:
            self.browser_worker.submit("shutdown")
        else:
            self.root.destroy()


def main() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "app.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                if lock.seek(0, 2) == 0:
                    lock.write(b"0")
                    lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            print(
                "[LỖI] Ứng dụng đang chạy. Hãy mở cửa sổ hiện có hoặc đóng phiên trước rồi chạy lại.",
                file=sys.stderr,
            )
            return 1

        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")
        try:
            root = ctk.CTk()
        except TclError as exc:
            print(f"[LỖI] Không thể mở cửa sổ Tkinter ({exc}).", file=sys.stderr)
            return 1

        App(root)
        root.update_idletasks()
        print(f"[OK] Đã khởi tạo giao diện {PROJECT_NAME}.", flush=True)
        root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
