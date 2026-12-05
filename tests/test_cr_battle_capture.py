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
        telemetry.history_status, telemetry.opening_ocr = "screen_since_opening", None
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


if __name__ == "__main__":
    unittest.main()
