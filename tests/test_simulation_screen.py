"""The Simulation screen draws what the simulation process sent, never switches engine, and leaves nothing running."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PySide6.QtCore import QProcess  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tracked_configs import tracked_configs  # noqa: E402
from royale import engine, simulation as S, sim_train  # noqa: E402


class SimulationScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = patch.dict(os.environ, {"USERPROFILE": folder.name, "HOME": folder.name, "CUDA_VISIBLE_DEVICES": ""})
        home.start()
        self.addCleanup(home.stop)
        with tracked_configs():
            from qt_ui.screens.royale_simulation_screen import RoyaleSimulationScreen
            self.screen = RoyaleSimulationScreen(SimpleNamespace(api=Mock(), store=Mock(), poller=Mock()))
        with patch.object(sim_train, "checkpoints", return_value=[]):
            self.screen.load()
        self.addCleanup(self.screen.shutdown)

    def until(self, done, seconds=20):
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done())

    def test_crforge_is_chosen_first_and_not_replaced(self):
        self.assertEqual(self.screen.engine.value(), "crforge")
        blocked = [{"key": "crforge", "battles": False, "status": "bridge_only", "why": "no tables"}]
        with patch.object(S, "status", return_value=blocked):
            self.screen.refresh()
        self.assertFalse(self.screen.buttons["watch"].isEnabled())
        self.assertFalse(self.screen.buttons["train"].isEnabled())
        self.assertIn("no tables", self.screen.status.text())
        self.assertEqual(self.screen.engine.value(), "crforge")

    def test_firstlight_is_offered_on_crforge_only(self):
        row = {"key": "general", "name": "FirstLight General", "why": ""}
        with patch("royale.firstlight_sim.available", return_value=[row, {**row, "key": "il", "why": "missing"}]):
            for engine_key, offered in (("cpp", False), ("crforge", True)):
                self.screen.engine.set_value(engine_key)
                for combo in (self.screen.model, self.screen.opponent):
                    self.assertEqual(combo.findData("general|") >= 0, offered)
                    self.assertLess(combo.findData("il|"), 0)

    def test_training_uses_the_chosen_model_and_opponent(self):
        row = {"key": "general", "name": "FirstLight General", "why": ""}
        with patch("royale.firstlight_sim.available", return_value=[row]):
            self.screen.load()
        self.screen.model.set_value("general|")
        self.screen.opponent.set_value("random|")
        with patch.object(self.screen, "start") as start:
            self.screen.train()
        args = start.call_args.args[0]
        self.assertEqual(args[args.index("--policy") + 1], "general")
        self.assertEqual(args[args.index("--opponent") + 1], "random")
        from royale import sim_session
        sim_session.parse(args)

    def test_the_arena_is_empty_until_something_is_simulated(self):
        self.assertIsNone(self.screen.arena.state)
        self.assertFalse(self.screen.arena.grab().isNull())

    @unittest.skipIf(engine.module() is None, "no C++ engine for this Python")
    def test_a_real_battle_is_shown_paused_resumed_and_stopped(self):
        s = self.screen
        s.engine.set_value("cpp")
        s.speed.set_value(8.0)
        s.model.addItem("random", "random|")
        s.model.set_value("random|")
        s.opponent.set_value("random|")
        s.watch()
        self.until(lambda: s.arena.state is not None and s.arena.state["tick"] > 100 and s.log)
        self.assertEqual(s.arena.state["engine"], "cpp")
        self.assertFalse(s.arena.grab().isNull())
        s.toggle_pause()
        self.until_quiet()
        held = s.arena.state["tick"]
        self.until_quiet()
        self.assertEqual(s.arena.state["tick"], held)
        s.toggle_pause()
        self.until(lambda: s.arena.state["tick"] > held)
        s.stop()
        self.until(lambda: not s.running())
        self.assertEqual(s._error, "")
        self.assertTrue(s.buttons["watch"].isEnabled())

    def until_quiet(self):
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    @unittest.skipIf(engine.module() is None, "no C++ engine for this Python")
    def test_closing_the_app_ends_the_process(self):
        s = self.screen
        s.engine.set_value("cpp")
        s.start(["watch", "--engine", "cpp", "--policy", "random", "--opponent", "random"])
        self.until(lambda: s.arena.state is not None)
        process = s.process
        s.shutdown()
        self.assertTrue(s.process is None or process.state() == QProcess.NotRunning)

    def test_the_apps_libraries_do_not_reach_the_engines_own_python(self):
        with patch.dict(os.environ, {"PYTHONPATH": "C:/other-python", "PYTHONHOME": "C:/other-home"}), \
                patch.object(QProcess, "start"):
            self.screen.start(["watch"], engine="crforge")
            environment = self.screen.process.processEnvironment()
            self.screen.process = None
            self.assertFalse(environment.contains("PYTHONPATH") or environment.contains("PYTHONHOME"))
            self.screen.start(["watch"], engine="cpp")
            self.assertTrue(self.screen.process.processEnvironment().contains("PYTHONPATH"))
            self.screen.process = None

    def test_a_model_of_one_deck_gets_that_deck(self):
        rows = [{"key": "royalefish-hog", "name": "RoyaleFish", "why": ""}]
        with patch("royale.firstlight_sim.available", return_value=rows):
            self.screen.load()
        self.screen.opponent_deck.set_value("native")
        self.screen.opponent.set_value("royalefish-hog|")
        self.assertEqual(self.screen.opponent_deck.value(), "hog")

    def test_an_error_from_the_process_is_shown(self):
        self.screen.on_event({"event": "error", "kind": "EngineUnavailable", "text": "CRForge: no tables"})
        self.assertIn("no tables", self.screen.status.text())

    def test_every_text_exists_in_both_languages(self):
        from qt_ui.i18n import EXTRA
        keys = [{k for k in EXTRA[lang] if k.startswith("sim_")} for lang in ("ar", "en")]
        self.assertEqual(*keys)
        self.assertGreater(len(keys[0]), 30)


if __name__ == "__main__":
    unittest.main()
