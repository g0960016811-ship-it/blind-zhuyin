"""Unit tests for HabitLearner SQLite persistence and ranking bonus."""

import tempfile
import unittest
from pathlib import Path

from src.decoder import FuzzyDecoder
from src.learner import HabitLearner
from src.lexicon import Lexicon


class TestLearner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lex = Lexicon.load()

    def test_confusion_persistence_and_bonus(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "habit.db"
            learner = HabitLearner(db)
            self.assertEqual(learner.get_confusion_bonus("e", "r"), 0.0)

            for _ in range(5):
                corr = learner.record_commit(["eu04", "q06"], "鍵盤", self.lex)
                self.assertEqual(corr, 1)

            stats = learner.get_summary_stats()
            self.assertEqual(stats["total_commits"], 5)
            self.assertEqual(stats["total_chars"], 10)
            self.assertEqual(stats["auto_corrected_chars"], 5)
            self.assertEqual(learner.get_learned_pair_count(), 1)
            last = learner.get_last_learning_event()
            self.assertIsNotNone(last)
            self.assertEqual(last["text"], "鍵盤")
            self.assertEqual(last["corrections"], 1)
            self.assertEqual(last["diff_pairs"], [("e", "r")])
            learner.close()

            # Reload from disk and verify persistence
            learner2 = HabitLearner(db)
            try:
                top = learner2.get_top_confusions(limit=5)
                self.assertEqual(top[0], ("e", "r", 5))
                bonus = learner2.get_confusion_bonus("e", "r")
                self.assertGreater(bonus, 0.35)
                self.assertLessEqual(bonus, 0.75)

                dec = FuzzyDecoder(self.lex, learner2)
                res = dec.decode(["eu04", "q06"], top_n=3)
                self.assertIn("鍵盤", [c.text for c in res.candidates])

                learner2.reset_learning()
                self.assertEqual(learner2.get_top_confusions(limit=5), [])
                self.assertEqual(learner2.get_confusion_bonus("e", "r"), 0.0)
            finally:
                learner2.close()

    def test_custom_phrase(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "habit.db"
            learner = HabitLearner(db)
            ok = learner.add_custom_phrase("光電所", "ej; 2u04 n.3", self.lex)
            # Use exact keys for 光電所: ㄍㄨㄤ (ej; ) ㄉㄧㄢˋ (2u04) ㄙㄨㄛˇ (nji3)
            ok2 = learner.add_custom_phrase("光電所", "ej; 2u04 nji3", self.lex)
            self.assertTrue(ok2)
            self.assertTrue(ok or ok2)
            saved = learner.get_custom_phrases()
            self.assertTrue(any(p[0] == "光電所" for p in saved))
            learner.delete_custom_phrase("光電所")
            self.assertFalse(any(p[0] == "光電所" for p in learner.get_custom_phrases()))
            learner.close()

    def test_one_shot_reading_override_and_slot_propagation(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ov.db"
            learner = HabitLearner(db)
            dec = FuzzyDecoder(self.lex, learner)

            # 1) Pick '蛤' over '蝦' for 'c86' ONCE -> immediately #1!
            learner.record_commit(
                ["c86"],
                "蛤",
                self.lex,
                aligned_syllable_keys=["c86"],
                was_non_top_choice=True,
                rejected_top_text="蝦",
            )
            last = learner.get_last_learning_event()
            self.assertEqual(last["learned_override"], "蛤")
            res1 = dec.decode(["c86"], top_n=3)
            self.assertEqual(res1.candidates[0].text, "蛤")

            # 2) Pick '好啦' over '好拉' ONCE -> standalone '啦' (x8 ) becomes #1,
            #    while real multi-char word '拉麵' (x8  au04) MUST remain #1!
            learner.record_commit(
                ["cl3", "x8 "],
                "好啦",
                self.lex,
                aligned_syllable_keys=["cl3", "x8 "],
                was_non_top_choice=True,
                rejected_top_text="好拉",
            )
            learner.close()

            # Verify persistence across reload
            learner2 = HabitLearner(db)
            dec2 = FuzzyDecoder(self.lex, learner2)
            try:
                self.assertEqual(dec2.decode(["c86"], top_n=3).candidates[0].text, "蛤")
                self.assertEqual(dec2.decode(["x8 "], top_n=3).candidates[0].text, "啦")
                self.assertEqual(dec2.decode(["x8 ", "au04"], top_n=3).candidates[0].text, "拉麵")
            finally:
                learner2.close()


if __name__ == "__main__":
    unittest.main()
