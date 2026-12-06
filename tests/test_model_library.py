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
        e = [Entry("board", "Original", "x", None, (), "", "lib_note_original", ""),
             Entry("general", "General", "x", None, ("hog-rider",) * 8, "lib_live_unseen", "", "",
                   ({"name": "run/it-1", "path": "C:/p.pt"},)),
             Entry("zero", "Zero", "", None, (), "lib_forms", "", "lib_forms")]
        d = ModelLibrary(e)
        self.assertEqual(set(d.buttons), {("board", "play"), ("board", "sim"), ("general", "sim"),
                                          ("general", "resume")})
        got = []
        d.play.connect(got.append)
        d.simulate.connect(lambda *a: got.append(a))
        for key in (("board", "play"), ("general", "sim"), ("general", "resume")):
            d.buttons[key].click()
        self.assertEqual(got, ["original", ("general", ""), ("general", "C:/p.pt")])


if __name__ == "__main__":
    unittest.main()
