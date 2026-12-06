"""CR-Bot plays: the safety gate between a Live proposal and a tap (royale.crbot_play), real code, fake ADB."""
import subprocess, sys, unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from royale.crbot_play import AdbTaps, CrBotPlayer, MAX_FRAME_AGE, MIN_GAP

HAND = [["hog-rider", True], ["cannon", True], ["log", False], ["musketeer", True]]
COSTS = {"hogrider": 4, "cannon": 3, "thelog": 2, "musketeer": 4}


def proposal(card="hog-rider", x=0.7, y=0.45, frame=5, elixir=6.0, hand=HAND, slot=None):
    decision = {"card": card, "x": x, "y": y}
    if slot is not None:
        decision["slot"] = slot
    return {"frame": frame, "outcome": "proposal", "decision": decision,
            "battle_evidence": {"elixir": elixir, "hand": hand}}


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class CrBotPlayerTest(unittest.TestCase):
    def setUp(self):
        self.taps, self.clock = [], Clock()
        self.player = CrBotPlayer(lambda c, t: self.taps.append((c, t)), clock=self.clock, costs=COSTS)
        self.player.enabled = True
        self.frame = (99.8, 900, 1600)               # received 0.2 s ago, 9:16

    def test_plays_valid_proposal_on_card_slot_and_target(self):
        text = self.player.offer(proposal(), self.frame)
        self.assertTrue(text.startswith("PLAYED"), text)
        (cx, cy), target = self.taps[0]
        self.assertAlmostEqual(cy, 0.891, places=2)  # hand row
        self.assertAlmostEqual(cx, 0.309, places=2)  # slot 0 = hog rider
        self.assertEqual(target, (0.7, 0.45))

    def test_slot_found_by_name(self):
        self.player.offer(proposal(card="musketeer"), self.frame)
        self.assertAlmostEqual(self.taps[0][0][0], 0.876, places=2)

    def test_off_by_default_and_when_unticked(self):
        player = CrBotPlayer(lambda c, t: self.taps.append(1), clock=self.clock, costs=COSTS)
        self.assertIsNone(player.offer(proposal(), self.frame))
        self.assertEqual(self.taps, [])

    def test_emergency_stop_wins_over_enabled(self):
        self.player.halted = True
        self.assertEqual(self.player.offer(proposal(), self.frame), "SKIP · emergency stop")
        self.assertEqual(self.taps, [])

    def test_rejections(self):
        cases = {
            "stale frame": (proposal(), (100.0 - MAX_FRAME_AGE - 0.05, 900, 1600)),
            "no measured layout": (proposal(), (99.9, 1080, 2340)),
            "outside the arena": (proposal(y=0.9), self.frame),
            "not in hand": (proposal(card="fireball"), self.frame),
            "not ready": (proposal(card="the-log"), self.frame),
            "elixir": (proposal(elixir=2.0), self.frame),
            "hand not visible": (proposal(hand=HAND[:3]), self.frame),
            "unknown frame": (proposal(), None),
        }
        for why, (event, frame) in cases.items():
            with self.subTest(why):
                text = self.player.offer(event, frame)
                self.assertIn(why, text)
        self.assertEqual(self.taps, [])

    def test_gap_and_same_frame(self):
        self.player.offer(proposal(frame=5), self.frame)
        self.clock.t += 0.1
        self.assertIn("already played", self.player.offer(proposal(frame=5), (100.0, 900, 1600)))
        self.assertIn("too soon", self.player.offer(proposal(frame=6), (100.0, 900, 1600)))
        self.clock.t += MIN_GAP
        self.assertTrue(self.player.offer(proposal(frame=7), (self.clock.t - 0.1, 900, 1600)).startswith("PLAYED"))
        self.assertEqual(len(self.taps), 2)

    def test_20_9_phone_maps_slots_and_stays_dry(self):
        text = self.player.offer(proposal(card="musketeer", y=0.5), (99.9, 1080, 2400))
        self.assertTrue(text.startswith("DRY"), text)
        self.assertIn("20:9 layout not verified", text)
        self.assertEqual(self.taps, [])
        card, target, dry = self.player.recent_marks()[0]
        self.assertTrue(dry)
        self.assertAlmostEqual(card[0], 0.8775, places=3)
        self.assertAlmostEqual(card[1], 0.9059, places=3)

    def test_20_9_target_checked_against_its_own_arena(self):
        self.assertIn("outside the arena", self.player.offer(proposal(y=0.12), (99.9, 1080, 2400)))
        self.assertIn("outside the arena", self.player.offer(proposal(y=0.80), (99.9, 1080, 2400)))

    def test_dry_run_switch_on_mumu(self):
        self.player.dry_run = True
        self.assertIn("dry run", self.player.offer(proposal(), self.frame))
        self.assertEqual(self.taps, [])

    def test_viewport_from_frame(self):
        text = self.player.offer(proposal(y=0.5), (99.9, 1080, 2520, (0, 60, 1080, 2460)))
        self.assertTrue(text.startswith("DRY"), text)

    def test_unknown_elixir_still_plays(self):
        self.assertTrue(self.player.offer(proposal(elixir=None), self.frame).startswith("PLAYED"))

    def test_input_error_is_reported_not_raised(self):
        def broken(c, t):
            raise RuntimeError("device offline")
        self.player.dispatch = broken
        self.assertIn("device offline", self.player.offer(proposal(), self.frame))
        self.assertEqual(self.player.plays, 0)

    def test_real_card_costs_cover_hog_deck(self):
        from royale.crbot_play import card_costs, card_key
        from royale.model_manager import HOG
        costs = card_costs()
        for name in HOG:
            self.assertIn(card_key(name), costs, name)


class AdbTapsTest(unittest.TestCase):
    def test_taps_mapped_to_display_pixels(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            out = "Physical size: 1080x1920\n" if argv[-2:] == ["wm", "size"] else ""
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        taps = AdbTaps("adb.exe", "127.0.0.1:16384", run=run)
        taps((0.5, 0.891), (0.25, 0.5))
        self.assertEqual(calls[-1], ["adb.exe", "-s", "127.0.0.1:16384", "shell", "input", "tap", "540", "1710",
                                     ";", "input", "tap", "270", "960"])

    def test_adb_failure_raises(self):
        run = lambda argv, **kw: SimpleNamespace(returncode=1, stdout="", stderr="device offline")
        with self.assertRaises(RuntimeError):
            AdbTaps("adb", "x", run=run)((0.5, 0.5), (0.5, 0.5))


if __name__ == "__main__":
    unittest.main()


class ManagerWiringTest(unittest.TestCase):
    """The real RoyaleModelManager.read_events sends a worker proposal through the player (Qt offscreen)."""

    def test_worker_proposal_is_played_and_shown(self):
        import json, os, time
        from unittest.mock import Mock, patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from tracked_configs import tracked_configs
        QApplication.instance() or QApplication([])
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from royale.model_manager import HOG, Model
            neural = Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
                           cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            with patch.object(ui, "models", return_value=[neural]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            taps = []
            manager.phone_feed = True
            manager.player.dispatch = lambda c, t: taps.append((c, t))
            manager.player.enabled = True
            manager.player.costs = COSTS
            manager._phone_times[5] = (time.monotonic() - 0.1, 900, 1600)
            line = json.dumps(proposal(frame=5)).encode() + b"\n"
            manager.worker = Mock()
            manager.pending, manager.last_proposal = b"", ""   # set by run() before a worker starts
            manager.worker.readAllStandardOutput.return_value = line
            manager.read_events()
            self.assertEqual(len(taps), 1)
            self.assertIn("PLAYED", manager.decision.text())
            # 6.9.87: F9 - nothing more is tapped, even when the battle loop switches playing on again.
            manager.stop_analysis = Mock()
            manager.emergency_stop()
            manager.stop_analysis.assert_called_once()
            manager.player.enabled = True
            manager._phone_times[6] = (time.monotonic() - 0.1, 900, 1600)
            manager.player.last_play_t = -1e9
            manager.worker.readAllStandardOutput.return_value = json.dumps(proposal(frame=6)).encode() + b"\n"
            manager.read_events()
            self.assertEqual(len(taps), 1)
