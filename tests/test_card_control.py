"""Tap to select, then tap to deploy (royale.crbot_play, 6.11): every tap follows a decision of the model.

Real CrBotPlayer and its gate; only the device is fake (it records where it was touched).
"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from royale import crbot_play as C  # noqa: E402
from test_crbot_play import COSTS, HAND, Clock, proposal  # noqa: E402


class Device:
    def __init__(self):
        self.taps = []

    def tap(self, point):
        self.taps.append(tuple(point))

    def __call__(self, card_at, target):
        raise AssertionError("a staged play never sends card and target together")


class StagedTest(unittest.TestCase):
    def setUp(self):
        self.device, self.clock = Device(), Clock()
        self.player = C.CrBotPlayer(self.device, clock=self.clock, costs=COSTS)
        self.player.enabled = True
        self.n = 0

    def offer(self, event):
        """Each answer is about a new frame, received 0.1 s before."""
        self.n += 1
        self.clock.t += 0.1
        event["frame"] = self.n
        return self.player.offer(event, (self.clock.t - 0.1, 900, 1600))

    def wait(self):
        self.n += 1
        self.clock.t += 0.1
        return self.player.offer({"frame": self.n, "outcome": "wait", "battle_evidence": {"hand": HAND}},
                                 (self.clock.t - 0.1, 900, 1600))

    def test_select_then_deploy_on_the_newest_target(self):
        self.assertTrue(self.offer(proposal(x=0.7, y=0.45)).startswith("SELECT"))
        self.assertEqual(len(self.device.taps), 1)
        card = self.device.taps[0]
        self.assertAlmostEqual(card[1], 0.891, places=2)          # the hand row: the card itself
        self.assertEqual(self.player.move["state"], "planned")
        text = self.offer(proposal(x=0.3, y=0.5))                  # the model looked again: a new target
        self.assertTrue(text.startswith("PLAYED"), text)
        self.assertEqual(self.device.taps[1], (0.3, 0.5))
        self.assertEqual(self.player.move["state"], "doing")
        self.assertEqual(self.player.move["target"], (0.3, 0.5))

    def test_the_game_confirms_the_deployment(self):
        self.offer(proposal())
        self.offer(proposal())
        moved = [["cannon", True], ["cannon", True], ["log", False], ["musketeer", True]]
        self.player.observe({"frame": 99, "battle_evidence": {"hand": moved}})
        self.assertEqual(self.player.move["state"], "done")

    def test_a_deployment_the_game_never_shows_is_unconfirmed(self):
        self.offer(proposal())
        self.offer(proposal())
        self.player.move["sent"] = time.time() - C.CONFIRM_SECONDS - 1
        self.wait()
        self.assertEqual(self.player.move["state"], "unconfirmed")

    def test_another_card_moves_the_selection(self):
        self.offer(proposal(card="hog-rider"))
        first = self.player.move
        text = self.offer(proposal(card="musketeer"))
        self.assertTrue(text.startswith("SWITCH"), text)
        self.assertEqual(first["state"], "cancelled")
        self.assertIn("musketeer", first["why"])
        self.assertEqual(len(self.device.taps), 2)                 # hog rider, then musketeer: no target yet
        self.assertAlmostEqual(self.device.taps[1][0], 0.876, places=2)
        self.assertTrue(self.offer(proposal(card="musketeer")).startswith("PLAYED"))

    def test_waiting_twice_lets_the_card_go(self):
        self.offer(proposal())
        card = self.device.taps[0]
        self.assertIsNone(self.wait())
        text = self.wait()
        self.assertTrue(text.startswith("CANCEL"), text)
        self.assertEqual(self.device.taps, [card, card])           # tapped again: the game drops the selection
        self.assertEqual(self.player.moves[-1]["state"], "cancelled")
        self.assertIsNone(self.player.selected)

    def test_a_card_that_cannot_be_played_any_more_is_let_go_at_once(self):
        self.offer(proposal(elixir=6.0))
        text = self.offer(proposal(elixir=2.0))
        self.assertTrue(text.startswith("CANCEL"), text)
        self.assertIn("elixir", text)
        self.assertEqual(len(self.device.taps), 2)

    def test_a_selection_not_followed_up_in_time_is_let_go(self):
        self.offer(proposal())
        self.clock.t += C.SELECT_SECONDS + 0.1
        self.player.offer({"frame": 50, "outcome": "wait", "battle_evidence": {"hand": HAND}}, (self.clock.t, 900, 1600))
        self.assertEqual(self.player.moves[-1]["state"], "cancelled")
        self.assertEqual(len(self.device.taps), 2)

    def test_nothing_is_tapped_after_stop_or_f9(self):
        for stop in ("halted", "enabled"):
            with self.subTest(stop):
                self.setUp()
                self.offer(proposal())
                setattr(self.player, stop, stop == "halted")
                self.offer(proposal())
                self.assertEqual(len(self.device.taps), 1)          # only the selection made before
                self.assertEqual(self.player.moves[-1]["state"], "cancelled")
                self.assertIsNone(self.player.selected)

    def test_no_two_plays_inside_the_gap(self):
        self.offer(proposal())
        self.offer(proposal())
        text = self.offer(proposal())
        self.assertIn("too soon", text)
        self.assertEqual(len(self.device.taps), 2)

    def test_dry_run_taps_nothing(self):
        self.player.dry_run = True
        self.assertTrue(self.offer(proposal()).startswith("DRY"))
        self.assertEqual(self.device.taps, [])
        self.assertEqual(self.player.move["state"], "dry")

    def test_taps_in_the_background_keep_their_order(self):
        self.player.background = True
        self.offer(proposal(x=0.7, y=0.45))
        for _ in range(100):
            if not self.player.tapping():
                break
            time.sleep(0.01)
        self.offer(proposal(x=0.3, y=0.5))
        for _ in range(100):
            if not self.player.tapping():
                break
            time.sleep(0.01)
        self.assertEqual(len(self.device.taps), 2)
        self.assertEqual(self.device.taps[1], (0.3, 0.5))


if __name__ == "__main__":
    unittest.main()
