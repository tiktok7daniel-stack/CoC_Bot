"""Selected-model Start routing and shared frame transport regressions."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import QProcess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tracked_configs import tracked_configs


class LiveStartTests(unittest.TestCase):
    def test_selected_model_start_does_not_substitute_original(self):
        with tracked_configs():
            from qt_ui.window import MainWindow
            manager = Mock()
            manager.start_selected_live.return_value = False
            window = SimpleNamespace(store=SimpleNamespace(APP={"royale_model_selection": {"model": "native"}}),
                                     screens={"royale_ai": SimpleNamespace(model_manager=manager)},
                                     show_screen=Mock(), toast=Mock())
            manager.status.text.return_value = "Recording only"
            self.assertTrue(MainWindow.start_selected_royale_model(window))
            manager.start_selected_live.assert_called_once_with("native")
            window.show_screen.assert_called_once_with("royale_ai")
            window.store.APP["royale_model_selection"] = {"model": "original"}
            self.assertFalse(MainWindow.start_selected_royale_model(window))

    def test_shared_frame_rejects_changed_source_before_writing(self):
        with tracked_configs():
            from qt_ui.components.royale_model_manager import RoyaleModelManager
            from royale.phone_feed import HEADER
            source = ("mumu", "manager.exe", "1")
            context = ("main", "mumu", "manager.exe", "1")
            worker = Mock()
            worker.state.return_value = QProcess.Running
            worker.bytesToWrite.return_value = 0
            manager = SimpleNamespace(phone_feed=True, stopping=False, worker=worker,
                                      feed_context=context, live_context=lambda: context,
                                      _phone_serial=source, _phone_sent=(0, 0), stop_analysis=Mock())
            frame = (9, np.zeros((8, 4, 3), dtype=np.uint8), 10.0)
            RoyaleModelManager.offer_phone_frame(manager, frame, source)
            self.assertEqual(worker.write.call_count, 2)
            self.assertEqual(HEADER.unpack(worker.write.call_args_list[0].args[0]), (9, 10.0, 4, 8))
            worker.reset_mock()
            RoyaleModelManager.offer_phone_frame(manager, frame, ("mumu", "manager.exe", "2"))
            manager.stop_analysis.assert_called_once()
            worker.write.assert_not_called()

    def test_visible_hand_is_not_complete_deck_verification(self):
        with tracked_configs():
            from royale.observation_contract import visible_hand_match
            from royale.model_manager import HOG
            hand = [("hog-rider", True), ("log", True), ("cannon-ev1", True), (None, False)]
            self.assertEqual(visible_hand_match(hand, HOG), (2, ("cannon-ev1",)))
            self.assertEqual(visible_hand_match([("hog-rider", True)] * 4, HOG), (1, ()))
            self.assertIsNone(visible_hand_match([], HOG))


if __name__ == "__main__":
    unittest.main()
