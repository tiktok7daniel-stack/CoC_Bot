"""6.9.86: troop health on recorded frames (1080x2400 crops, boxes as the 6.9.85 replay recorded them)."""
import os
import sys
import unittest
from collections import namedtuple
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
FIXTURES = Path(__file__).parent / "fixtures/royale_units"
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path[:0] = [str(SRC), str(CLASH_AI)]
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
    from royale import cr_battle_capture as capture
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    capture = None


def frame(name):
    """The recorded crop placed back where it was in its 1080x2400 frame (offset in the file name)."""
    import cv2

    crop = cv2.imread(str(FIXTURES / name))
    x0, y0 = map(int, name[:-4].split("_")[-2:])
    image = np.zeros((2400, 1080, 3), np.uint8)
    image[y0:y0 + crop.shape[0], x0:x0 + crop.shape[1]] = crop
    return image


def box(class_name, team, x1, y1, x2, y2, confidence, track_id=None):
    return dict(class_name=class_name, team=team, confidence=confidence, x1=x1, y1=y1, x2=x2, y2=y2,
                center_x=(x1 + x2) / 2, center_y=(y1 + y2) / 2, track_id=track_id)


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class SeatHealthTest(unittest.TestCase):
    def telemetry(self):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.farmer_health, telemetry.marked = {}, set()
        return telemetry

    def test_a_bar_seated_on_the_cannon_is_not_given_to_the_musketeer_beside_it(self):
        # phone1203a 11738: 6.9.85 gave the Musketeer the Cannon's bar (0.34) and the Cannon nothing.
        cannon = box("cannon", "ally", 320, 1153, 464, 1312, .93, 338)
        musketeer = box("musketeer", "ally", 472, 1106, 544, 1218, .78, 417)
        hud = [box("bar-level", "ally", 334, 1134, 364, 1169, .88), box("bar", "ally", 361, 1139, 460, 1162, .86)]
        health = self.telemetry()._health(frame("phone1203a_11738_200_946.png"), [cannon, musketeer], hud)
        self.assertNotIn("417", health)
        self.assertAlmostEqual(health["338"], 0.34, delta=.05)

    def test_our_troop_with_no_bar_over_it_is_unhurt(self):
        # phone1203b 1381: our Skeleton shows no badge or bar (the bar below its feet is an enemy troop's).
        skeleton = box("skeletons", "ally", 189, 1146, 242, 1208, .76, 68)
        hud = [box("bar-level", "enemy", 156, 1192, 189, 1229, .88), box("bar", "enemy", 187, 1196, 253, 1219, .84)]
        telemetry = self.telemetry()
        self.assertEqual(telemetry._health(frame("phone1203b_1381_69_986.png"), [skeleton], hud), {"68": 1.0})
        self.assertEqual(telemetry.farmer_health, {"68": "unmarked"})

    def test_a_damaged_troop_whose_bar_no_detector_boxed_stays_unread(self):
        # phone1203b 2340: the Witch's bar (0.78) is on screen; without its box she is not taken as unhurt, and
        # once seen with it she is never taken as unhurt again, even where no bar shows.
        witch = box("witch", "enemy", 224, 554, 332, 673, .79, 102)
        badge = box("bar-level", "enemy", 244, 514, 275, 550, .87)
        telemetry = self.telemetry()
        self.assertEqual(telemetry._health(frame("phone1203b_2340_104_394.png"), [witch], [badge]), {})
        self.assertEqual(telemetry._health(np.zeros((2400, 1080, 3), np.uint8), [witch], []), {})

    def test_an_enemy_bar_in_this_phones_pink_red_is_read_as_its_fill(self):
        # phone1203a 7617: the Witch's bar is 0.8 full; 6.9.85 read 0.04 (fill hue just below CR-Bot's H 170).
        witch = box("witch", "enemy", 195, 703, 312, 821, .95, 72)
        hud = [box("bar-level", "enemy", 217, 671, 250, 707, .88), box("bar", "enemy", 245, 676, 314, 699, .83)]
        health = self.telemetry()._health(frame("phone1203a_7617_135_623.png"), [witch], hud)
        self.assertAlmostEqual(health["72"], 0.8, delta=.06)

    def test_a_light_pink_enemy_bar_is_read_as_its_fill(self):
        # phone1203b 1334: a bar about 0.78 full; 6.9.85 read 0 and left the troop unread.
        rascal = box("rascal-boy", "enemy", 118, 1121, 249, 1256, .95, 60)
        hud = [box("bar-level", "enemy", 147, 1105, 178, 1139, .91), box("bar", "enemy", 174, 1110, 242, 1132, .79)]
        health = self.telemetry()._health(frame("phone1203b_1334_58_1041.png"), [rascal], hud)
        self.assertAlmostEqual(health["60"], 0.78, delta=.06)

    def test_a_troop_the_detector_is_unsure_of_or_a_building_is_not_taken_as_unhurt(self):
        image = frame("phone1203b_1381_69_986.png")
        skeleton = box("skeletons", "ally", 189, 1146, 242, 1208, .6, 68)
        cannon = box("cannon", "ally", 189, 1146, 242, 1208, .9, 69)
        self.assertEqual(self.telemetry()._health(image, [skeleton, cannon], []), {})


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class ArenaUnitsTest(unittest.TestCase):
    Unit = namedtuple("Unit", "name box track_id enemy conf coasted")

    def test_spells_and_screen_furniture_are_not_units(self):
        # phone1203b (1216x2688): a sign beside the timer read as a Heal Spirit for 51 s; Arrows over our side.
        sign = self.Unit("heal-spirit", (954, 130, 1190, 281), 14, True, .8, False)
        arrows = self.Unit("arrows", (24, 1328, 413, 1875), 21, False, .42, False)
        log = self.Unit("the-log", (80, 1200, 300, 1300), 28, True, .6, False)
        skeleton = self.Unit("skeleton", (189, 1146, 242, 1208), 68, False, .76, False)
        kept, excluded = capture.arena_units([sign, arrows, log, skeleton], (2688, 1216, 3))
        self.assertEqual(kept, [skeleton])
        self.assertEqual(excluded, [["heal-spirit", 14, "off_arena"], ["arrows", 21, "spell"], ["the-log", 28, "spell"]])


if __name__ == "__main__":
    unittest.main()
