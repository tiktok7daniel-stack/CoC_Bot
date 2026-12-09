"""The list of all models says only what is true of each, and its buttons lead to the right place."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tracked_configs import tracked_configs
from royale import firstlight_sim
from royale.model_library import Entry, entries


class EntriesTest(unittest.TestCase):
    def test_only_models_that_play_the_game_are_said_to(self):
        rows = {e.key: e for e in entries()}
        for key in firstlight_sim.RELEASED:
            self.assertTrue(rows[key].live, key)                # simulator models: never offered for the game
        for key in ("zero", "fish-furnace", "fish-minion-giant"):
            self.assertTrue(rows[key].live and rows[key].sim)   # weights that load here but cannot play
            self.assertEqual(len(rows[key].cards), 8)
        self.assertEqual(len(rows["hog-specialist-1"].cards), 8)
        self.assertEqual(rows["general"].cards, ())

    def test_no_weights_or_decks_twice(self):
        from royale import simulation
        self.assertEqual(len(set(firstlight_sim.RELEASED.values())), len(firstlight_sim.RELEASED))
        paths = [e.weights for e in entries() if e.weights]
        self.assertEqual(len(set(paths)), len(paths))
        decks = list(simulation.decks().values())
        for n, a in enumerate(decks):
            self.assertTrue(all(len(set(a) & set(b)) < 7 for b in decks[:n]))

    def test_trained_checkpoints_belong_to_their_model(self):
        rows = {e.key: e for e in entries([{"model": "general", "name": "run/it-1", "path": "p"}])}
        self.assertEqual(len(rows["general"].trained), 1)
        self.assertEqual(rows["everlight"].trained, ())


class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_buttons(self):
        with tracked_configs():
            from qt_ui.components.model_library import ModelLibrary
        e = [Entry("board", "Original", "x", None, (), live_note="lib_note_original",
                   best=(("hog", ("hog-rider",) * 8, 34, .6),)),
             Entry("general", "General", "x", None, ("hog-rider",) * 8, live="lib_live_unseen",
                   trained=({"name": "run/it-1", "run": "run", "iteration": 1, "path": "C:/p.pt", "goes_on": True},)),
             Entry("zero", "Zero", "", None, (), live="lib_forms", sim="lib_forms")]
        d = ModelLibrary(e)
        self.assertEqual(d.pictures, 16)                        # real card pictures, not names
        self.assertEqual(set(d.buttons), {("board", "play"), ("board", "sim"), ("general", "play"), ("general", "sim"),
                                          ("zero", "play"), *(("general@run", n) for n in
                                                              ("play", "sim", "resume", "compare", "folder"))})
        got = []
        d.play.connect(got.append)
        d.simulate.connect(lambda key: got.append(("sim", key)))
        d.resume.connect(lambda *a: got.append(a))
        for key in (("board", "play"), ("general", "sim"), ("general@run", "resume"), ("general@run", "play")):
            d.buttons[key].click()
        self.assertEqual(got, ["original", ("sim", "general"), ("general@run", "run"), "general@run"])

    def test_every_trained_version_can_be_chosen(self):
        with tracked_configs():
            from qt_ui.components.model_library import ModelLibrary
        def version(n, wins, low):
            return {"name": f"run/{n}", "path": f"C:/{n}.pt", "deck": ["knight:evo", "giant:hero", "tower:chef"],
                    "run": "run", "iteration": n, "battles": 16 * n, "against": None, "engine": "crforge",
                    "evaluation": wins and {"wins": wins, "games": 40, "win_rate_95": [low, .9]}}
        rows = tuple(version(*r) for r in ((3, 22, .4), (2, 30, .6), (1, None, None)))
        d = ModelLibrary([Entry("general", "General", "x", None, live="x", trained=rows)])
        self.assertIs(d.best_version(rows), rows[1])            # the newest is not the best, and is not said to be
        self.assertIsNone(d.best_version(rows[:1]))             # 22 of 40 proves nothing
        self.assertEqual(d.pictures, 6)
        got = []
        d.play.connect(got.append)
        d.buttons["general@run", "play"].click()                # a training's newest version, and its proven best
        d.buttons["general@run#2", "play"].click()
        self.assertEqual(got, ["general@run", "general@run#2"])


if __name__ == "__main__":
    unittest.main()
