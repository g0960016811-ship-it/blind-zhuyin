"""Collapsible right-edge Windows 11 dark-glass live AI & key-learning status drawer."""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Dict, List, Optional, Tuple

from src.layout import KEY_TO_BPMF
from src.win_hook import make_window_noactivate

# Matching refined dark obsidian palette
BG_MAIN = "#12161F"
BG_CARD = "#191F2D"
BG_STRIP = "#161B26"
BG_HOVER = "#222A3B"
BG_TRACK = "#232B3D"
BG_DIVIDER = "#1F2636"
FG_TEXT = "#F1F5F9"
FG_MUTED = "#7C8BA1"
FG_ACCENT = "#34D399"
FG_WARN = "#FBBF24"
FG_AI = "#C4B5FD"
FG_BLUE = "#60A5FA"

PANEL_WIDTH = 276
STRIP_WIDTH = 18
TOTAL_EXPANDED_WIDTH = PANEL_WIDTH + STRIP_WIDTH
TAB_WIDTH = 20
TAB_HEIGHT = 52


def _short_key_label(k: str) -> str:
    if k == " ":
        return "␣(ˉ)"
    b = KEY_TO_BPMF.get(k, "")
    return f"{k}({b})" if b else k


class LearningStatusBox:
    """Right-edge collapsible arrow drawer showing real-time adaptive key-offset & AI learning."""

    def __init__(
        self,
        root: tk.Tk,
        on_open_settings: Callable[[], None],
        on_hide: Callable[[], None],
        on_position_changed: Callable[[int, int], None],
        on_topmost_changed: Callable[[bool], None],
        topmost: bool = True,
        pinned_position: Optional[List[int]] = None,
        collapsed: bool = True,
        edge_y: Optional[int] = None,
        on_collapsed_changed: Optional[Callable[[bool], None]] = None,
        on_edge_y_changed: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.root = root
        self._on_open_settings = on_open_settings
        self._on_hide = on_hide
        self._on_pos_changed = on_position_changed
        self._on_topmost_changed = on_topmost_changed
        self._on_collapsed_changed = on_collapsed_changed
        self._on_edge_y_changed = on_edge_y_changed
        self._topmost = bool(topmost)
        self._collapsed = bool(collapsed)
        self._edge_y: Optional[int] = int(edge_y) if edge_y is not None else None
        self._scale = max(1.0, min(2.5, root.winfo_fpixels("1i") / 96.0))
        self._drag_origin: Optional[Tuple[int, int]] = None  # (y_root, win_y)
        self._drag_moved = False
        self._visible = False
        self._anim_after_id: Optional[str] = None
        self._anim_step = 0

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", self._topmost)
        try:
            self.win.attributes("-alpha", 0.94)
        except Exception:
            pass
        self.win.configure(bg=BG_MAIN)
        self.win.withdraw()

        # ---- Collapsed Arrow Tab Mode ---- #
        self._tab_frame = tk.Frame(
            self.win, bg=BG_CARD, width=self._s(TAB_WIDTH), height=self._s(TAB_HEIGHT), cursor="hand2"
        )
        self._tab_frame.pack_propagate(False)

        self._lbl_tab_dot = tk.Label(
            self._tab_frame, text="●", font=("Segoe UI", 6), bg=BG_CARD, fg=FG_ACCENT, cursor="hand2"
        )
        self._lbl_tab_dot.pack(pady=(self._s(8), 0))

        self._lbl_tab_arrow = tk.Label(
            self._tab_frame,
            text="‹",
            font=("Segoe UI", 14, "bold"),
            bg=BG_CARD,
            fg=FG_TEXT,
            cursor="hand2",
        )
        self._lbl_tab_arrow.pack(expand=True)

        for w in (self._tab_frame, self._lbl_tab_dot, self._lbl_tab_arrow):
            w.bind("<Enter>", lambda _e: self._set_tab_bg(BG_HOVER))
            w.bind("<Leave>", lambda _e: self._set_tab_bg(BG_CARD))
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag_y)
            w.bind("<ButtonRelease-1>", self._end_drag_tab)

        # ---- Expanded Drawer Mode ---- #
        self._drawer_frame = tk.Frame(self.win, bg=BG_MAIN)

        # Left slim collapse arrow strip ('›')
        self._strip = tk.Frame(self._drawer_frame, bg=BG_STRIP, width=STRIP_WIDTH, cursor="hand2")
        self._strip.pack(side="left", fill="y")
        self._strip.pack_propagate(False)
        self._lbl_strip_arrow = tk.Label(
            self._strip,
            text="›",
            font=("Segoe UI", 15, "bold"),
            bg=BG_STRIP,
            fg=FG_MUTED,
            cursor="hand2",
        )
        self._lbl_strip_arrow.pack(expand=True)

        for w in (self._strip, self._lbl_strip_arrow):
            w.bind("<Enter>", lambda _e: self._set_strip_bg(BG_HOVER, FG_TEXT))
            w.bind("<Leave>", lambda _e: self._set_strip_bg(BG_STRIP, FG_MUTED))
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag_y)
            w.bind("<ButtonRelease-1>", self._end_drag_strip)

        # Subtle vertical hairline divider between arrow strip and content
        tk.Frame(self._drawer_frame, bg=BG_DIVIDER, width=1).pack(side="left", fill="y")

        # Content column
        outer = tk.Frame(self._drawer_frame, bg=BG_MAIN, width=PANEL_WIDTH)
        outer.pack(side="left", fill="both", expand=True)

        # Header bar (draggable vertically along right edge)
        hdr = tk.Frame(outer, bg=BG_CARD, padx=12, pady=7)
        hdr.pack(fill="x")

        self._lbl_dot = tk.Label(hdr, text="●", font=("Segoe UI", 8), bg=BG_CARD, fg=FG_ACCENT)
        self._lbl_dot.pack(side="left")

        self._lbl_title = tk.Label(
            hdr,
            text="  按鍵學習狀態",
            font=("Microsoft JhengHei UI", 9, "bold"),
            bg=BG_CARD,
            fg=FG_TEXT,
            anchor="w",
        )
        self._lbl_title.pack(side="left")

        btn_close = self._make_hdr_btn(hdr, "✕", FG_MUTED, lambda: self._on_hide())
        btn_close.pack(side="right")

        btn_collapse = self._make_hdr_btn(hdr, "›", FG_MUTED, self.toggle_collapse, font_size=11)
        btn_collapse.pack(side="right", padx=(0, 2))

        btn_gear = self._make_hdr_btn(hdr, "⚙", FG_MUTED, lambda: self._on_open_settings())
        btn_gear.pack(side="right", padx=(0, 2))

        self._btn_pin = self._make_hdr_btn(
            hdr, "置頂", FG_ACCENT if self._topmost else FG_MUTED, self._toggle_topmost, font_size=8
        )
        self._btn_pin.pack(side="right", padx=(0, 4))

        for w in (hdr, self._lbl_dot, self._lbl_title):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag_y)
            w.bind("<ButtonRelease-1>", self._end_drag_header)

        tk.Frame(outer, bg=BG_DIVIDER, height=1).pack(fill="x")

        # Body
        body = tk.Frame(outer, bg=BG_MAIN, padx=12, pady=10)
        body.pack(fill="both", expand=True)

        status_row = tk.Frame(body, bg=BG_MAIN)
        status_row.pack(fill="x", pady=(0, 8))
        self._lbl_kbd = tk.Label(
            status_row,
            text="偵測中...",
            font=("Microsoft JhengHei UI", 8),
            bg=BG_MAIN,
            fg=FG_MUTED,
            anchor="w",
        )
        self._lbl_kbd.pack(side="left")
        self._lbl_ai = tk.Label(
            status_row,
            text="離線學習",
            font=("Microsoft JhengHei UI", 8, "bold"),
            bg=BG_MAIN,
            fg=FG_BLUE,
            anchor="e",
        )
        self._lbl_ai.pack(side="right")

        prog_hdr = tk.Frame(body, bg=BG_MAIN)
        prog_hdr.pack(fill="x")
        self._lbl_stage = tk.Label(
            prog_hdr,
            text="剛開始認識你的手感",
            font=("Microsoft JhengHei UI", 8),
            bg=BG_MAIN,
            fg=FG_TEXT,
            anchor="w",
        )
        self._lbl_stage.pack(side="left")
        self._lbl_pct = tk.Label(
            prog_hdr,
            text="0%",
            font=("Segoe UI", 8, "bold"),
            bg=BG_MAIN,
            fg=FG_ACCENT,
            anchor="e",
        )
        self._lbl_pct.pack(side="right")

        self._prog_canvas = tk.Canvas(
            body, width=PANEL_WIDTH - 24, height=4, bg=BG_TRACK, highlightthickness=0, bd=0
        )
        self._prog_canvas.pack(fill="x", pady=(4, 10))

        kpi_row = tk.Frame(body, bg=BG_MAIN)
        kpi_row.pack(fill="x", pady=(0, 8))
        self._kpi_chars = self._make_kpi(kpi_row, "累計字數", "0", FG_TEXT)
        self._kpi_corr = self._make_kpi(kpi_row, "自動救回", "0", FG_ACCENT)
        self._kpi_pairs = self._make_kpi(kpi_row, "記住偏移", "0組", FG_WARN)

        self._lbl_drift = tk.Label(
            body,
            text="",
            font=("Microsoft JhengHei UI", 8),
            bg=BG_CARD,
            fg=FG_AI,
            padx=8,
            pady=3,
            anchor="w",
        )

        self._fb_card = tk.Frame(body, bg=BG_CARD, padx=9, pady=7)
        self._fb_card.pack(fill="x", pady=(0, 8))
        tk.Label(
            self._fb_card,
            text="即時回饋",
            font=("Microsoft JhengHei UI", 7, "bold"),
            bg=BG_CARD,
            fg=FG_MUTED,
            anchor="w",
        ).pack(fill="x")
        self._lbl_last = tk.Label(
            self._fb_card,
            text="打字送出後，這裡會即時顯示\n學習到的按鍵偏移與選字偏好。",
            font=("Microsoft JhengHei UI", 8),
            bg=BG_CARD,
            fg=FG_TEXT,
            justify="left",
            anchor="w",
            wraplength=PANEL_WIDTH - 44,
        )
        self._lbl_last.pack(fill="x", pady=(2, 0))

        tk.Label(
            body,
            text="最常按偏鍵位 TOP 5",
            font=("Microsoft JhengHei UI", 7, "bold"),
            bg=BG_MAIN,
            fg=FG_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        self._top_frame = tk.Frame(body, bg=BG_MAIN)
        self._top_frame.pack(fill="x")
        tk.Label(
            self._top_frame,
            text="打幾句或退格重打就會自動記錄",
            font=("Microsoft JhengHei UI", 8),
            bg=BG_MAIN,
            fg="#5B677C",
            anchor="w",
        ).pack(fill="x")

    def _s(self, px: float) -> int:
        return max(1, int(round(px * self._scale)))

    def _set_tab_bg(self, color: str) -> None:
        self._tab_frame.config(bg=color)
        self._lbl_tab_dot.config(bg=color)
        self._lbl_tab_arrow.config(bg=color)

    def _set_strip_bg(self, bg: str, arrow_fg: str) -> None:
        self._strip.config(bg=bg)
        self._lbl_strip_arrow.config(bg=bg, fg=arrow_fg)

    def _make_hdr_btn(
        self, parent: tk.Frame, text: str, fg: str, cmd: Callable[[], None], font_size: int = 9
    ) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            font=("Microsoft JhengHei UI", font_size),
            bg=BG_CARD,
            fg=fg,
            cursor="hand2",
            padx=5,
            pady=1,
        )
        lbl.bind("<Button-1>", lambda _e: cmd())
        lbl.bind("<Enter>", lambda _e: lbl.config(bg=BG_HOVER))
        lbl.bind("<Leave>", lambda _e: lbl.config(bg=BG_CARD))
        return lbl

    def _make_kpi(self, parent: tk.Frame, title: str, value: str, fg: str) -> tk.Label:
        cell = tk.Frame(parent, bg=BG_CARD, padx=6, pady=5)
        cell.pack(side="left", fill="both", expand=True, padx=2)
        tk.Label(
            cell, text=title, font=("Microsoft JhengHei UI", 7), bg=BG_CARD, fg=FG_MUTED
        ).pack(anchor="center")
        lbl_val = tk.Label(
            cell, text=value, font=("Segoe UI", 10, "bold"), bg=BG_CARD, fg=fg
        )
        lbl_val.pack(anchor="center")
        return lbl_val

    def _apply_window_style(self) -> None:
        self.win.update_idletasks()
        self.win.attributes("-topmost", self._topmost)
        make_window_noactivate(self.win.winfo_id(), topmost=self._topmost, rounded=True)

    def _toggle_topmost(self) -> None:
        self._topmost = not self._topmost
        self._btn_pin.config(fg=FG_ACCENT if self._topmost else FG_MUTED)
        if self._visible:
            self._apply_window_style()
        self._on_topmost_changed(self._topmost)

    def _compute_y(self, win_h: int) -> int:
        sh = self.root.winfo_screenheight()
        if self._edge_y is not None:
            return max(20, min(self._edge_y, sh - win_h - 48))
        return max(20, sh - win_h - 72)

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_origin = (event.y_root, self.win.winfo_y())
        self._drag_moved = False

    def _do_drag_y(self, event: tk.Event) -> None:
        if not self._drag_origin:
            return
        sy, wy = self._drag_origin
        dy = event.y_root - sy
        if abs(dy) >= 4:
            self._drag_moved = True
        sh = self.root.winfo_screenheight()
        wh = self.win.winfo_height()
        ny = max(20, min(wy + dy, sh - wh - 48))
        self.win.geometry(f"+{self.win.winfo_x()}+{ny}")

    def _persist_edge_y(self) -> None:
        self._edge_y = int(self.win.winfo_y())
        if self._on_edge_y_changed is not None:
            self._on_edge_y_changed(self._edge_y)

    def _end_drag_tab(self, _event: tk.Event) -> None:
        moved = self._drag_moved
        self._drag_origin = None
        if moved:
            self._persist_edge_y()
        else:
            self.toggle_collapse()

    def _end_drag_strip(self, _event: tk.Event) -> None:
        moved = self._drag_moved
        self._drag_origin = None
        if moved:
            self._persist_edge_y()
        else:
            self.toggle_collapse()

    def _end_drag_header(self, _event: tk.Event) -> None:
        moved = self._drag_moved
        self._drag_origin = None
        if moved:
            self._persist_edge_y()

    def _cancel_anim(self) -> None:
        if self._anim_after_id is not None:
            try:
                self.root.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None

    def _animate_x(self, start_x: int, target_x: int, y: int, on_done: Optional[Callable[[], None]] = None) -> None:
        self._cancel_anim()
        steps = 8
        self._anim_step = 0

        def _tick() -> None:
            self._anim_step += 1
            t = min(1.0, self._anim_step / steps)
            # Smooth ease-out cubic
            eased = 1.0 - (1.0 - t) ** 3
            cx = int(round(start_x + (target_x - start_x) * eased))
            self.win.geometry(f"+{cx}+{y}")
            if t < 1.0:
                self._anim_after_id = self.root.after(12, _tick)
            else:
                self._anim_after_id = None
                if on_done is not None:
                    on_done()

        _tick()

    def _render_collapsed_now(self) -> None:
        self._drawer_frame.pack_forget()
        self._tab_frame.pack(fill="both", expand=True)
        self.win.update_idletasks()
        sw = self.root.winfo_screenwidth()
        tw = self._s(TAB_WIDTH)
        th = self._s(TAB_HEIGHT)
        y = self._compute_y(th)
        self.win.geometry(f"{tw}x{th}+{sw - tw}+{y}")
        self._apply_window_style()

    def _render_expanded_now(self, start_from_edge: bool = False) -> None:
        self._tab_frame.pack_forget()
        self._drawer_frame.pack(fill="both", expand=True)
        self.win.update_idletasks()
        w = max(self._s(TOTAL_EXPANDED_WIDTH), self.win.winfo_reqwidth())
        h = max(self._s(230), self.win.winfo_reqheight())
        sw = self.root.winfo_screenwidth()
        y = self._compute_y(h)
        target_x = max(12, sw - w)
        if start_from_edge:
            start_x = sw - self._s(TAB_WIDTH)
            self.win.geometry(f"{w}x{h}+{start_x}+{y}")
            self._apply_window_style()
            self._animate_x(start_x, target_x, y)
        else:
            self.win.geometry(f"{w}x{h}+{target_x}+{y}")
            self._apply_window_style()

    def is_visible(self) -> bool:
        return self._visible

    def is_collapsed(self) -> bool:
        return self._collapsed

    def toggle_collapse(self) -> None:
        self._cancel_anim()
        self._collapsed = not self._collapsed
        if self._on_collapsed_changed is not None:
            self._on_collapsed_changed(self._collapsed)
        if not self._visible:
            return
        sw = self.root.winfo_screenwidth()
        if self._collapsed:
            cur_x = self.win.winfo_x()
            cur_y = self.win.winfo_y()
            self._animate_x(cur_x, sw - self._s(TAB_WIDTH), cur_y, on_done=self._render_collapsed_now)
        else:
            self._render_expanded_now(start_from_edge=True)

    def show(self) -> None:
        self._visible = True
        self.win.deiconify()
        if self._collapsed:
            self._render_collapsed_now()
        else:
            self._render_expanded_now(start_from_edge=False)

    def hide(self) -> None:
        self._cancel_anim()
        if self._visible:
            self.win.withdraw()
            self._visible = False

    def refresh(
        self,
        enabled: bool,
        keyboard_label: str,
        ai_ready: bool,
        stats: Dict[str, int],
        pair_count: int,
        top_confusions: List[Tuple[str, str, int]],
        last_event: Optional[Dict[str, object]],
        bonus_fn: Callable[[str, str], float],
        hand_drift_summary: str = "",
        ai_label: str = "",
    ) -> None:
        dot_color = FG_ACCENT if enabled else FG_MUTED
        self._lbl_dot.config(fg=dot_color)
        self._lbl_tab_dot.config(fg=dot_color)
        self._lbl_kbd.config(text=keyboard_label)
        if ai_ready:
            self._lbl_ai.config(text=ai_label or "✦ AI已啟用", fg=FG_AI)
        else:
            self._lbl_ai.config(text="離線自適應", fg=FG_BLUE)

        total_chars = int(stats.get("total_chars", 0))
        corrected = int(stats.get("auto_corrected_chars", 0))
        rate = (corrected / total_chars * 100.0) if total_chars > 0 else 0.0

        self._kpi_chars.config(text=str(total_chars))
        self._kpi_corr.config(text=f"{corrected} ({rate:.0f}%)" if total_chars > 0 else "0")
        self._kpi_pairs.config(text=f"{pair_count}組")

        pct = min(100, int(min(60.0, total_chars * 0.5) + min(40.0, pair_count * 3.5)))
        if pct < 25:
            stage = "剛開始認識你的手感"
        elif pct < 70:
            stage = "持續校正按鍵偏移中"
        else:
            stage = "已熟悉你的盲打習慣"
        self._lbl_stage.config(text=stage)
        self._lbl_pct.config(text=f"{pct}%")

        cw = PANEL_WIDTH - 24
        self._prog_canvas.delete("all")
        self._prog_canvas.create_rectangle(0, 0, cw, 4, fill=BG_TRACK, outline="")
        fill_w = max(2, int(cw * (pct / 100.0))) if pct > 0 else 0
        if fill_w > 0:
            bar_color = FG_ACCENT if pct >= 50 else FG_BLUE
            self._prog_canvas.create_rectangle(0, 0, fill_w, 4, fill=bar_color, outline="")

        if hand_drift_summary:
            self._lbl_drift.config(text=f"手勢偏移補償：{hand_drift_summary}")
            self._lbl_drift.pack(fill="x", pady=(0, 8), before=self._fb_card)
        else:
            self._lbl_drift.pack_forget()

        if last_event:
            txt = str(last_event.get("text", ""))
            diffs = last_event.get("diff_pairs") or []
            learned_ov = str(last_event.get("learned_override") or "")
            used_ai = bool(last_event.get("used_ai", False))
            ai_tag = " ✦AI" if used_ai else ""
            if learned_ov:
                self._lbl_last.config(
                    text=f"剛剛改選「{learned_ov}」{ai_tag}\n已記住，下次優先出現！",
                    fg=FG_AI,
                )
            elif diffs:
                parts = [f"{_short_key_label(pk)}→{_short_key_label(ik)}" for pk, ik in diffs[:2]]
                self._lbl_last.config(
                    text=f"剛剛「{txt}」{ai_tag}\n已強化：{', '.join(parts)}",
                    fg=FG_WARN,
                )
            else:
                self._lbl_last.config(
                    text=f"剛剛「{txt}」{ai_tag}\n精準命中，已強化詞頻。",
                    fg=FG_ACCENT,
                )
        else:
            self._lbl_last.config(
                text="打字送出後，這裡會即時顯示\n學習到的按鍵偏移與選字偏好。",
                fg=FG_TEXT,
            )

        for child in self._top_frame.winfo_children():
            child.destroy()

        if not top_confusions:
            tk.Label(
                self._top_frame,
                text="打幾句或退格重打就會自動記錄",
                font=("Microsoft JhengHei UI", 8),
                bg=BG_MAIN,
                fg="#5B677C",
                anchor="w",
            ).pack(fill="x")
        else:
            max_cnt = max(1, top_confusions[0][2])
            for pk, ik, cnt in top_confusions[:5]:
                row = tk.Frame(self._top_frame, bg=BG_MAIN, pady=1)
                row.pack(fill="x")
                bonus = bonus_fn(pk, ik)
                tk.Label(
                    row,
                    text=f"{_short_key_label(pk)} → {_short_key_label(ik)}",
                    font=("Microsoft JhengHei UI", 8),
                    bg=BG_MAIN,
                    fg=FG_TEXT,
                    width=12,
                    anchor="w",
                ).pack(side="left")

                c = tk.Canvas(row, width=64, height=4, bg=BG_TRACK, highlightthickness=0, bd=0)
                c.pack(side="left", padx=(4, 6))
                fw = max(4, int(64 * (cnt / max_cnt)))
                c.create_rectangle(0, 0, fw, 4, fill=FG_WARN, outline="")

                tk.Label(
                    row,
                    text=f"{cnt}次 -{bonus:.2f}",
                    font=("Consolas", 7),
                    bg=BG_MAIN,
                    fg=FG_ACCENT,
                    anchor="e",
                ).pack(side="right")

        # Keep expanded drawer docked cleanly flush to right edge if content height grew
        if self._visible and not self._collapsed:
            self.win.update_idletasks()
            w = max(TOTAL_EXPANDED_WIDTH, self.win.winfo_reqwidth())
            h = max(230, self.win.winfo_reqheight())
            sw = self.root.winfo_screenwidth()
            self.win.geometry(f"{w}x{h}+{max(12, sw - w)}+{self._compute_y(h)}")
