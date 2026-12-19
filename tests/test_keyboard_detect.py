"""Unit tests for USB/HID keyboard detection, dynamic key geometry, and AI layout JSON parsing."""

import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.ai_corrector import AICorrector
from src.config import AppConfig
from src.keyboard_detect import (
    PRESET_PROFILES,
    DetectedKeyboard,
    _raw_input_path_to_instance_id,
    detect_connected_keyboards_checked,
    get_external_keyboards,
    is_real_external_keyboard,
    match_builtin_profile,
    profile_from_ai_dict,
    rank_detected_keyboards,
    save_profile,
    load_saved_profiles,
)
from src.layout import KEY_DISTANCE, apply_keyboard_profile, key_distance


class TestKeyboardDetect(unittest.TestCase):
    def tearDown(self):
        # Always restore standard ANSI geometry so other tests aren't affected
        apply_keyboard_profile(None)

    def test_win60_he_matches_by_vid_pid(self):
        dev = DetectedKeyboard(
            instance_id=r"HID\VID_2E3C&PID_C365&MI_00\8&1720EDC&0&0000",
            friendly_name="HID Keyboard Device",
            bus_reported_name="WIN 60 HE",
            vid="2E3C",
            pid="C365",
        )
        prof = match_builtin_profile(dev)
        self.assertIsNotNone(prof)
        self.assertEqual(prof.profile_id, "aula_win60_he")
        self.assertTrue(prof.is_hall_effect)
        self.assertEqual(prof.debounce_ms, 45)
        self.assertFalse(prof.has_dedicated_arrows)
        self.assertEqual(prof.form_factor, "60%")

    def test_mouse_deprioritized_below_win60_he(self):
        mouse = DetectedKeyboard(
            instance_id=r"HID\VID_A8A5&PID_2255&MI_00\8&1369699B&0&0000",
            friendly_name="HID Keyboard Device",
            bus_reported_name="EWEADN X23 Pro",
            vid="A8A5",
            pid="2255",
        )
        ps2 = DetectedKeyboard(
            instance_id=r"ACPI\MSFT0001\4&51D55E1&0",
            friendly_name="Standard PS/2 Keyboard",
            is_internal_ps2=True,
        )
        kbd = DetectedKeyboard(
            instance_id=r"HID\VID_2E3C&PID_C365&MI_00\8&1720EDC&0&0000",
            friendly_name="HID Keyboard Device",
            bus_reported_name="WIN 60 HE",
            vid="2E3C",
            pid="C365",
        )
        ranked = rank_detected_keyboards([mouse, ps2, kbd])
        self.assertEqual(ranked[0].vid, "2E3C")
        self.assertEqual(ranked[0].pid, "C365")

    def test_is_real_external_keyboard_filters_mice_ps2_vhf(self):
        win60 = DetectedKeyboard(
            instance_id=r"HID\VID_2E3C&PID_C365&MI_00\8&1720EDC&0&0000",
            friendly_name="HID Keyboard Device",
            bus_reported_name="WIN 60 HE",
            vid="2E3C",
            pid="C365",
        )
        eweadn_mouse = DetectedKeyboard(
            instance_id=r"HID\VID_A8A5&PID_2255&MI_00\8&1369699B&0&0000",
            friendly_name="HID Keyboard Device",
            bus_reported_name="EWEADN X23 Pro",
            vid="A8A5",
            pid="2255",
            has_mouse_sibling=True,
        )
        unnamed_mouse = DetectedKeyboard(
            instance_id=r"HID\VID_A51C&PID_0003&MI_00&COL01\4&84C87C8&0&0000",
            friendly_name="HID Keyboard Device",
            vid="A51C",
            pid="0003",
            has_mouse_sibling=True,
        )
        ps2 = DetectedKeyboard(
            instance_id=r"ACPI\MSFT0001\4&51D55E1&0",
            friendly_name="Standard PS/2 Keyboard",
            is_internal_ps2=True,
        )
        vhf = DetectedKeyboard(
            instance_id=r"HID\HID_DEVICE_SYSTEM_VHF&COL01\2&35732071&0&0000",
            friendly_name="HID Keyboard Device",
        )
        self.assertTrue(is_real_external_keyboard(win60))
        self.assertFalse(is_real_external_keyboard(eweadn_mouse))
        self.assertFalse(is_real_external_keyboard(unnamed_mouse))
        self.assertFalse(is_real_external_keyboard(ps2))
        self.assertFalse(is_real_external_keyboard(vhf))
        ext = get_external_keyboards(rank_detected_keyboards([eweadn_mouse, unnamed_mouse, ps2, vhf, win60]))
        self.assertEqual([d.vid for d in ext], ["2E3C"])

    def test_apply_keyboard_profile_mutates_in_place(self):
        # Default ANSI: '1' at (0,0), 'q' at (0.5, 1.0) -> hypot(0.5, 1.0) ~= 1.1180
        d_ansi = key_distance("1", "q")
        self.assertAlmostEqual(d_ansi, math.hypot(0.5, 1.0), places=3)
        self.assertIs(KEY_DISTANCE, __import__("src.layout", fromlist=["KEY_DISTANCE"]).KEY_DISTANCE)

        # Switch to Ortholinear: '1' at (0,0), 'q' at (0,1) -> 1.0
        apply_keyboard_profile(PRESET_PROFILES["ortho"])
        self.assertAlmostEqual(key_distance("1", "q"), 1.0, places=3)
        self.assertAlmostEqual(KEY_DISTANCE[("1", "q")], 1.0, places=3)

        # Switch to AULA WIN 60 HE: softer top-row reach (0.92)
        apply_keyboard_profile(PRESET_PROFILES["aula_win60_he"])
        expected_win60 = math.hypot(0.5, 0.92)
        self.assertAlmostEqual(key_distance("1", "q"), expected_win60, places=3)

        # Restore ANSI
        apply_keyboard_profile(None)
        self.assertAlmostEqual(key_distance("1", "q"), d_ansi, places=3)

    def test_profile_save_and_load(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "keyboard_profiles.json"
            prof = PRESET_PROFILES["aula_win60_he"]
            save_profile(prof, p)
            loaded = load_saved_profiles(p)
            self.assertIn("aula_win60_he", loaded)
            self.assertEqual(loaded["aula_win60_he"].vid, "2E3C")
            self.assertEqual(loaded["aula_win60_he"].debounce_ms, 45)

    @patch("src.ai_corrector.requests.post")
    def test_ai_detect_keyboard_layout_fenced_json(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": (
                                    "```json\n"
                                    '{"model_name":"Custom 60 HE","form_factor":"60%","key_pitch_mm":19.0,'
                                    '"row_stagger":[0.0,0.5,0.75,1.25],"row_pitch_y_ratio":1.0,'
                                    '"top_row_reach_factor":0.91,"is_hall_effect":true,"debounce_ms":50,'
                                    '"has_dedicated_arrows":false,"extra_key_neighbor_penalty":0.84,'
                                    '"notes":"磁軸 60% 鍵盤"}\n'
                                    "```"
                                )
                            }
                        ]
                    }
                }
            ]
        }
        mock_post.return_value = mock_resp

        cfg = AppConfig(ai_enabled=True, ai_provider="gemini", gemini_api_key="TEST_KEY")
        ai = AICorrector(cfg)
        data = ai.detect_keyboard_layout_sync("Custom 60 HE", "1234", "5678")
        prof = profile_from_ai_dict(data, "Custom 60 HE", vid="1234", pid="5678")
        self.assertEqual(prof.source, "ai")
        self.assertTrue(prof.is_hall_effect)
        self.assertEqual(prof.debounce_ms, 50)
        self.assertFalse(prof.has_dedicated_arrows)
        self.assertAlmostEqual(prof.top_row_reach_factor, 0.91, places=2)

    def test_raw_input_path_to_instance_id(self):
        self.assertEqual(
            _raw_input_path_to_instance_id(
                r"\\?\HID#VID_2E3C&PID_C365&MI_00#8&1720edc&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"
            ),
            r"HID\VID_2E3C&PID_C365&MI_00\8&1720edc&0&0000",
        )
        self.assertEqual(
            _raw_input_path_to_instance_id(
                r"\\?\ACPI#MSFT0001#4&51d55e1&0#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"
            ),
            r"ACPI\MSFT0001\4&51d55e1&0",
        )
        self.assertEqual(
            _raw_input_path_to_instance_id(
                r"\\?\HID#HID_DEVICE_SYSTEM_VHF&Col01#2&35732071&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"
            ),
            r"HID\HID_DEVICE_SYSTEM_VHF&Col01\2&35732071&0&0000",
        )

    @patch("src.keyboard_detect._detect_keyboards_powershell_fallback", return_value=(False, []))
    @patch("src.keyboard_detect._detect_keyboards_native_win32", return_value=None)
    @patch("src.keyboard_detect.sys.platform", "win32")
    def test_detect_connected_keyboards_checked_returns_false_on_failure(self, mock_native, mock_ps):
        ok, devices = detect_connected_keyboards_checked()
        self.assertFalse(ok)
        self.assertEqual(devices, [])
        mock_native.assert_called_once()
        mock_ps.assert_called_once()


if __name__ == "__main__":
    unittest.main()
