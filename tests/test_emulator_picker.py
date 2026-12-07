"""6.9.67: choose the emulator copy before a model plays. Real detect_all / best_choice / picker code;
only the emulator tools (copies, ADB) are faked."""
import os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


LD = [{"index": 0, "title": "LDPlayer", "running": True}, {"index": 1, "title": "LDPlayer-1", "running": False}]
MUMU = [{"index": "0", "title": "MuMu 12", "running": True, "adb_host_ip": "127.0.0.1", "adb_port": 16384}]


def fake_copies(profile):
    return {"ldplayer": ("ldconsole.exe", LD), "mumu": ("MuMuManager.exe", MUMU), "bluestacks": (None, [])}[
        profile["emulator"]]


def fake_shell(adb, addr, cmd, timeout=10):
    if cmd.startswith("pm list packages"):
        return "package:com.supercell.clashroyale\n" if addr == "127.0.0.1:16384" else ""
    return ""


class DetectAllTest(unittest.TestCase):
    def detect(self, app, account="main"):
        from tracked_configs import tracked_configs
        from gui_server import emu_setup
        with tracked_configs(), patch.object(emu_setup, "copies", fake_copies), \
                patch.object(emu_setup, "adb_exe", return_value="adb"), \
                patch.object(emu_setup, "adb_state", lambda adb, addr: "device"), \
                patch.object(emu_setup, "wm_size", return_value=(720, 1280)), \
                patch.object(emu_setup, "shell", fake_shell), \
                patch.object(emu_setup, "game_open", lambda adb, addr, pkg: addr == "127.0.0.1:16384"):
            return emu_setup.detect_all(app, account)

    def test_every_emulator_listed_and_the_one_with_the_game_first(self):
        from gui_server.emu_setup import best_choice
        rows = self.detect({})
        self.assertEqual([(r["emulator"], r["index"]) for r in rows],
                         [("mumu", "0"), ("ldplayer", "0"), ("ldplayer", "1")])
        mumu, ld_running, ld_stopped = rows
        self.assertTrue(mumu["game_open"] and mumu["royale"])
        self.assertEqual(mumu["size"], (720, 1280))
        self.assertEqual(ld_running["address"], "127.0.0.1:5555")
        self.assertFalse(ld_running["royale"])
        self.assertIsNone(ld_stopped["adb"])                 # a stopped copy is not probed
        self.assertIs(best_choice(rows), mumu)              # the only copy with the game open

    def test_linked_copy_wins_and_no_guess_between_two(self):
        from gui_server.emu_setup import best_choice
        rows = self.detect({"emulator_links": {"main": 1}}, "main")
        linked = [r for r in rows if r["linked"]]
        self.assertEqual([(r["emulator"], r["index"]) for r in linked], [("ldplayer", "1")])
        self.assertIs(best_choice(rows), linked[0])
        two = [dict(r, game_open=True, linked=False) for r in rows[:2]]
        self.assertIsNone(best_choice(two))


class PickerTest(unittest.TestCase):
    def test_choice_is_saved_as_the_accounts_emulator_and_link(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from qt_ui.components.emulator_picker import EmulatorPicker, describe, usable
        store = SimpleNamespace(APP={"royale_emulator": "ldplayer"}, account="main", changed=Mock(), save=Mock())
        rows = [{"emulator": "mumu", "name": "MuMu Player", "index": "0", "title": "MuMu 12", "running": True,
                 "address": "127.0.0.1:16384", "adb": "device", "size": (720, 1280), "royale": True,
                 "game_open": True, "linked": False},
                {"emulator": "ldplayer", "name": "LDPlayer", "index": "0", "title": "LDPlayer", "running": True,
                 "address": "127.0.0.1:5555", "adb": "device", "size": (720, 1280), "royale": False,
                 "game_open": False, "linked": False}]
        picker = EmulatorPicker(store)
        picker.show_rows(rows)
        self.assertIs(picker.choice, rows[0])               # preselected: the only copy with the game open
        self.assertTrue(picker.go.isEnabled())
        self.assertFalse(usable(rows[1]))                   # running, ADB ok, but no Clash Royale: cannot be picked
        self.assertIn("720x1280", describe(rows[0]))
        from tracked_configs import tracked_configs
        import tempfile
        from qt_ui.components import emulator_picker as ep
        with tempfile.TemporaryDirectory() as folder, patch.object(ep, "MEMORY", Path(folder) / "m.json"), \
                tracked_configs():
            picker.confirm()
            self.assertEqual(ep.remembered(store.APP, "main")["index"], "0")      # the next Start goes straight to it
            self.assertIsNone(ep.remembered(store.APP, "other"))
            self.assertIsNone(ep.remembered({**store.APP, "royale_emulator": "ldplayer"}, "main"))
            ep.remember(rows=rows)
            again = EmulatorPicker(store, detect=Mock(side_effect=AssertionError("searched")))
            again.scan()                                    # shown from memory, no search
            self.assertEqual(again.choice["index"], "0")
        self.assertEqual(store.APP["royale_emulator"], "mumu")
        self.assertEqual(store.APP["royale_live_source"], "emulator")
        self.assertEqual(store.APP["royale_emulator_links"], {"mumu": {"main": "0"}})
        store.save.assert_called_once()
        self.assertEqual(picker.result(), EmulatorPicker.Accepted)

    def test_a_saved_or_single_copy_is_taken_without_asking(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        import tempfile
        from qt_ui.components import emulator_picker as ep
        from tracked_configs import tracked_configs
        row = {"emulator": "ldplayer", "name": "LDPlayer", "index": "2", "title": "two", "running": True,
               "address": "127.0.0.1:5559", "adb": "device", "size": (720, 1280), "royale": True,
               "game_open": False, "linked": False}
        stopped = {**row, "index": "0", "running": False, "adb": ""}
        self.assertIs(ep.only_one([stopped, row]), row)
        self.assertIsNone(ep.only_one([row, {**row, "index": "3"}]))
        self.assertIsNone(ep.only_one([stopped]))
        app = {"royale_emulator": "ldplayer", "emulator_links": {"main": "2"}}
        self.assertEqual(ep.configured(app, "main")["index"], "2")
        self.assertIsNone(ep.configured(app, "other"))
        store = SimpleNamespace(APP={"royale_emulator": "ldplayer"}, account="main", changed=Mock(), save=Mock())
        with tempfile.TemporaryDirectory() as folder, patch.object(ep, "MEMORY", Path(folder) / "m.json"), \
                tracked_configs():
            several = ep.EmulatorPicker(store)
            several.alone = True
            several.show_rows([row, {**row, "index": "3"}])
            self.assertEqual(several.result(), 0)           # two are open: the user is asked
            one = ep.EmulatorPicker(store)
            one.alone = True
            one.show_rows([stopped, row])
            self.assertEqual(one.result(), ep.EmulatorPicker.Accepted)
            self.assertEqual(store.APP["emulator_links"], {"main": "2"})

    def test_cancel_starts_nothing(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from qt_ui.components.royale_model_manager import RoyaleModelManager
        manager = SimpleNamespace(configured_transport=lambda: "ldplayer", start_autoplay=Mock(), store=None,
                                  sync_configured_source=Mock(), refresh_controls=Mock(), _chosen=None)
        manager.pick_device = lambda picker=None, **kw: RoyaleModelManager.pick_device(manager, picker, **kw)
        manager.known_device = lambda: RoyaleModelManager.known_device(manager)
        with patch("qt_ui.components.emulator_picker.EmulatorPicker") as cls:
            cls.Accepted = 1
            cls.return_value.exec.return_value = 0
            manager.window = lambda: None
            self.assertFalse(RoyaleModelManager.choose_device_then_play(manager))
            manager.start_autoplay.assert_not_called()
            cls.return_value.exec.return_value = 1
            cls.return_value.choice = {"emulator": "mumu", "index": "0", "name": "MuMu Player"}
            self.assertTrue(RoyaleModelManager.choose_device_then_play(manager))
            manager.start_autoplay.assert_called_once()
            self.assertEqual(manager._chosen["emulator"], "mumu")     # the prepare step starts this copy only


if __name__ == "__main__":
    unittest.main()


class StartButtonTest(unittest.TestCase):
    def test_pressing_start_playing_opens_the_emulator_choice(self):
        """6.9.69: clicked(bool) used to arrive as `picker`=False -> False.exec() failed silently, nothing showed."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from tracked_configs import tracked_configs
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from royale.model_manager import HOG, Model
            neural = Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
                           cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            with patch.object(ui, "models", return_value=[neural]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            with patch.object(manager, "configured_transport", return_value="mumu"), \
                    patch.object(manager, "start_autoplay") as start, \
                    patch("qt_ui.components.emulator_picker.EmulatorPicker") as cls:
                cls.return_value.exec.return_value = 0          # the user cancels the dialog
                manager.auto_button.setEnabled(True)
                manager.auto_button.click()                     # the real button and its real signal
                cls.return_value.search.assert_called_once()    # nothing is saved: it was built, searched and shown
                cls.return_value.exec.assert_called_once()
                start.assert_not_called()
