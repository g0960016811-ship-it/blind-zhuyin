"""Unit tests for self-written LocalTypingAI (corpus bigrams, context homophones, Perceptron, calibration)."""

import tempfile
import time
import unittest
from pathlib import Path

from src.ai_corrector import AICorrector
from src.config import AppConfig
from src.decoder import FuzzyDecoder, SentenceCandidate
from src.keyboard_detect import PRESET_PROFILES
from src.learner import HabitLearner
from src.lexicon import Lexicon
from src.local_ai import WEIGHT_BOUNDS, LocalTypingAI


class TestLocalAI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lex = Lexicon.load()

    def test_corpus_bigrams_load_fast_and_score_real_pairs(self):
        with tempfile.TemporaryDirectory() as td:
            t0 = time.perf_counter()
            ai = LocalTypingAI(db_path=Path(td) / "ai.db")
            dt = time.perf_counter() - t0
            try:
                self.assertLess(dt, 0.8)
                self.assertGreater(ai.get_stats()["corpus_bigrams"], 50_000)
                # Real Taiwan bigrams should score much higher than nonsense pairs
                self.assertGreater(ai.get_corpus_bigram_lp("電", "腦"), ai.get_corpus_bigram_lp("電", "蛙"))
                self.assertGreater(ai.get_corpus_bigram_lp("插", "件"), ai.get_corpus_bigram_lp("插", "龜"))
                self.assertGreater(ai.get_corpus_bigram_lp("按", "鍵"), ai.get_corpus_bigram_lp("按", "貓"))
            finally:
                ai.close()

    def test_context_homophone_and_perceptron_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ai.db"
            learner = HabitLearner(db)
            ai = LocalTypingAI(db_path=db)

            c_top = SentenceCandidate(text="案件", score=-5.0, raw_chunks=("04", "ru04"), diffs=())
            c_want = SentenceCandidate(text="按鍵", score=-5.2, raw_chunks=("04", "ru04"), diffs=())

            # Simulate user choosing "按鍵" after "的"
            updated = ai.learn_from_commit(c_want, c_top, ["04", "ru04"], prev_char="的", learner=learner)
            self.assertTrue(updated)
            self.assertEqual(ai.get_stats()["weight_updates"], 1)

            # Weights must remain safely clamped within WEIGHT_BOUNDS
            w = ai.get_weights()
            for k, (lo, hi) in WEIGHT_BOUNDS.items():
                self.assertGreaterEqual(w[k], lo)
                self.assertLessEqual(w[k], hi)

            ai.close()
            learner.close()

            # Reload from SQLite and verify persistence + rerank prefers "按鍵" after "的"
            learner2 = HabitLearner(db)
            ai2 = LocalTypingAI(db_path=db)
            try:
                self.assertEqual(ai2.get_stats()["weight_updates"], 1)
                self.assertGreater(ai2.get_stats()["context_rules"], 0)
                ranked = ai2.rerank_candidates([c_top, c_want], ["04", "ru04"], prev_char="的", learner=learner2)
                self.assertEqual(ranked[0].text, "按鍵")
            finally:
                ai2.close()
                learner2.close()

    def test_refine_sentence_and_ai_corrector_local_mode(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ai.db"
            learner = HabitLearner(db)
            dec = FuzzyDecoder(self.lex, learner)
            ai = LocalTypingAI(db_path=db)
            try:
                t0 = time.perf_counter()
                best, _imp, note = ai.refine_sentence(["2u04", "sl3", "t/6", "g4"], "", dec, learner=learner)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(best, "電腦程式")
                self.assertLess(dt_ms, 80.0)
                self.assertTrue(note)

                cfg = AppConfig()  # Defaults to ai_enabled=True, ai_provider='local_ai'
                self.assertTrue(cfg.is_ai_ready())
                self.assertEqual(cfg.ai_provider, "local_ai")
                corr = AICorrector(cfg, local_ai=ai)
                ok, msg = corr.test_connection()
                self.assertTrue(ok)
                self.assertIn("本機自寫 AI", msg)
            finally:
                ai.close()
                learner.close()

    def test_calibrate_profile_from_habits(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ai.db"
            learner = HabitLearner(db)
            ai = LocalTypingAI(db_path=db)
            try:
                for _ in range(10):
                    learner.record_key_slip("3", "4")
                for _ in range(6):
                    learner.record_key_slip("7", "6")
                base = PRESET_PROFILES["aula_win60_he"]
                cal, msg = ai.calibrate_profile_from_habits(base, learner)
                self.assertEqual(cal.source, "local_ai")
                self.assertLessEqual(cal.top_row_reach_factor, base.top_row_reach_factor)
                self.assertIn("本機 AI 校準完成", msg)
            finally:
                ai.close()
                learner.close()

    def test_no_overcorrection_under_heavy_personal_slips(self):
        from src.win_hook import enable_dpi_awareness

        # Verify DPI helper is safe to import/call in test harness
        self.assertTrue(callable(enable_dpi_awareness))

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "heavy_slips.db"
            learner = HabitLearner(db)
            ai = LocalTypingAI(db_path=db)
            dec = FuzzyDecoder(self.lex, learner)
            try:
                # Simulate the user's real heavy slip profile
                for _ in range(15):
                    learner.record_key_slip("3", "4")
                for _ in range(10):
                    learner.record_key_slip(".", "/")
                for _ in range(8):
                    learner.record_key_slip("7", "6")

                # Even with an unrelated prev_char from a previous sentence, exact typing must stay #1!
                exact_cases = [
                    (["ao6", "u.3", "5j4", "up "], "沒有注音"),
                    (["ji3", "vu;3", "ul4"], "我想要"),
                    (["2u04", "sl3", "t/6", "g4"], "電腦程式"),
                ]
                for chunks, expected in exact_cases:
                    res = dec.decode(chunks, top_n=7)
                    ranked = ai.rerank_candidates(res.candidates, chunks, prev_char="醜", learner=learner)
                    self.assertEqual(
                        ranked[0].text,
                        expected,
                        f"Over-corrected {chunks}: got {[c.text for c in ranked[:4]]}",
                    )

                # Genuine neighbor typos must still recover cleanly
                for chunks, expected in [
                    (["r8", "ru94"], "插件"),
                    (["eu04", "q06"], "鍵盤"),
                ]:
                    res = dec.decode(chunks, top_n=7)
                    ranked = ai.rerank_candidates(res.candidates, chunks, prev_char="醜", learner=learner)
                    self.assertEqual(
                        ranked[0].text,
                        expected,
                        f"Failed typo recovery {chunks}: got {[c.text for c in ranked[:4]]}",
                    )
            finally:
                ai.close()
                learner.close()


if __name__ == "__main__":
    unittest.main()
