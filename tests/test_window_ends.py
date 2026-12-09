"""The window's process dying by itself ends the app and is written down, instead of leaving it running unseen."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tracked_configs import tracked_configs


class WindowEndsTest(unittest.TestCase):
    def launch(self, pipe, alive):
        with tracked_configs():
            import gui
            import launch
            window = SimpleNamespace(is_alive=lambda: alive, exitcode=1)
            app = SimpleNamespace(server_port=1, window_proc=window, stop=Mock())
            args = SimpleNamespace(id=None, ids=None)
            with patch.object(gui, "init_gui", return_value=pipe), patch.object(gui, "get_gui", return_value=app), \
                    patch.object(gui, "start_log") as log, patch.object(launch, "DISABLE_DEVICE_SLEEP", False, create=True):
                launch.gui_launch(args)
            return app, log

    def test_a_dead_window_ends_the_app_and_is_logged(self):
        app, log = self.launch(Mock(poll=Mock(return_value=False)), alive=False)
        app.stop.assert_called_once()
        log.assert_called_once()

    def test_a_closed_window_ends_it_without_a_word(self):
        app, log = self.launch(Mock(poll=Mock(side_effect=[False, True]), recv=Mock(return_value=-1)), alive=True)
        app.stop.assert_called_once()
        log.assert_not_called()


if __name__ == "__main__":
    unittest.main()
