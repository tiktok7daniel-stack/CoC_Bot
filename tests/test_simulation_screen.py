"""The Simulation screen draws what the simulation process sent, never switches engine, and leaves nothing running."""
import json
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
            from qt_ui.components.crforge_lab import CRForgeLab
            self.screen = CRForgeLab()
        with patch.object(sim_train, "checkpoints", return_value=[]):
            self.screen.load()
        self.addCleanup(self.screen.shutdown)

    def until(self, done, seconds=20):
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done())

    def test_crforge_is_not_replaced(self):
        blocked = [{"key": "crforge", "battles": False, "status": "bridge_only", "why": "no tables"}]
        with patch.object(S, "status", return_value=blocked):
            self.screen.refresh()
        self.assertFalse(self.screen.buttons["start"].isEnabled())
        self.assertIn("no tables", self.screen.status.text())

    ROW = {"key": "general", "name": "FirstLight General", "why": ""}

    def offered(self):
        rows = [self.ROW, {**self.ROW, "key": "il", "name": "IL"}, {**self.ROW, "key": "everlight", "why": "missing"}]
        with patch("royale.firstlight_sim.available", return_value=rows), \
                patch.object(sim_train, "checkpoints", return_value=[]):
            self.screen.load()
        return self.screen

    def started(self):
        from royale import sim_session
        with patch.object(self.screen, "start") as start:
            self.screen.begin()
        if not start.called:
            return None
        sim_session.parse(start.call_args.args[0])
        return start.call_args.args[0]

    def test_only_models_that_play_here_are_offered(self):
        s = self.offered()
        for combo in (s.model, s.rival):
            self.assertGreaterEqual(combo.findData("general|"), 0)
            self.assertLess(combo.findData("everlight|"), 0)

    def test_a_specialist_is_trained_with_what_was_chosen(self):
        s = self.offered()
        s.what.set_value("frozen")
        s.model.set_value("general|")
        s.deck.set_value("pekka_bridge_spam")
        s.rivals.set_values(["il|"])
        s.decks.set_values(["hog", "miner_poison_control"])
        s.name.setText("My Pekka 1")
        with patch.object(sim_train, "HOME", Path(os.environ["HOME"])):
            args = self.started()
        at = lambda flag: args[args.index(flag) + 1]
        self.assertEqual((args[0], at("--mode"), at("--policy"), at("--deck"), at("--title"), at("--run")),
                         ("train", "frozen", "general", "pekka_bridge_spam", "My Pekka 1", "My-Pekka-1"))
        n = args.index("--opponents")
        self.assertEqual(set(args[n + 1:n + 3]), {"hog", "miner_poison_control"})
        self.assertTrue(at("--rivals").startswith("il"))

    def test_a_name_that_is_taken_is_refused(self):
        s = self.offered()
        s.what.set_value("self")
        s.name.setText("same")
        (Path(os.environ["HOME"]) / "same").mkdir()
        with patch.object(sim_train, "HOME", Path(os.environ["HOME"])):
            self.assertIsNone(self.started())

    def test_every_job_shows_its_own_fields_in_both_languages(self):
        from qt_ui import i18n
        from qt_ui.components.crforge_lab import JOBS, SHOWN
        s = self.offered()
        for lang in ("ar", "en"):
            table = i18n.EXTRA[lang]
            for key in (*s.fields, *(f"job_{j}" for j in JOBS), *(f"help_{j}" for j in JOBS)):
                self.assertIn(f"lab_{key}", table)
            for n in range(6):
                for end in ("", "_short", "_text"):
                    self.assertIn(f"flh_{n}{end}", table)
        for job in JOBS:
            s.what.set_value(job)
            self.assertEqual({k for k, w in s.fields.items() if not w.isHidden()}, set(SHOWN[job]))

    def test_the_old_page_is_gone(self):
        from qt_ui.components import sidebar
        src = Path(__file__).resolve().parents[1] / "src"
        self.assertFalse((src / "qt_ui/screens/royale_simulation_screen.py").exists())
        self.assertNotIn('"royale_sim"', Path(sidebar.__file__).read_text(encoding="utf-8"))

    def test_the_arena_is_empty_until_something_is_simulated(self):
        self.assertIsNone(self.screen.arena.state)
        self.assertFalse(self.screen.arena.grab().isNull())

    @unittest.skipIf(engine.module() is None, "no C++ engine for this Python")
    def test_a_real_battle_is_shown_paused_resumed_and_stopped(self):
        s = self.screen
        s.speed.set_value(8.0)
        with patch.object(s, "python", return_value=sys.executable):
            s.start(["watch", "--engine", "cpp", "--policy", "random", "--opponent", "random"])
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
        self.assertIsNone(s.process)

    def until_quiet(self):
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    @unittest.skipIf(engine.module() is None, "no C++ engine for this Python")
    def test_closing_the_app_ends_the_process(self):
        s = self.screen
        with patch.object(s, "python", return_value=sys.executable):
            s.start(["watch", "--engine", "cpp", "--policy", "random", "--opponent", "random"])
        self.until(lambda: s.arena.state is not None)
        process = s.process
        s.shutdown()
        self.assertTrue(s.process is None or process.state() == QProcess.NotRunning)

    def test_the_apps_libraries_do_not_reach_the_engines_own_python(self):
        with patch.dict(os.environ, {"PYTHONPATH": "C:/other-python", "PYTHONHOME": "C:/other-home"}), \
                patch.object(QProcess, "start"):
            self.screen.start(["watch"])
            environment = self.screen.process.processEnvironment()
            self.screen.process = None
            self.assertFalse(environment.contains("PYTHONPATH") or environment.contains("PYTHONHOME"))

    def test_a_model_of_one_deck_gets_that_deck(self):
        rows = [{"key": "royalefish-hog", "name": "RoyaleFish", "why": ""}]
        with patch("royale.firstlight_sim.available", return_value=rows):
            self.screen.load()
        self.screen.rival_deck.set_value("native")
        self.screen.rival.set_value("royalefish-hog|")
        self.assertEqual(self.screen.rival_deck.value(), "hog")

    def test_an_error_from_the_process_is_shown(self):
        self.screen.on_event({"event": "error", "kind": "EngineUnavailable", "text": "CRForge: no tables"})
        self.assertIn("no tables", self.screen.status.text())

    def test_every_text_exists_in_both_languages(self):
        from qt_ui.i18n import EXTRA
        keys = [{k for k in EXTRA[lang] if k.startswith(("sim_", "eng_", "lab_", "flh_", "lib_"))} for lang in ("ar", "en")]
        self.assertEqual(*keys)
        self.assertGreater(len(keys[0]), 30)


class SectionsTest(unittest.TestCase):
    """What FirstLight chose reaches CRForge's section whole."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with tracked_configs():
            from qt_ui.screens.royale_engines_screen import CRForgeScreen, FirstLightScreen
            window = SimpleNamespace(screens={}, show_screen=Mock())
            ctx = SimpleNamespace(api=Mock(), store=Mock(), poller=Mock(), window=window)
            self.crforge, self.firstlight = CRForgeScreen(ctx), FirstLightScreen(ctx)
        window.screens["royale_crforge"] = self.crforge
        self.window = window
        self.deck = ["pekka:evo", "battle_ram:evo", "bandit", "royal_ghost", "electro_wizard", "zap", "poison", "minions",
                     "tower:duchess"]
        self.asked = {"seat0": "human", "checkpoint0": None, "deck0": self.deck, "seat1": "general", "checkpoint1": None,
                      "deck1": ["hog_rider", "cannon", "musketeer", "skeletons", "ice_golem", "ice_spirit", "fireball",
                                "the_log"]}

    def test_a_firstlight_battle_is_shown_as_it_was_chosen(self):
        s = self.crforge
        self.assertFalse(s.pick.isHidden())
        launched = []
        with patch("royale.bridge.request", return_value=self.asked), patch.object(s, "_ready", return_value=True), \
                patch.object(s, "launch", side_effect=lambda *a, **k: launched.append((a, k))):
            self.firstlight.on_event({"event": "match", "kind": "human", "models": [], "sides": []})
        self.assertTrue(s.pick.isHidden())                       # no second choice of what was chosen already
        self.assertFalse(s.now.isHidden())
        from qt_ui.i18n import tr
        self.assertIn(tr("eng_human"), s.sides[0].text.text())
        self.assertIn("General", s.sides[1].text.text())
        self.assertEqual(len(s.sides[0].deck.shown), 8)
        self.assertEqual(s.sides[0].deck.shown[:2], ["pekka-ev1", "battle_ram-ev1"])
        arguments = [str(x) for x in launched[0][0][1]]
        self.assertEqual(json.loads(arguments[arguments.index("--deck0") + 1]), self.deck)
        s.end()
        self.assertFalse(s.pick.isHidden())

    def test_a_halted_battle_says_so(self):
        self.crforge.on_event({"event": "halted", "text": "tick 5"})
        self.assertIn("tick 5", self.crforge.status.text())

    def test_training_opens_in_crforge_and_waits_for_start(self):
        self.firstlight.chosen = {"x": 1}
        names = ("chosen:blue", "chosen:red")
        with patch("royale.bridge.request", return_value=self.asked), \
                patch("royale.bridge.choose_decks", return_value=names), \
                patch.object(self.crforge.lab, "choose", return_value=True) as choose, \
                patch.object(self.crforge.lab, "start") as start:
            self.firstlight.train()
        choose.assert_called_once_with("general", "", None, "", names, job="frozen")
        self.window.show_screen.assert_called_with("royale_crforge", "lab")
        start.assert_not_called()

    def test_a_menu_that_cannot_start_a_battle_has_no_battle_button(self):
        self.firstlight.chosen = {"x": 1}
        for n, on in enumerate((True, True, True, False, False, False)):
            self.firstlight.on_event({"event": "page", "page": n})
            self.assertEqual(self.firstlight.buttons["battle"].isEnabled(), on)
        self.firstlight.show_help().close()


if __name__ == "__main__":
    unittest.main()
