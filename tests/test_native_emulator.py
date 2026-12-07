"""6.9.64: Native Brain's Training Camp session on an emulator copy (MuMu / LDPlayer / BlueStacks).
Real NativeTraining / emulator_info / manager code; only ADB (subprocess) and the video source are faked."""
import os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

WM_SIZE = "Physical size: 720x1280\n"
WM_DENSITY = "Physical density: 240\n"
DISPLAYS = "mCurrentRotation=ROTATION_0\n mAppBounds=Rect(0, 0 - 720, 1280)\n"


def fake_adb(calls):
    def output(adb, *args, **_kw):
        calls.append(args)
        words = args[3:]
        if words[:2] == ("wm", "size"): return WM_SIZE
        if words[:2] == ("wm", "density"): return WM_DENSITY
        if words[:2] == ("dumpsys", "window"):
            return DISPLAYS if words[2:] == ("displays",) else \
                "  mCurrentFocus=Window{1 u0 com.supercell.clashroyale/com.supercell.titan.GameApp}\n"
        if words[:3] == ("cmd", "package", "list"): return "package:com.supercell.clashroyale\n"
        if words[:1] == ("getprop",): return "9\n"
        return ""
    return output


class NativeOnEmulatorTest(unittest.TestCase):
    identity = ("ldplayer", "C:/LDPlayer9/ldconsole.exe", "1")

    def test_emulator_info_and_session_bound_to_the_copy(self):
        from royale import android_phone, native_training
        calls = []
        with patch.object(android_phone, "adb_output", fake_adb(calls)):
            info = android_phone.emulator_info("C:/LDPlayer9/adb.exe", "127.0.0.1:5557", self.identity)
        self.assertEqual(info["serial"], "127.0.0.1:5557")
        self.assertEqual(info["identity"], self.identity)
        self.assertEqual(info["adb"], "C:/LDPlayer9/adb.exe")
        self.assertEqual(tuple(info["size"]), (720, 1280))
        self.assertTrue(all(c[:2] == ("-s", "127.0.0.1:5557") for c in calls))

        frame = np.zeros((1280, 720, 3), np.uint8)
        video = SimpleNamespace(latest_array=lambda: (1, frame, native_training.monotonic()),
                                source_identity=self.identity, is_fresh=lambda: True)
        job = native_training.NativeTraining(video, info, (), Path("bank.npz"), 1)
        self.assertEqual((job.adb, job.target, job.device), ("C:/LDPlayer9/adb.exe", "127.0.0.1:5557", "ldplayer"))
        taps = []
        with patch.object(native_training, "adb_output", fake_adb(taps)):
            job._tap(.5, .5)                              # a menu tap lands on this copy, in its own pixels
        self.assertEqual(taps[-1], ("-s", "127.0.0.1:5557", "shell", "input", "tap", "360", "640"))
        video.source_identity = ("ldplayer", "C:/LDPlayer9/ldconsole.exe", "2")   # Live switched to another copy
        with self.assertRaises(ConnectionError):
            job._sample()

    def test_not_installed_is_a_clear_error(self):
        from royale import android_phone
        def output(adb, *args, **_kw):
            return "" if "package" in args else WM_SIZE
        with patch.object(android_phone, "adb_output", output):
            with self.assertRaisesRegex(RuntimeError, "not installed on ldplayer copy 1"):
                android_phone.emulator_info("adb", "127.0.0.1:5557", self.identity)

    def test_manager_hands_the_prepared_copy_to_the_native_session(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from tracked_configs import tracked_configs
        QApplication.instance() or QApplication([])
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            with patch.object(ui, "page", return_value={"total": 0, "items": []}), \
                    patch.object(ui, "playable", return_value=True):     # no Clash-AI runtime on this machine
                manager = ui.RoyaleModelManager()
            got = []
            manager.native_device_ready.connect(lambda info, limit: got.append((info, limit)))
            manager._device = ("adb.exe", "127.0.0.1:5557", self.identity)
            native = next(i for i in range(manager.engine.count()) if manager.engine.itemData(i).key == "native")
            manager.engine.setCurrentIndex(native)
            self.assertFalse(manager.auto_button.isHidden())
            for n in range(manager.engine.count()):         # Start stays, and says why when it cannot be pressed
                manager.engine.setCurrentIndex(n)
                self.assertFalse(manager.auto_button.isHidden())
                self.assertEqual(manager.start_reason.isHidden(), not manager.start_problem())
            manager.engine.setCurrentIndex(native)
            manager.auto_matches.setValue(3)
            device = {"serial": "127.0.0.1:5557", "size": (720, 1280)}
            manager._display = device
            if True:
                with patch.object(manager, "_launch_loop") as loop:
                    manager._launch_native()                # 9:16: the checked match loop, no phone session
                    loop.assert_called_once_with()
                    manager.autoplay = type("Loop", (), {"running": True})()
                    manager._launch_native()                # running: the timer that shows the match window goes on
                    self.assertTrue(manager._auto_timer.isActive())
                    manager.autoplay = None
                    loop.reset_mock()
                    loop()
                    device["size"] = (900, 1280)            # no measured layout: refused, nothing asked
                    manager._launch_native()
                    loop.assert_called_once_with()
                self.assertIsNone(manager._match_dialog)
                device["size"] = (1080, 2400)
                manager._launch_native()
            self.assertEqual(got, [])                       # not before the user chose
            self.assertTrue(manager._match_dialog.battle.isHidden())
            manager._match_dialog.training.setChecked(True)
            manager._match_dialog.go.click()
            self.assertEqual(got, [(device, 3)])
            manager._device = None                          # nothing prepared: a message, no session
            manager._launch_native()
            self.assertEqual(len(got), 1)
            self.assertIn("Native", manager.auto_status.text())


if __name__ == "__main__":
    unittest.main()
