"""Unit tests for FuzzyDecoder accuracy, typo recovery, and latency."""

import tempfile
import time
import unittest
from pathlib import Path

from src.decoder import FuzzyDecoder
from src.learner import HabitLearner
from src.lexicon import Lexicon


def _split(raw: str):
    chunks = []
    buf = []
    for ch in raw.lower():
        buf.append(ch)
        if ch in (" ", "3", "4", "6", "7") and len(buf) > 1:
            chunks.append("".join(buf))
            buf = []
    return chunks, "".join(buf)


class TestDecoder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lex = Lexicon.load()

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.learner = HabitLearner(Path(self._td.name) / "profile.db")
        self.decoder = FuzzyDecoder(self.lex, self.learner)

    def tearDown(self):
        self.learner.close()
        self._td.cleanup()

    def _top_texts(self, raw: str, top_n: int = 5):
        comp, act = _split(raw)
        res = self.decoder.decode(comp, active_buffer=act, top_n=top_n)
        return [c.text for c in res.candidates], res

    def test_exact_typing(self):
        for raw, expected in [
            ("t8 ru04", "插件"),
            ("ru04 q06", "鍵盤"),
            ("2u04 sl3", "電腦"),
            ("t/6 g4", "程式"),
            ("2u04 sl3 t/6 g4", "電腦程式"),
            ("ao6 u.3 5j4 up ", "沒有注音"),
            ("1ul g4", "標示"),
        ]:
            top, _ = self._top_texts(raw)
            self.assertIn(expected, top[:3], f"{raw} -> {top}, expected {expected}")

    def test_adjacent_key_typos(self):
        cases = [
            ("t8 ru94", "插件"),   # 9 next to 0
            ("eu04 q06", "鍵盤"),  # e next to r
            ("2u04 so3", "電腦"),  # o next to l (dist=1.03)
            ("2u04 sl3 r/6 g4", "電腦程式"),  # r next to t (dist=1.0)
            ("ao6 u.3 5j4 uo ", "沒有注音"),  # o next to p (dist=1.0)
            ("ao6 u.3 5j4 uo 1ul g4", "沒有注音標示"),
        ]
        for raw, expected in cases:
            top, _ = self._top_texts(raw, top_n=5)
            self.assertIn(expected, top[:5], f"{raw} -> {top}, expected {expected}")

    def test_out_of_order_keys(self):
        # ㄔㄚ (t8) typed as 8t, ㄐㄧㄢˋ (ru04) typed as 0ru4
        top, _ = self._top_texts("8t 0ru4", top_n=5)
        self.assertIn("插件", top[:5], f"out-of-order 8t 0ru4 -> {top}")

    def test_merged_chunk_recovery(self):
        # User aimed for '4' in 2u04 but hit '5' -> '2u05sl3'
        top, res = self._top_texts("2u05sl3", top_n=5)
        self.assertTrue(len(res.candidates) > 0, "Should decode merged chunk")

    def test_taiwan_modal_particles(self):
        for raw, expected in [
            ("i ", "喔"),
            ("i7", "喔"),
            ("i4", "喔"),
            (", ", "欸"),
            (",4", "欸"),
            ("u, ", "耶"),
            ("u,7", "耶"),
            ("c. ", "齁"),
            ("su, ", "捏"),
            ("cl3 i7", "好喔"),
            ("2jo4 87", "對啊"),
            ("g4 i7", "是喔"),
        ]:
            top, _ = self._top_texts(raw, top_n=5)
            self.assertIn(expected, top[:3], f"Particle {raw!r} -> {top}, expected {expected!r}")

    def test_latency_under_25ms(self):
        comp, act = _split("ao6 u.3 5j4 up 1ul g4")
        # Warm cache once
        self.decoder.decode(comp, active_buffer=act, top_n=5)
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            self.decoder.decode(comp, active_buffer=act, top_n=5)
            times.append((time.perf_counter() - t0) * 1000.0)
        avg_ms = sum(times) / len(times)
        self.assertLess(avg_ms, 25.0, f"6-char decode too slow: {avg_ms:.2f} ms")

    def test_expanded_single_syllable_homophones(self):
        # 'u4' (ㄧˋ) has dozens of homophones; verify beyond old 5-item & 16-item caps
        comp, act = _split("u4")
        res = self.decoder.decode(comp, active_buffer=act, top_n=80)
        texts = [c.text for c in res.candidates]
        self.assertGreater(len(texts), 20, f"Expected >20 homophones for 'u4', got {len(texts)}")
        self.assertEqual(len(texts), len(set(texts)), "Candidates must be deduplicated")


if __name__ == "__main__":
    unittest.main()
