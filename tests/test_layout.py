"""Unit tests for DaChen keyboard layout and geometry."""

import unittest

from src.layout import (
    ALL_ZHUYIN_KEYS,
    BPMF_TO_KEY,
    KEY_TO_BPMF,
    TONE_KEYS,
    bpmf_to_keys,
    key_distance,
    keys_to_bpmf,
    normalize_bpmf,
    split_body_tone,
)


class TestLayout(unittest.TestCase):
    def test_42_keys_unique(self):
        # 41 DaChen symbol/tone keys + Space
        self.assertEqual(len(KEY_TO_BPMF), 42)
        self.assertEqual(len(ALL_ZHUYIN_KEYS), 42)
        # Every non-empty Zhuyin symbol maps back uniquely
        self.assertEqual(len(BPMF_TO_KEY), 41)
        for sym, key in BPMF_TO_KEY.items():
            self.assertEqual(KEY_TO_BPMF[key], sym)

    def test_neutral_tone_normalization(self):
        self.assertEqual(normalize_bpmf("˙ㄉㄜ"), "ㄉㄜ˙")
        self.assertEqual(normalize_bpmf("ㄉㄜ˙"), "ㄉㄜ˙")
        self.assertEqual(bpmf_to_keys("˙ㄉㄜ"), "2k7")
        self.assertEqual(bpmf_to_keys("ㄉㄜ˙"), "2k7")
        self.assertEqual(keys_to_bpmf("2k7"), "ㄉㄜ˙")

    def test_first_tone_roundtrip(self):
        self.assertEqual(bpmf_to_keys("ㄅㄚ"), "18 ")
        self.assertEqual(bpmf_to_keys("ㄔㄚ"), "t8 ")
        self.assertEqual(keys_to_bpmf("t8 "), "ㄔㄚ")
        self.assertEqual(split_body_tone("t8 "), ("t8", " "))
        self.assertEqual(split_body_tone("ru04"), ("ru0", "4"))
        self.assertEqual(split_body_tone("ru0"), ("ru0", ""))

    def test_distance_symmetry_and_adjacency(self):
        self.assertEqual(key_distance("e", "e"), 0.0)
        self.assertAlmostEqual(key_distance("e", "r"), key_distance("r", "e"), places=6)
        self.assertAlmostEqual(key_distance("e", "r"), 1.0, places=3)
        self.assertLess(key_distance("t", "r"), key_distance("t", "m"))
        self.assertGreater(key_distance("1", "/"), 8.0)

    def test_tone_keys(self):
        self.assertEqual(TONE_KEYS, {" ", "3", "4", "6", "7"})


if __name__ == "__main__":
    unittest.main()
