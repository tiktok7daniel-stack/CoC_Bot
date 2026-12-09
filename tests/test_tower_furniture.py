"""6.9.87: tower artwork read as units, and a deploy clock read as an active King (LDPlayer Training Camp, 2026-12-06)."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path[:0] = [str(SRC), str(CLASH_AI)]
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
    from royale import cr_battle_capture as capture
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    capture = None


def unit(track, name, enemy, box):
    return SimpleNamespace(track_id=track, name=name, enemy=enemy, box=box, coasted=False)


ENEMY_KING = unit(1, "king-tower", True, [292, 79, 428, 224])
OWN_KING = unit(2, "king-tower", False, [291, 807, 425, 920])


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class TowerFurnitureTest(unittest.TestCase):
    def test_a_still_detection_on_its_own_king_is_left_out_after_two_seconds(self):
        furniture = capture.TowerFurniture()
        gate = unit(9, "dark-prince", True, [369, 177, 423, 258])
        towers = [ENEMY_KING, OWN_KING]
        self.assertEqual(furniture.split([gate], towers + [gate], 69.6), ([gate], []))
        self.assertEqual(furniture.split([gate], towers + [gate], 71.0), ([gate], []))
        self.assertEqual(furniture.split([gate], towers + [gate], 71.7), ([], [gate]))

    def test_a_unit_that_moves_or_stands_off_the_tower_is_kept(self):
        furniture = capture.TowerFurniture()
        giant = unit(11, "giant", True, [226, 44, 434, 142])
        towers = [ENEMY_KING, OWN_KING]
        furniture.split([giant], towers + [giant], 80.0)
        walked = unit(11, "giant", True, [226, 64, 434, 162])
        self.assertEqual(furniture.split([walked], towers + [walked], 83.0), ([walked], []))
        field = unit(12, "musketeer", True, [300, 400, 360, 480])
        for elapsed in (80.0, 85.0):
            self.assertEqual(furniture.split([field], towers + [field], elapsed), ([field], []))

    def test_an_opponent_on_the_tower_keeps_a_still_defender(self):
        furniture = capture.TowerFurniture()
        defender = unit(9, "dark-prince", True, [369, 177, 423, 258])
        hog = unit(20, "hog-rider", False, [300, 150, 360, 230])
        everything = [ENEMY_KING, OWN_KING, defender, hog]
        for elapsed in (90.0, 93.0):
            kept, out = furniture.split([defender, hog], everything, elapsed)
        self.assertEqual(out, [])


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class KingActivationTest(unittest.TestCase):
    def telemetry(self, bar=None):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.kings = [False, False]
        telemetry.king_signal = {}
        telemetry._tower_bar_crop = lambda *_args: bar
        return telemetry

    def flag(self, telemetry, elapsed, enemy_signal):
        before = list(telemetry.kings)
        telemetry.now = elapsed
        telemetry.kings[1] |= enemy_signal
        hp = [4424, None, 4424, 4424, 3 if telemetry.kings[1] else None, 4424]
        details = {}
        active = telemetry._settle_kings(None, [], before, hp, details)
        return active, hp, details

    def test_a_one_second_deploy_clock_does_not_activate_the_king(self):
        telemetry = self.telemetry()
        for elapsed, signal in ((79.745, True), (79.778, True), (79.811, False), (79.844, True), (80.9, True)):
            active, hp, details = self.flag(telemetry, elapsed, signal)
            self.assertEqual(active, [False, False])
            self.assertIsNone(hp[4])
        self.assertEqual(details["enemy_king"]["rejection"], "king_activation_unconfirmed")

    def test_a_steady_signal_activates_the_king(self):
        telemetry = self.telemetry()
        for elapsed in (100.0, 100.5, 101.0, 101.4):
            active, _hp, _details = self.flag(telemetry, elapsed, True)
            self.assertEqual(active, [False, False])
        active, hp, _details = self.flag(telemetry, 101.6, True)
        self.assertEqual(active, [False, True])
        self.assertEqual(hp[4], 3)
        active, _hp, _details = self.flag(telemetry, 102.0, False)
        self.assertEqual(active, [False, True])          # latched once confirmed

    def test_a_detected_king_bar_activates_at_once(self):
        telemetry = self.telemetry(bar=object())
        active, _hp, _details = self.flag(telemetry, 110.0, True)
        self.assertEqual(active, [False, True])


if __name__ == "__main__":
    unittest.main()
