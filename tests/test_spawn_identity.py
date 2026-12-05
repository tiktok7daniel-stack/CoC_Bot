import unittest
from dataclasses import dataclass

from royale.perception.identity import FIRST_ID, SpawnIdentity


@dataclass(frozen=True)
class Unit:
    track_id: int
    enemy: bool
    box: tuple
    coasted: bool = False


# Recorded match hog26-phone-20261203-214554, frames 8513-9070 (1216 px wide): firecracker track 248 is lost after
# frame 8920, an enemy deploy clock appears at frame 8995 and the tracker hands 248 to the Mega Knight standing on it.
CLOCK = (True, (211, 736, 292, 828))
FIRECRACKER = Unit(248, True, (240, 680, 360, 810))
MEGA_KNIGHT = Unit(248, True, (196, 647, 326, 807))


class SpawnIdentityTest(unittest.TestCase):
    def setUp(self):
        self.spawns = SpawnIdentity()
        self.spawns.update(141.9, [Unit(248, True, (330, 380, 430, 520))], [], 1216)   # born at frame 8513
        self.spawns.update(148.7, [FIRECRACKER], [], 1216)                              # last seen at frame 8920

    def test_lost_identity_reappearing_on_a_fresh_clock_is_split(self):
        self.spawns.update(149.9, [], [CLOCK], 1216)
        units, splits = self.spawns.update(151.2, [MEGA_KNIGHT], [CLOCK], 1216)
        self.assertEqual(splits, [(248, FIRST_ID)])
        self.assertEqual(units[0].track_id, FIRST_ID)
        later, again = self.spawns.update(151.5, [MEGA_KNIGHT], [], 1216)
        self.assertEqual((later[0].track_id, again), (FIRST_ID, []))

    def test_newborn_on_the_clock_keeps_the_old_unit_intact(self):
        self.spawns.update(149.9, [Unit(300, True, (200, 660, 300, 760))], [CLOCK], 1216)
        units, splits = self.spawns.update(151.2, [MEGA_KNIGHT, Unit(300, True, (200, 660, 300, 760))], [CLOCK], 1216)
        self.assertEqual(splits, [])
        self.assertEqual(units[0].track_id, 248)

    def test_unit_visible_while_the_clock_appeared_is_not_split(self):
        _, splits = self.spawns.update(149.9, [MEGA_KNIGHT], [CLOCK], 1216)
        self.assertEqual(splits, [])

    def test_other_team_and_stale_clock_are_ignored(self):
        self.spawns.update(149.9, [], [(False, CLOCK[1])], 1216)
        _, splits = self.spawns.update(151.2, [MEGA_KNIGHT], [], 1216)
        self.assertEqual(splits, [])
        self.spawns.update(152.0, [], [CLOCK], 1216)
        _, splits = self.spawns.update(153.6, [MEGA_KNIGHT], [], 1216)
        self.assertEqual(splits, [])

    def test_our_own_clock_never_splits(self):
        ours = Unit(248, False, MEGA_KNIGHT.box)
        self.spawns.update(148.7, [Unit(248, False, FIRECRACKER.box)], [], 1216)
        self.spawns.update(149.9, [], [(False, CLOCK[1])], 1216)
        _, splits = self.spawns.update(151.2, [ours], [(False, CLOCK[1])], 1216)
        self.assertEqual(splits, [])

    def test_unit_beside_the_clock_is_not_split(self):
        self.spawns.update(149.9, [], [CLOCK], 1216)
        _, splits = self.spawns.update(151.2, [Unit(248, True, (320, 672, 407, 799))], [CLOCK], 1216)
        self.assertEqual(splits, [])


if __name__ == "__main__":
    unittest.main()
