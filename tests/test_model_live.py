"""6.9.70: the "playing now" panel of a model session - worker lines -> real model manager -> real play gate ->
ModelLive -> the AI Live panel text. Only the worker process (its stdout) and ADB (dispatch) are faked."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from royale.model_live import ModelLive, PLAYED, PROPOSED, REJECTED, SIMULATED

HAND = [["hog-rider", True], ["cannon", True], ["the-log", False], ["musketeer", True]]
COSTS = {"hogrider": 4, "cannon": 3, "thelog": 2, "musketeer": 4}


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def frame_event(frame, outcome, *, clock_s=150, elixir=6.0, hand=HAND, decision=None, reason=None, ms=14.0):
    event = {"frame": frame, "outcome": outcome, "inference_ms": ms,
             "battle_evidence": {"clock_s": clock_s, "elixir": elixir, "hand": hand, "next_card": "fireball"}}
    if decision:
        event["decision"] = decision
    if reason:
        event["wait_reason"] = reason
    return event


class ModelLiveTest(unittest.TestCase):
    def test_kinds_are_kept_apart(self):
        live = ModelLive(clock=Clock())
        live.reset(model="CR-Bot v0.5", deck="Hog 2.6", device="ldplayer")
        live.mode = "watch"
        hog = {"card": "hog-rider", "x": 0.7, "y": 0.45}
        live.update(frame_event(1, "proposal", decision=hog))                       # nobody asked the gate
        live.update(frame_event(2, "proposal", decision=hog), "SKIP · elixir 2.0 < 4")
        live.update(frame_event(3, "proposal", decision=hog), "DRY · hog → (0.70, 0.45) · dry run")
        live.update(frame_event(4, "proposal", decision=hog), "PLAYED · hog → (0.70, 0.45) · 9:16 · #1")
        self.assertEqual([item["kind"] for item in live.history], [PROPOSED, REJECTED, SIMULATED, PLAYED])
        self.assertEqual(live.history[0]["why"], "playing is off")
        self.assertEqual(live.history[1]["why"], "elixir 2.0 < 4")
        self.assertEqual(live.rejections["elixir 2.0 < 4"], 1)
        self.assertEqual(live.clock_text, "2:30")

    def test_missing_readings_stay_missing(self):
        live = ModelLive(clock=Clock())
        live.reset(model="CR-Bot v0.5")
        live.update({"frame": 1, "outcome": "observation_rejected", "wait_reason": "unsupported card form",
                     "battle_evidence": {"clock_s": None, "elixir": None, "hand": ()}})
        self.assertIsNone(live.elixir)
        self.assertIsNone(live.clock_text)
        self.assertEqual(live.hand, ())
        self.assertEqual(live.confidence, 0.0)
        self.assertEqual(live.reason, "unsupported card form")

    def test_quiet_after_no_frames(self):
        clock = Clock()
        live = ModelLive(clock=clock)
        live.reset(model="CR-Bot v0.5")
        self.assertTrue(live.quiet)
        live.update(frame_event(1, "neural_wait", reason="WAIT"))
        self.assertFalse(live.quiet)
        clock.t += 10
        self.assertTrue(live.quiet)


class PipelineTest(unittest.TestCase):
    """A whole simulated battle as the CR-Bot worker reports it, through the app's own code."""

    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from qt_ui import i18n
        previous = i18n.LANG
        i18n.set_lang("en")
        self.addCleanup(i18n.set_lang, previous)

    def feed(self, manager, *events):
        manager.worker.readAllStandardOutput.return_value = b"".join(
            json.dumps(event).encode() + b"\n" for event in events)
        manager.read_events()

    def test_battle_from_menu_to_played_cards(self):
        from tracked_configs import tracked_configs
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from qt_ui.screens.royale_ai_screen import model_text
            from royale.model_manager import HOG, Model
            neural = Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
                           cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            with patch.object(ui, "models", return_value=[neural]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            clock = Clock()
            taps = []
            manager.worker = Mock()
            manager.pending, manager.last_proposal = b"", ""          # set by run() before a worker starts
            manager.phone_feed = True
            manager.live = ModelLive(clock=clock)
            manager.live.reset(model=neural.name, deck="Hog 2.6 (base cards)", device="ldplayer")
            player = manager.player
            player.clock, player.costs = clock, COSTS
            player.dispatch = lambda card, target: taps.append((card, target))    # ADB
            for number in range(1, 12):
                manager._phone_times[number] = (clock.t - 0.1, 900, 1600)

            # menu: no battle, the model only reports its state
            self.feed(manager, {"status": "Vision runtime ready"},
                      {"frame": 1, "outcome": "not_battle", "battle_evidence": {}})
            text = model_text(manager.live)
            self.assertIn("ldplayer", text)
            self.assertIn("Watching only", text)                     # gate closed: no tap possible
            self.assertFalse(manager.live.battle)

            # battle starts; the hand of a wrong form is refused by the model itself
            self.feed(manager, frame_event(2, "observation_rejected", reason="unsupported card form"),
                      frame_event(3, "neural_wait", reason="WAIT"))
            self.assertTrue(manager.live.battle)
            self.assertIn("2:30", model_text(manager.live))

            # dry run on: a valid proposal is simulated, not tapped
            player.enabled, player.dry_run = True, True
            hog = {"card": "hog-rider", "x": 0.7, "y": 0.45}
            self.feed(manager, frame_event(4, "proposal", decision=hog))
            self.assertEqual(taps, [])
            self.assertEqual(manager.live.history[-1]["kind"], SIMULATED)
            self.assertIn("Dry run", model_text(manager.live))

            # dry run off: too little elixir is rejected with its reason, then a valid one is played
            player.dry_run = False
            clock.t += 1.0
            for number in range(5, 12):
                manager._phone_times[number] = (clock.t - 0.1, 900, 1600)
            self.feed(manager, frame_event(5, "proposal", elixir=2.0, decision=hog))
            self.assertEqual(manager.live.history[-1]["kind"], REJECTED)
            self.assertIn("elixir 2.0 < 4", manager.live.history[-1]["why"])
            self.feed(manager, frame_event(6, "proposal", elixir=7.0, decision=hog))
            self.assertEqual(len(taps), 1)
            self.assertEqual(manager.live.history[-1]["kind"], PLAYED)

            text = model_text(manager.live)
            for word in ("Playing for real", "PLAYED", "REJECTED", "DRY", "elixir 2.0 &lt; 4", "7.0", "14 ms"):
                self.assertIn(word, text)
            summary = manager.live.summary()
            self.assertEqual(summary["actions"], {SIMULATED: 1, REJECTED: 1, PLAYED: 1})
            self.assertEqual(summary["frames"], 6)
            self.assertAlmostEqual(summary["confidence"], 4 / 6)

    def test_ai_live_panel_shows_the_model_not_the_original_bot(self):
        from qt_ui.screens.royale_ai_screen import RoyaleAiScreen
        live = ModelLive(clock=Clock())
        live.reset(model="CR-Bot v0.5", deck="Hog 2.6", device="mumu")
        import time
        view = Mock(model_manager=Mock(live=live))
        battle = {"phase": "battle", "t": time.time(), "elixir": 5, "their_elixir": 4}   # the Original bot's look
        self.assertIn("CR-Bot v0.5", RoyaleAiScreen.text(view, battle))
        live.stop()                                          # session over: back to the Original bot's panel
        text = RoyaleAiScreen.text(view, battle)
        self.assertNotIn("CR-Bot v0.5", text)
        self.assertIn("5", text)


if __name__ == "__main__":
    unittest.main()
