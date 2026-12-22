import unittest
from unittest.mock import Mock, patch

from src.candidate_anchor import place_candidate


class TestCandidateAnchor(unittest.TestCase):
    def test_prefers_above(self):
        self.assertEqual(place_candidate((400, 250, 750, 280), None, (0, 0, 1200, 800), 400, 80), (400, 162))

    def test_falls_below(self):
        self.assertEqual(place_candidate((400, 20, 750, 48), None, (0, 0, 1200, 800), 400, 80), (400, 56))

    def test_below_avoids_suggestions_when_space_available(self):
        self.assertEqual(place_candidate((400, 20, 750, 48), (400, 49, 750, 500),
                                        (0, 0, 1200, 800), 400, 80), (758, 56))

    def test_full_width_suggestions(self):
        self.assertEqual(place_candidate((50, 20, 1150, 48), (50, 49, 1150, 500),
                                        (0, 0, 1200, 800), 400, 80), (50, 508))

    def test_clamps_right_edge(self):
        self.assertEqual(place_candidate((1000, 250, 1180, 280), None, (0, 0, 1200, 800), 400, 80), (800, 162))

    def test_composition_anchor_does_not_move_until_hide(self):
        from src.ui_candidate import FloatingCandidateBar

        bar = FloatingCandidateBar.__new__(FloatingCandidateBar)
        bar._pinned = None
        bar._composition_anchor = None
        bar._visible = False
        bar.win = Mock()
        bar._redraw = Mock(return_value=(380, 80))
        bar._apply_noactivate = Mock()
        with patch("src.ui_candidate.get_caret_or_window_anchor", side_effect=[(100, 150), (500, 20)]) as locate, \
                patch("src.ui_candidate.make_window_noactivate"):
            bar.update("ㄕ", [], 0, [])
            bar.update("ㄕ", [], 1, [], selection_mode=True)
            bar.update("ㄕ", [], 5, [], selection_mode=True)
            self.assertEqual(locate.call_count, 1)
            self.assertEqual([call.args[0] for call in bar.win.geometry.call_args_list], ["380x80+100+150"] * 3)
            bar.hide()
            bar.update("ㄕ", [], 0, [])
            self.assertEqual(locate.call_count, 2)
            bar.win.geometry.assert_called_with("380x80+500+20")
