"""Setup checks (royale.setup_check): read-only answers per emulator copy; emulator consoles and adb are mocked."""
import unittest
from unittest import mock

from royale import setup_check as S

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (720).to_bytes(4, "big") + (1280).to_bytes(4, "big") + b"\x08\x06"


def fake_shell(cmd, timeout=10, binary=False):
    """What a running LDPlayer copy with Clash Royale open answers."""
    line = " ".join(cmd)
    if "screencap" in line:
        return PNG
    for key, answer in (("getprop", "9\n"), ("wm size", "Physical size: 720x1280\n"), ("wm density", "Physical density: 240\n"),
                        ("pm list", "package:com.supercell.clashroyale\n"), ("dumpsys", "versionName=10.4.3\n"),
                        ("pidof", "4242\n")):
        if key in line:
            return answer
    return ""


class SetupCheckTest(unittest.TestCase):
    def test_png_size_and_display_shape(self):
        self.assertEqual(S.png_size(PNG), (720, 1280))
        self.assertIsNone(S.png_size(b"not a png"))
        self.assertTrue(S.display_ok(720, 1280))
        self.assertTrue(S.display_ok(1080, 1920))
        self.assertFalse(S.display_ok(1280, 720))          # landscape
        self.assertFalse(S.display_ok(900, 1600 + 200))    # not 9:16

    def _run(self, rows, links):
        app = {"royale_emulator": "ldplayer", "emulator_links": links, "accounts": ["main"]}
        with mock.patch("settings.load_app", return_value=app), \
                mock.patch("gui_server.emu_setup.copies", side_effect=lambda p: ("ldconsole", [{"index": 2}])
                           if p["emulator"] == "ldplayer" else (None, [])), \
                mock.patch("gui_server.emu_setup.detect_all", return_value=rows), \
                mock.patch("gui_server.emu_setup.adb_exe", return_value="adb.exe"), \
                mock.patch.object(S, "_out", side_effect=fake_shell):
            return S.run("main")

    def test_every_check_passes_on_a_ready_copy(self):
        rows = [{"emulator": "ldplayer", "name": "LDPlayer", "index": "2", "title": "LDPlayer-2", "running": True,
                 "address": "127.0.0.1:5559", "adb": "device", "size": (720, 1280), "royale": True, "game_open": True}]
        out = self._run(rows, {"main": "2"})
        self.assertEqual({s["key"]: s["state"] for s in out["steps"]},
                         {"emulator": "pass", "device": "pass", "android": "pass", "display": "pass", "game": "pass",
                          "observer": "pass"})
        self.assertEqual(out["chosen"]["title"], "LDPlayer-2")
        self.assertTrue(out["devices"][0]["chosen"])
        self.assertEqual(out["devices"][0]["game_version"], "10.4.3")

    def test_preview_comes_from_the_selected_game_and_disappears_when_focus_changes(self):
        def answer(cmd, timeout=10, binary=False):
            seen.append(cmd)
            if "dumpsys window" in cmd:
                return focus.pop(0)
            return fake_shell(cmd, timeout, binary)

        game = "mCurrentFocus=Window{1 u0 com.supercell.clashroyale/GameActivity}"
        rows = [{"emulator": "ldplayer", "name": "LDPlayer", "index": str(index),
                 "title": f"LDPlayer-{index}", "running": True, "address": f"serial-{index}",
                 "adb": "device", "size": (720, 1280)} for index in (1, 2)]
        for second in (game, "mCurrentFocus=Window{2 u0 com.android.launcher/Launcher}"):
            with self.subTest(focus_after=second):
                seen, focus = [], [game, second]
                with mock.patch("settings.load_app", return_value={"royale_emulator": "ldplayer",
                                                                     "emulator_links": {"main": "2"}}), \
                        mock.patch("gui_server.emu_setup.copies", return_value=("console", [{}])), \
                        mock.patch("gui_server.emu_setup.detect_all", return_value=[dict(row) for row in rows]), \
                        mock.patch("gui_server.emu_setup.adb_exe", return_value="adb"), \
                        mock.patch.object(S, "_out", side_effect=answer):
                    result = S.run("main", preview=True)
                self.assertEqual(["serial-2", "serial-2"],
                                 [cmd[2] for cmd in seen if "dumpsys window" in cmd])
                self.assertEqual(bool(result["preview"]), second == game)
                self.assertNotIn("preview", result["devices"][1])

    def test_no_linked_copy_waits_and_never_guesses(self):
        rows = [{"emulator": "ldplayer", "name": "LDPlayer", "index": "2", "title": "LDPlayer-2", "running": True,
                 "address": "127.0.0.1:5559", "adb": "device", "size": (720, 1280), "royale": True, "game_open": True}]
        out = self._run(rows, {})
        steps = {s["key"]: s["state"] for s in out["steps"]}
        self.assertEqual(steps["device"], "todo")
        self.assertEqual({steps[k] for k in ("android", "display", "game", "observer")}, {"wait"})
        self.assertIsNone(out["chosen"])


if __name__ == "__main__":
    unittest.main()
