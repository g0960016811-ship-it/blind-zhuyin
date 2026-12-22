"""Settings, personal habit analytics, AI configuration, and live testing window."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import colorchooser, messagebox, ttk
from typing import Callable, Optional

from src.ai_corrector import AICorrector
from src.autostart import is_autostart_enabled, set_autostart
from src.config import AppConfig
from src.candidate_theme import PRESETS, CUSTOM_LABEL, contrast, palette, readable_on
from src.decoder import FuzzyDecoder
from src.keyboard_detect import (
    PRESET_PROFILES,
    DetectedKeyboard,
    KeyboardProfile,
    detect_and_resolve_profile,
    save_profile,
)
from src.layout import get_active_profile_summary, key_display
from src.learner import HabitLearner
from src.lexicon import Lexicon
from src.version import __version__


class SettingsWindow:
    """Tabbed dashboard for BlindZhuyin configuration and learning insights."""

    def __init__(
        self,
        root: tk.Tk,
        config: AppConfig,
        lexicon: Lexicon,
        learner: HabitLearner,
        decoder: FuzzyDecoder,
        ai_corrector: AICorrector,
        is_enabled: Callable[[], bool],
        on_toggle_enabled: Callable[[bool], None],
        on_config_saved: Callable[[], None],
        on_reset_position: Callable[[], None],
        get_active_profile: Optional[Callable[[], KeyboardProfile]] = None,
        get_detected_keyboard: Optional[Callable[[], Optional[DetectedKeyboard]]] = None,
        on_apply_keyboard_profile: Optional[Callable[[KeyboardProfile], None]] = None,
        local_ai=None,
        on_check_update: Optional[Callable[[], None]] = None,
    ) -> None:
        self.root = root
        self.config = config
        self.lexicon = lexicon
        self.learner = learner
        self.decoder = decoder
        self.ai = ai_corrector
        self.local_ai = local_ai
        self._is_enabled = is_enabled
        self._on_toggle_enabled = on_toggle_enabled
        self._on_config_saved = on_config_saved
        self._on_reset_position = on_reset_position
        self._get_active_profile = get_active_profile
        self._get_detected_keyboard = get_detected_keyboard
        self._on_apply_keyboard_profile = on_apply_keyboard_profile
        self._on_check_update = on_check_update
        self._win: Optional[tk.Toplevel] = None
        self._notebook: Optional[ttk.Notebook] = None
        self._lbl_kbd_detected: Optional[ttk.Label] = None
        self._lbl_kbd_summary: Optional[ttk.Label] = None
        self._lbl_kbd_status: Optional[ttk.Label] = None
        self._ent_kbd_model: Optional[ttk.Entry] = None
        self._var_preset: Optional[tk.StringVar] = None
        self._var_debounce: Optional[tk.StringVar] = None

    def show(self, initial_tab: int = 0, *, display: bool = True) -> None:
        if self._win is not None and self._win.winfo_exists():
            if self._notebook is not None:
                self._notebook.select(initial_tab)
            self._refresh_stats()
            if display:
                self._win.deiconify()
                self._win.lift()
                self._win.focus_set()
            return

        win = tk.Toplevel(self.root)
        win.withdraw()
        self._win = win
        try:
            win.title("BlindZhuyin 盲打注音容錯助手 — 設定與習慣分析")
            win.geometry("680x500")
            win.minsize(620, 440)
            win.configure(bg="#F8FAFC")
            win.protocol("WM_DELETE_WINDOW", win.withdraw)

            style = ttk.Style(win)
            try:
                style.theme_use("vista")
            except tk.TclError:
                pass

            nb = ttk.Notebook(win)
            nb.pack(fill="both", expand=True, padx=10, pady=10)
            self._notebook = nb
            self._build_general_tab(nb)
            self._build_keyboard_tab(nb)
            self._build_stats_tab(nb)
            self._build_ai_tab(nb)
            self._build_test_tab(nb)
            self._build_appearance_tab(nb)
            nb.select(initial_tab)
            self._refresh_stats()
            self.refresh_keyboard_info()
            if display:
                win.deiconify()
                win.lift()
                win.focus_set()
        except Exception:
            win.destroy()
            self._win = None
            self._notebook = None
            raise

    def _build_appearance_tab(self, nb: ttk.Notebook) -> None:
        frame = ttk.Frame(nb, padding=18)
        nb.add(frame, text=" 外觀配色 ")
        ttk.Label(frame, text="候選字框配色", font=("Microsoft JhengHei UI", 13, "bold")).pack(anchor="w", pady=(0, 8))
        names = {value[0]: key for key, value in PRESETS.items()}
        names[CUSTOM_LABEL] = "custom"
        key = self.config.candidate_theme if self.config.candidate_theme in PRESETS or self.config.candidate_theme == "custom" else "midnight"
        label = CUSTOM_LABEL if key == "custom" else PRESETS[key][0]
        selected = tk.StringVar(value=label)
        custom_bg = tk.StringVar(value=self.config.candidate_custom_bg)
        custom_text = tk.StringVar(value=self.config.candidate_custom_text)

        chooser = ttk.Combobox(frame, state="readonly", textvariable=selected, values=list(names), width=26)
        chooser.pack(anchor="w", pady=(0, 12))
        ttk.Label(frame, text="外觀預覽").pack(anchor="w", pady=(0, 4))
        preview = tk.Frame(frame, padx=12, pady=10)
        preview.pack(fill="x", pady=(0, 14))
        header = tk.Frame(preview)
        header.pack(fill="x", pady=(0, 7))
        dot = tk.Label(header, text="●", font=("Segoe UI", 9))
        dot.pack(side="left")
        bpmf = tk.Label(header, text="ㄕㄨ　ㄖㄨˋ", font=("Microsoft JhengHei UI", 10, "bold"))
        bpmf.pack(side="left", padx=4)
        hint = tk.Label(header, text="Tab 選字 · Alt+1–5", font=("Microsoft JhengHei UI", 9))
        hint.pack(side="right")
        chips = tk.Frame(preview)
        chips.pack(fill="x")
        words = ["1 輸入", "2 輸入的", "3 輸入到", "4 輸入法", "5 輸入地"]
        samples = [tk.Label(chips, text=word, font=("Microsoft JhengHei UI", 10), padx=8, pady=7) for word in words]
        for sample in samples:
            sample.pack(side="left", padx=(0, 5))

        custom_row = ttk.Frame(frame)
        custom_row.pack(fill="x", pady=(0, 6))
        bg_btn = tk.Button(custom_row, text="背景顏色", padx=12, relief="flat")
        bg_btn.pack(side="left", padx=(0, 8))
        text_btn = tk.Button(custom_row, text="文字顏色", padx=12, relief="flat")
        text_btn.pack(side="left")
        note = ttk.Label(frame, text="")
        note.pack(anchor="w", pady=(0, 12))

        def render(*_):
            colors = palette(names[selected.get()], custom_bg.get(), custom_text.get())
            bg, fg = colors["BG_MAIN"], colors["FG_TEXT"]
            for widget in (preview, header, chips):
                widget.configure(bg=bg)
            dot.configure(bg=bg, fg=colors["FG_ACCENT"])
            bpmf.configure(bg=bg, fg=colors["FG_BPMF"])
            hint.configure(bg=bg, fg=colors["FG_MUTED"])
            for index, sample in enumerate(samples):
                sample.configure(bg=colors["BG_CHIP_SEL"] if index == 0 else colors["BG_CHIP_IDLE"],
                                 fg=colors["FG_SELECTED"] if index == 0 else fg)
            bg_btn.configure(bg=bg, fg=readable_on(bg), activebackground=bg, activeforeground=readable_on(bg))
            text_btn.configure(bg=fg, fg=readable_on(fg), activebackground=fg, activeforeground=readable_on(fg))
            note.configure(text="背景與文字對比偏低，請依預覽調整。" if contrast(bg, fg) < 4.5 else "配色會套用到候選框及選字提示。")

        def pick(which):
            active = palette(names[selected.get()], custom_bg.get(), custom_text.get())
            _, chosen = colorchooser.askcolor(color=active["BG_MAIN"] if which == "bg" else active["FG_TEXT"], parent=self._win)
            if not chosen:
                return
            custom_bg.set(chosen if which == "bg" else active["BG_MAIN"])
            custom_text.set(chosen if which == "text" else active["FG_TEXT"])
            selected.set(CUSTOM_LABEL)
            render()

        def save():
            self.config.candidate_theme = names[selected.get()]
            self.config.candidate_custom_bg = custom_bg.get()
            self.config.candidate_custom_text = custom_text.get()
            self.config.save()
            self._on_config_saved()
            note.configure(text="配色已套用並儲存。")

        chooser.bind("<<ComboboxSelected>>", render)
        bg_btn.configure(command=lambda: pick("bg"))
        text_btn.configure(command=lambda: pick("text"))
        ttk.Button(frame, text="套用配色", command=save).pack(anchor="w")
        render()

    # ---------------- Tab 1: General Settings ---------------- #

    def _build_general_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=14)
        nb.add(f, text=" 基本設定 ")

        self._var_enabled = tk.BooleanVar(value=self._is_enabled())
        chk = ttk.Checkbutton(
            f,
            text="目前啟用盲打注音容錯（右邊 Shift 或 Ctrl + Alt + Z 切換中／英）",
            variable=self._var_enabled,
            command=lambda: self._on_toggle_enabled(self._var_enabled.get()),
        )
        chk.pack(anchor="w", pady=(0, 4))

        self._var_sync_ime = tk.BooleanVar(value=bool(self.config.sync_with_windows_ime))
        ttk.Checkbutton(
            f,
            text="跟隨 Windows 內建「中／英」自動切換（推薦：中＝盲打注音、英＝純英文，不衝突）",
            variable=self._var_sync_ime,
        ).pack(anchor="w", pady=(0, 4))

        self._var_rshift = tk.BooleanVar(value=bool(self.config.right_shift_tap))
        ttk.Checkbutton(
            f,
            text="單按右邊 Shift 鍵切換中／英（關閉上方「跟隨 Windows 中／英」時生效）",
            variable=self._var_rshift,
        ).pack(anchor="w", pady=(0, 4))

        self._var_autostart = tk.BooleanVar(value=is_autostart_enabled())
        ttk.Checkbutton(
            f,
            text="開機自動啟動 BlindZhuyin（像內建輸入法一樣常駐系統匣）",
            variable=self._var_autostart,
        ).pack(anchor="w", pady=(0, 4))

        self._var_auto_update = tk.BooleanVar(value=bool(self.config.auto_check_updates))
        ttk.Checkbutton(
            f,
            text="啟動時自動檢查更新（收到作者新版提示）",
            variable=self._var_auto_update,
        ).pack(anchor="w", pady=(0, 8))

        # Injection mode
        grp_inj = ttk.LabelFrame(f, text="文字輸出方式", padding=10)
        grp_inj.pack(fill="x", pady=6)
        self._var_inj = tk.StringVar(value=self.config.injection_mode)
        ttk.Radiobutton(
            grp_inj,
            text="Unicode 直接輸入（推薦：不覆蓋剪貼簿、相容 LINE / Chrome / Word / VS Code）",
            variable=self._var_inj,
            value="unicode",
        ).pack(anchor="w", pady=2)
        ttk.Radiobutton(
            grp_inj,
            text="剪貼簿貼上模式（備用：若少數遊戲或老舊軟體吃不到 Unicode 時改用此項）",
            variable=self._var_inj,
            value="clipboard",
        ).pack(anchor="w", pady=2)

        row_btn = ttk.Frame(f)
        row_btn.pack(fill="x", pady=8)
        ttk.Button(row_btn, text="儲存設定", command=self._save_general).pack(side="left")
        ttk.Button(row_btn, text="重設候選列位置（跟隨游標）", command=self._on_reset_position).pack(
            side="left", padx=8
        )
        if self._on_check_update is not None:
            ttk.Button(row_btn, text=f"檢查更新 (v{__version__})", command=self._on_check_update).pack(
                side="left", padx=(0, 8)
            )

        # Custom phrases
        grp_ph = ttk.LabelFrame(f, text="自訂常用詞彙（可輸入大千鍵位或注音，以空白分隔）", padding=10)
        grp_ph.pack(fill="both", expand=True, pady=(8, 0))

        add_row = ttk.Frame(grp_ph)
        add_row.pack(fill="x", pady=(0, 6))
        ttk.Label(add_row, text="詞彙:").pack(side="left")
        self._ent_phrase = ttk.Entry(add_row, width=16)
        self._ent_phrase.pack(side="left", padx=(4, 10))
        ttk.Label(add_row, text="讀音(注音或鍵位):").pack(side="left")
        self._ent_reading = ttk.Entry(add_row, width=24)
        self._ent_reading.pack(side="left", padx=(4, 10))
        ttk.Button(add_row, text="新增", command=self._add_custom_phrase).pack(side="left")

        self._tree_ph = ttk.Treeview(grp_ph, columns=("phrase", "reading"), show="headings", height=6)
        self._tree_ph.heading("phrase", text="詞彙")
        self._tree_ph.heading("reading", text="讀音")
        self._tree_ph.column("phrase", width=180)
        self._tree_ph.column("reading", width=320)
        self._tree_ph.pack(fill="both", expand=True)

        ttk.Button(grp_ph, text="刪除選取詞彙", command=self._del_custom_phrase).pack(anchor="e", pady=(6, 0))

    def _save_general(self) -> None:
        self.config.injection_mode = self._var_inj.get()
        self.config.sync_with_windows_ime = bool(self._var_sync_ime.get())
        self.config.right_shift_tap = bool(self._var_rshift.get())
        self.config.auto_check_updates = bool(self._var_auto_update.get())
        self.config.save()
        ok, msg = set_autostart(bool(self._var_autostart.get()))
        self._on_config_saved()
        if ok:
            messagebox.showinfo("已儲存", f"基本設定已儲存。\n{msg}", parent=self._win)
        else:
            messagebox.showwarning("部分儲存", f"基本設定已儲存，但開機自動啟動設定失敗：\n{msg}", parent=self._win)

    def _add_custom_phrase(self) -> None:
        ph = self._ent_phrase.get().strip()
        rk = self._ent_reading.get().strip()
        if not ph or not rk:
            messagebox.showwarning("輸入不完整", "請輸入詞彙與讀音（例如：插件 / ㄔㄚ ㄐㄧㄢˋ 或 t8 ru04）。", parent=self._win)
            return
        if self.learner.add_custom_phrase(ph, rk, self.lexicon):
            self._ent_phrase.delete(0, "end")
            self._ent_reading.delete(0, "end")
            self._refresh_stats()
        else:
            messagebox.showerror("格式錯誤", "無法解析讀音，請以空白分隔每個字的注音或大千按鍵。", parent=self._win)

    def _del_custom_phrase(self) -> None:
        sel = self._tree_ph.selection()
        if not sel:
            return
        vals = self._tree_ph.item(sel[0], "values")
        if vals:
            self.learner.delete_custom_phrase(vals[0])
            self._refresh_stats()

    # ---------------- Tab 2: Keyboard Detection & Physical Geometry ---------------- #

    def _build_keyboard_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=14)
        nb.add(f, text=" 鍵盤偵測與鍵位 ")

        grp_det = ttk.LabelFrame(f, text="外接鍵盤自動偵測", padding=10)
        grp_det.pack(fill="x", pady=(0, 8))

        self._lbl_kbd_detected = ttk.Label(
            grp_det,
            text="偵測中...",
            font=("Microsoft JhengHei UI", 10, "bold"),
            foreground="#0F172A",
        )
        self._lbl_kbd_detected.pack(anchor="w")

        self._lbl_kbd_summary = ttk.Label(
            grp_det,
            text=get_active_profile_summary(),
            foreground="#334155",
        )
        self._lbl_kbd_summary.pack(anchor="w", pady=(4, 6))

        btn_det = ttk.Frame(grp_det)
        btn_det.pack(fill="x")
        ttk.Button(btn_det, text="🔍 重新偵測鍵盤", command=lambda: self._run_kbd_detect(use_ai=False)).pack(
            side="left"
        )
        self._var_auto_det = tk.BooleanVar(value=bool(self.config.auto_detect_keyboard))
        ttk.Checkbutton(
            btn_det,
            text="啟動時自動偵測外接鍵盤",
            variable=self._var_auto_det,
            command=self._save_auto_detect_toggle,
        ).pack(side="left", padx=12)

        self._var_auto_plug = tk.BooleanVar(value=bool(self.config.auto_enable_on_external_keyboard))
        ttk.Checkbutton(
            grp_det,
            text="外接鍵盤插上時自動開啟、拔除時自動暫停（偵測到滑鼠不會誤判）",
            variable=self._var_auto_plug,
            command=self._save_auto_detect_toggle,
        ).pack(anchor="w", pady=(6, 0))

        # AI layout analysis
        grp_ai_kbd = ttk.LabelFrame(f, text="AI 偵測鍵盤尺寸與鍵位並即時更新", padding=10)
        grp_ai_kbd.pack(fill="x", pady=6)
        ttk.Label(
            grp_ai_kbd,
            text="確認或輸入你的鍵盤型號，讓 AI 自動分析鍵距、排列錯位、是否為磁軸與防連點時間：",
            foreground="#475569",
        ).pack(anchor="w", pady=(0, 6))
        r_model = ttk.Frame(grp_ai_kbd)
        r_model.pack(fill="x")
        ttk.Label(r_model, text="鍵盤型號：").pack(side="left")
        self._ent_kbd_model = ttk.Entry(r_model, width=34)
        self._ent_kbd_model.pack(side="left", padx=(4, 8), fill="x", expand=True)
        ttk.Button(
            r_model,
            text="🤖 AI 偵測鍵位並更新",
            command=lambda: self._run_kbd_detect(use_ai=True),
        ).pack(side="left")

        self._lbl_kbd_status = ttk.Label(grp_ai_kbd, text="", foreground="#2563EB", wraplength=580, justify="left")
        self._lbl_kbd_status.pack(anchor="w", pady=(6, 0))

        # Manual preset + debounce override
        grp_man = ttk.LabelFrame(f, text="快速鍵盤尺寸預設與磁軸防連點微調", padding=10)
        grp_man.pack(fill="x", pady=6)

        self._preset_map = {p.model_name: p.profile_id for p in PRESET_PROFILES.values()}
        preset_names = list(self._preset_map.keys())
        self._var_preset = tk.StringVar(value=preset_names[0])
        r_pre = ttk.Frame(grp_man)
        r_pre.pack(fill="x", pady=2)
        ttk.Label(r_pre, text="鍵盤尺寸預設：", width=14).pack(side="left")
        cb = ttk.Combobox(r_pre, textvariable=self._var_preset, values=preset_names, state="readonly", width=40)
        cb.pack(side="left", padx=(0, 8))

        r_deb = ttk.Frame(grp_man)
        r_deb.pack(fill="x", pady=(6, 4))
        ttk.Label(r_deb, text="防連點 (ms)：", width=14).pack(side="left")
        self._var_debounce = tk.StringVar(value="45")
        ttk.Spinbox(r_deb, from_=0, to=150, increment=5, textvariable=self._var_debounce, width=8).pack(side="left")
        ttk.Label(
            r_deb,
            text="（磁軸 Rapid Trigger 建議 35～55ms，一般機械軸 0ms）",
            foreground="#64748B",
        ).pack(side="left", padx=8)

        ttk.Button(grp_man, text="套用並更新鍵位", command=self._apply_manual_preset).pack(anchor="w", pady=(6, 0))

        self._lbl_kbd_notes = ttk.Label(f, text="", foreground="#475569", wraplength=600, justify="left")
        self._lbl_kbd_notes.pack(anchor="w", pady=(8, 0))

    def _save_auto_detect_toggle(self) -> None:
        self.config.auto_detect_keyboard = bool(self._var_auto_det.get())
        self.config.auto_enable_on_external_keyboard = bool(self._var_auto_plug.get())
        self.config.save()

    def refresh_keyboard_info(self) -> None:
        if self._win is None or not self._win.winfo_exists() or self._lbl_kbd_detected is None:
            return
        prof = self._get_active_profile() if self._get_active_profile else PRESET_PROFILES["ansi_standard"]
        dev = self._get_detected_keyboard() if self._get_detected_keyboard else None
        src_map = {"builtin": "內建資料庫", "ai": "AI 偵測", "manual": "手動預設"}
        src_label = src_map.get(prof.source, prof.source)
        det_text = f"目前套用：{prof.model_name}（來源：{src_label}）"
        if dev is not None:
            det_text += f"\n硬體裝置：{dev.display_name}"
        self._lbl_kbd_detected.config(text=det_text)
        if self._lbl_kbd_summary is not None:
            self._lbl_kbd_summary.config(text=get_active_profile_summary())
        if self._ent_kbd_model is not None and not self._ent_kbd_model.get().strip():
            model_hint = (
                self.config.active_keyboard_override_name
                or (dev.bus_reported_name if dev else "")
                or prof.model_name
            )
            self._ent_kbd_model.delete(0, "end")
            self._ent_kbd_model.insert(0, model_hint)
        if self._var_preset is not None and prof.model_name in self._preset_map:
            self._var_preset.set(prof.model_name)
        if self._var_debounce is not None:
            eff_deb = self.config.debounce_ms_override if self.config.debounce_ms_override is not None else prof.debounce_ms
            self._var_debounce.set(str(eff_deb))
        if hasattr(self, "_lbl_kbd_notes") and self._lbl_kbd_notes is not None:
            self._lbl_kbd_notes.config(text=f"說明：{prof.notes}" if prof.notes else "")

    def _run_kbd_detect(self, use_ai: bool) -> None:
        if self._lbl_kbd_status is None:
            return
        override = self._ent_kbd_model.get().strip() if self._ent_kbd_model else ""
        self.config.active_keyboard_override_name = override
        self.config.save()
        self._lbl_kbd_status.config(
            text="正在分析鍵盤與鍵位參數..." if use_ai else "正在掃描 USB/HID 鍵盤裝置...",
            foreground="#2563EB",
        )

        def _worker() -> None:
            if use_ai and self.config.ai_provider == "local_ai" and self.local_ai is not None:
                dev, base_prof, _det_msg = detect_and_resolve_profile(
                    self.config,
                    ai_corrector=self.ai,
                    use_ai=False,
                    override_model_name=override,
                )
                prof, msg = self.local_ai.calibrate_profile_from_habits(base_prof, self.learner)
                save_profile(prof)
            else:
                dev, prof, msg = detect_and_resolve_profile(
                    self.config,
                    ai_corrector=self.ai,
                    use_ai=use_ai,
                    override_model_name=override,
                )

            def _done() -> None:
                if self._on_apply_keyboard_profile:
                    self._on_apply_keyboard_profile(prof)
                self.config.debounce_ms_override = None
                self.config.save()
                self.refresh_keyboard_info()
                if self._lbl_kbd_status is not None:
                    self._lbl_kbd_status.config(text=msg, foreground="#059669" if "失敗" not in msg else "#DC2626")

            self.root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_manual_preset(self) -> None:
        if self._var_preset is None or self._var_debounce is None:
            return
        pid = self._preset_map.get(self._var_preset.get(), "ansi_standard")
        base = PRESET_PROFILES[pid]
        try:
            deb = max(0, min(150, int(self._var_debounce.get())))
        except ValueError:
            deb = base.debounce_ms
        prof = KeyboardProfile(
            profile_id=base.profile_id,
            model_name=base.model_name,
            vid=base.vid,
            pid=base.pid,
            form_factor=base.form_factor,
            key_pitch_mm=base.key_pitch_mm,
            row_stagger=list(base.row_stagger),
            row_pitch_y_ratio=base.row_pitch_y_ratio,
            top_row_reach_factor=base.top_row_reach_factor,
            is_hall_effect=(base.is_hall_effect or deb > 0),
            debounce_ms=deb,
            has_dedicated_arrows=base.has_dedicated_arrows,
            extra_key_neighbor_penalty=base.extra_key_neighbor_penalty,
            source="manual",
            notes=base.notes,
        ).sanitized()
        save_profile(prof)
        self.config.debounce_ms_override = deb
        self.config.active_keyboard_profile_id = prof.profile_id
        self.config.save()
        if self._on_apply_keyboard_profile:
            self._on_apply_keyboard_profile(prof)
        self.refresh_keyboard_info()
        if self._lbl_kbd_status is not None:
            self._lbl_kbd_status.config(text=f"已套用「{prof.model_name}」（防連點 {deb}ms）並立即更新鍵位！", foreground="#059669")

    # ---------------- Tab 3: Personal Habit Analytics ---------------- #

    def _build_stats_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=14)
        nb.add(f, text=" 個人習慣分析 ")

        self._lbl_summary = ttk.Label(
            f, text="累計統計載入中...", font=("Microsoft JhengHei UI", 10, "bold")
        )
        self._lbl_summary.pack(anchor="w", pady=(0, 8))

        ttk.Label(
            f,
            text="系統會自動記住你常按偏的鄰近鍵位，並降低該誤觸組合的懲罰分數，讓你越打越準：",
            foreground="#475569",
        ).pack(anchor="w", pady=(0, 6))

        self._tree_conf = ttk.Treeview(
            f, columns=("pressed", "intended", "count"), show="headings", height=12
        )
        self._tree_conf.heading("pressed", text="常誤按的鍵位")
        self._tree_conf.heading("intended", text="實際想按的鍵位")
        self._tree_conf.heading("count", text="學習次數")
        self._tree_conf.column("pressed", width=180, anchor="center")
        self._tree_conf.column("intended", width=180, anchor="center")
        self._tree_conf.column("count", width=120, anchor="center")
        self._tree_conf.pack(fill="both", expand=True)

        btn_row = ttk.Frame(f)
        btn_row.pack(fill="x", pady=(8, 0))
        ttk.Button(btn_row, text="重新整理", command=self._refresh_stats).pack(side="left")
        ttk.Button(btn_row, text="重設個人學習紀錄", command=self._reset_learning).pack(side="right")

    def _refresh_stats(self) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._var_enabled.set(self._is_enabled())
        self._var_sync_ime.set(bool(self.config.sync_with_windows_ime))
        self._var_rshift.set(bool(self.config.right_shift_tap))
        self._var_autostart.set(is_autostart_enabled())

        st = self.learner.get_summary_stats()
        total_chars = st.get("total_chars", 0)
        corrected = st.get("auto_corrected_chars", 0)
        ai_cnt = st.get("ai_corrections", 0)
        rate = (corrected / total_chars * 100.0) if total_chars > 0 else 0.0
        self._lbl_summary.config(
            text=f"累計送出：{total_chars} 字 ｜ 自動修正誤觸：{corrected} 字 ({rate:.1f}%) ｜ AI 校正：{ai_cnt} 次"
        )

        for item in self._tree_conf.get_children():
            self._tree_conf.delete(item)
        for pk, ik, cnt in self.learner.get_top_confusions(limit=30):
            self._tree_conf.insert("", "end", values=(key_display(pk), key_display(ik), cnt))

        for item in self._tree_ph.get_children():
            self._tree_ph.delete(item)
        for ph, rk, _cnt in self.learner.get_custom_phrases():
            self._tree_ph.insert("", "end", values=(ph, rk))

    def _reset_learning(self) -> None:
        if messagebox.askyesno(
            "確認重設", "確定要清除所有自動學習的按鍵偏移與統計紀錄嗎？（自訂詞彙會保留）", parent=self._win
        ):
            self.learner.reset_learning()
            if self.local_ai is not None:
                self.local_ai.reset_learning()
            self._refresh_stats()
            self._on_config_saved()

    # ---------------- Tab 3: AI Semantic Corrector ---------------- #

    def _build_ai_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=14)
        nb.add(f, text=" AI 語意校正 ")

        self._var_ai_en = tk.BooleanVar(value=self.config.ai_enabled)
        ttk.Checkbutton(
            f,
            text="啟用選配 AI 語意校正（在輸入時按 Tab 觸發，修正同音異字如「插劍→插件」）",
            variable=self._var_ai_en,
        ).pack(anchor="w", pady=(0, 6))

        self._var_ai_auto = tk.BooleanVar(value=self.config.ai_auto_on_pause)
        ttk.Checkbutton(
            f,
            text="停頓時自動觸發 AI 校正（建議搭配本機 Ollama 或高速 API）",
            variable=self._var_ai_auto,
        ).pack(anchor="w", pady=(0, 10))

        prov_row = ttk.Frame(f)
        prov_row.pack(fill="x", pady=4)
        ttk.Label(prov_row, text="AI 引擎：", width=10).pack(side="left")
        self._var_prov = tk.StringVar(value=self.config.ai_provider)
        for val, label in (
            ("local_ai", "本機自寫學習 AI（免金鑰）"),
            ("gemini", "Gemini API"),
            ("ollama", "本機 Ollama"),
            ("openai_compat", "OpenAI 相容"),
        ):
            ttk.Radiobutton(prov_row, text=label, variable=self._var_prov, value=val).pack(side="left", padx=4)

        if self.local_ai is not None:
            lst = self.local_ai.get_stats()
            self._lbl_local_ai_stats = ttk.Label(
                f,
                text=(
                    f"本機自寫 AI 狀態：內建 {lst['corpus_bigrams']:,} 雙連詞組 ｜ "
                    f"個人已學 {lst['user_bigrams']} 雙連 / {lst['context_rules']} 語境規則 ｜ "
                    f"感知器權重更新 {lst['weight_updates']} 次"
                ),
                foreground="#059669",
            )
            self._lbl_local_ai_stats.pack(anchor="w", pady=(0, 6))

        # Gemini settings
        grp_g = ttk.LabelFrame(f, text="Gemini API 設定", padding=8)
        grp_g.pack(fill="x", pady=5)
        r1 = ttk.Frame(grp_g)
        r1.pack(fill="x", pady=2)
        ttk.Label(r1, text="API Key：", width=12).pack(side="left")
        self._ent_gkey = ttk.Entry(r1, show="*", width=48)
        self._ent_gkey.insert(0, self.config.gemini_api_key)
        self._ent_gkey.pack(side="left", fill="x", expand=True)
        r2 = ttk.Frame(grp_g)
        r2.pack(fill="x", pady=2)
        ttk.Label(r2, text="模型名稱：", width=12).pack(side="left")
        self._ent_gmodel = ttk.Entry(r2, width=32)
        self._ent_gmodel.insert(0, self.config.gemini_model)
        self._ent_gmodel.pack(side="left")

        # Ollama settings
        grp_o = ttk.LabelFrame(f, text="本機 Ollama 設定", padding=8)
        grp_o.pack(fill="x", pady=5)
        ro1 = ttk.Frame(grp_o)
        ro1.pack(fill="x", pady=2)
        ttk.Label(ro1, text="API 位址：", width=12).pack(side="left")
        self._ent_ourl = ttk.Entry(ro1, width=48)
        self._ent_ourl.insert(0, self.config.ollama_url)
        self._ent_ourl.pack(side="left", fill="x", expand=True)
        ro2 = ttk.Frame(grp_o)
        ro2.pack(fill="x", pady=2)
        ttk.Label(ro2, text="模型名稱：", width=12).pack(side="left")
        self._ent_omodel = ttk.Entry(ro2, width=32)
        self._ent_omodel.insert(0, self.config.ollama_model)
        self._ent_omodel.pack(side="left")

        # OpenAI-compatible settings
        grp_x = ttk.LabelFrame(f, text="OpenAI 相容 API 設定", padding=8)
        grp_x.pack(fill="x", pady=5)
        rx1 = ttk.Frame(grp_x)
        rx1.pack(fill="x", pady=2)
        ttk.Label(rx1, text="Endpoint：", width=12).pack(side="left")
        self._ent_xurl = ttk.Entry(rx1, width=48)
        self._ent_xurl.insert(0, self.config.openai_base_url)
        self._ent_xurl.pack(side="left", fill="x", expand=True)
        rx2 = ttk.Frame(grp_x)
        rx2.pack(fill="x", pady=2)
        ttk.Label(rx2, text="API Key：", width=12).pack(side="left")
        self._ent_xkey = ttk.Entry(rx2, show="*", width=26)
        self._ent_xkey.insert(0, self.config.openai_api_key)
        self._ent_xkey.pack(side="left", padx=(0, 8))
        ttk.Label(rx2, text="模型：").pack(side="left")
        self._ent_xmodel = ttk.Entry(rx2, width=18)
        self._ent_xmodel.insert(0, self.config.openai_model)
        self._ent_xmodel.pack(side="left")

        btn_row = ttk.Frame(f)
        btn_row.pack(fill="x", pady=(8, 4))
        ttk.Button(btn_row, text="儲存 AI 設定", command=self._save_ai).pack(side="left")
        ttk.Button(btn_row, text="測試連線", command=self._test_ai).pack(side="left", padx=8)
        self._lbl_ai_test = ttk.Label(btn_row, text="", foreground="#475569")
        self._lbl_ai_test.pack(side="left", padx=6)

    def _apply_ai_fields_to_config(self) -> None:
        self.config.ai_enabled = self._var_ai_en.get()
        self.config.ai_auto_on_pause = self._var_ai_auto.get()
        self.config.ai_provider = self._var_prov.get()
        self.config.gemini_api_key = self._ent_gkey.get().strip()
        self.config.gemini_model = self._ent_gmodel.get().strip() or "gemini-2.5-flash-lite"
        self.config.ollama_url = self._ent_ourl.get().strip() or "http://localhost:11434/api/chat"
        self.config.ollama_model = self._ent_omodel.get().strip() or "qwen2.5:3b"
        self.config.openai_base_url = self._ent_xurl.get().strip()
        self.config.openai_api_key = self._ent_xkey.get().strip()
        self.config.openai_model = self._ent_xmodel.get().strip() or "gpt-4o-mini"

    def _save_ai(self) -> None:
        self._apply_ai_fields_to_config()
        self.config.save()
        self._on_config_saved()
        messagebox.showinfo("已儲存", "AI 語意校正設定已儲存。", parent=self._win)

    def _test_ai(self) -> None:
        self._apply_ai_fields_to_config()
        self._lbl_ai_test.config(text="測試連線中...", foreground="#2563EB")

        def _worker() -> None:
            ok, msg = self.ai.test_connection()
            self.root.after(
                0,
                lambda: self._lbl_ai_test.config(
                    text=msg, foreground="#059669" if ok else "#DC2626"
                ),
            )

        threading.Thread(target=_worker, daemon=True).start()

    # ---------------- Tab 4: Live Test Pad ---------------- #

    def _build_test_tab(self, nb: ttk.Notebook) -> None:
        f = ttk.Frame(nb, padding=14)
        nb.add(f, text=" 即時測試區 ")

        ttk.Label(
            f,
            text="1. 實際盲打測試：直接點下方輸入框打字即可（按右邊 Shift 或 Ctrl+Alt+Z 切換中／英）：",
            font=("Microsoft JhengHei UI", 9, "bold"),
        ).pack(anchor="w")
        txt = tk.Text(f, height=6, font=("Microsoft JhengHei UI", 12), wrap="word")
        txt.pack(fill="x", pady=(4, 12))

        ttk.Label(
            f,
            text="2. 離線解碼模擬器（輸入大千英文按鍵，用空白代表一聲，例如 t8 ru04 或刻意按偏 r8 ru94）：",
            font=("Microsoft JhengHei UI", 9, "bold"),
        ).pack(anchor="w")
        sim_row = ttk.Frame(f)
        sim_row.pack(fill="x", pady=4)
        self._ent_sim = ttk.Entry(sim_row, font=("Consolas", 11))
        self._ent_sim.pack(side="left", fill="x", expand=True)
        self._ent_sim.insert(0, "t8 ru94")
        ttk.Button(sim_row, text="解碼測試", command=self._run_sim).pack(side="left", padx=6)

        self._lbl_sim_out = ttk.Label(
            f,
            text="",
            font=("Microsoft JhengHei UI", 11),
            foreground="#0F172A",
            justify="left",
        )
        self._lbl_sim_out.pack(anchor="w", pady=8)
        self._run_sim()

    def _run_sim(self) -> None:
        raw = self._ent_sim.get()
        if not raw:
            self._lbl_sim_out.config(text="")
            return
        # Split into chunks by tone keys (' ', '3', '4', '6', '7')
        chunks = []
        buf = []
        for ch in raw.lower():
            buf.append(ch)
            if ch in (" ", "3", "4", "6", "7") and len(buf) > 1:
                chunks.append("".join(buf))
                buf = []
        active = "".join(buf)
        res = self.decoder.decode(chunks, active_buffer=active, top_n=5)
        lines = [f"注音預覽：{res.raw_bpmf_preview}"]
        for i, c in enumerate(res.candidates, 1):
            lines.append(f"  {i}. {c.text}   (score={c.score:.2f}, diffs={c.diffs})")
        self._lbl_sim_out.config(text="\n".join(lines))
