"""Model-manager layout and live-source regressions (no device or weights needed)."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
from tracked_configs import tracked_configs


class ModelManagerLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_controls_do_not_overlap_in_ltr_or_rtl(self):
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from qt_ui.theme import qss
            from royale.model_manager import Model, HOG, NATIVE
            from royale.deck_catalog import signature

            native = Model("native", "Clash-AI Native Brain", "Tactical rules / learned placement",
                           cards=NATIVE, deck_name="Native starter deck", mode="replay")
            neural = Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
                           cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            original = Model("original", "Clash Farmer Original AI", "ONNX", mode="simulator")
            with patch.object(ui, "models", return_value=[native, neural, original]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                card = ui.RoyaleModelManager()
                host = QWidget()
                host.setStyleSheet(qss())
                layout = QVBoxLayout(host)
                layout.addWidget(card)
                try:
                    for direction in (Qt.LeftToRight, Qt.RightToLeft):
                        host.setLayoutDirection(direction)
                        for width in (960, 1280):
                            host.resize(width, 420)
                            host.show()
                            self.app.processEvents()
                            fields = (card.engine, card.checkpoint, card.deck, card.device, card.input)
                            buttons = (card.recording_button, card.evidence_button, card.start, card.stop)
                            for control in fields:
                                self.assertGreaterEqual(control.height(), 42, control.currentText())
                            for button in buttons:
                                self.assertGreaterEqual(button.height(), 40, button.text())
                            self.assertLess(max(control.geometry().bottom() for control in fields),
                                            min(button.geometry().top() for button in buttons))
                            self.assertLess(max(button.geometry().bottom() for button in buttons),
                                            min(picture.geometry().top() for picture, _ in card.deck_tiles))
                    self.assertEqual(signature(card.deck.currentData()), signature(NATIVE))
                    self.assertTrue(all(not picture.isHidden() for picture, _ in card.deck_tiles))
                    card.store = SimpleNamespace(APP={"royale_emulator": "mumu"},
                                                 filling=True)
                    card.engine.setCurrentIndex(1)
                    self.assertEqual(card.input.value(), "live")
                    self.assertEqual(signature(card.deck.currentData()), signature(HOG))
                    for source in ("usb", "wifi"):
                        card.store.APP = {"royale_live_source": source}
                        self.assertEqual(card.preferred_input(neural), "live")
                    card.store.APP = {"royale_emulator": "ldplayer"}
                    self.assertEqual(card.preferred_input(neural), "recording")
                    card.sync_configured_source()
                    self.assertEqual(card.input.value(), "recording")
                    card.store.APP = {"royale_emulator": "mumu"}
                    card.sync_configured_source()
                    self.assertEqual(card.input.value(), "live")
                    # An intentional recording choice survives re-entering the same device.
                    card.input.set_value("recording")
                    card.sync_configured_source()
                    self.assertEqual(card.input.value(), "recording")
                    card.engine.setCurrentIndex(0)
                    self.assertEqual(card.input.value(), "live")
                    card.store.APP = {"royale_emulator": "ldplayer"}
                    card.sync_configured_source()
                    self.assertEqual(card.input.value(), "recording")
                    from qt_ui.i18n import tr
                    self.assertEqual(card.input.currentText(), tr("rm_recording_only"))
                    card.engine.setCurrentIndex(2)
                    self.assertEqual(card.input.value(), "simulator")
                finally:
                    card.store = None
                    card.shutdown()
                    host.close()


if __name__ == "__main__":
    unittest.main()
