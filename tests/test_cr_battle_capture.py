"""6.9.71: Clash Farmer's CR-Bot capture additions, run against the installed local Clash-AI runtime."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path[:0] = [str(SRC), str(CLASH_AI)]
    import numpy as np
    from royale import cr_battle_capture as capture
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    capture = None


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class ElixirMeterFlagTest(unittest.TestCase):
    def read(self, flag):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.history_status, telemetry.opening_ocr, telemetry.supplement = "screen_since_opening", None, None
        telemetry.clock = capture.ReviewedScreenCountdown()
        result = ({"elixir_display": None, "elixir_bar_verified": flag}, "tracker")
        with patch.object(capture.AutomaticTelemetry, "read", return_value=result):
            return telemetry.read(None, 1.0, [], [], [], (), None, {})

    def test_numpy_verdict_of_the_meter_check_is_a_plain_bool_for_the_policy_gate(self):
        telemetry, tracker = self.read(np.True_)
        self.assertIs(telemetry["elixir_bar_verified"], True)
        self.assertEqual(tracker, "tracker")

    def test_an_unverified_meter_stays_unverified(self):
        self.assertIs(self.read(np.False_)[0]["elixir_bar_verified"], False)


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class NarrowCountdownTest(unittest.TestCase):
    """6.9.72: the released readers lose the countdown while it shows narrow digits such as 1:11."""

    @classmethod
    def setUpClass(cls):
        from clashai.neural_telemetry import _load_upstream

        _load_upstream()

    def frame(self, crop=None):
        frame = np.zeros((2400, 1080, 3), np.uint8)
        if crop is not None:
            frame[56:108, 934:1053] = crop
        return frame

    def test_narrow_digits_are_read_from_the_fixed_timer_position(self):
        import cv2

        crop = cv2.imread(str(Path(__file__).parent / "fixtures/timer_1_11.png"))
        self.assertEqual(capture.visible_timer(self.frame(crop)), ("1:11", "1:11", False))

    def test_a_blank_timer_position_stays_unread(self):
        from cr_bot.vision import timer

        original, expert, _ = capture.visible_timer(self.frame())
        self.assertEqual([timer.parse_time_left_s(original), timer.parse_time_left_s(expert)], [0, 0])


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class TrackerUnitNameTest(unittest.TestCase):
    """6.9.80: the opponent-card tracker gets detector unit names; the policy's plural card names map to no card."""

    def test_swarm_units_keep_their_detector_name(self):
        from collections import namedtuple
        from cr_bot.trackers.enemy_cards.tracker import DIRECT_UNIT_TO_CARD

        Unit = namedtuple("Unit", "name box track_id enemy conf")
        img = np.zeros((2400, 1080, 3), np.uint8)
        for name in ("skeleton", "bat", "archer", "minion"):
            box = capture.FarmerTelemetry._box(Unit(name, (10, 10, 50, 50), 3, True, .9), img)
            self.assertEqual(box["class_name"], name)
        self.assertEqual(DIRECT_UNIT_TO_CARD["skeleton"], "skeletons")


if __name__ == "__main__":
    unittest.main()
