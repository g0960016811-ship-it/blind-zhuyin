"""Regression tests for BlindZhuyinApp init order, 60% selection, and adaptive learning."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.app import BlindZhuyinApp
from src.config import AppConfig
from src.layout import apply_keyboard_profile
from src.learner import HabitLearner
from src.win_hook import (
    VK_OEM_4,
    VK_OEM_5,
    VK_OEM_6,
    VK_OEM_PLUS,
    VK_PRIOR,
    VK_TAB,
    KeyEvent,
    apply_win11_rounded_style,
)


class TestAppLogic(unittest.TestCase):
    def tearDown(self):
        apply_keyboard_profile(None)

    def _make_app(self, td: str) -> BlindZhuyinApp:
        cfg = AppConfig(active_keyboard_profile_id="aula_win60_he", ai_enabled=False)
        with patch("src.app.HabitLearner", side_effect=lambda: HabitLearner(Path(td) / "prof.db")), patch(
            "src.app.load_saved_profiles", return_value={}
        ):
            app = BlindZhuyinApp(config=cfg)
        return app

    def test_init_with_cached_win60_he_profile(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            self.assertEqual(app.get_active_profile().profile_id, "aula_win60_he")
            app.learner.close()
            app.local_ai.close()

    def test_60pct_selection_tab_brackets_and_alt_pick(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            injected = []
            try:
                with patch("src.app.inject_text", side_effect=lambda txt, mode="unicode": injected.append(txt) or True):
                    # Type 't8 ru04' (插件 / 差間 / ...)
                    for ch in "t8 ru04":
                        vk = 0x20 if ch == " " else ord(ch.upper())
                        app._handle_key_event(KeyEvent(vk=vk, scan=0, ctrl=False, alt=False, shift=False, win=False))

                    self.assertGreaterEqual(len(app._last_result.candidates), 2)
                    second_text = app._last_result.candidates[1].text

                    # Tab enters selection mode and moves 0 -> 1
                    app._handle_key_event(KeyEvent(vk=VK_TAB, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertTrue(app._selection_mode)
                    self.assertEqual(app._selected_idx, 1)

                    # ']' moves forward (1->2), '[' moves backward (2->1)
                    app._handle_key_event(KeyEvent(vk=VK_OEM_6, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 2)
                    app._handle_key_event(KeyEvent(vk=VK_OEM_4, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 1)
                    # '=' flips to Page 2 (index 5) when multi-page, '\' flips back to Page 1 (index 0)
                    app._handle_key_event(KeyEvent(vk=VK_OEM_PLUS, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 5)
                    app._handle_key_event(KeyEvent(vk=VK_OEM_5, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 0)

                    # Pressing '2' in selection mode directly commits candidate #2
                    app._handle_key_event(KeyEvent(vk=0x32, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(injected[-1], second_text)
                    self.assertFalse(app._selection_mode)

                    # Non-top choice boosted by +3 in learner!
                    self.assertGreaterEqual(app.learner._phrase_counts.get(second_text, 0), 3)

                    # Now test Alt+2 direct commit while NOT in selection mode
                    for ch in "t8 ru04":
                        vk = 0x20 if ch == " " else ord(ch.upper())
                        app._handle_key_event(KeyEvent(vk=vk, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    target_alt2 = app._last_result.candidates[1].text
                    evt_alt2 = KeyEvent(vk=0x32, scan=0, ctrl=False, alt=True, shift=False, win=False)
                    self.assertTrue(app.should_intercept(evt_alt2))
                    app._handle_key_event(evt_alt2)
                    self.assertEqual(injected[-1], target_alt2)
            finally:
                app.learner.close()
                app.local_ai.close()

    def test_hand_drift_and_record_key_slip(self):
        with tempfile.TemporaryDirectory() as td:
            learner = HabitLearner(Path(td) / "drift.db")
            try:
                # Simulate left-hand consistently pressing 1 key to the right (e->r, w->e, s->d, a->s)
                for _ in range(2):
                    learner.record_key_slip("r", "e")
                    learner.record_key_slip("e", "w")
                    learner.record_key_slip("d", "s")
                dx, dy, cnt = learner.get_hand_drift("e")
                self.assertEqual(cnt, 6)
                self.assertGreater(dx, 0.8)
                self.assertIn("左手略偏右", learner.get_hand_drift_summary())
            finally:
                learner.close()

    def test_rounded_style_noop_on_zero_hwnd(self):
        apply_win11_rounded_style(0)

    def test_sync_with_windows_ime_english_passthrough(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            try:
                app.config.sync_with_windows_ime = True
                # Windows is in 英 / ENG mode -> pass ALL letters straight through!
                app._win_ime_is_chinese = False
                self.assertFalse(app.is_effectively_active())
                for ch in ("A", "T", "R", "E"):
                    evt = KeyEvent(vk=ord(ch), scan=0, ctrl=False, alt=False, shift=False, win=False)
                    self.assertFalse(app.should_intercept(evt), f"Should pass {ch} in English mode")

                # Windows is in 中 mode -> intercept Zhuyin keys normally!
                app._win_ime_is_chinese = True
                self.assertTrue(app.is_effectively_active())
                evt_t = KeyEvent(vk=ord("T"), scan=0, ctrl=False, alt=False, shift=False, win=False)
                self.assertTrue(app.should_intercept(evt_t))
            finally:
                app.learner.close()
                app.local_ai.close()

    def test_learning_drawer_defaults_collapsed(self):
        from src.ui_learning_box import LearningStatusBox, TAB_WIDTH, TOTAL_EXPANDED_WIDTH

        cfg = AppConfig()
        self.assertTrue(cfg.learning_box_collapsed)
        self.assertIsNone(cfg.learning_box_edge_y)
        self.assertLess(TAB_WIDTH, TOTAL_EXPANDED_WIDTH)
        self.assertTrue(callable(LearningStatusBox.toggle_collapse))

    def test_failed_keyboard_scan_does_not_disable_app(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            try:
                app.config.auto_enable_on_external_keyboard = True
                app._enabled = True

                # Execute worker synchronously by capturing the Thread target
                captured = {}

                class FakeThread:
                    def __init__(self, target, name=None, daemon=False):
                        captured["target"] = target

                    def start(self):
                        captured["target"]()

                with patch("src.app.detect_connected_keyboards_checked", return_value=(False, [])), patch(
                    "src.app.threading.Thread", FakeThread
                ):
                    app._run_background_keyboard_detect(from_hotplug=False)

                self.assertTrue(app.is_enabled())
                self.assertFalse(app._rescan_in_flight)
            finally:
                app.learner.close()
                app.local_ai.close()

    def test_autostart_frozen_launch_command(self):
        import sys
        from src import autostart

        fake_exe = r"C:\Apps\BlindZhuyin\BlindZhuyin.exe"
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", fake_exe):
            target, args, work_dir = autostart.get_launch_command()
            icon = autostart.ensure_icon()
        self.assertEqual(target, Path(fake_exe).resolve())
        self.assertEqual(args, "")
        self.assertEqual(work_dir, Path(fake_exe).resolve().parent)
        self.assertEqual(icon, Path(fake_exe).resolve())

    def test_fresh_config_defaults_and_upgrade_skips_welcome(self):
        import json

        with tempfile.TemporaryDirectory() as td:
            fresh_path = Path(td) / "fresh.json"
            fresh = AppConfig.load(fresh_path)
            self.assertFalse(fresh.auto_enable_on_external_keyboard)
            self.assertFalse(fresh.first_run_guide_shown)

            # Existing user upgrading from v1.0/v1.1.0 without first_run_guide_shown field
            old_path = Path(td) / "old.json"
            old_path.write_text(json.dumps({"auto_enable_on_external_keyboard": True}), encoding="utf-8")
            upgraded = AppConfig.load(old_path)
            self.assertTrue(upgraded.auto_enable_on_external_keyboard)
            self.assertTrue(upgraded.first_run_guide_shown)

    def test_multipage_candidate_navigation_and_selection(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            injected = []
            try:
                with patch("src.app.inject_text", side_effect=lambda txt, mode="unicode": injected.append(txt) or True):
                    # Type 'u4' (ㄧˋ) — many homophones across multiple pages
                    for ch in "u4":
                        app._handle_key_event(KeyEvent(vk=ord(ch.upper()), scan=0, ctrl=False, alt=False, shift=False, win=False))
                    total = len(app._last_result.candidates)
                    self.assertGreater(total, 15, f"Expected >15 candidates for u4, got {total}")

                    # Press '=' to flip to Page 2 (index 5)
                    app._handle_key_event(KeyEvent(vk=VK_OEM_PLUS, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertTrue(app._selection_mode)
                    self.assertEqual(app._selected_idx, 5)

                    # Press '\' and PageUp to test backward page flip
                    app._handle_key_event(KeyEvent(vk=VK_OEM_5, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 0)
                    app._handle_key_event(KeyEvent(vk=VK_OEM_PLUS, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 5)
                    app._handle_key_event(KeyEvent(vk=VK_PRIOR, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 0)

                    # Flip to Page 2 again and press '2' -> commits global candidate index 6
                    target_page2_item2 = app._last_result.candidates[6].text
                    app._handle_key_event(KeyEvent(vk=VK_OEM_PLUS, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    app._handle_key_event(KeyEvent(vk=0x32, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(injected[-1], target_page2_item2)

                    # Re-type 'u4', press Tab 5 times to cross onto Page 2 (index 5), then Alt+1 commits index 5
                    for ch in "u4":
                        app._handle_key_event(KeyEvent(vk=ord(ch.upper()), scan=0, ctrl=False, alt=False, shift=False, win=False))
                    target_page2_item1 = app._last_result.candidates[5].text
                    for _ in range(5):
                        app._handle_key_event(KeyEvent(vk=VK_TAB, scan=0, ctrl=False, alt=False, shift=False, win=False))
                    self.assertEqual(app._selected_idx, 5)
                    app._handle_key_event(KeyEvent(vk=0x31, scan=0, ctrl=False, alt=True, shift=False, win=False))
                    self.assertEqual(injected[-1], target_page2_item1)
            finally:
                app.learner.close()
                app.local_ai.close()


    def test_tray_settings_request_is_dispatched_on_ui_poll(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._make_app(td)
            try:
                app.root = Mock()
                app.settings = Mock()
                app._open_settings_threadsafe(5)
                app._open_settings_threadsafe(2)
                app.settings.show.assert_not_called()
                app.root.after.assert_not_called()
                app._poll_events()
                app.settings.show.assert_called_once_with(2)
                app.root.after.assert_called_once()
            finally:
                app.local_ai.close()
                app.learner.close()


if __name__ == "__main__":
    unittest.main()
