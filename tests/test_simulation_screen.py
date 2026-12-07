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
from royale import engine, sim_train  # noqa: E402


class TrainingPanelTest(unittest.TestCase):
    """The panel beside CRForge's window says what the training said, and leaves nothing running."""

    DECK = ["hog_rider", "cannon", "musketeer", "skeletons", "ice_golem", "ice_spirit", "fireball", "the_log"]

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
            from qt_ui.components.crforge_lab import TrainingPanel
            self.panel = TrainingPanel()
        self.addCleanup(self.panel.shutdown)

    def until(self, done, seconds=20):
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done())

    def told(self, **more):
        p, saved, mirrored = self.panel, [], []
        p.saved.connect(lambda: saved.append(1))
        p.mirror.connect(mirrored.append)
        p.on_event({"event": "training", "run": "Pekka-1", "engine": "crforge", "device": "cuda", "model": "general",
                    "against": None, "mode": "league", "title": "Pekka-1", "deck": self.DECK, "opponents": {},
                    "iteration": 0, "totals": {}, "parallel": 8, "parent": "C:/x/general.pt", "rounds": 4,
                    "minutes": None, "scratch": False})
        p.on_event({"event": "mirror", "number": 1, "command": ["java"]})
        p.on_event({"event": "iteration", "iteration": 1, "return": .25, "battle_speed": 90.0, "seconds": 60.0,
                    "play_seconds": 40.0, "steps_per_s": 900, "battles_per_minute": 8.0, "decisions_per_s": 70,
                    "rival": "everlight", "file": "C:/models/Pekka-1/Pekka-1.pt", "checkpoint": "C:/sim/Pekka-1/00001",
                    "parallel": 8, "totals": {"battles": 8, "wins": 5, "losses": 2, "draws": 1, "updates": 4,
                                              "decisions": 5000, "seconds": 60.0},
                    "league": {"decks": {"hog": [5, 2, 1]}, "rivals": {"everlight": [5, 2, 1]}},
                    "evaluation": None, **more})
        return saved, mirrored

    def test_everything_the_training_said_is_shown(self):
        saved, mirrored = self.told()
        summary = self.panel.results.text()                   # details hidden: what it is and how far it is
        for word in ("Pekka-1", "5–2–1", "900", "1/4"):
            self.assertIn(word, summary)
        self.assertNotIn("+0.250", summary)
        self.panel.details.setChecked(True)
        self.panel.refresh()
        text = self.panel.results.text()
        for word in ("Pekka-1", "everlight", "5\u20132\u20131", "900", "8.0", "+0.250", "C:/models/Pekka-1/Pekka-1.pt"):
            self.assertIn(word, text)
        self.assertEqual((len(saved), [m["number"] for m in mirrored]), (1, [1]))
        self.assertTrue(self.panel.buttons["compare"].isEnabled())
        self.assertEqual(len(self.panel.cards.shown), 8)

    def test_what_was_not_measured_says_so(self):
        from qt_ui.i18n import tr
        self.told()
        self.assertIn(tr("lib_v_unmeasured"), self.panel.results.text())

    def test_comparing_measures_the_version_that_was_trained(self):
        self.told()
        with patch.object(self.panel, "start") as start:
            self.panel.compare()
        self.assertEqual(start.call_args.args[0][:3],
                         ["compare", "--checkpoint", str(Path("C:/sim/Pekka-1/00001/policy.pt"))])

    @unittest.skipIf(engine.module() is None, "no C++ engine for this Python")
    def test_closing_the_app_ends_the_process(self):
        p = self.panel
        with patch.object(p, "python", return_value=sys.executable):
            p.start(["watch", "--engine", "cpp", "--policy", "random", "--opponent", "random", "--battles", "1000"])
        self.until(lambda: p.process.state() == QProcess.Running)
        process = p.process
        p.shutdown()
        self.assertTrue(p.process is None or process.state() == QProcess.NotRunning)

    def test_the_apps_libraries_do_not_reach_the_engines_own_python(self):
        with patch.dict(os.environ, {"PYTHONPATH": "C:/other-python", "PYTHONHOME": "C:/other-home"}), \
                patch.object(QProcess, "start"):
            self.panel.start(["watch"])
            environment = self.panel.process.processEnvironment()
            self.panel.process = None
            self.assertFalse(environment.contains("PYTHONPATH") or environment.contains("PYTHONHOME"))

    def test_an_error_from_the_process_is_shown(self):
        self.panel.on_event({"event": "error", "kind": "EngineUnavailable", "text": "CRForge: no tables"})
        self.assertIn("no tables", self.panel.status.text())

    def test_the_old_page_is_gone(self):
        from qt_ui.components import crforge_lab, sidebar
        src = Path(__file__).resolve().parents[1] / "src"
        self.assertFalse((src / "qt_ui/screens/royale_simulation_screen.py").exists())
        self.assertNotIn('"royale_sim"', Path(sidebar.__file__).read_text(encoding="utf-8"))
        self.assertFalse(hasattr(crforge_lab, "Arena"))

    def test_every_text_exists_in_both_languages(self):
        from qt_ui.i18n import EXTRA
        keys = [{k for k in EXTRA[lang] if k.startswith(("sim_", "eng_", "lab_", "flh_", "lib_"))} for lang in ("ar", "en")]
        self.assertEqual(*keys)
        for n in range(7):
            for end in ("", "_short", "_text"):
                self.assertIn(f"flh_{n}{end}", keys[0])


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

    ROW = {"event": "train", "model": "C:/general.pt", "name": "Pekka 1", "scratch": False, "rounds": 3, "minutes": None,
           "parallel": "auto", "every": 5, "show": True,
           "side": {"deck": [26000004, 26000036, 26000050, 26000093, 26000046, 26000042, 28000008, 28000009],
                    "forms": [1, 1, 0, 0, 0, 0, 0, 0], "tower": 159000000}}

    def test_a_training_asked_for_in_firstlight_runs_in_crforge(self):
        from royale import sim_session
        with tempfile.TemporaryDirectory() as folder, patch("royale.bridge.model", return_value=("general", None)), \
                patch.object(sim_train, "HOME", Path(folder) / "a"), patch.object(sim_train, "MODELS", Path(folder) / "b"), \
                patch("qt_ui.screens.royale_engines_screen.LOGS", Path(folder)), \
                patch.object(self.firstlight, "tell"), patch.object(self.crforge.lab, "start") as start:
            self.firstlight.on_event(self.ROW)
            given = json.loads((Path(folder) / "training_setup.json").read_text(encoding="utf-8"))
        args = sim_session.parse(start.call_args.args[0])
        self.assertEqual((args.job, args.mode, args.run, args.policy, args.iterations, args.mirror, args.evaluate_every),
                         ("train", "league", "Pekka-1", "general", 3, True, 5))
        self.assertEqual(given["deck"][:2], ["pekka:evo", "battle_ram:evo"])
        self.window.show_screen.assert_called_with("royale_crforge")
        self.assertTrue(self.crforge.lab.show_battle.isChecked())

    def test_the_window_follows_the_training_and_never_holds_it(self):
        s = self.crforge
        s.lab.show_battle.setChecked(True)
        opened = []

        def open_window(program, arguments):
            s.viewer = Mock()
            s.processes.append(s.viewer)
            opened.append((program, arguments))
        with patch.object(s, "open_window", side_effect=open_window):
            s.follow({"event": "mirror", "number": 1, "command": ["java", "-x"]})
            s.follow({"event": "mirror", "number": 2, "command": ["java", "-x"]})
            s.viewer.write.assert_not_called()                  # it is still showing the first
            s.follow({"event": "mirror_end", "number": 1, "checked": 9, "same": True})
            s.viewer.write.assert_called_once_with(b"restart\n")
        self.assertEqual(opened, [("java", ["-x"])])
        s.processes.clear()

    def test_only_one_training_at_a_time(self):
        self.crforge.lab.process = Mock()
        with patch.object(self.firstlight, "tell"), patch.object(self.crforge.lab, "start") as start:
            self.firstlight.on_event(self.ROW)
        start.assert_not_called()
        self.crforge.lab.process = None

    def test_a_menu_that_cannot_start_a_battle_has_no_battle_button(self):
        self.firstlight.chosen = {"x": 1}
        for n, on in enumerate((True, True, True, False, False, False, False)):
            self.firstlight.on_event({"event": "page", "page": n})
            self.assertEqual(self.firstlight.buttons["battle"].isEnabled(), on)
        self.firstlight.show_help().close()


if __name__ == "__main__":
    unittest.main()
