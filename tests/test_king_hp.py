"""6.9.84: King tower HP read by BuildABot's digit model on the detected king bar (royale.perception.king_hp)."""
import os
import re
import unittest

import cv2

from royale.perception.king_hp import KingHealth, read_king_hp

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "royale_towers")
# king_<side>_<HP seen on screen>_<recording>_<frame>_<x1>_<y1>_<x2>_<y2>.png: a full-width strip of a frame scaled to
# 1080x2400 (as the telemetry reads it) and the KataCR king-tower-bar box inside the strip.
NAME = re.compile(r"king_(own|enemy)_(\d+)_\w+?_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)\.png")


def fixtures():
    for name in sorted(os.listdir(FIXTURES)):
        match = NAME.fullmatch(name)
        if match:
            side, hp, _, *box = match.groups()
            yield name, cv2.imread(os.path.join(FIXTURES, name)), side == "enemy", int(hp), tuple(map(int, box))


class ReadKingTest(unittest.TestCase):
    def test_recorded_king_bars_are_read(self):
        """Our reader returned 703, 4 and 2980 for the own King and nothing for the enemy King on these frames."""
        cases = list(fixtures())
        self.assertEqual(len(cases), 5)
        for name, strip, enemy, hp, box in cases:
            with self.subTest(name):
                self.assertEqual(read_king_hp(strip, box, enemy)[0], hp)

    def test_a_bar_without_a_number_is_unread(self):
        name, strip, enemy, _, (x1, y1, x2, y2) = next(fixtures())
        blank = strip.copy()
        blank[:] = blank[y1 + 5, x1 + 5]
        self.assertIsNone(read_king_hp(blank, (x1, y1, x2, y2), enemy)[0])


class KingHealthTest(unittest.TestCase):
    def test_both_readers_agreeing_are_taken(self):
        self.assertEqual(KingHealth().update("own", 4212, 4212), 4212)

    def test_a_dropped_digit_loses_to_the_longer_reading(self):
        health = KingHealth()
        self.assertEqual(health.update("own", 703, 7032), 7032)       # ours dropped the last digit
        self.assertEqual(health.update("own", 1854, 854), 1854)       # the digit model dropped the first

    def test_same_length_readings_take_the_digit_model(self):
        """5060 / 6060 and 4044 / 4644: our reader's misreads, checked by eye."""
        self.assertEqual(KingHealth().update("own", 5060, 6060), 6060)

    def test_one_reader_alone_is_taken(self):
        health = KingHealth()
        self.assertEqual(health.update("enemy", None, 1449), 1449)
        self.assertEqual(health.update("own", 2980, None), 2980)

    def test_a_reading_far_below_the_last_hp_needs_both_readers(self):
        """A dropped digit on a single reader (75 for 1752, 4 for 4212) is not taken as the King's HP."""
        health = KingHealth()
        health.update("own", 4212, 4212)
        self.assertIsNone(health.update("own", 4, None))
        self.assertIsNone(health.update("own", None, 75))
        self.assertEqual(health.update("own", 4100, 4100), 4100)
        self.assertEqual(health.update("own", 600, 600), 600)          # both readers: a real big hit

    def test_sides_are_kept_apart_and_reset_forgets(self):
        health = KingHealth()
        health.update("own", 4212, 4212)
        self.assertEqual(health.update("enemy", 400, None), 400)
        health.reset()
        self.assertEqual(health.update("own", 400, None), 400)

    def test_nothing_read_is_unknown(self):
        self.assertIsNone(KingHealth().update("own", None, None))


if __name__ == "__main__":
    unittest.main()
