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
        """No Windows frame: the page's own title bar with four window buttons; the name in text only."""
        self.assertTrue(self.p["frameless"])
        self.assertEqual(self.p["window_title"], "Crownlab")
        self.assertIn("Crownlab", self.p["titlebar"])
        self.assertEqual(self.p["win_buttons"], ["Full screen (F11)", "Minimize", "Maximize", "Close"])
        self.assertFalse(self.p["win_state"]["fullscreen"])
        self.assertTrue(self.p["after_max"])
        self.assertGreater(self.p["components"], 8)
        self.assertEqual(self.p["sources"], ["screen_vision", "crforge_seat", "crforge_observer", "memory_reading"])

    def test_workbench_and_back(self):
        self.assertEqual((self.p["workbench"], self.p["web_again"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
