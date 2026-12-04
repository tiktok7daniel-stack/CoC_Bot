"""Regressions for account-scoped MuMu setup and read-only capture."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mumu_runtime import MuMuRuntime, adb_address, choose_instance, royale_activity
from royale.mumu_capture import portrait_point
from tracked_configs import tracked_configs


class MuMuTests(unittest.TestCase):
    def test_selected_index_and_reported_address_override_automatic_match(self):
        rows = [{"index": "1", "name": "main", "adb_port": 59141},
                {"index": "7", "name": "other", "adb_port": 60142}]
        self.assertEqual(adb_address(choose_instance(rows, "main", "7")), "127.0.0.1:60142")
        self.assertIsNone(choose_instance(rows, "main", "3"))
        self.assertIsNone(adb_address({"index": "1", "is_process_started": True}))
        self.assertIsNone(adb_address({"adb_port": 60142, "adb_host_ip": "192.168.1.1"}))

    def test_launch_reads_the_current_port_after_android_is_ready(self):
        runtime = MuMuRuntime("MuMuManager.exe")
        answers = iter([{"is_process_started": False}, {"errcode": 0},
                        {"is_android_started": False, "adb_port": 63017},
                        {"is_android_started": True, "adb_port": 63018}])
        from subprocess import CompletedProcess
        import json

        def command(args, **kwargs):
            return CompletedProcess(args, 0, stdout=json.dumps(next(answers)), stderr="")

        with patch("mumu_runtime.subprocess.run", side_effect=command) as run:
            runtime.launch(4)
            self.assertEqual(runtime.wait_address(4, timeout=5), "127.0.0.1:63018")
        self.assertEqual(run.call_args_list[1].args[0][1:], ["control", "--vmindex", "4", "launch"])

    def test_game_resolution_uses_only_the_official_package(self):
        self.assertIsNone(royale_activity(lambda cmd: "No activity found"))
        self.assertIsNone(royale_activity(lambda cmd: "other.package/.Main"))
        self.assertEqual(royale_activity(lambda cmd: "priority=0\ncom.supercell.clashroyale/.Game"),
                         "com.supercell.clashroyale/.Game")

    def test_portrait_mapping_tracks_frame_dimensions(self):
        self.assertEqual(portrait_point(1080, 2400, (.5, .5)), (540, 1200))
        self.assertEqual(portrait_point(720, 1280, (1, 1)), (719, 1279))
        self.assertIsNone(portrait_point(2400, 1080, (.5, .5)))

    def test_royale_emulator_and_links_do_not_modify_coc(self):
        with tracked_configs():
            from settings import emulator_for, emulator_links_for, set_emulator_link

            app = {"emulator": "ldplayer", "royale_emulator": "mumu", "emulator_links": {"same": "0"}}
            set_emulator_link(app, "same", "7", royale=True)
            self.assertEqual(emulator_for(app), "ldplayer")
            self.assertEqual(emulator_links_for(app), {"same": "0"})
            self.assertEqual(emulator_for(app, royale=True), "mumu")
            self.assertEqual(emulator_links_for(app, royale=True), {"same": "7"})
            app["royale_emulator"] = "bluestacks"
            self.assertEqual(emulator_links_for(app, royale=True), {})
