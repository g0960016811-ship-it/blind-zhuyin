"""Main BlindZhuyin application orchestrating hook, decoder, learner, AI, tray, and UI."""

from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
from typing import List, Optional, Tuple

from src.ai_corrector import AICorrector
from src.config import AppConfig
from src.decoder import DecodeResult, FuzzyDecoder, SentenceCandidate
from src.diagnostics import report_exception
from src.keyboard_detect import (
    PRESET_PROFILES,
    DetectedKeyboard,
    KeyboardProfile,
    detect_and_resolve_profile,
    detect_connected_keyboards_checked,
    get_external_keyboards,
    load_saved_profiles,
    match_builtin_profile,
)
from src.layout import (
    ALL_ZHUYIN_KEYS,
    NON_SPACE_TONE_KEYS,
    PHONETIC_KEYS,
    PUNCT_MAP_CTRL,
    PUNCT_MAP_SHIFT,
    TONE_KEYS,
    apply_keyboard_profile as apply_layout_profile,
    key_distance,
)
from src.learner import HabitLearner
from src.lexicon import Lexicon
from src.local_ai import LocalTypingAI
from src.ui_candidate import FloatingCandidateBar
from src.ui_learning_box import LearningStatusBox
from src.ui_settings import SettingsWindow
from src.ui_update import UpdateDialog
from src.updater import UpdateInfo, check_for_updates_sync
from src.version import __version__
from src.win_hook import (
    VK_A,
    VK_BACK,
    VK_DOWN,
    VK_ESCAPE,
    VK_LEFT,
    VK_NEXT,
    VK_OEM_4,
    VK_OEM_5,
    VK_OEM_6,
    VK_OEM_7,
    VK_OEM_PLUS,
    VK_PRIOR,
    VK_RETURN,
    VK_RIGHT,
    VK_SPACE,
    VK_TAB,
    VK_TO_CHAR_SHIFTED,
    VK_TO_CHAR_UNSHIFTED,
    VK_UP,
    GlobalKeyboardHook,
    KeyEvent,
    acquire_single_instance_mutex,
    enable_dpi_awareness,
    inject_text,
    query_windows_ime_is_chinese,
    release_mutex,
    show_info_box,
)
from src.win_tray import SystemTrayIcon


CANDIDATES_PER_PAGE = 5


class BlindZhuyinApp:
    """System-wide fuzzy Zhuyin assistant with real-time learning and optional AI."""

    def __init__(self, config: Optional[AppConfig] = None) -> None:
        self.config = config or AppConfig.load()
        self.lexicon = Lexicon.load()
        self.learner = HabitLearner()
        self.learner.apply_custom_phrases_to_lexicon(self.lexicon)
        self.decoder = FuzzyDecoder(self.lexicon, self.learner)
        self.local_ai = LocalTypingAI(db_path=self.learner.db_path)
        self.ai = AICorrector(self.config, local_ai=self.local_ai)

        # Composition state (accessed safely across hook check & main UI thread)
        self._state_lock = threading.Lock()
        self._enabled: bool = bool(self.config.enabled_on_startup)
        self._win_ime_is_chinese: bool = True
        self._ime_recheck_after_id: Optional[str] = None
        self._completed_chunks: List[str] = []
        self._active_buffer: str = ""
        self._raw_ascii_history: str = ""
        self._last_result: DecodeResult = DecodeResult()
        self._selected_idx: int = 0
        self._selection_mode: bool = False
        self._last_deleted_key: Optional[Tuple[str, float]] = None
        self._last_committed_char: str = ""
        self._ai_status: str = ""
        self._ai_after_id: Optional[str] = None

        self._event_queue: queue.Queue = queue.Queue()
        self._settings_requests: queue.SimpleQueue = queue.SimpleQueue()
        self._hook: Optional[GlobalKeyboardHook] = None
        self._tray: Optional[SystemTrayIcon] = None
        self._mutex_handle: Optional[int] = None

        self.root: Optional[tk.Tk] = None
        self.bar: Optional[FloatingCandidateBar] = None
        self.learning_box: Optional[LearningStatusBox] = None
        self.settings: Optional[SettingsWindow] = None
        self._update_dialog: Optional[UpdateDialog] = None
        self._update_check_in_flight: bool = False
        self._quitting = False

        # Active keyboard profile state (safe now that UI attributes are initialized to None!)
        self._active_profile: KeyboardProfile = PRESET_PROFILES["ansi_standard"]
        self._detected_keyboard: Optional[DetectedKeyboard] = None
        self._last_has_external_kbd: Optional[bool] = None
        self._last_external_vid_pid: Optional[Tuple[str, str]] = None
        self._device_change_after_id: Optional[str] = None
        self._rescan_in_flight: bool = False
        self._apply_cached_startup_profile()

    def _apply_cached_startup_profile(self) -> None:
        saved = load_saved_profiles()
        pid = self.config.active_keyboard_profile_id
        prof = saved.get(pid) or PRESET_PROFILES.get(pid)
        if prof is not None:
            self.apply_keyboard_profile(prof, persist=False)

    def get_effective_debounce_ms(self) -> int:
        if self.config.debounce_ms_override is not None:
            return max(0, int(self.config.debounce_ms_override))
        return int(getattr(self._active_profile, "debounce_ms", 0))

    def get_active_profile(self) -> KeyboardProfile:
        return self._active_profile

    def get_detected_keyboard(self) -> Optional[DetectedKeyboard]:
        return self._detected_keyboard

    def apply_keyboard_profile(self, profile: KeyboardProfile, persist: bool = True) -> None:
        """Apply keyboard physical geometry, fat-finger tolerance, debounce, and hints live."""
        self._active_profile = profile.sanitized()
        apply_layout_profile(self._active_profile)
        self.decoder.apply_profile(self._active_profile)
        if self.bar:
            if not self._active_profile.has_dedicated_arrows:
                self.bar.set_hint_text("Enter 送出 · Tab / [ ] 選字 · Alt+1~5 直選 · 點擊也可選")
            else:
                self.bar.set_hint_text("Enter 送出 · ↑↓ / Tab 選字 · Alt+1~5 直選 · Alt+A AI校正")
        if persist:
            self.config.active_keyboard_profile_id = self._active_profile.profile_id
            self.config.save()
        self._refresh_learning_box()

    def _refresh_learning_box(self) -> None:
        if not self.learning_box:
            return
        prof = self._active_profile
        short_kbd = prof.model_name.split("(")[0].strip()
        if prof.form_factor == "60%" and prof.is_hall_effect:
            short_kbd = f"{short_kbd} · 60%磁軸"
        ai_label = ""
        if self.config.is_ai_ready():
            if self.config.ai_provider == "local_ai":
                lst = self.local_ai.get_stats()
                ai_label = f"✦ 本機AI ({lst['user_bigrams']})"
            else:
                ai_label = "✦ AI已啟用"
        self.learning_box.refresh(
            enabled=self.is_effectively_active(),
            keyboard_label=short_kbd,
            ai_ready=self.config.is_ai_ready(),
            stats=self.learner.get_summary_stats(),
            pair_count=self.learner.get_learned_pair_count(),
            top_confusions=self.learner.get_top_confusions(limit=5),
            last_event=self.learner.get_last_learning_event(),
            bonus_fn=self.learner.get_confusion_bonus,
            hand_drift_summary=self.learner.get_hand_drift_summary(),
            ai_label=ai_label,
        )

    def _toggle_learning_box(self) -> None:
        if not self.learning_box:
            return
        if self.learning_box.is_visible():
            self.learning_box.hide()
            self.config.show_learning_box = False
        else:
            self._refresh_learning_box()
            self.learning_box.show()
            self.config.show_learning_box = True
        self.config.save()

    def _on_learning_box_hide(self) -> None:
        if self.learning_box:
            self.learning_box.hide()
        self.config.show_learning_box = False
        self.config.save()

    def _on_learning_box_pos(self, x: int, y: int) -> None:
        self.config.learning_box_position = [x, y]
        self.config.save()

    def _on_learning_box_topmost(self, topmost: bool) -> None:
        self.config.learning_box_topmost = bool(topmost)
        self.config.save()

    def _on_learning_box_collapsed(self, collapsed: bool) -> None:
        self.config.learning_box_collapsed = bool(collapsed)
        self.config.save()

    def _on_learning_box_edge_y(self, edge_y: int) -> None:
        self.config.learning_box_edge_y = int(edge_y)
        self.config.save()

    def _schedule_device_rescan(self) -> None:
        """Debounce rapid USB composite arrival/removal bursts from WM_DEVICECHANGE."""
        if self._quitting or not self.root:
            return
        if self._device_change_after_id is not None:
            try:
                self.root.after_cancel(self._device_change_after_id)
            except Exception:
                pass
            self._device_change_after_id = None
        self._device_change_after_id = self.root.after(
            700, lambda: self._run_background_keyboard_detect(from_hotplug=True)
        )

    def _run_background_keyboard_detect(self, from_hotplug: bool = False) -> None:
        if self._rescan_in_flight:
            return
        self._rescan_in_flight = True

        def _worker() -> None:
            try:
                scan_ok, devices = detect_connected_keyboards_checked()
                if not scan_ok:
                    return
                ext_kbds = get_external_keyboards(devices)
                has_ext = bool(ext_kbds)
                top_ext = ext_kbds[0] if has_ext else None
                ext_vp = (top_ext.vid.upper(), top_ext.pid.upper()) if top_ext else None

                prof = None
                if top_ext is not None:
                    saved = load_saved_profiles()
                    for sp in saved.values():
                        if ext_vp and sp.vid == ext_vp[0] and sp.pid == ext_vp[1] and sp.source in ("ai", "local_ai", "manual"):
                            prof = sp
                            break
                    if prof is None:
                        prof = match_builtin_profile(top_ext, self.config.active_keyboard_override_name)
                    if prof is None:
                        _, prof, _ = detect_and_resolve_profile(
                            self.config,
                            ai_corrector=self.ai,
                            use_ai=False,
                            override_model_name=self.config.active_keyboard_override_name,
                        )
            finally:
                self._rescan_in_flight = False

            def _apply_ui() -> None:
                prev_has = self._last_has_external_kbd
                prev_vp = self._last_external_vid_pid
                self._last_has_external_kbd = has_ext
                self._last_external_vid_pid = ext_vp

                auto_toggle = bool(self.config.auto_enable_on_external_keyboard)

                if not from_hotplug:
                    # Startup scan
                    self._detected_keyboard = top_ext
                    if has_ext and prof is not None:
                        self.apply_keyboard_profile(prof, persist=True)
                        if auto_toggle and not self.is_enabled():
                            self._set_enabled_silent(True)
                        if self.config.sync_with_windows_ime:
                            self._sync_windows_ime_state()
                        short = prof.model_name.split("(")[0].strip()
                        if self.bar:
                            self.bar.show_toast(
                                f"● 已偵測外接鍵盤：{short} · 盲打注音已開啟",
                                active=self.is_effectively_active(),
                                duration_ms=2600,
                            )
                    elif not has_ext and auto_toggle:
                        self._set_enabled_silent(False)
                        if self.bar:
                            self.bar.show_toast(
                                "● 未偵測到外接鍵盤 · 插入時將自動開啟",
                                active=False,
                                duration_ms=2600,
                            )
                    if self.settings:
                        self.settings.refresh_keyboard_info()
                    return

                # Hotplug scan: only react on genuine connect/disconnect or model change
                if has_ext == prev_has and ext_vp == prev_vp:
                    return
                self._detected_keyboard = top_ext
                if has_ext and prof is not None:
                    self.apply_keyboard_profile(prof, persist=True)
                    if auto_toggle:
                        self._set_enabled_silent(True)
                    if self.config.sync_with_windows_ime:
                        self._sync_windows_ime_state()
                    short = prof.model_name.split("(")[0].strip()
                    if self.bar:
                        self.bar.show_toast(
                            f"● 已插上外接鍵盤：{short} · 盲打注音已自動開啟",
                            active=self.is_effectively_active(),
                            duration_ms=2600,
                        )
                elif not has_ext and auto_toggle:
                    self._set_enabled_silent(False)
                    if self.bar:
                        self.bar.show_toast(
                            "● 外接鍵盤已拔除 · 盲打注音已自動暫停",
                            active=False,
                            duration_ms=2600,
                        )
                if self.settings:
                    self.settings.refresh_keyboard_info()

            if self.root and not self._quitting:
                self.root.after(0, _apply_ui)

        threading.Thread(target=_worker, name="BlindZhuyin-KbdDetect", daemon=True).start()

    def _set_enabled_silent(self, new_state: bool) -> None:
        with self._state_lock:
            self._enabled = bool(new_state)
        if not new_state:
            self._clear_composition()
        if self._tray:
            self._tray.update_state(self.is_effectively_active())
        self._refresh_learning_box()

    def is_enabled(self) -> bool:
        with self._state_lock:
            return self._enabled

    def is_effectively_active(self) -> bool:
        """True when BlindZhuyin is enabled AND (if synced) Windows IME is in 中 mode."""
        with self._state_lock:
            if not self._enabled:
                return False
            if self.config.sync_with_windows_ime:
                return self._win_ime_is_chinese
            return True

    def _schedule_ime_recheck(self, delay_ms: int = 35) -> None:
        if not self.root or self._quitting:
            return
        if self._ime_recheck_after_id is not None:
            try:
                self.root.after_cancel(self._ime_recheck_after_id)
            except Exception:
                pass
            self._ime_recheck_after_id = None
        self._ime_recheck_after_id = self.root.after(delay_ms, self._sync_windows_ime_state)

    def _sync_windows_ime_state(self) -> None:
        self._ime_recheck_after_id = None
        if not self.config.sync_with_windows_ime:
            return
        new_zh = query_windows_ime_is_chinese()
        if new_zh is None:
            return
        with self._state_lock:
            old_zh = self._win_ime_is_chinese
            self._win_ime_is_chinese = new_zh
            composing = bool(self._completed_chunks or self._active_buffer)
        if new_zh != old_zh:
            if not new_zh and composing:
                # Switched to English mid-composition: clear partial buffer so English isn't polluted
                self._clear_composition()
            if self._tray:
                self._tray.update_state(self.is_effectively_active())
            self._refresh_learning_box()

    def _poll_windows_ime_state(self) -> None:
        if self._quitting or not self.root:
            return
        if self.is_enabled() and self.config.sync_with_windows_ime:
            self._sync_windows_ime_state()
        self.root.after(250, self._poll_windows_ime_state)

    def is_composing(self) -> bool:
        with self._state_lock:
            return bool(self._completed_chunks or self._active_buffer)

    def should_intercept(self, evt: KeyEvent) -> bool:
        """Fast hook predicate (<1ms). Decides whether to swallow a keystroke."""
        with self._state_lock:
            enabled = self._enabled
            win_zh = self._win_ime_is_chinese
            composing = bool(self._completed_chunks or self._active_buffer)
            sel_mode = self._selection_mode

        if not enabled:
            return False

        # When synced with Windows IME and Windows is in 英 / ENG mode, pass 100% of keys through!
        if self.config.sync_with_windows_ime and not win_zh and not composing:
            return False

        # Alt shortcuts: only intercept Alt+1..5 (direct pick) and Alt+A (AI refine) while composing!
        if evt.alt:
            if composing and not evt.ctrl and evt.vk in (0x31, 0x32, 0x33, 0x34, 0x35, VK_A):
                return True
            return False

        # Ctrl shortcuts: pass through unless composing fullwidth punctuation Ctrl+, / Ctrl+.
        if evt.ctrl:
            if composing:
                ch = VK_TO_CHAR_UNSHIFTED.get(evt.vk)
                if ch and ch in PUNCT_MAP_CTRL:
                    return True
            return False

        # When composing, intercept navigation/commit/cancel/punctuation keys
        if composing:
            if evt.vk in (
                VK_RETURN,
                VK_BACK,
                VK_ESCAPE,
                VK_TAB,
                VK_UP,
                VK_DOWN,
                VK_LEFT,
                VK_RIGHT,
                VK_SPACE,
                VK_OEM_4,
                VK_OEM_6,
                VK_OEM_PLUS,
                VK_PRIOR,
                VK_NEXT,
            ):
                return True
            if not evt.shift and evt.vk in (VK_OEM_5, VK_OEM_7):
                return True
            if sel_mode and not evt.shift and evt.vk in (0x31, 0x32, 0x33, 0x34, 0x35):
                return True
            if evt.shift:
                sch = VK_TO_CHAR_SHIFTED.get(evt.vk)
                if sch and sch in PUNCT_MAP_SHIFT:
                    return True
                return False
            ch = VK_TO_CHAR_UNSHIFTED.get(evt.vk)
            if ch and ch in ALL_ZHUYIN_KEYS:
                return True
            return False

        # When NOT composing, intercept only phonetic keys
        if evt.shift:
            return False
        ch = VK_TO_CHAR_UNSHIFTED.get(evt.vk)
        if ch and ch in PHONETIC_KEYS:
            return True
        return False

    def _clear_composition(self) -> None:
        self.ai.cancel_pending()
        self._cancel_ai_timer()
        with self._state_lock:
            self._completed_chunks.clear()
            self._active_buffer = ""
            self._raw_ascii_history = ""
            self._last_result = DecodeResult()
            self._selected_idx = 0
            self._selection_mode = False
            self._ai_status = ""
        if self.bar:
            self.bar.hide()

    def _cancel_ai_timer(self) -> None:
        if self.root and self._ai_after_id is not None:
            try:
                self.root.after_cancel(self._ai_after_id)
            except Exception:
                pass
            self._ai_after_id = None

    def _schedule_ai_if_enabled(self) -> None:
        self._cancel_ai_timer()
        if not self.root or not self.config.ai_auto_on_pause or not self.config.is_ai_ready():
            return
        if not self.is_composing():
            return
        self._ai_after_id = self.root.after(max(300, self.config.ai_pause_ms), self._trigger_ai)

    def _trigger_ai(self) -> None:
        if not self.config.is_ai_ready():
            return
        res = self._last_result
        if not res.candidates:
            return

        if self.config.ai_provider == "local_ai":
            with self._state_lock:
                comp = list(self._completed_chunks)
                act = self._active_buffer
            baseline = res.candidates[0].text

            def _on_local_ok(best: str, improved: bool, _note: str) -> None:
                if self.root and improved:
                    self.root.after(0, lambda: self._apply_ai_result(best, label="✦ 本機AI已優化"))

            self.ai.refine_local_async(
                comp,
                act,
                self.decoder,
                self.learner,
                self._last_committed_char,
                baseline,
                on_result=_on_local_ok,
            )
            return

        top_texts = [c.text for c in res.candidates[:3]]
        raw_keys = res.raw_keys_joined
        raw_bpmf = res.raw_bpmf_preview
        self._ai_status = "✨ AI思考中..."
        self._refresh_bar()

        def _on_ok(text: str) -> None:
            if self.root:
                self.root.after(0, lambda: self._apply_ai_result(text))

        def _on_err(err: str) -> None:
            if self.root:
                self.root.after(0, lambda: self._apply_ai_error(err))

        self.ai.correct_async(raw_keys, raw_bpmf, top_texts, on_result=_on_ok, on_error=_on_err)

    def _apply_ai_result(self, text: str, label: str = "✨ AI已校正") -> None:
        if not self.is_composing():
            return
        text = text.strip()
        if not text:
            self._ai_status = ""
            self._refresh_bar()
            return
        cands = list(self._last_result.candidates)
        if cands and cands[0].text == text:
            cands[0] = SentenceCandidate(
                text=text,
                score=cands[0].score + 1.0,
                syllable_ids=cands[0].syllable_ids,
                raw_chunks=cands[0].raw_chunks,
                diffs=cands[0].diffs,
                source="ai",
            )
        else:
            existing_rest = [c for c in cands if c.text != text]
            ai_cand = SentenceCandidate(text=text, score=999.0, source="ai")
            cands = [ai_cand] + existing_rest[:79]
        self._last_result.candidates = cands
        self._selected_idx = 0
        self._ai_status = label
        self._refresh_bar()

    def _apply_ai_error(self, _err: str) -> None:
        if not self.is_composing():
            return
        self._ai_status = "AI離線"
        self._refresh_bar()

    def _redecode(self) -> None:
        with self._state_lock:
            comp = list(self._completed_chunks)
            act = self._active_buffer
        if not comp and not act:
            self._clear_composition()
            return
        self.ai.cancel_pending()
        res = self.decoder.decode(comp, active_buffer=act, top_n=80)
        if (
            self.config.ai_enabled
            and self.config.ai_provider == "local_ai"
            and len(res.candidates) >= 2
        ):
            raw_c = comp + ([act] if act else [])
            head = self.local_ai.rerank_candidates(
                res.candidates[:12], raw_c, prev_char=self._last_committed_char, learner=self.learner
            )
            res.candidates = head + res.candidates[12:]
        self._last_result = res
        self._selected_idx = 0
        self._selection_mode = False
        self._ai_status = ""
        self._refresh_bar()
        self._schedule_ai_if_enabled()

    def _refresh_bar(self) -> None:
        if not self.bar:
            return
        res = self._last_result
        self.bar.update(
            raw_bpmf_preview=res.raw_bpmf_preview,
            candidates=res.candidates,
            selected_idx=self._selected_idx,
            correction_hints=res.correction_hints,
            ai_status=self._ai_status,
            raw_ascii_fallback=self._raw_ascii_history,
            selection_mode=self._selection_mode,
        )

    def _commit_candidate(self, idx: Optional[int] = None, suffix: str = "") -> None:
        cands = self._last_result.candidates
        use_idx = self._selected_idx if idx is None else idx
        raw_chunks = list(self._completed_chunks) + ([self._active_buffer] if self._active_buffer else [])
        raw_ascii = self._raw_ascii_history

        chosen_text = ""
        chosen_cand: Optional[SentenceCandidate] = None
        top1_cand: Optional[SentenceCandidate] = cands[0] if cands else None
        prev_ch = self._last_committed_char
        if cands and 0 <= use_idx < len(cands):
            chosen_cand = cands[use_idx]
            chosen_text = chosen_cand.text
        elif raw_ascii:
            chosen_text = raw_ascii

        self._clear_composition()

        full_out = chosen_text + suffix
        if full_out:
            inject_text(full_out, mode=self.config.injection_mode)

        if chosen_cand is not None:
            aligned_keys: Optional[List[str]] = None
            if chosen_cand.syllable_ids:
                aligned_keys = [self.lexicon.syllables[sid].keys for sid in chosen_cand.syllable_ids]
            record_chunks = list(chosen_cand.raw_chunks) if chosen_cand.raw_chunks else raw_chunks
            self.learner.record_commit(
                record_chunks,
                chosen_cand.text,
                self.lexicon,
                aligned_syllable_keys=aligned_keys,
                was_non_top_choice=(use_idx > 0),
                rejected_top_text=(top1_cand.text if (top1_cand and use_idx > 0) else ""),
            )
            self.local_ai.learn_from_commit(
                chosen_cand,
                top1_cand,
                record_chunks,
                prev_char=prev_ch,
                learner=self.learner,
            )
            if chosen_cand.source == "ai":
                self.learner.record_ai_correction()
            if chosen_text:
                self._last_committed_char = chosen_text[-1]
            self._refresh_learning_box()
        elif full_out:
            self._last_committed_char = full_out[-1]

    def _commit_raw_ascii(self) -> None:
        txt = self._raw_ascii_history
        self._clear_composition()
        if txt:
            inject_text(txt, mode=self.config.injection_mode)

    def _toggle_enabled(self, force_state: Optional[bool] = None) -> None:
        with self._state_lock:
            new_state = (not self._enabled) if force_state is None else bool(force_state)
            self._enabled = new_state
        if not new_state:
            self._clear_composition()
        if self._tray:
            self._tray.update_state(self.is_effectively_active())
        self._refresh_learning_box()
        if self.bar:
            msg = "● 盲打注音：中文模式" if new_state else "● 盲打注音：英文模式"
            self.bar.show_toast(msg, active=new_state)

    def _check_retype_slip(self, new_key: str) -> None:
        """Learn directly from Backspace -> immediate physical-neighbor retype corrections."""
        if not self._last_deleted_key:
            return
        del_key, del_t = self._last_deleted_key
        self._last_deleted_key = None
        if (time.monotonic() - del_t) > 2.0 or del_key == new_key:
            return
        both_phonetic = del_key in PHONETIC_KEYS and new_key in PHONETIC_KEYS
        both_tone = del_key in NON_SPACE_TONE_KEYS and new_key in NON_SPACE_TONE_KEYS
        if (both_phonetic or both_tone) and 0.0 < key_distance(del_key, new_key) <= 1.6:
            self.learner.record_key_slip(del_key, new_key)
            self._refresh_learning_box()

    def _turn_candidate_page(self, delta: int) -> None:
        cands = self._last_result.candidates
        total = len(cands)
        if total <= 0:
            return
        total_pages = (total + CANDIDATES_PER_PAGE - 1) // CANDIDATES_PER_PAGE
        if total_pages <= 1:
            step = 1 if delta > 0 else -1
            self._selected_idx = (self._selected_idx + step) % total
        else:
            cur_page = self._selected_idx // CANDIDATES_PER_PAGE
            new_page = (cur_page + delta) % total_pages
            self._selected_idx = new_page * CANDIDATES_PER_PAGE
        self._selection_mode = True
        self._refresh_bar()

    def _handle_key_event(self, evt: KeyEvent) -> None:
        if evt.is_ime_recheck:
            self._schedule_ime_recheck(35)
            if not evt.is_toggle:
                return
        if evt.is_toggle:
            self._toggle_enabled()
            return

        # Alt+1..5 direct candidate pick (on CURRENT page) / Alt+A AI semantic refinement while composing
        if evt.alt and self.is_composing():
            if evt.vk in (0x31, 0x32, 0x33, 0x34, 0x35):
                page_start = (self._selected_idx // CANDIDATES_PER_PAGE) * CANDIDATES_PER_PAGE
                idx = page_start + (evt.vk - 0x31)
                if idx < len(self._last_result.candidates):
                    self._commit_candidate(idx)
                return
            if evt.vk == VK_A and self.config.is_ai_ready():
                self._trigger_ai()
                return
            return

        # Ctrl fullwidth punctuation while composing
        if evt.ctrl and self.is_composing():
            ch = VK_TO_CHAR_UNSHIFTED.get(evt.vk)
            if ch and ch in PUNCT_MAP_CTRL:
                self._commit_candidate(suffix=PUNCT_MAP_CTRL[ch])
            return

        # Shift+Enter -> raw ASCII escape hatch
        if evt.vk == VK_RETURN:
            if evt.shift:
                self._commit_raw_ascii()
            else:
                self._commit_candidate()
            return

        if evt.vk == VK_ESCAPE:
            self._clear_composition()
            return

        if evt.vk == VK_BACK:
            with self._state_lock:
                if self._selection_mode:
                    self._selection_mode = False
                    exited_sel = True
                else:
                    exited_sel = False
                    if self._active_buffer:
                        deleted = self._active_buffer[-1]
                        self._last_deleted_key = (deleted, time.monotonic())
                        self._active_buffer = self._active_buffer[:-1]
                        if self._raw_ascii_history:
                            self._raw_ascii_history = self._raw_ascii_history[:-1]
                    elif self._completed_chunks:
                        last = self._completed_chunks.pop()
                        # Reopen the last completed chunk (strip trailing tone marker to edit easily)
                        self._active_buffer = last[:-1] if last else ""
                        if self._raw_ascii_history:
                            self._raw_ascii_history = self._raw_ascii_history[:-1]
            if exited_sel:
                self._refresh_bar()
            else:
                self._redecode()
            return

        # Whole-page candidate flip (60% arrow-less friendly: = / ' / PageDown next, \ / PageUp prev)
        if not evt.shift and evt.vk in (VK_OEM_PLUS, VK_OEM_7, VK_NEXT):
            self._turn_candidate_page(+1)
            return

        if not evt.shift and evt.vk in (VK_OEM_5, VK_PRIOR):
            self._turn_candidate_page(-1)
            return

        # Item-by-item cycling across ALL pages: Down/Right/]/Tab forward, Up/Left/[/Shift+Tab backward
        if evt.vk in (VK_DOWN, VK_RIGHT, VK_OEM_6) or (evt.vk == VK_TAB and not evt.shift):
            if self._last_result.candidates:
                n = len(self._last_result.candidates)
                self._selection_mode = True
                self._selected_idx = (self._selected_idx + 1) % n
                self._refresh_bar()
            return

        if evt.vk in (VK_UP, VK_LEFT, VK_OEM_4) or (evt.vk == VK_TAB and evt.shift):
            if self._last_result.candidates:
                n = len(self._last_result.candidates)
                self._selection_mode = True
                self._selected_idx = (self._selected_idx - 1) % n
                self._refresh_bar()
            return

        # In selection mode, 1..5 immediately commit candidate #1..#5 on the CURRENT page!
        if self._selection_mode and not evt.shift and evt.vk in (0x31, 0x32, 0x33, 0x34, 0x35):
            page_start = (self._selected_idx // CANDIDATES_PER_PAGE) * CANDIDATES_PER_PAGE
            idx = page_start + (evt.vk - 0x31)
            if idx < len(self._last_result.candidates):
                self._commit_candidate(idx)
            return

        if evt.shift:
            sch = VK_TO_CHAR_SHIFTED.get(evt.vk)
            if sch and sch in PUNCT_MAP_SHIFT and self.is_composing():
                self._commit_candidate(suffix=PUNCT_MAP_SHIFT[sch])
            return

        ch = VK_TO_CHAR_UNSHIFTED.get(evt.vk)
        if not ch:
            return

        if ch == " ":
            if self._selection_mode:
                self._commit_candidate()
                return
            commit_now = False
            with self._state_lock:
                if self._active_buffer:
                    self._completed_chunks.append(self._active_buffer + " ")
                    self._active_buffer = ""
                    self._raw_ascii_history += " "
                else:
                    commit_now = True
            if commit_now:
                self._commit_candidate()
                return
            self._redecode()
            return

        if ch in NON_SPACE_TONE_KEYS:
            self._check_retype_slip(ch)
            with self._state_lock:
                self._selection_mode = False
                self._raw_ascii_history += ch
                if self._active_buffer:
                    self._completed_chunks.append(self._active_buffer + ch)
                    self._active_buffer = ""
                else:
                    self._active_buffer = ch
            self._redecode()
            return

        if ch in PHONETIC_KEYS:
            self._check_retype_slip(ch)
            with self._state_lock:
                self._selection_mode = False
                self._active_buffer += ch
                self._raw_ascii_history += ch
            self._redecode()

    def _poll_events(self) -> None:
        if self._quitting or not self.root:
            return
        had_event = False
        try:
            while True:
                evt = self._event_queue.get_nowait()
                self._handle_key_event(evt)
                had_event = True
        except queue.Empty:
            pass
        # The tray callback runs on a native Windows thread. Open Tk windows only here.
        requested_tab = None
        try:
            while True:
                requested_tab = self._settings_requests.get_nowait()
        except queue.Empty:
            pass
        if requested_tab is not None:
            self._show_settings(requested_tab)
        # Adaptive polling: ultra-responsive when typing, near-zero CPU when idle/paused
        if had_event or self.is_composing():
            interval_ms = 8
        elif self.is_enabled():
            interval_ms = 45
        else:
            interval_ms = 120
        self.root.after(interval_ms, self._poll_events)

    def _on_position_changed(self, x: int, y: int) -> None:
        self.config.pinned_position = [x, y]
        self.config.save()

    def _on_reset_position(self) -> None:
        self.config.pinned_position = None
        self.config.save()
        if self.bar:
            self.bar.set_pinned_position(None)
            self.bar.show_toast("候選列已重設為跟隨游標", active=True)

    def _on_config_saved(self) -> None:
        self.ai.config = self.config
        if self.bar:
            self.bar.set_theme(self.config.candidate_theme, self.config.candidate_custom_bg, self.config.candidate_custom_text)
        self._refresh_learning_box()

    def _open_settings_threadsafe(self, tab: int = 0) -> None:
        if self.root and not self._quitting:
            self._settings_requests.put(tab)

    def _show_settings(self, tab: int = 0) -> None:
        if not self.settings or not self.root or self._quitting:
            return
        try:
            self._clear_composition()
            self.settings.show(tab)
        except Exception:
            report_exception(*sys.exc_info())
            from tkinter import messagebox
            messagebox.showwarning("設定無法開啟", "盲打注音會繼續執行。請重試設定，若仍失敗可回報本機 diagnostics.log。", parent=self.root)

    def _show_first_run_welcome(self) -> None:
        if self._quitting or not self.root or self.config.first_run_guide_shown:
            return
        self.config.first_run_guide_shown = True
        self.config.save()
        if self.bar:
            self.bar.show_toast(
                "● BlindZhuyin 已啟動！維持微軟注音「中」直接打字即可",
                active=self.is_effectively_active(),
                duration_ms=3500,
            )
        from tkinter import messagebox

        messagebox.showinfo(
            "BlindZhuyin 已啟動 — 快速上手",
            "BlindZhuyin 已經在背景啟動囉！\n\n"
            "【重要】它不是獨立輸入法，不用按 Win + 空白鍵 找新選項！\n\n"
            "1. 維持在 Windows 原本的「微軟注音（中）」直接打字，就會自動出現容錯候選列。\n"
            "2. 切換到「中」時：右下角圖示與螢幕右側小箭頭 ‹ 會亮綠燈。\n"
            "3. 切換到「英」時：燈號轉灰，100% 放行正常打英文。\n"
            "4. 若右下角沒看到圖示，請點工作列右邊的「^」展開箭頭；按右鍵可開啟「設定與習慣分析」或「即時測試區」。\n"
            "5. 若你是用筆電內建鍵盤，現在也能直接使用；如需「拔掉外接鍵盤就自動暫停」，可到設定的「鍵盤偵測與鍵位」勾選。",
            parent=self.root,
        )

    def _quit_threadsafe(self) -> None:
        if self.root:
            self.root.after(0, self.shutdown)

    def _on_skip_update_version(self, version: str) -> None:
        self.config.skipped_update_version = version
        self.config.save()

    def _show_update_dialog(self, info: UpdateInfo) -> None:
        if not self.root or self._quitting:
            return
        if self._update_dialog is not None:
            self._update_dialog.close()
        self._update_dialog = UpdateDialog(
            root=self.root,
            info=info,
            on_skip_version=self._on_skip_update_version,
            on_request_quit=self.shutdown,
        )
        self._update_dialog.show()

    def _check_updates_async(self, manual: bool = False) -> None:
        if self._update_check_in_flight or self._quitting:
            return
        self._update_check_in_flight = True

        def _worker() -> None:
            try:
                info, err = check_for_updates_sync(current_version=__version__)
            finally:
                self._update_check_in_flight = False

            def _apply() -> None:
                if self._quitting or not self.root:
                    return
                if err:
                    if manual:
                        from tkinter import messagebox

                        messagebox.showwarning("無法檢查更新", f"連線至 GitHub 失敗：\n{err}", parent=self.root)
                    return
                if info is None:
                    if manual:
                        from tkinter import messagebox

                        messagebox.showinfo("已是最新版本", f"BlindZhuyin 目前已是最新版本（v{__version__}）！", parent=self.root)
                    return
                if not manual and info.version == self.config.skipped_update_version:
                    return
                self._show_update_dialog(info)

            if self.root and not self._quitting:
                self.root.after(0, _apply)

        threading.Thread(target=_worker, name="BlindZhuyin-UpdateCheck", daemon=True).start()

    def shutdown(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.ai.cancel_pending()
        if self._hook:
            self._hook.stop()
        if self._tray:
            self._tray.stop()
        self.learner.close()
        self.local_ai.close()
        release_mutex(self._mutex_handle)
        self._mutex_handle = None
        if self.root:
            self.root.quit()
            self.root.destroy()

    def run(self, open_settings_on_start: bool = False) -> None:
        handle, is_first = acquire_single_instance_mutex()
        if not is_first:
            show_info_box(
                "BlindZhuyin 盲打注音",
                "BlindZhuyin 已在右下角系統匣執行中！\n按右邊 Shift 或 Ctrl+Alt+Z 可快速切換中／英模式。",
            )
            return
        self._mutex_handle = handle

        enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.report_callback_exception = report_exception
        self.root.withdraw()

        self.bar = FloatingCandidateBar(
            root=self.root,
            on_select_candidate=lambda idx: self._commit_candidate(idx),
            on_position_changed=self._on_position_changed,
            pinned_position=self.config.pinned_position,
            on_page_change=self._turn_candidate_page,
            theme=self.config.candidate_theme,
            custom_bg=self.config.candidate_custom_bg,
            custom_text=self.config.candidate_custom_text,
        )
        self.learning_box = LearningStatusBox(
            root=self.root,
            on_open_settings=lambda: self._open_settings_threadsafe(2),
            on_hide=self._on_learning_box_hide,
            on_position_changed=self._on_learning_box_pos,
            on_topmost_changed=self._on_learning_box_topmost,
            topmost=self.config.learning_box_topmost,
            pinned_position=self.config.learning_box_position,
            collapsed=self.config.learning_box_collapsed,
            edge_y=self.config.learning_box_edge_y,
            on_collapsed_changed=self._on_learning_box_collapsed,
            on_edge_y_changed=self._on_learning_box_edge_y,
        )
        self.settings = SettingsWindow(
            root=self.root,
            config=self.config,
            lexicon=self.lexicon,
            learner=self.learner,
            decoder=self.decoder,
            ai_corrector=self.ai,
            is_enabled=self.is_enabled,
            on_toggle_enabled=lambda st: self._toggle_enabled(st),
            on_config_saved=self._on_config_saved,
            on_reset_position=self._on_reset_position,
            get_active_profile=self.get_active_profile,
            get_detected_keyboard=self.get_detected_keyboard,
            on_apply_keyboard_profile=lambda p: self.apply_keyboard_profile(p, persist=True),
            local_ai=self.local_ai,
            on_check_update=lambda: self._check_updates_async(manual=True),
        )

        self._hook = GlobalKeyboardHook(
            should_intercept=self.should_intercept,
            event_queue=self._event_queue,
            toggle_hotkey=self.config.toggle_hotkey,
            enable_right_shift_tap=lambda: (
                self.config.right_shift_tap and not self.config.sync_with_windows_ime
            ),
            get_debounce_ms=self.get_effective_debounce_ms,
        )
        hook_ok = self._hook.start()

        self._tray = SystemTrayIcon(
            is_enabled=self.is_enabled,
            on_toggle=lambda: self.root.after(0, self._toggle_enabled) if self.root else None,
            on_open_settings=lambda: self._open_settings_threadsafe(0),
            on_open_test=lambda: self._open_settings_threadsafe(4),
            on_quit=self._quit_threadsafe,
            is_learning_box_visible=lambda: bool(self.learning_box and self.learning_box.is_visible()),
            on_toggle_learning_box=lambda: self.root.after(0, self._toggle_learning_box) if self.root else None,
            on_device_change=lambda: self.root.after(0, self._schedule_device_rescan) if self.root else None,
            on_check_update=lambda: self.root.after(0, lambda: self._check_updates_async(manual=True)) if self.root else None,
        )
        self._tray.start()

        # Sync initial Windows IME 中/英 state immediately
        if self.config.sync_with_windows_ime:
            init_zh = query_windows_ime_is_chinese()
            if init_zh is not None:
                self._win_ime_is_chinese = init_zh
            self._tray.update_state(self.is_effectively_active())

        # Apply hint text matching cached profile immediately & display learning status box
        self.apply_keyboard_profile(self._active_profile, persist=False)
        if self.config.show_learning_box:
            self.learning_box.show()

        if hook_ok:
            if self.config.auto_detect_keyboard:
                self._run_background_keyboard_detect()
            else:
                self.bar.show_toast(
                    "● 盲打注音已就緒（跟隨 Windows 中／英自動切換）",
                    active=self.is_effectively_active(),
                    duration_ms=2000,
                )
        else:
            self.bar.show_toast(f"⚠ 鍵盤監聽啟動失敗：{self._hook.error}", active=False, duration_ms=3000)

        if open_settings_on_start:
            self._show_settings(0)

        self.root.after(8, self._poll_events)
        self.root.after(250, self._poll_windows_ime_state)
        if not self.config.first_run_guide_shown:
            self.root.after(1200, self._show_first_run_welcome)
        if self.config.auto_check_updates:
            self.root.after(4000, lambda: self._check_updates_async(manual=False))
        self.root.mainloop()
