"""6.9.86: the AI Live page never squeezes the model card below its own height (Advanced open on a laptop screen
drew the checkpoint, device, vision source and Dry run under the picture cards)."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PySide6.QtWidgets import QApplication
from tracked_configs import tracked_configs


class AiScreenFitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_advanced_settings_get_their_full_height_in_a_short_window(self):
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from qt_ui.screens.royale_ai_screen import RoyaleAiScreen
            from royale.model_manager import Model, HOG

            neural = Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
                           cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            store = SimpleNamespace(APP={"royale_emulator": "ldplayer"}, account="main", filling=False,
                                    set=Mock(), bind=Mock())
            ctx = SimpleNamespace(api=Mock(), store=store, poller=Mock())
            with patch.object(ui, "models", return_value=[neural]), \
                    patch.object(ui, "page", return_value={"total": 0, "items": []}), \
                    patch.object(ui, "playable", return_value=True):
                screen = RoyaleAiScreen(ctx)
            try:
                screen.timer.stop(); screen.ftimer.stop()
                screen.setFixedSize(1366, 640)       # a maximised window cannot grow past the screen
                screen.show()
                card = screen.model_manager
                card.advanced_toggle.setChecked(True)
                for _ in range(5):
                    self.app.processEvents()
                pictures = screen.pic.parentWidget().parentWidget()        # the picture + "AI mind" row
                card_bottom = card.mapTo(screen, card.rect().bottomLeft()).y()
                self.assertGreater(pictures.mapTo(screen, pictures.rect().topLeft()).y(), card_bottom)
                self.assertGreaterEqual(card.height(), card.minimumSizeHint().height())
            finally:
                screen.close()


if __name__ == "__main__":
    unittest.main()
