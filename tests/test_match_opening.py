"""6.9.87: the match opening is confirmed from the first clear battle frames even when 3:00 is never on screen.

LDPlayer 720x1280, Training Camp (recording 2026-12-06, PyAV decode order): the VS banner covers the arena until
68.57 s and the next frame, 68.61 s, already reads 2:57, so a rule that needs 3:00 on screen never confirms and
CR-Bot rejected every frame ("public deployments: match_opening_not_observed")."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path[:0] = [str(SRC), str(CLASH_AI)]
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
    from royale import cr_battle_capture as capture
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    capture = None


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class MatchOpeningTest(unittest.TestCase):
    def telemetry(self):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.history_status = "match_opening_not_observed"
        telemetry.pending_opening = None
        telemetry.tracker = Mock()
        telemetry.clock = SimpleNamespace(anchor=None)
        return telemetry

    def look(self, telemetry, elapsed, clock, units=(), hud=()):
        telemetry.clock.anchor = (clock, elapsed)
        row = {"timer_candidates_s": [clock], "public_time_left_s": clock}
        telemetry._confirm_opening(elapsed, list(units), list(hud), row)
        return row

    def test_an_empty_arena_first_seen_at_2_57_confirms_the_opening(self):
        telemetry = self.telemetry()
        self.look(telemetry, 68.61, 177)
        row = self.look(telemetry, 68.9, 177)
        self.assertEqual(telemetry.history_status, "screen_since_opening")
        self.assertEqual(row["public_opening_evidence"], "confirmed_clear_arena_from_2_57")
        time_left, total, = telemetry.tracker.start_match.call_args.args
        self.assertEqual((time_left, total), (177, 177 + 120))
        self.assertEqual(telemetry.tracker.start_match.call_args.kwargs, {"now_s": 68.61})

    def test_3_00_on_screen_is_still_confirmed_as_before(self):
        telemetry = self.telemetry()
        self.look(telemetry, 10.0, 180)
        row = self.look(telemetry, 10.3, 179)
        self.assertEqual(row["public_opening_evidence"], "confirmed_3_00_then_clear_arena")

    def test_a_first_clear_frame_later_than_2_56_is_not_an_opening(self):
        telemetry = self.telemetry()
        self.look(telemetry, 70.0, 175)
        self.look(telemetry, 70.3, 175)
        self.assertEqual(telemetry.history_status, "match_opening_not_observed")
        telemetry.tracker.start_match.assert_not_called()

    def test_a_troop_on_the_arena_means_a_play_may_be_missed(self):
        telemetry = self.telemetry()
        troop = SimpleNamespace(coasted=False, name="hog-rider", box=[500, 600, 560, 680])
        self.look(telemetry, 68.61, 177, units=[troop])
        self.look(telemetry, 68.9, 177, units=[troop])
        self.assertEqual(telemetry.history_status, "match_opening_not_observed")

    def test_screen_furniture_on_an_empty_arena_does_not_block_the_opening(self):
        # Boxes from the recording at 69.08-69.61 s (720x1280): an empty arena, yet the detector reported these.
        def unit(name, box):
            return SimpleNamespace(coasted=False, name=name, box=box)
        king = unit("king-tower", [292, 79, 428, 224])
        furniture = [king, unit("the-log", [73, 517, 198, 554]), unit("tesla-evolution", [330, 207, 397, 266]),
                     unit("dark-prince", [369, 177, 423, 258])]
        self.assertEqual(capture.opening_activity(furniture), [])
        telemetry = self.telemetry()
        self.look(telemetry, 69.08, 176, units=furniture)
        self.look(telemetry, 69.34, 176, units=furniture)
        self.assertEqual(telemetry.history_status, "screen_since_opening")
        walking = unit("hog-rider", [500, 600, 560, 680])
        self.assertEqual(capture.opening_activity(furniture + [walking]), [walking])

    def test_a_match_whose_opening_went_by_is_joined_on_a_steady_clock(self):
        telemetry = self.telemetry()
        for elapsed, clock in ((80.0, 150), (80.3, 150), (80.8, 149)):
            self.look(telemetry, elapsed, clock)
        self.assertEqual(telemetry.history_status, "match_opening_not_observed")
        row = self.look(telemetry, 81.1, 149)
        self.assertEqual(telemetry.history_status, "screen_since_opening")
        self.assertEqual((row["public_opening_evidence"], telemetry.partial), ("joined_late", "joined_late"))
        self.assertEqual(telemetry.tracker.start_match.call_args.args, (149, 149 + 120))

    def test_a_jumping_clock_joins_nothing(self):
        telemetry = self.telemetry()
        for elapsed, clock in ((80.0, 150), (80.6, 90), (81.2, 149), (81.9, 60)):
            self.look(telemetry, elapsed, clock)
        self.assertEqual(telemetry.history_status, "match_opening_not_observed")

    def test_a_gap_in_the_history_does_not_end_the_match(self):
        telemetry = self.telemetry()
        telemetry.history_status = "screen_since_opening"
        telemetry.history_status = "partial_after_gap"
        self.assertEqual((telemetry.history_status, telemetry.partial), ("screen_since_opening", "partial_after_gap"))
        telemetry.history_status = "match_opening_not_observed"
        self.assertIsNone(telemetry.partial)

    def test_the_clock_must_not_jump_between_the_two_readings(self):
        telemetry = self.telemetry()
        self.look(telemetry, 68.61, 177)
        self.look(telemetry, 68.9, 174)
        self.assertEqual(telemetry.history_status, "match_opening_not_observed")


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class FullElixirMessageTest(unittest.TestCase):
    """6.9.88: "Elixir bar is full!" covers the bar clashai.battle.in_battle reads (recording tc1 76.51-76.84 s, live
    2026-12-06 15:48 56.55-57.07 s); the hand bar continues a live match instead of opening a history gap."""

    def telemetry(self, status="screen_since_opening", anchor=(156, 56.28), hand_bar=True):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.history_status = status
        telemetry.clock = SimpleNamespace(anchor=anchor)
        telemetry.hand_bar = lambda img: hand_bar
        return telemetry

    def continued(self, telemetry, elapsed):
        from unittest.mock import patch
        with patch.object(capture.AutomaticTelemetry, "full_elixir_hud", return_value=False):
            return telemetry.full_elixir_hud(object(), elapsed)

    def test_the_hand_bar_continues_a_live_match(self):
        self.assertTrue(self.continued(self.telemetry(), 57.07))

    def test_not_without_a_recent_clock(self):
        self.assertFalse(self.continued(self.telemetry(), 57.5))          # clock confirmed 1.22 s ago

    def test_not_before_the_opening_was_seen(self):
        self.assertFalse(self.continued(self.telemetry(status="match_opening_not_observed"), 56.5))

    def test_not_without_the_hand_bar(self):
        self.assertFalse(self.continued(self.telemetry(hand_bar=False), 56.5))
        unset = self.telemetry()
        unset.hand_bar = None
        self.assertFalse(self.continued(unset, 56.5))


if __name__ == "__main__":
    unittest.main()
