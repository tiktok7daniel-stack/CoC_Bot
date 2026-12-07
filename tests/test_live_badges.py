import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from royale import team_color as T  # noqa: E402
from royale.box_tracker import BoxTracker  # noqa: E402

RED, BLUE = (148, 30, 66), (64, 150, 215)


def picture(*badges):
    """The grass, with level badges as the game draws them (720 pixels wide: a white number on the team's colour)."""
    img = np.full((1280, 720, 3), (140, 190, 70), np.uint8)
    for x, y, color in badges:
        cv2.rectangle(img, (x - 10, y - 11), (x + 10, y + 11), color, -1)
        cv2.putText(img, "15", (x - 8, y + 5), cv2.FONT_HERSHEY_SIMPLEX, .4, (255, 255, 255), 2)
    return img


class BadgesTest(unittest.TestCase):
    def test_a_badge_says_whose_its_unit_is(self):
        found = T.badges(picture((200, 300, RED), (500, 700, BLUE)))
        self.assertEqual(sorted((round(x / 20), round(y / 20), ours) for x, y, ours in found), [(10, 15, False), (25, 35, True)])
        boxes = [(170, 310, 230, 390), (470, 710, 530, 790), (50, 900, 110, 980)]
        self.assertEqual(T.sides(boxes, found), [(False, False), (True, False), (None, True)])

    def test_a_coloured_body_or_the_river_is_no_badge(self):
        img = picture()
        img[600:640] = BLUE
        cv2.circle(img, (300, 300), 60, (220, 60, 40), -1)
        self.assertEqual(T.badges(img), [])

    def test_one_badge_is_one_units_only(self):
        found = [(200.0, 300.0, False)]
        self.assertEqual(T.sides([(170, 310, 230, 390), (185, 318, 245, 398)], found), [(False, False), (None, False)])

    def look(self, tracker, n, mine, bare=False):
        for _ in range(n):
            self.t += 1 / 30
            tracker.update([{"n": "giant", "m": mine, "bare": bare, "c": .9, "b": [.4, .4, .5, .5]}], self.t)
        return tracker.boxes_at(self.t)[0]["m"]

    def test_one_wrong_badge_does_not_stay(self):
        self.t, tracker = 0.0, BoxTracker()
        self.assertTrue(self.look(tracker, 1, True))
        self.assertFalse(self.look(tracker, 6, False))
        self.assertEqual(len(tracker.tracks), 1)

    def test_no_badge_look_after_look_is_ours_only_where_none_could_hide(self):
        self.t, tracker = 0.0, BoxTracker()
        self.assertIsNone(self.look(tracker, 2, None, True))
        self.assertTrue(self.look(tracker, 15, None, True))
        self.t, tracker = 0.0, BoxTracker()
        self.assertIsNone(self.look(tracker, 40, None, False))


class DrawingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_letter_has_its_shape(self):
        from qt_ui.theme import ui_font
        metrics = QFontMetrics(ui_font(8))
        self.assertEqual([c for c in "ABCXYZabcxyz0189.-%" if not metrics.inFont(c)], [])

    def test_a_crowd_gets_one_name(self):
        from qt_ui.live_boxes import crowds
        bat = lambda x, mine=False: ({"n": "bat", "m": mine}, QRectF(x, 0, 20, 20), None)
        got = crowds([bat(0), bat(25), bat(50), bat(200), bat(30, True)])
        self.assertEqual(sorted(many for *_r, many in got), [1, 1, 3])


if __name__ == "__main__":
    unittest.main()
