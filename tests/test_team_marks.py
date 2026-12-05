"""6.9.75: a troop's team follows the colour of its own level badge (blue: ours, red: theirs)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    import cv2
except ImportError:                      # pragma: no cover - opencv is optional on bare runners
    cv2 = None
if cv2 is not None:
    from royale.perception.teams import TeamMarks

BLUE, RED = (230, 120, 20), (30, 30, 220)
BADGE = (250, 665, 285, 705)             # 1080x2400 frame: at the head of the troop below
TROOP = (200, 700, 330, 830)


def frame(colour=BLUE, badge=BADGE):
    img = np.full((2400, 1080, 3), (170, 200, 230), np.uint8)
    cv2.rectangle(img, badge[:2], badge[2:], colour, -1)
    return img


@unittest.skipIf(cv2 is None, "opencv not installed")
class TeamMarksTest(unittest.TestCase):
    def watch(self, frames=3, name="hog-rider", enemy=True, colour=BLUE, marks=(BADGE,), towers=(), others=()):
        marks_ = TeamMarks()
        out = {}
        for _ in range(frames):
            out = marks_.read(frame(colour), [(7, name, enemy, TROOP), *others], list(marks), list(towers))
        return out

    def test_our_troop_labelled_enemy_under_a_blue_badge_becomes_ours(self):
        self.assertEqual(self.watch(), {7: False})
        self.assertEqual(self.watch(enemy=False, colour=RED), {7: True})

    def test_agreement_or_too_few_frames_changes_nothing(self):
        self.assertEqual(self.watch(enemy=False), {})
        self.assertEqual(self.watch(frames=2), {})

    def test_spells_and_tower_badges_are_ignored(self):
        self.assertEqual(self.watch(name="zap"), {})
        self.assertEqual(self.watch(towers=[(150, 600, 400, 720)]), {})

    def test_a_badge_another_troop_could_own_is_not_used(self):
        twin = (8, "skeleton", True, (210, 698, 320, 826))
        self.assertEqual(self.watch(others=[twin]), {})

    def test_an_unclear_colour_is_no_evidence(self):
        self.assertEqual(self.watch(colour=(128, 128, 128)), {})


if __name__ == "__main__":
    unittest.main()
