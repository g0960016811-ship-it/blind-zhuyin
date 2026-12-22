import tempfile
import unittest
from pathlib import Path

from src.candidate_theme import PRESETS, contrast, palette
from src.config import AppConfig


class TestCandidateTheme(unittest.TestCase):
    def test_presets_have_readable_candidate_text(self):
        for name in PRESETS:
            with self.subTest(name=name):
                colors = palette(name)
                self.assertGreaterEqual(contrast(colors["BG_CHIP_IDLE"], colors["FG_TEXT"]), 4.5)
                self.assertGreaterEqual(contrast(colors["BG_CHIP_SEL"], colors["FG_SELECTED"]), 4.5)

    def test_custom_colors_and_unknown_preset(self):
        colors = palette("custom", "#f8c5d8", "#542c43")
        self.assertEqual(colors["BG_MAIN"], "#F8C5D8")
        self.assertEqual(colors["FG_TEXT"], "#542C43")
        self.assertEqual(palette("unknown"), palette("midnight"))

    def test_settings_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            original = AppConfig(candidate_theme="custom", candidate_custom_bg="#F8C5D8", candidate_custom_text="#542C43")
            original.save(path)
            loaded = AppConfig.load(path)
            self.assertEqual(loaded.candidate_theme, "custom")
            self.assertEqual(loaded.candidate_custom_bg, "#F8C5D8")
            self.assertEqual(loaded.candidate_custom_text, "#542C43")
