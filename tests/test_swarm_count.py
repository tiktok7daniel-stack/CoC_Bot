"""6.9.80: Skeleton Army is told from Skeletons by how many skeletons are born together, and the label stays."""
import os
import sys
import unittest
from collections import namedtuple
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
sys.path.insert(0, str(SRC))
from royale.perception.history import SwarmCount

try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path.insert(0, str(CLASH_AI))
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
    from cr_bot.domain.game_state import Match
    from cr_bot.trackers.enemy_cards.tracker import EnemyCardTracker
    from cr_bot.vision.units import detection_from_dict
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    EnemyCardTracker = None

Unit = namedtuple("Unit", "track_id name enemy box coasted")


@unittest.skipIf(EnemyCardTracker is None, "local Clash-AI runtime not available")
class SwarmCountTest(unittest.TestCase):
    def setUp(self):
        self.tracker = EnemyCardTracker(debug=False)
        self.tracker.start_match(150, 270, now_s=0)
        self.swarms = SwarmCount()

    def skeleton(self, track, i):
        x, y = 300 + (track % 5) * 30, 700 + (track // 5) * 30 + i * 10
        return x, y

    def frame(self, i, tracks):
        """One frame: the tracker sees track 0; SwarmCount sees every skeleton in `tracks`."""
        x, y = self.skeleton(0, i)
        box = dict(class_name="skeleton", team="enemy", confidence=.9, x1=x - 20, y1=y - 20, x2=x + 20, y2=y + 20,
                   center_x=x, center_y=y, track_id=0)
        # The tracker records a skeleton only on a fresh enemy deploy clock under it.
        clocks = [dict(class_name="clock", team="enemy", confidence=.9, x1=x - 25, y1=y + 35, x2=x + 25, y2=y + 85,
                       center_x=x, center_y=y + 60)] if i < 2 else []
        self.tracker.update(270 - i * .25, [Match(detection_from_dict(box), None)], clocks, now_s=i * .25)
        units = [Unit(t, "skeleton", True, (sx - 20, sy - 20, sx + 20, sy + 20), False)
                 for t in tracks for sx, sy in [self.skeleton(t, i)]]
        return self.swarms.update(self.tracker, i * .25, units, 1080)

    def cards(self):
        return [play.card for play in self.tracker.detected_card_plays]

    def test_a_large_group_is_skeleton_army_and_charges_its_cost(self):
        changes = []
        for i in range(8):
            changes += self.frame(i, range(10))
        self.assertEqual(self.cards(), ["skeleton-army"])
        self.assertEqual(changes, [(0, "skeletons", "skeleton-army")])
        self.assertEqual(self.tracker.detected_card_plays[0].cost, 3)

    def test_the_label_survives_the_trackers_own_revision(self):
        for i in range(8):
            self.frame(i, range(10))
        elixir = self.tracker.elixir_enemy_est
        for i in range(8, 20):
            self.frame(i, [0])
        self.assertEqual(self.cards(), ["skeleton-army"])
        self.assertGreaterEqual(self.tracker.elixir_enemy_est, elixir)   # no second charge, no refund

    def test_three_skeletons_stay_skeletons(self):
        for i in range(8):
            self.frame(i, range(3))
        self.assertEqual(self.cards(), ["skeletons"])

    def test_skeletons_born_later_do_not_count(self):
        for i in range(8):
            self.frame(i, [0] if i < 6 else range(10))
        self.assertEqual(self.cards(), ["skeletons"])


if __name__ == "__main__":
    unittest.main()
