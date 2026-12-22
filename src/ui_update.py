"""Dark-themed update notification and one-click updater dialog for BlindZhuyin."""

from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable, Optional

from src.updater import (
    UpdateInfo,
    download_and_stage_update,
    launch_self_replace_and_restart,
)
from src.version import __version__

BG_DARK = "#181A20"
BG_CARD = "#242833"
FG_PRIMARY = "#F3F4F6"
FG_MUTED = "#9CA3AF"
ACCENT = "#4ADE80"
ACCENT_HOVER = "#22C55E"
BTN_SECONDARY = "#2F3545"
BTN_SECONDARY_HOVER = "#3D4457"


class UpdateDialog:
    """Modal-less notification dialog shown when a newer GitHub release is available."""

    def __init__(
        self,
        root: tk.Tk,
        info: UpdateInfo,
        on_skip_version: Callable[[str], None],
        on_request_quit: Callable[[], None],
    ) -> None:
        self.root = root
        self.info = info
        self._on_skip_version = on_skip_version
        self._on_request_quit = on_request_quit
        self._win: Optional[tk.Toplevel] = None
        self._downloading = False
        self._is_frozen = bool(getattr(sys, "frozen", False))

    def show(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            self._win.lift()
            self._win.focus_force()
            return

        win = tk.Toplevel(self.root)
        win.title(f"BlindZhuyin 更新提示 — v{self.info.version}")
        win.configure(bg=BG_DARK)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        self._win = win

        outer = tk.Frame(win, bg=BG_DARK, padx=20, pady=18)
        outer.pack(fill="both", expand=True)

        # Header
        tk.Label(
            outer,
            text=f"✦ 發現新版本 v{self.info.version}",
            font=("Microsoft JhengHei UI", 14, "bold"),
            bg=BG_DARK,
            fg=ACCENT,
        ).pack(anchor="w")
        tk.Label(
            outer,
            text=f"目前版本：v{__version__}  →  最新版本：v{self.info.version}",
            font=("Microsoft JhengHei UI", 9),
            bg=BG_DARK,
            fg=FG_MUTED,
        ).pack(anchor="w", pady=(2, 12))

        # Release notes card
        card = tk.Frame(outer, bg=BG_CARD, padx=10, pady=10, highlightthickness=1, highlightbackground="#374151")
        card.pack(fill="both", expand=True)
        tk.Label(
            card,
            text="更新內容",
            font=("Microsoft JhengHei UI", 9, "bold"),
            bg=BG_CARD,
            fg=FG_PRIMARY,
        ).pack(anchor="w", pady=(0, 6))

        txt_wrap = tk.Frame(card, bg=BG_CARD)
        txt_wrap.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(txt_wrap, orient="vertical")
        txt = tk.Text(
            txt_wrap,
            width=54,
            height=11,
            wrap="word",
            bg=BG_CARD,
            fg=FG_PRIMARY,
            font=("Microsoft JhengHei UI", 9),
            relief="flat",
            borderwidth=0,
            yscrollcommand=sb.set,
        )
        sb.config(command=txt.yview)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", self.info.notes)
        txt.config(state="disabled")

        # Progress area
        self._lbl_status = tk.Label(
            outer,
            text="你的個人學習資料與設定會完整保留，不會被覆蓋。",
            font=("Microsoft JhengHei UI", 8),
            bg=BG_DARK,
            fg=FG_MUTED,
        )
        self._lbl_status.pack(anchor="w", pady=(10, 4))
        self._progress = ttk.Progressbar(outer, orient="horizontal", mode="determinate", length=430)
        self._progress.pack(fill="x", pady=(0, 12))

        # Action buttons
        btns = tk.Frame(outer, bg=BG_DARK)
        btns.pack(fill="x")

        primary_label = "立即一鍵自動更新" if self._is_frozen and self.info.download_url else "前往下載最新版本"
        self._btn_primary = tk.Button(
            btns,
            text=primary_label,
            command=self._on_primary_click,
            bg=ACCENT,
            fg="#0B1410",
            activebackground=ACCENT_HOVER,
            activeforeground="#0B1410",
            font=("Microsoft JhengHei UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        )
        self._btn_primary.pack(side="left")

        btn_web = tk.Button(
            btns,
            text="前往下載頁",
            command=lambda: webbrowser.open(self.info.html_url),
            bg=BTN_SECONDARY,
            fg=FG_PRIMARY,
            activebackground=BTN_SECONDARY_HOVER,
            activeforeground=FG_PRIMARY,
            font=("Microsoft JhengHei UI", 9),
            relief="flat",
            padx=10,
            pady=6,
            cursor="hand2",
        )
        btn_web.pack(side="left", padx=(8, 0))

        tk.Button(
            btns,
            text="稍後提醒",
            command=self.close,
            bg=BTN_SECONDARY,
            fg=FG_PRIMARY,
            activebackground=BTN_SECONDARY_HOVER,
            activeforeground=FG_PRIMARY,
            font=("Microsoft JhengHei UI", 9),
            relief="flat",
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side="right")

        tk.Button(
            btns,
            text="略過此版本",
            command=self._skip,
            bg=BG_DARK,
            fg=FG_MUTED,
            activebackground=BTN_SECONDARY,
            activeforeground=FG_PRIMARY,
            font=("Microsoft JhengHei UI", 8),
            relief="flat",
            padx=8,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=(0, 6))

        # Center on screen
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"+{max(20, (sw - w) // 2)}+{max(20, (sh - h) // 2)}")
        win.lift()

    def _skip(self) -> None:
        self._on_skip_version(self.info.version)
        self.close()

    def close(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            self._win.destroy()
        self._win = None

    def _on_primary_click(self) -> None:
        if not self._is_frozen or not self.info.download_url:
            webbrowser.open(self.info.html_url)
            self.close()
            return
        if self._downloading:
            return
        self._downloading = True
        self._btn_primary.config(state="disabled", text="下載更新中...")
        self._lbl_status.config(text="正在從 GitHub 下載最新版本，請稍候...", fg=FG_PRIMARY)

        def _worker() -> None:
            def _progress(received: int, total: int) -> None:
                pct = int(received * 100 / total) if total > 0 else 0
                mb_r = received / (1024 * 1024)
                mb_t = total / (1024 * 1024) if total > 0 else 0.0
                if self.root and self._win and self._win.winfo_exists():
                    self.root.after(0, lambda p=pct, r=mb_r, t=mb_t: self._update_progress(p, r, t))

            ok, err, staged_exe = download_and_stage_update(self.info, on_progress=_progress)
            if self.root:
                self.root.after(0, lambda: self._on_download_done(ok, err, staged_exe))

        threading.Thread(target=_worker, name="BlindZhuyin-UpdateDL", daemon=True).start()

    def _update_progress(self, pct: int, mb_r: float, mb_t: float) -> None:
        if not self._win or not self._win.winfo_exists():
            return
        self._progress["value"] = max(0, min(100, pct))
        if mb_t > 0:
            self._lbl_status.config(text=f"下載中... {pct}% ({mb_r:.1f} / {mb_t:.1f} MB)")
        else:
            self._lbl_status.config(text=f"下載中... {mb_r:.1f} MB")

    def _on_download_done(self, ok: bool, err: str, staged_exe: Optional[Path]) -> None:
        if not ok or staged_exe is None:
            self._downloading = False
            if self._win and self._win.winfo_exists():
                self._btn_primary.config(state="normal", text="重試自動更新")
                self._lbl_status.config(text=err, fg="#FCA5A5")
                messagebox.showwarning("更新失敗", f"{err}\n\n你也可以點「前往下載頁」手動下載。", parent=self._win)
            return

        target_exe = Path(sys.executable).resolve()
        started, start_err = launch_self_replace_and_restart(staged_exe, target_exe, os.getpid())
        if not started:
            self._downloading = False
            if self._win and self._win.winfo_exists():
                self._btn_primary.config(state="normal", text="重試自動更新")
                self._lbl_status.config(text=start_err, fg="#FCA5A5")
                messagebox.showwarning("無法套用更新", start_err, parent=self._win)
            return

        if self._win and self._win.winfo_exists():
            self._lbl_status.config(text="更新已就緒，正在自動重啟 BlindZhuyin...", fg=ACCENT)

        def _exit_now() -> None:
            self.close()
            # Backstop ensures frozen exe releases file lock promptly even if Tk teardown stalls
            def _force_exit() -> None:
                import time

                time.sleep(1.8)
                os._exit(0)

            threading.Thread(target=_force_exit, daemon=True).start()
            self._on_request_quit()

        self.root.after(200, _exit_now)
