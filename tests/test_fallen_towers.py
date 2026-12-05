"""6.9.73: a princess tower counts as destroyed only on continuous on-screen evidence."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.perception.towers import FallenTowers

ALIVE = [4424, None, 4424, 4032, None, 4032]
GONE = [None, 7032, 4424, 4032, None, 4032]


class FallenTowersTest(unittest.TestCase):
    def setUp(self):
        self.towers = FallenTowers()
        self.towers.update(0.0, ALIVE, {0, 2, 3, 5}, (False, False))

    def watch(self, hp=GONE, bars=frozenset({2, 3, 5}), kings=(True, False), start=0.25, seconds=2.5, step=0.25):
        out = None
        for n in range(int(seconds / step) + 1):
            out = self.towers.update(start + n * step, hp, bars, kings)
        return out

    def test_missing_bar_and_hp_with_an_awake_king_becomes_zero(self):
        self.assertEqual(self.watch(), [0, 7032, 4424, 4032, None, 4032])

    def test_a_short_disappearance_stays_unread(self):
        self.assertIsNone(self.watch(seconds=1.5)[0])

    def test_a_visible_bar_or_sleeping_king_stays_unread(self):
        self.assertIsNone(self.watch(bars={0, 2, 3, 5})[0])
        self.assertIsNone(self.watch(kings=(False, True), start=10)[0])

    def test_a_tower_never_read_alive_stays_unread(self):
        self.towers = FallenTowers()
        self.assertIsNone(self.watch()[0])

    def test_an_observation_gap_restarts_the_evidence(self):
        self.watch(seconds=1.5)
        self.assertIsNone(self.towers.update(9.0, GONE, {2, 3, 5}, (True, False))[0])

    def test_unreadable_side_restarts_the_evidence(self):
        self.watch()
        self.assertIsNone(self.towers.update(3.0, GONE, {2, 3, 5}, (True, False), hidden=(0, 1, 2))[0])
        self.assertIsNone(self.towers.update(3.25, GONE, {2, 3, 5}, (True, False))[0])

    def test_a_new_reading_overrides_the_verdict(self):
        self.watch()
        self.assertEqual(self.towers.update(3.0, ALIVE, {0, 2, 3, 5}, (True, False))[0], 4424)


if __name__ == "__main__":
    unittest.main()
