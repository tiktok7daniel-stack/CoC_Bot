"""MuMuManager / LDPlayer consoles are Qt programs: our Qt settings must not reach them (offscreen made MuMuManager
stop with a "no Qt platform plugin" dialog during offscreen tests)."""
import os
import unittest
from unittest import mock

import mumu_runtime


class ExternalEnv(unittest.TestCase):
    def test_qt_settings_removed_rest_kept(self):
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen", "QT_PLUGIN_PATH": "x",
                                          "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu", "KEEP_ME": "1"}):
            env = mumu_runtime.external_env()
        self.assertNotIn("QT_QPA_PLATFORM", env)
        self.assertNotIn("QT_PLUGIN_PATH", env)
        self.assertNotIn("QTWEBENGINE_CHROMIUM_FLAGS", env)
        self.assertEqual(env["KEEP_ME"], "1")

    def test_manager_command_uses_it(self):
        rt = mumu_runtime.MuMuRuntime("C:/nowhere/MuMuManager.exe")
        done = mock.Mock(returncode=0, stdout='{"errcode": 0}', stderr="")
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}), \
                mock.patch.object(mumu_runtime.subprocess, "run", return_value=done) as run:
            try:
                rt.command("info", "-v", "all")
            except RuntimeError:
                pass
        self.assertNotIn("QT_QPA_PLATFORM", run.call_args.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
