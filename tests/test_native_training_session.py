"""Fail-closed admission and lifecycle checks for Native Training Camp."""
import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale.native_training import NativeTraining, admitted_play


class NativeTrainingTests(unittest.TestCase):
    def setUp(self):
        self.deck = {"cannon", "minions", "knight", "fireball", "giant", "witch", "musketeer", "minipekka"}
        self.costs = {"minions": 3}
        self.event = {
            "outcome": "proposal", "native_battle": True,
            "battle_evidence": {"hand": [["minions", True], ["knight", True], ["giant", False], ["witch", False]],
                                "elixir": 4},
            "decision": {"slot": 0, "card": "minions", "x": .3, "y": .5},
        }

    def test_only_complete_compatible_native_observations_can_play(self):
        self.assertEqual(admitted_play(self.event, self.deck, self.costs), (0, (.3, .5)))
        for field in ("stale", "incomplete", "duplicate", "evolution", "hero", "elixir", "slot", "geometry"):
            with self.subTest(field=field):
                event = copy.deepcopy(self.event)
                hand = event["battle_evidence"]["hand"]
                if field == "stale": event["outcome"] = "stale_frame"
                if field == "incomplete": hand[1][0] = None
                if field == "duplicate": hand[1][0] = "minions"
                if field == "evolution": hand[1][0] = "knight-ev1"
                if field == "hero": hand[1][0] = "knight-hero"
                if field == "elixir": event["battle_evidence"]["elixir"] = 2.9
                if field == "slot": event["decision"]["slot"] = 1
                if field == "geometry": event["decision"]["y"] = .99
                self.assertIsNone(admitted_play(event, self.deck, self.costs))

    def test_restart_reverifies_deck_and_stops_at_the_limit(self):
        cancel = SimpleNamespace(is_set=Mock(return_value=False), wait=Mock(return_value=False))
        job = SimpleNamespace(cancel=cancel, model_ready=True, target="usb", identity="usb", device="USB", bank=Path("cards.npz"), limit=2,
                              video=SimpleNamespace(is_fresh=lambda: True, source_identity="usb"),
                              _verify_deck=Mock(), _match=Mock(side_effect=("loss", "win")), _record=Mock())
        NativeTraining.run(job)
        self.assertEqual(job._verify_deck.call_count, 2)
        self.assertEqual(job._match.call_count, 2)
        self.assertEqual(job.result, "Training Camp · win · 2 completed")
        self.assertEqual(job.status, job.result)

    def test_expired_input_distinguishes_a_rejected_proposal_from_a_partial_play(self):
        job = SimpleNamespace(adb="adb", target="phone", _sample=Mock(), cancel=Mock())
        job.cancel.is_set.return_value = False
        points = ((11, 12), (13, 14))
        focus = "mCurrentFocus=Window{1 u0 com.supercell.clashroyale/GameApp}"
        for timestamps, expected, input_count in (([3.], TimeoutError, 0), ([1., 3.], RuntimeError, 1)):
            with (patch("royale.native_training.monotonic", side_effect=timestamps),
                  patch("royale.native_training.adb_output", return_value=focus) as adb):
                with self.assertRaises(expected):
                    NativeTraining._tap_pixels(job, points, deadline=2.)
                self.assertEqual(adb.call_count, 1 + input_count)

    def test_stop_during_deck_check_prevents_battle_entry(self):
        with patch("royale.native_training.adb_executable", return_value="adb"):
            job = NativeTraining(SimpleNamespace(is_fresh=lambda: True, source_identity="usb"),
                                 {"serial": "usb"}, (), Path("cards.npz"), 0)
        job.model_ready = True
        job._verify_deck = job.cancel.set
        job._match = Mock()
        job._record = Mock()
        job.run()
        job._match.assert_not_called()

    def test_partial_play_ends_the_session_without_restarting(self):
        from threading import Event

        message = "Native placement expired after the card tap; session stopped"
        job = SimpleNamespace(cancel=Event(), model_ready=True, target="usb", identity="usb", device="USB", bank=Path("cards.npz"), limit=2,
                              video=SimpleNamespace(is_fresh=lambda: True, source_identity="usb"),
                              _verify_deck=Mock(), _match=Mock(side_effect=RuntimeError(message)), _record=Mock())
        NativeTraining.run(job)
        self.assertEqual(job.result, message)
        job._verify_deck.assert_called_once()
        job._match.assert_called_once()
        job._record.assert_any_call(f"Session stopped: {message}")
