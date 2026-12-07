"""6.9.71: Clash Farmer's CR-Bot capture additions, run against the installed local Clash-AI runtime."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path[:0] = [str(SRC), str(CLASH_AI)]
    import numpy as np
    from royale import cr_battle_capture as capture
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    capture = None


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class ElixirDigitTest(unittest.TestCase):
    """6.9.82: recorded frame showing 1 elixir, where cr-bot's digit read 7 and the meter alone reads below 1."""

    def test_the_visible_one_bounds_the_meter(self):
        import cv2
        strip = cv2.imread(str(Path(__file__).parent / "fixtures/royale_elixir/elixir_1_Screenreco_1695.png"))
        bottom = cv2.resize(strip, (1216, round(strip.shape[0] * 1216 / 368)), interpolation=cv2.INTER_CUBIC)
        frame = np.zeros((2688, 1216, 3), np.uint8)
        frame[-bottom.shape[0]:] = bottom
        self.assertTrue(1.0 <= capture.visible_elixir(frame) <= 1.9)

    def test_upstream_digit_checks_use_the_shared_reader(self):
        stop = type("Stop", (), {"is_set": lambda self: True})()
        with patch.object(capture, "verify_models", side_effect=RuntimeError("stop here")), \
                patch.object(capture.neural_telemetry, "_visible_elixir", None), \
                patch.object(capture.neural_telemetry, "_verified_bar_elixir", None), \
                patch.object(capture.neural_module, "visual_observation", None), \
                patch.object(capture.neural_telemetry, "_visible_timer", None), \
                patch.object(capture.battle, "read_elixir", None):
            with self.assertRaises(RuntimeError):
                capture.run_automatic(None, stop, lambda message: None)
            self.assertIs(capture.neural_telemetry._visible_elixir, capture.shared_elixir.read_digit_scored)


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class EvolutionSlotTest(unittest.TestCase):
    """6.9.83: a base Cannon below the evolution header (pips empty) was refused as an unsupported form."""

    @classmethod
    def setUpClass(cls):
        import cv2

        strip = cv2.imread(str(Path(__file__).parent /
                               "fixtures/royale_cards/hand_skeletons_ice-spirit_fireball_cannon-evo-slot_8152.png"))
        bottom = cv2.resize(strip, (1080, round(strip.shape[0] * 1080 / 368)), interpolation=cv2.INTER_CUBIC)
        cls.frame = np.zeros((2400, 1080, 3), np.uint8)
        cls.frame[-bottom.shape[0]:] = bottom
        cls.recognition = capture.FarmerRecognition()

    def test_the_base_cannon_in_the_evolution_slot_is_read(self):
        slots = self.recognition.read(self.frame)
        self.assertEqual([slot.status for slot in slots], ["recognized"] * 4)
        self.assertEqual(slots[3].card, "cannon")

    def test_an_unsure_deck_card_named_by_its_art_too_is_read(self):
        """6.9.85: our classifier gave the Ice Golem 0.82 (below 0.95); the art match names the same card."""
        import cv2

        strip = cv2.imread(str(Path(__file__).parent /
                               "fixtures/royale_cards/hand_musketeer_ice-golem_fireball_cannon_7344.png"))
        frame = np.zeros((2688, 1216, 3), np.uint8)
        frame[-strip.shape[0]:] = strip
        slots = self.recognition.read(frame)
        self.assertEqual([slot.card for slot in slots], ["musketeer", "ice-golem", "fireball", "cannon"])
        self.assertEqual(slots[1].status, "recognized_art_agreed")

    def test_explicit_evolution_labels_stay_unsupported(self):
        self.recognition._form_frame, self.recognition._form_slot = self.frame, 4
        self.assertTrue(self.recognition._unsupported_form("evo-cannon", None))


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class KingHpTest(unittest.TestCase):
    """6.9.84: recorded King bars where the released reader gave 703 (own, 7032 on screen) and nothing (enemy 1449)."""

    @staticmethod
    def frame_with(name, row):
        import cv2
        import re

        strip = cv2.imread(str(Path(__file__).parent / "fixtures/royale_towers" / name))
        x1, y1, x2, y2 = map(int, re.findall(r"\d+", name)[-4:])
        frame = np.zeros((2400, 1080, 3), np.uint8)
        frame[row:row + strip.shape[0]] = strip
        return frame, dict(x1=x1, y1=y1 + row, x2=x2, y2=y2 + row, center_x=(x1 + x2) / 2,
                           center_y=(y1 + y2) / 2 + row, confidence=.97, class_name="king-tower-bar")

    def telemetry(self):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.kings, telemetry.king_health = [True, True], capture.KingHealth()
        return telemetry

    def test_own_king_dropped_digit_is_replaced(self):
        frame, bar = self.frame_with("king_own_7032_phone1203a_11738_411_90_670_167.png", 1600)
        hp, details = [2828, 703, 4424, 3067, None, 4032], {"own_king": {"value": 703}}
        self.telemetry()._king_hp(frame, [dict(bar, team="ally")], hp, details)
        self.assertEqual(hp[1], 7032)
        self.assertEqual(details["own_king"]["source"], "king_digits")

    def test_enemy_king_number_above_its_bar_is_read(self):
        frame, bar = self.frame_with("king_enemy_1449_player_2545_410_90_665_118.png", 80)
        hp = [1400, None, 1400, 0, None, 1400]
        self.telemetry()._king_hp(frame, [dict(bar, team="enemy")], hp, {})
        self.assertEqual(hp[4], 1449)

    def test_no_bar_keeps_the_released_reading(self):
        hp = [2828, 7032, 4424, 3067, None, 4032]
        self.telemetry()._king_hp(np.zeros((2400, 1080, 3), np.uint8), [], hp, {})
        self.assertEqual(hp, [2828, 7032, 4424, 3067, None, 4032])

    def test_an_emote_over_our_side_keeps_the_own_king_unread_by_the_new_reader(self):
        frame, bar = self.frame_with("king_own_7032_phone1203a_11738_411_90_670_167.png", 1600)
        emote = dict(class_name="emote", team="ally", confidence=.9, center_x=500, center_y=1500)
        hp = [2828, 703, 4424, 3067, None, 4032]
        self.telemetry()._king_hp(frame, [dict(bar, team="ally"), emote], hp, {})
        self.assertEqual(hp[1], 703)


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class ElixirMeterFlagTest(unittest.TestCase):
    def read(self, flag):
        telemetry = capture.FarmerTelemetry.__new__(capture.FarmerTelemetry)
        telemetry.history_status, telemetry.opening_ocr, telemetry.supplement = "screen_since_opening", None, None
        telemetry.clock = capture.ReviewedScreenCountdown()
        telemetry.elixir_guard = capture.ElixirGuard()
        result = ({"elixir_display": None, "elixir_bar_verified": flag}, "tracker")
        with patch.object(capture.AutomaticTelemetry, "read", return_value=result):
            return telemetry.read(None, 1.0, [], [], [], (), None, {"elixir": 4.0})

    def test_numpy_verdict_of_the_meter_check_is_a_plain_bool_for_the_policy_gate(self):
        telemetry, tracker = self.read(np.True_)
        self.assertIs(telemetry["elixir_bar_verified"], True)
        self.assertEqual(tracker, "tracker")

    def test_an_unverified_meter_stays_unverified(self):
        self.assertIs(self.read(np.False_)[0]["elixir_bar_verified"], False)


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class NarrowCountdownTest(unittest.TestCase):
    """6.9.72: the released readers lose the countdown while it shows narrow digits such as 1:11."""

    @classmethod
    def setUpClass(cls):
        from clashai.neural_telemetry import _load_upstream

        _load_upstream()

    def frame(self, crop=None):
        frame = np.zeros((2400, 1080, 3), np.uint8)
        if crop is not None:
            frame[56:108, 934:1053] = crop
        return frame

    def test_narrow_digits_are_read_from_the_fixed_timer_position(self):
        import cv2

        crop = cv2.imread(str(Path(__file__).parent / "fixtures/timer_1_11.png"))
        self.assertEqual(capture.visible_timer(self.frame(crop)), ("1:11", "1:11", False))

    def test_a_blank_timer_position_stays_unread(self):
        from cr_bot.vision import timer

        original, expert, _ = capture.visible_timer(self.frame())
        self.assertEqual([timer.parse_time_left_s(original), timer.parse_time_left_s(expert)], [0, 0])


@unittest.skipIf(capture is None, "local Clash-AI runtime not available")
class TrackerUnitNameTest(unittest.TestCase):
    """6.9.80: the opponent-card tracker gets detector unit names; the policy's plural card names map to no card."""

    def test_swarm_units_keep_their_detector_name(self):
        from collections import namedtuple
        from cr_bot.trackers.enemy_cards.tracker import DIRECT_UNIT_TO_CARD

        Unit = namedtuple("Unit", "name box track_id enemy conf")
        img = np.zeros((2400, 1080, 3), np.uint8)
        for name in ("skeleton", "bat", "archer", "minion"):
            box = capture.FarmerTelemetry._box(Unit(name, (10, 10, 50, 50), 3, True, .9), img)
            self.assertEqual(box["class_name"], name)
        self.assertEqual(DIRECT_UNIT_TO_CARD["skeleton"], "skeletons")


if __name__ == "__main__":
    unittest.main()
