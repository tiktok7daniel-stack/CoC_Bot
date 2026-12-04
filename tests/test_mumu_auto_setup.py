"""MuMu automatic discovery, linking and setup regression tests without hardware."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mumu_runtime import find_manager
from gui_server.emu_setup import mumu_auto_copy


class MuMuAutoSetupTests(unittest.TestCase):
    def test_discovers_global_versioned_folder_despite_stale_saved_path(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manager = root / "Netease" / "MuMuPlayerGlobal-12.0" / "nx_main" / "MuMuManager.exe"
            manager.parent.mkdir(parents=True)
            manager.touch()
            with patch.dict(os.environ, {"ProgramW6432": folder, "ProgramFiles": folder,
                                        "ProgramFiles(x86)": folder, "LOCALAPPDATA": folder},
                            clear=True), patch("mumu_runtime.sys.platform", "win32"), patch(
                                "mumu_runtime.shutil.which", return_value=None):
                self.assertEqual(find_manager(str(root / "old")), manager)
                self.assertEqual(find_manager(str(manager.with_name("MuMuPlayer.exe"))), manager)

    def test_resolves_only_unique_available_royale_instance(self):
        copies = [
            {"index": "0", "title": "first", "running": True, "adb_port": 16384},
            {"index": "1", "title": "second", "running": True, "adb_port": 16416},
        ]
        probe = lambda adb, addr: addr.endswith(":16416")
        self.assertEqual(mumu_auto_copy("main", copies, {}, "adb", probe)["index"], "1")
        self.assertIsNone(mumu_auto_copy("main", copies, {}, "adb", lambda *_: True))
        self.assertIsNone(mumu_auto_copy("main", copies, {}, "adb", lambda *_: False))
        self.assertEqual(mumu_auto_copy("main", copies, {"main": "0"}, "adb", probe)["index"], "0")
        self.assertIsNone(mumu_auto_copy("main", copies, {"main": "7"}, "adb", probe))
        self.assertEqual(mumu_auto_copy("main", copies, {"other": "1"}, "adb", probe)["index"], "0")
        self.assertIsNone(mumu_auto_copy("main", copies, {"other": "1", "other2": "0"}, "adb", probe))
        self.assertEqual(mumu_auto_copy("second", copies, {}, "adb", lambda *_: True)["index"], "1")

    def test_multiple_stopped_copies_are_not_guessed(self):
        rows = [{"index": str(i), "title": str(i), "running": False} for i in range(2)]
        self.assertIsNone(mumu_auto_copy("main", rows, {}, "adb", lambda *_: True))
        self.assertEqual(mumu_auto_copy("main", rows[:1], {}, None, lambda *_: False)["index"], "0")


if __name__ == "__main__":
    unittest.main()
