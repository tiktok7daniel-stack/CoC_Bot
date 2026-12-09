"""6.9.97: what CR-Bot is given when something is not read."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
sys.path.insert(0, str(SRC))
from royale.crbot_contract import ElixirGuard, LastSeen, known_unit
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path.insert(1, str(CLASH_AI))
    from royale import cr_battle_capture as capture
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    capture = None


class ElixirGuardTest(unittest.TestCase):
    def test_a_jump_to_ten_after_a_play_is_doubted_and_a_fall_is_not(self):
        guard = ElixirGuard()
        self.assertTrue(guard.accept(6.0, 1.0))
        self.assertTrue(guard.accept(2.0, 1.25))
        self.assertFalse(guard.accept(10.0, 1.5))
        self.assertTrue(guard.accept(2.1, 1.75))

    def test_a_jump_read_twice_is_believed(self):
        guard = ElixirGuard()
        guard.accept(0.5, 1.0)
        self.assertFalse(guard.accept(5.0, 1.25))
        self.assertTrue(guard.accept(5.1, 1.5))


class LastSeenTest(unittest.TestCase):
    def test_a_tower_never_read_stays_unread(self):
        seen = LastSeen()
        seen.fill_towers([100, None, 300, 400, None, 600])
        self.assertEqual(seen.fill_towers([None, None, 250, 400, 900, 600]), ([100, None, 250, 400, 900, 600], [0]))

    def test_a_unit_keeps_its_own_last_hp_only(self):
        seen = LastSeen()
        seen.fill_units([(1, "giant", True)], {"1": 0.4})
        self.assertEqual(seen.fill_units([(1, "giant", True), (2, "bat", True)], {}),
                         ({"1": 0.4}, {"1": "last_seen", "2": "no_bar_unhurt"}))
        self.assertEqual(seen.fill_units([(1, "knight", True)], {})[0], {})


class KnownUnitTest(unittest.TestCase):
    def test_names(self):
        cards, aliases = {"tesla", "skeletons"}, {"skeleton": "skeletons"}
        self.assertEqual(known_unit("tesla-evolution", cards, aliases), "tesla")
        self.assertEqual(known_unit("skeleton", cards, aliases), "skeleton")
        self.assertIsNone(known_unit("signpost", cards, aliases))


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class MemoryTest(unittest.TestCase):
    def neural(self):
        policy = SimpleNamespace(previous_time=10.0, resets=0)
        policy.reset = lambda: setattr(policy, "resets", policy.resets + 1)
        return capture.FarmerNeural(policy, None, None, None), policy

    def look(self, neural, elapsed):
        row = {}

        def analyze(self, img, number, elapsed, slots, elixir, units, row, hud_boxes=()):
            self.reset_recurrent()
            row["recurrent_reset"] = "gap_between_admitted_samples"
        with patch.object(capture.NeuralAnalysis, "analyze", analyze):
            neural.analyze(None, 1, elapsed, [], 0, [], row)
        return row

    def test_kept_through_unused_looks_and_cleared_after_a_long_gap_or_a_match(self):
        neural, policy = self.neural()
        self.assertEqual((self.look(neural, 13.0), policy.resets), ({}, 0))
        self.assertIn("recurrent_reset", self.look(neural, 20.0))
        self.assertEqual(policy.resets, 1)
        neural.reset()
        self.assertEqual(policy.resets, 2)


if __name__ == "__main__":
    unittest.main()
