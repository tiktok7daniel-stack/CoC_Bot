"""The web face (web/dist in Qt WebEngine) on the real Ultimate window: loads from disk, answers through the real
QWebChannel, pushes the live state, drives the manager's own widgets, refuses what it cannot do, switches faces."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist" / "index.html"


def _webengine():
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(DIST.is_file(), "web/dist not built (npm run build in web/)")
@unittest.skipUnless(_webengine(), "this PySide6 has no Qt WebEngine")
class WebFace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
        env.pop("PYTHONHOME", None)
        r = subprocess.run([sys.executable, str(ROOT / "tests" / "web_face_probe.py")], capture_output=True,
                           text=True, timeout=240, env=env, cwd=str(ROOT))
        line = next((l for l in r.stdout.splitlines() if l.startswith("PROBE ")), None)
        if line is None:
            raise AssertionError(f"probe failed (exit {r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}")
        cls.p = json.loads(line[6:])

    def test_page_loads_from_disk(self):
        self.assertIsNotNone(self.p["ready_s"], "the page never said it was ready")
        self.assertEqual(self.p["title"], "Crownlab")
        # the page must get the window's size; with Direct3D next to the Live view's OpenGL widget it got 0x0 (black)
        self.assertEqual(self.p["graphics_api"], "OpenGL")  # (OpenGLRhi is its alias)
        self.assertGreater(min(self.p["viewport"]), 100, f"page viewport {self.p['viewport']}")

    def test_data_through_real_channel(self):
        self.assertTrue(self.p["info_version"])
        self.assertGreater(self.p["builder_cards"], 100)
        self.assertTrue(self.p["builder_keys_unique"], "each base card must appear once in the deck builder")

    def test_unknown_call_is_refused(self):
        self.assertIn("unknown call", self.p["unknown_answer"]["error"])

    def test_state_is_pushed(self):
        self.assertEqual(self.p["push_keys"], ["can_start", "decks", "model", "models", "running"])

    def test_actions_drive_the_manager_widgets(self):
        self.assertEqual(self.p["matches_widget"], 3)

    def test_every_page_draws(self):
        slow = {k: v for k, v in self.p["switch_ms"].items() if v is None}
        self.assertEqual(slow, {}, "pages that never reported drawn")
        self.assertEqual(self.p["h1_decks"], "Decks")

    def test_crownlab_window(self):
        """Windows retains the Snap frame styles beneath the Crownlab controls."""
        self.assertFalse(self.p["frameless"])
        self.assertEqual(self.p["window_title"], "Crownlab")
        self.assertNotIn("Crownlab", self.p["titlebar"])
        self.assertEqual(self.p["win_buttons"], ["Full screen (F11)", "Minimize", "Maximize", "Close"])
        self.assertFalse(self.p["win_state"]["fullscreen"])
        self.assertTrue(self.p["after_max"])
        self.assertGreater(self.p["components"], 8)
        self.assertEqual(self.p["sources"], ["screen_vision", "crforge_seat", "crforge_observer", "memory_reading"])

    def test_decks_language_and_web_notifications(self):
        self.assertTrue(self.p["rtl_decks"])
        self.assertTrue(self.p["web_notices"])
        self.assertTrue(self.p["legacy_notices_hidden"])

    def test_workbench_and_back(self):
        self.assertEqual((self.p["workbench"], self.p["web_again"]), (1, 0))


class PersistentDeckSelection(unittest.TestCase):
    def test_save_and_use_survives_reload_with_order_and_forms(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from royale import deck_library
        from qt_ui.web.api import deck_save

        cards = ["cannon:evo", "knight:hero", "bats:evo", "icewizard", "fireball", "skeletons", "hog-rider", "barbarianbarrel"]
        with TemporaryDirectory() as folder, patch.object(deck_library, "STORE", Path(folder) / "decks.json"):
            result = deck_save("My active deck", cards, True)
            self.assertTrue(result["ok"], result)
            self.assertEqual(deck_library.active()["cards"], cards)
            self.assertEqual(deck_library.active()["id"], result["id"])
            other = deck_save("Other draft", cards[::-1], False)
            self.assertTrue(other["ok"], other)
            self.assertNotEqual(other["id"], result["id"])
            self.assertEqual(deck_library.active()["name"], "My active deck")
            deck_library.set_favorite(result["id"], True)
            self.assertEqual(deck_library.active()["cards"], cards)
            deck_library.delete_custom(result["id"])
            self.assertIsNone(deck_library.active())


class InlineEmulatorSelection(unittest.TestCase):
    def test_selects_detected_copy_and_handles_a_failed_save(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from qt_ui.web.bridge import Bridge

        row = {"emulator": "ldplayer", "index": "2", "name": "LDPlayer",
               "title": "LDPlayer-2", "running": False, "adb": None, "royale": False}
        store = SimpleNamespace(account="account", APP={"royale_emulator": "mumu"},
                                changed=Mock(), save=lambda *, silent, done: done(False))
        manager = SimpleNamespace(store=store, _auto_pending=False, _chosen=None,
                                  sync_configured_source=Mock(), refresh_controls=Mock())
        bridge = SimpleNamespace(m=manager, state=lambda: {"running": False, "analyzing": False},
                                 _emulator_snapshot=("account", (row,)), _saving_emulator=False,
                                 push=Mock(), answered=SimpleNamespace(emit=Mock()))
        with patch("qt_ui.components.emulator_picker.remember") as remember:
            Bridge._select_emulator(bridge, "invalid", "ldplayer", "99")
            remember.assert_not_called()
            self.assertIn("Refresh the emulator", bridge.answered.emit.call_args.args[1])
            Bridge._select_emulator(bridge, "failed", "ldplayer", "2")
            self.assertEqual(store.APP, {"royale_emulator": "mumu"})
            self.assertIsNone(manager._chosen)
            store.save = lambda *, silent, done: done(True)
            Bridge._select_emulator(bridge, "saved", "ldplayer", "2")
            remember.assert_called_once_with(account="account", choice=row)
        self.assertEqual(store.APP["emulator_links"]["account"], "2")
        self.assertIs(manager._chosen, row)
        self.assertTrue(json.loads(bridge.answered.emit.call_args.args[1])["data"]["ok"])


class PlayerScan(unittest.TestCase):
    def test_collection_unlocks_do_not_change_deck_forms(self):
        from unittest.mock import patch
        from qt_ui.web.api import player_scan
        profile = {"tag": "#C0G20PR2", "name": "Example",
                   "cards": [{"id": 26000000, "level": 12, "maxLevel": 16, "evolutionLevel": 3}],
                   "currentDeck": [{"id": 27000000, "evolutionLevel": 1},
                                   {"id": 26000000, "evolutionLevel": 2}]}
        with patch("royale.cr_api._get", return_value=profile) as read:
            result = player_scan("cOg2Opr2", "test-token")
        read.assert_called_once_with("/players/#C0G20PR2", "test-token")
        self.assertEqual(result["deck"], ["cannon:evo", "knight:hero"])
        self.assertEqual(result["levels"], {"knight": 12})
        self.assertFalse(result["ambiguous"])

    def test_invalid_tag_and_ambiguous_deck_slot(self):
        from unittest.mock import patch
        from qt_ui.web.api import player_scan
        with patch("royale.cr_api._get", return_value={"currentDeck": [{"id": 26000000, "evolutionLevel": 3}]}) as read:
            self.assertEqual(player_scan("https://example.com", "test-token")["code"], "bad_tag")
            read.assert_not_called()
            self.assertTrue(player_scan("#C0G20PR2", "test-token")["ambiguous"])


if __name__ == "__main__":
    unittest.main()
