"""6.9.74: a troop whose level badge shows no HP bar beside it is at full health."""
import os
import sys
import unittest
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path[:0] = [str(SRC), str(CLASH_AI)]
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    _load_upstream = None
if _load_upstream is not None:
    from royale.perception.unit_health import full_health
else:                                    # pragma: no cover
    full_health = None


def box(name, team, x1, y1, x2, y2, confidence=0.9, track=None):
    return dict(class_name=name, team=team, confidence=confidence, x1=x1, y1=y1, x2=x2, y2=y2,
                center_x=(x1 + x2) / 2, center_y=(y1 + y2) / 2, track_id=track)


WITCH = box("witch", "enemy", 200, 700, 330, 830, track=7)
BADGE = box("bar-level", "enemy", 250, 665, 285, 705)


@unittest.skipIf(full_health is None, "local Clash-AI runtime not available")
class FullHealthTest(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((2400, 1080, 3), (170, 200, 230), np.uint8)    # light arena floor

    def test_badge_without_a_bar_means_full_health(self):
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE], {}), {"7": 1.0})

    def test_a_detected_or_painted_bar_beside_the_badge_blocks_it(self):
        bar = box("bar", "enemy", 287, 673, 360, 697)
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE, bar], {}), {})
        self.frame[672:700, 288:345] = (40, 40, 200)                         # red fill no detector saw
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE], {}), {})

    def test_measured_units_and_other_teams_are_left_alone(self):
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE], {"7": 0.4}), {})
        self.assertEqual(full_health(self.frame, [dict(WITCH, team="ally")], [BADGE], {}), {})

    def test_a_badge_two_troops_could_own_is_not_used(self):
        twin = box("skeleton", "enemy", 210, 698, 320, 826, track=8)
        self.assertEqual(full_health(self.frame, [WITCH, twin], [BADGE], {}), {})

    def test_a_second_badge_near_the_head_is_judged_with_it(self):
        # 6.9.87: whichever of two bar-less badges is the troop's own, it shows no damage (a Giant beside a small
        # troop, LDPlayer Training Camp 2026-12-06); a bar beside either one, or two equally close, is not guessed.
        other = box("bar-level", "enemy", 230, 600, 265, 640)
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE, other], {}), {"7": 1.0})
        bar = box("bar", "enemy", 267, 608, 340, 632)
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE, other, bar], {}), {})
        twin = box("bar-level", "enemy", 252, 667, 287, 707)
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE, twin], {}), {})

    def test_a_closer_marker_of_the_other_team_means_the_team_label_is_doubtful(self):
        # Our own troop in the enemy half, labelled enemy by the detector, under its own blue bar.
        ours = box("bar", "ally", 235, 700, 300, 722)
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE, ours], {}), {})
        blue_badge = box("bar-level", "ally", 245, 690, 280, 730)
        self.assertEqual(full_health(self.frame, [WITCH], [BADGE, blue_badge], {}), {})

    def test_a_badge_away_from_the_head_belongs_to_another_troop(self):
        middle = box("bar-level", "enemy", 250, 735, 285, 775)
        above = box("bar-level", "enemy", 250, 600, 285, 640)
        self.assertEqual(full_health(self.frame, [WITCH], [middle], {}), {})
        self.assertEqual(full_health(self.frame, [WITCH], [above], {}), {})

    def test_weak_badges_and_untracked_units_are_ignored(self):
        self.assertEqual(full_health(self.frame, [WITCH], [dict(BADGE, confidence=0.6)], {}), {})
        self.assertEqual(full_health(self.frame, [dict(WITCH, track_id=None)], [BADGE], {}), {})


if __name__ == "__main__":
    unittest.main()
