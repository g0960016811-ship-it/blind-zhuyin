"""Designer-grade DPI-aware rounded-pill Canvas floating candidate bar & slim toast."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, List, Optional, Tuple

from src.decoder import SentenceCandidate
from src.layout import KEY_TO_BPMF
from src.win_hook import get_caret_or_window_anchor, make_window_noactivate

# Refined dark obsidian IME palette
BG_MAIN = "#12161F"
BG_DIVIDER = "#1F2636"
BG_CHIP_IDLE = "#191F2D"
BG_CHIP_BORDER = "#232B3D"
BG_CHIP_HOVER = "#222A3B"
BG_CHIP_HOVER_BORDER = "#334155"
BG_CHIP_SEL = "#2563EB"
BG_CHIP_SEL_BORDER = "#4F8BFF"
BG_CHIP_AI = "#4F46E5"
BG_CHIP_AI_BORDER = "#818CF8"
BG_BADGE_WARN = "#2C2213"
BG_BADGE_WARN_BORDER = "#4D3A1A"
BG_BADGE_SEL = "#172554"
BG_BADGE_SEL_BORDER = "#2563EB"
BG_BADGE_AI = "#252046"
BG_BADGE_AI_BORDER = "#4338CA"

FG_TEXT = "#F1F5F9"
FG_BPMF = "#E2E8F0"
FG_ACCENT = "#34D399"
FG_MUTED = "#59667C"
FG_IDX_IDLE = "#7C8BA1"
FG_IDX_SEL = "#BFDBFE"
FG_WARN = "#FBBF24"
FG_SEL_TEXT = "#93C5FD"
FG_AI_TEXT = "#C4B5FD"


def draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    fill: str = "",
    outline: str = "",
    width: int = 1,
) -> int:
    """Draw a smooth rounded rectangle on a Tkinter Canvas using a smoothed polygon."""
    r = max(1.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x1 + r, y1,
        x2 - r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, fill=fill, outline=outline, width=width)


class FloatingCandidateBar:
    """Always-on-top, non-activating Win11 rounded-pill IME candidate bar."""

    def __init__(
        self,
        root: tk.Tk,
        on_select_candidate: Callable[[int], None],
        on_position_changed: Callable[[int, int], None],
        pinned_position: Optional[List[int]] = None,
        on_page_change: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.root = root
        self._on_select = on_select_candidate
        self._on_pos_changed = on_position_changed
        self._on_page_change = on_page_change
        self._pinned = list(pinned_position) if pinned_position and len(pinned_position) == 2 else None
        self._scale = max(1.0, min(2.5, root.winfo_fpixels("1i") / 96.0))
        self._visible = False
        self._toast_after_id: Optional[str] = None
        self._hover_idx: int = -1
        self._chip_boxes: List[Tuple[int, float, float, float, float]] = []
        self._header_bottom_y: float = 0.0
        self._drag_origin: Optional[Tuple[int, int, int, int]] = None
        self._drag_moved = False
        self._last_state: Optional[tuple] = None
        self._default_hint = "Tab選字 · =翻頁 · Alt+1-5"

        # Fonts (crisp native HDPI sizes)
        self._font_bpmf = tkfont.Font(family="Microsoft JhengHei UI", size=10, weight="bold")
        self._font_badge = tkfont.Font(family="Microsoft JhengHei UI", size=8, weight="bold")
        self._font_whisper = tkfont.Font(family="Microsoft JhengHei UI", size=8)
        self._font_idx = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self._font_chip = tkfont.Font(family="Microsoft JhengHei UI", size=11)
        self._font_chip_sel = tkfont.Font(family="Microsoft JhengHei UI", size=11, weight="bold")
        self._font_toast = tkfont.Font(family="Microsoft JhengHei UI", size=9)

        # Main candidate bar window
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.96)
        except Exception:
            pass
        self.win.configure(bg=BG_MAIN)
        self.win.withdraw()

        self._canvas = tk.Canvas(
            self.win, bg=BG_MAIN, highlightthickness=0, bd=0, width=self._s(340), height=self._s(84)
        )
        self._canvas.pack(fill="both", expand=True)

        self._canvas.bind("<Motion>", self._on_motion)
        self._canvas.bind("<Leave>", self._on_leave)
        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._canvas.bind("<MouseWheel>", self._on_mousewheel)

        # Slim compact toast window
        self._toast = tk.Toplevel(root)
        self._toast.overrideredirect(True)
        self._toast.attributes("-topmost", True)
        try:
            self._toast.attributes("-alpha", 0.95)
        except Exception:
            pass
        self._toast.configure(bg=BG_MAIN)
        self._toast.withdraw()
        self._toast_lbl = tk.Label(
            self._toast,
            text="",
            font=self._font_toast,
            bg=BG_MAIN,
            fg=FG_ACCENT,
            padx=self._s(12),
            pady=self._s(5),
        )
        self._toast_lbl.pack()

    def _s(self, px: float) -> int:
        return max(1, int(round(px * self._scale)))

    def _apply_noactivate(self, win: tk.Toplevel) -> None:
        win.update_idletasks()
        make_window_noactivate(win.winfo_id(), topmost=True, rounded=True)

    def set_pinned_position(self, pos: Optional[List[int]]) -> None:
        self._pinned = list(pos) if pos and len(pos) == 2 else None

    def set_hint_text(self, text: str) -> None:
        # Keep the right-aligned whisper ultra concise and refined
        self._default_hint = "Tab選字 · =翻頁 · Alt+1-5"

    def _on_mousewheel(self, event: tk.Event) -> None:
        if self._on_page_change is not None and event.delta:
            self._on_page_change(+1 if event.delta < 0 else -1)

    def _hit_chip(self, x: float, y: float) -> int:
        for idx, x1, y1, x2, y2 in self._chip_boxes:
            if x1 <= x <= x2 and y1 <= y <= y2:
                return idx
        return -1

    def _on_motion(self, event: tk.Event) -> None:
        hit = self._hit_chip(event.x, event.y)
        if hit != self._hover_idx:
            self._hover_idx = hit
            self._canvas.config(
                cursor="hand2" if hit != -1 else ("fleur" if event.y <= self._header_bottom_y else "")
            )
            if self._last_state is not None:
                self._redraw(*self._last_state)

    def _on_leave(self, _event: tk.Event) -> None:
        if self._hover_idx != -1:
            self._hover_idx = -1
            if self._last_state is not None:
                self._redraw(*self._last_state)

    def _on_press(self, event: tk.Event) -> None:
        hit = self._hit_chip(event.x, event.y)
        if hit == -2:
            self._drag_origin = None
            if self._on_page_change is not None:
                self._on_page_change(-1)
            return
        if hit == -3:
            self._drag_origin = None
            if self._on_page_change is not None:
                self._on_page_change(+1)
            return
        if hit >= 0:
            self._drag_origin = None
            self._on_select(hit)
            return
        self._drag_origin = (event.x_root, event.y_root, self.win.winfo_x(), self.win.winfo_y())
        self._drag_moved = False

    def _on_drag(self, event: tk.Event) -> None:
        if not self._drag_origin:
            return
        sx, sy, wx, wy = self._drag_origin
        dx = event.x_root - sx
        dy = event.y_root - sy
        if abs(dx) >= 3 or abs(dy) >= 3:
            self._drag_moved = True
        self.win.geometry(f"+{wx + dx}+{wy + dy}")

    def _on_release(self, _event: tk.Event) -> None:
        if self._drag_origin and self._drag_moved:
            nx, ny = self.win.winfo_x(), self.win.winfo_y()
            self._pinned = [nx, ny]
            self._on_pos_changed(nx, ny)
        self._drag_origin = None

    def _redraw(
        self,
        raw_bpmf_preview: str,
        candidates: List[SentenceCandidate],
        selected_idx: int,
        correction_hints: List[Tuple[str, str]],
        ai_status: str,
        raw_ascii_fallback: str,
        selection_mode: bool,
    ) -> Tuple[int, int]:
        c = self._canvas
        c.delete("all")
        self._chip_boxes.clear()

        pad_x = self._s(13)
        pad_y = self._s(9)
        hdr_h = self._s(24)
        div_gap = self._s(7)
        chip_h = self._s(34)
        chip_gap = self._s(7)
        chip_pad_x = self._s(12)
        badge_h = self._s(19)
        badge_pad_x = self._s(8)

        page_size = 5
        total = len(candidates)
        total_pages = max(1, (total + page_size - 1) // page_size)
        safe_sel = max(0, min(selected_idx, max(0, total - 1)))
        page = safe_sel // page_size
        page_start = page * page_size
        shown = candidates[page_start : page_start + page_size]
        if not shown and raw_ascii_fallback:
            shown = [SentenceCandidate(text=raw_ascii_fallback, score=0.0, source="offline")]

        # Measure header elements
        bpmf_text = raw_bpmf_preview or raw_ascii_fallback
        bpmf_w = self._font_bpmf.measure(bpmf_text)
        dot_w = self._s(12)
        hdr_left_w = dot_w + bpmf_w

        warn_text = ""
        warn_w = 0
        if correction_hints:
            parts = []
            for pk, ik in correction_hints[:2]:
                pb = KEY_TO_BPMF.get(pk, pk) or "ˉ"
                ib = KEY_TO_BPMF.get(ik, ik) or "ˉ"
                parts.append(f"{pb}→{ib}")
            warn_text = "修正 " + " ".join(parts)
            warn_w = self._font_badge.measure(warn_text) + badge_pad_x * 2
            hdr_left_w += self._s(8) + warn_w

        ai_text = ""
        ai_w = 0
        if ai_status:
            ai_text = "✦ AI" if "AI" in ai_status else ai_status
            ai_w = self._font_badge.measure(ai_text) + badge_pad_x * 2
            hdr_left_w += self._s(7) + ai_w

        right_text = (
            ("選字中 · 1~5送出 · =翻頁" if total_pages > 1 else "選字中 · 按 1~5 送出")
            if selection_mode
            else self._default_hint
        )
        right_w = (
            self._font_badge.measure(right_text) + badge_pad_x * 2
            if selection_mode
            else self._font_whisper.measure(right_text)
        )
        hdr_needed_w = hdr_left_w + self._s(24) + right_w

        # Measure candidate chips
        chip_widths: List[int] = []
        chips_total_w = 0
        for local_idx, cand in enumerate(shown):
            global_idx = page_start + local_idx
            idx_str = str(local_idx + 1)
            label_str = f"✦ {cand.text}" if cand.source == "ai" else cand.text
            f_txt = self._font_chip_sel if global_idx == safe_sel else self._font_chip
            cw = chip_pad_x * 2 + self._font_idx.measure(idx_str) + self._s(6) + f_txt.measure(label_str)
            cw = max(cw, self._s(48))
            chip_widths.append(cw)
            chips_total_w += cw + (chip_gap if local_idx > 0 else 0)

        # Inline compact pager measurements when multiple pages exist
        pager_btn_w = self._s(22)
        pager_txt = f"{page + 1}/{total_pages}"
        pager_txt_w = self._font_badge.measure(pager_txt) + self._s(10)
        pager_total_w = (self._s(8) + pager_btn_w + pager_txt_w + pager_btn_w) if total_pages > 1 else 0

        content_w = max(hdr_needed_w, chips_total_w + pager_total_w, self._s(280))
        total_w = pad_x * 2 + content_w
        div_y = pad_y + hdr_h + div_gap // 2
        chip_y1 = pad_y + hdr_h + div_gap
        chip_y2 = chip_y1 + chip_h
        total_h = chip_y2 + pad_y + self._s(2)
        self._header_bottom_y = div_y

        c.config(width=total_w, height=total_h)

        # ---- Draw Header ---- #
        hx = pad_x
        hdr_cy = pad_y + hdr_h / 2.0
        dot_r = self._s(3)
        c.create_oval(
            hx, hdr_cy - dot_r, hx + dot_r * 2, hdr_cy + dot_r, fill=FG_ACCENT, outline=""
        )
        hx += dot_w
        c.create_text(hx, hdr_cy, text=bpmf_text, font=self._font_bpmf, fill=FG_BPMF, anchor="w")
        hx += bpmf_w

        if warn_text:
            hx += self._s(8)
            by1 = hdr_cy - badge_h / 2.0
            draw_rounded_rect(
                c, hx, by1, hx + warn_w, by1 + badge_h, r=self._s(6),
                fill=BG_BADGE_WARN, outline=BG_BADGE_WARN_BORDER
            )
            c.create_text(
                hx + warn_w / 2.0, hdr_cy, text=warn_text, font=self._font_badge, fill=FG_WARN
            )
            hx += warn_w

        if ai_text:
            hx += self._s(7)
            by1 = hdr_cy - badge_h / 2.0
            draw_rounded_rect(
                c, hx, by1, hx + ai_w, by1 + badge_h, r=self._s(6),
                fill=BG_BADGE_AI, outline=BG_BADGE_AI_BORDER
            )
            c.create_text(
                hx + ai_w / 2.0, hdr_cy, text=ai_text, font=self._font_badge, fill=FG_AI_TEXT
            )

        # Right-aligned quiet hint or active selection pill
        rx2 = total_w - pad_x
        if selection_mode:
            rx1 = rx2 - right_w
            by1 = hdr_cy - badge_h / 2.0
            draw_rounded_rect(
                c, rx1, by1, rx2, by1 + badge_h, r=self._s(6),
                fill=BG_BADGE_SEL, outline=BG_BADGE_SEL_BORDER
            )
            c.create_text(
                (rx1 + rx2) / 2.0, hdr_cy, text=right_text, font=self._font_badge, fill=FG_SEL_TEXT
            )
        else:
            c.create_text(rx2, hdr_cy, text=right_text, font=self._font_whisper, fill=FG_MUTED, anchor="e")

        # Subtle hairline divider
        c.create_line(pad_x, div_y, total_w - pad_x, div_y, fill=BG_DIVIDER, width=1)

        # ---- Draw Rounded Candidate Chips ---- #
        cx = pad_x
        chip_cy = (chip_y1 + chip_y2) / 2.0
        for local_idx, (cand, cw) in enumerate(zip(shown, chip_widths)):
            global_idx = page_start + local_idx
            is_sel = global_idx == safe_sel
            is_hov = (global_idx == self._hover_idx) and not is_sel
            if is_sel:
                fill = BG_CHIP_AI if cand.source == "ai" else BG_CHIP_SEL
                outline = BG_CHIP_AI_BORDER if cand.source == "ai" else BG_CHIP_SEL_BORDER
                idx_fg = FG_IDX_SEL
                txt_fg = "#FFFFFF"
                f_txt = self._font_chip_sel
            elif is_hov:
                fill = BG_CHIP_HOVER
                outline = BG_CHIP_HOVER_BORDER
                idx_fg = FG_TEXT
                txt_fg = "#FFFFFF"
                f_txt = self._font_chip
            else:
                fill = BG_CHIP_IDLE
                outline = BG_CHIP_BORDER
                idx_fg = FG_IDX_IDLE
                txt_fg = FG_TEXT
                f_txt = self._font_chip

            draw_rounded_rect(c, cx, chip_y1, cx + cw, chip_y2, r=self._s(8), fill=fill, outline=outline)
            self._chip_boxes.append((global_idx, cx, chip_y1, cx + cw, chip_y2))

            idx_str = str(local_idx + 1)
            idx_w = self._font_idx.measure(idx_str)
            c.create_text(cx + chip_pad_x, chip_cy, text=idx_str, font=self._font_idx, fill=idx_fg, anchor="w")
            label_str = f"✦ {cand.text}" if cand.source == "ai" else cand.text
            c.create_text(
                cx + chip_pad_x + idx_w + self._s(6),
                chip_cy,
                text=label_str,
                font=f_txt,
                fill=txt_fg,
                anchor="w",
            )
            cx += cw + chip_gap

        # ---- Draw Compact Inline Pager (‹ 1/N ›) when multiple pages exist ---- #
        if total_pages > 1:
            px = cx + self._s(1)
            py1 = chip_y1 + self._s(4)
            py2 = chip_y2 - self._s(4)
            # Previous page button (sentinel -2)
            prev_hov = self._hover_idx == -2
            draw_rounded_rect(
                c, px, py1, px + pager_btn_w, py2, r=self._s(6),
                fill=BG_CHIP_HOVER if prev_hov else BG_CHIP_IDLE,
                outline=BG_CHIP_HOVER_BORDER if prev_hov else BG_CHIP_BORDER,
            )
            c.create_text(
                px + pager_btn_w / 2.0, chip_cy, text="‹", font=self._font_chip_sel,
                fill="#FFFFFF" if prev_hov else FG_TEXT,
            )
            self._chip_boxes.append((-2, px, py1, px + pager_btn_w, py2))
            px += pager_btn_w

            c.create_text(
                px + pager_txt_w / 2.0, chip_cy, text=pager_txt, font=self._font_badge, fill=FG_MUTED
            )
            px += pager_txt_w

            # Next page button (sentinel -3)
            next_hov = self._hover_idx == -3
            draw_rounded_rect(
                c, px, py1, px + pager_btn_w, py2, r=self._s(6),
                fill=BG_CHIP_HOVER if next_hov else BG_CHIP_IDLE,
                outline=BG_CHIP_HOVER_BORDER if next_hov else BG_CHIP_BORDER,
            )
            c.create_text(
                px + pager_btn_w / 2.0, chip_cy, text="›", font=self._font_chip_sel,
                fill="#FFFFFF" if next_hov else FG_TEXT,
            )
            self._chip_boxes.append((-3, px, py1, px + pager_btn_w, py2))

        return int(total_w), int(total_h)

    def update(
        self,
        raw_bpmf_preview: str,
        candidates: List[SentenceCandidate],
        selected_idx: int,
        correction_hints: List[Tuple[str, str]],
        ai_status: str = "",
        raw_ascii_fallback: str = "",
        selection_mode: bool = False,
    ) -> None:
        self._last_state = (
            raw_bpmf_preview,
            candidates,
            selected_idx,
            correction_hints,
            ai_status,
            raw_ascii_fallback,
            selection_mode,
        )
        bw, bh = self._redraw(*self._last_state)

        if self._pinned:
            x, y = int(self._pinned[0]), int(self._pinned[1])
        else:
            x, y = get_caret_or_window_anchor(bar_width=bw, bar_height=bh)

        self.win.geometry(f"{bw}x{bh}+{x}+{y}")
        if not self._visible:
            self.win.deiconify()
            self._visible = True
            self._apply_noactivate(self.win)
        else:
            make_window_noactivate(self.win.winfo_id(), topmost=True, rounded=True)

    def hide(self) -> None:
        if self._visible:
            self._hover_idx = -1
            self.win.withdraw()
            self._visible = False

    def show_toast(self, text: str, active: bool = True, duration_ms: int = 1600) -> None:
        if self._toast_after_id is not None:
            try:
                self.root.after_cancel(self._toast_after_id)
            except Exception:
                pass
            self._toast_after_id = None

        self._toast_lbl.config(text=text, fg=FG_ACCENT if active else FG_MUTED)
        self._toast.update_idletasks()
        tw = self._toast.winfo_reqwidth()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - tw) // 2
        y = sh - self._s(112)
        self._toast.geometry(f"+{x}+{y}")
        self._toast.deiconify()
        self._apply_noactivate(self._toast)
        self._toast_after_id = self.root.after(duration_ms, self._toast.withdraw)
