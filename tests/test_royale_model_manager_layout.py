"""Model-manager layout and live-source regressions (no device or weights needed)."""
import os
import sys
import unittest
from time import monotonic
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QWidget, QVBoxLayout
from tracked_configs import tracked_configs


DECK = ("pekka:evo", "battle_ram:evo", "bandit", "electro_wizard", "royal_ghost", "magic_archer", "zap", "poison")


class ModelManagerLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_painted_live_badge_uses_plain_text(self):
        with tracked_configs():
            from qt_ui.screens.royale_ai_screen import AiPicture

            painter = Mock()
            painter.fontMetrics().horizontalAdvance.return_value = 120
            view = SimpleNamespace(live_t=monotonic(), fps=30, source_label="USB", capture_age=.05,
                                   frame_boxes=[], mirror=None, mirror_note="",
                                   layers={"metrics": True})
            AiPicture._badge(view, painter, 0, 0, 200, 400, 576, 1273)
            text = painter.drawText.call_args.args[-1]
            self.assertIn("LIVE · 30 fps", text)
            self.assertNotIn("<", text)
            self.assertNotIn("file:", text)

    def test_completed_native_failure_is_visible_after_analysis_stops(self):
        with tracked_configs():
            from qt_ui.screens.royale_ai_screen import RoyaleAiScreen

            reason = "Native placement expired after the card tap; session stopped"
            job = SimpleNamespace(accept=Mock(), cancel=Mock(), result=reason)
            manager = Mock(phone_feed=False, info=QLabel())
            view = SimpleNamespace(_native_training=job, _native_thread=Mock(),
                                   model_manager=manager, panel=QLabel(), isVisible=lambda: False,
                                   video=Mock(), tracker=Mock(), mumu_video=Mock(), mumu_tracker=Mock(), _mirror_tick=Mock(),
                                   session_active=lambda: True, preview=SimpleNamespace(isChecked=lambda: False))
            view._native_thread.is_alive.return_value = False
            RoyaleAiScreen.frame_tick(view)
            self.assertIsNone(view._native_training)
            manager.stop_analysis.assert_called_once()
            self.assertEqual(manager.info.text(), reason)

    def test_worker_shutdown_message_does_not_replace_stop_status(self):
        with tracked_configs():
            from qt_ui.components.royale_model_manager import RoyaleModelManager
            from royale.model_live import ModelLive

            status = QLabel("Stopping analysis…")
            worker = Mock()
            worker.readAllStandardOutput.return_value = b'{"status":"Native Brain finished"}\n'
            manager = SimpleNamespace(pending=b"", stopping=True, phone_feed=True, native_feed=False,
                                      worker=worker, status=status, player=SimpleNamespace(enabled=False),
                                      live=ModelLive(), session_log=None, _answer=lambda event: None)
            RoyaleModelManager.read_events(manager)
            self.assertEqual(status.text(), "Stopping analysis…")

    def test_live_capture_stays_stopped_during_worker_teardown(self):
        with tracked_configs():
            from qt_ui.screens.royale_ai_screen import RoyaleAiScreen

            view = SimpleNamespace(model_manager=SimpleNamespace(phone_feed=True, stopping=True, analyzing=True),
                                   isVisible=lambda: False, video=Mock(), tracker=Mock(),
                                   mumu_video=Mock(), mumu_tracker=Mock(), _mumu_tick=Mock(), _mirror_tick=Mock(return_value=False), _move=lambda: None,
                                   _panes=lambda popped: [],
                                   session_active=lambda: True, preview=SimpleNamespace(isChecked=lambda: False))
            RoyaleAiScreen.frame_tick(view)
            view.mumu_video.stop.assert_called_once()
            view._mumu_tick.assert_not_called()

    def test_nothing_watches_the_game_until_start(self):
        """6.9.64: idle = no video, no YOLO; preview = video only; a started session = Live + AI."""
        with tracked_configs():
            from qt_ui.screens.royale_ai_screen import RoyaleAiScreen

            def view(**manager):
                values = dict(phone_feed=False, stopping=False, analyzing=False, _auto_pending=False, autoplay=None)
                values.update(manager)
                v = SimpleNamespace(model_manager=SimpleNamespace(**values), isVisible=lambda: True,
                                    video=Mock(), tracker=Mock(), mumu_video=Mock(), mumu_tracker=Mock(),
                                    _mumu_tick=Mock(), _mirror_tick=Mock(return_value=False), _move=lambda: None,
                                   _panes=lambda popped: [], pic=Mock(d={"phase": "none"}), panel=QLabel(), _live_on=True,
                                    preview=SimpleNamespace(isChecked=lambda: False), _private_source=lambda: True,
                                    _showing_mumu=True)
                v.session_active = lambda: RoyaleAiScreen.session_active(v)
                return v

            idle = view()
            RoyaleAiScreen.frame_tick(idle)
            idle._mumu_tick.assert_not_called()                   # no stream, no tracker
            idle.mumu_video.stop.assert_called_once()
            idle.mumu_tracker.stop.assert_called_once()
            self.assertFalse(idle._live_on)
            from qt_ui.i18n import tr
            self.assertEqual(idle.panel.text(), tr("ra_idle"))     # says why nothing moves

            preview = view()
            preview.preview = SimpleNamespace(isChecked=lambda: True)
            RoyaleAiScreen.frame_tick(preview)
            preview._mumu_tick.assert_called_once()                # the picture only ...
            self.assertTrue(preview._preview_only)                 # ... and _mumu_tick keeps YOLO off for it

            for started in (dict(analyzing=True), dict(_auto_pending=True),
                            dict(autoplay=SimpleNamespace(running=True))):
                with self.subTest(**{k: str(v) for k, v in started.items()}):
                    live = view(**started)
                    RoyaleAiScreen.frame_tick(live)
                    live._mumu_tick.assert_called_once()
                    self.assertFalse(live._preview_only)

            bot = view()                                           # the Original bot is running: its look is fresh
            bot.pic.d = {"phase": "battle", "t": __import__("time").time()}
            RoyaleAiScreen.frame_tick(bot)
            bot._mumu_tick.assert_called_once()

    def test_yolo_keeps_drawing_while_a_model_plays(self):
        """6.9.66: a running model session (phone_feed) no longer switches the app's own YOLO tracker off."""
        with tracked_configs():
            from qt_ui.screens.royale_ai_screen import RoyaleAiScreen

            for preview_only, expected in ((False, True), (True, False)):
                manager = SimpleNamespace(phone_feed=True, feeds_itself=True, inference_fps=2.0, offer_phone_frame=Mock(),
                                          player=SimpleNamespace(recent_marks=lambda: ()))
                view = SimpleNamespace(model_manager=manager, isVisible=lambda: True, pic=Mock(d={"phase": "none"}),
                                       mumu_video=Mock(phone_capture=False, phone_info={}),
                                       mumu_tracker=Mock(local_ms=20.0, local_fps=10.0), store=Mock(APP={}),
                                       panel=QLabel(), _txt="", _vision_panel_t=0.0, _mumu_seq=0,
                                       _preview_only=preview_only, text=lambda d: "")
                view.mumu_video.start.return_value = False
                view.mumu_video.is_fresh.return_value = False
                with self.subTest(preview_only=preview_only):
                    RoyaleAiScreen._mumu_tick(view, False)
                    self.assertEqual(view.mumu_tracker.start.called, expected)
                    self.assertEqual(view.mumu_tracker.stop.called, not expected)

    def test_every_model_is_listed_with_its_own_deck_and_what_it_can_do(self):
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from royale.model_manager import Model, HOG
            ready = Model("cr-bot", "CR-Bot", "x", cards=HOG, mode="replay")
            trained = Model("general@pekka", "Pekka v1", "x", Path(__file__), DECK, mode="crforge", reason="lib_live_unseen",
                            plays="general", trained=str(Path(__file__)))
            broken = Model("zero", "Zero", "x", Path(__file__), mode="inventory", reason="lib_forms")
            with patch.object(ui, "roster", return_value=[ready, trained, broken]), \
                    patch.object(ui, "page", return_value={"total": 0, "items": []}):
                card = ui.RoyaleModelManager()
                self.assertEqual([card.engine.itemData(i).key for i in range(card.engine.count())],
                                 ["cr-bot", "general@pekka", "zero"])
                self.assertEqual([m.status for m in (trained, broken)], ["simulation", "incompatible"])
                self.assertTrue(card.choose_model("general@pekka"))          # as from All Models
                self.assertEqual((card.engine.value(), card.deck.currentData()), (trained, DECK))
                self.assertEqual(sum(not t[0].isHidden() for t in card.deck_tiles), 8)
                self.assertTrue(card.auto_button.isEnabled())
                window = card.window()
                window.show_screen, window.screens = Mock(), {"royale_crforge": Mock()}
                card.start_pressed()
                asked = window.screens["royale_crforge"].battle.call_args[0][0]
                self.assertEqual((asked["seat0"], asked["checkpoint0"], asked["deck0"]),
                                 ("general", str(Path(__file__)), list(DECK)))
                card.choose_model("zero")
                self.assertFalse(card.auto_button.isEnabled())
                self.assertTrue(card.start_reason.text())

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
            with patch.object(ui, "roster", return_value=[native, neural, original]), patch.object(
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
                            # 6.9.66: main = model + deck, deck pictures; test tools closed under Advanced
                            card.advanced_toggle.setChecked(False)
                            self.app.processEvents()
                            self.assertTrue(card.advanced_box.isHidden())
                            for control in (card.engine, card.deck):
                                self.assertGreaterEqual(control.height(), 42, control.currentText())
                            self.assertLess(max(c.geometry().bottom() for c in (card.engine, card.deck)),
                                            min(picture.geometry().top() for picture, _ in card.deck_tiles))
                            card.advanced_toggle.setChecked(True)
                            self.app.processEvents()
                            fields = (card.checkpoint, card.device, card.input)
                            buttons = (card.recording_button, card.evidence_button, card.start, card.stop)
                            for control in fields:
                                self.assertGreaterEqual(control.height(), 42, control.currentText())
                            for button in buttons:
                                self.assertGreaterEqual(button.height(), 40, button.text())
                            self.assertLess(max(control.geometry().bottom() for control in fields),
                                            min(button.geometry().top() for button in buttons))
                            card.advanced_toggle.setChecked(False)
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
                    card.store.APP = {"royale_emulator": "ldplayer"}       # 6.9.63: every emulator has Live
                    self.assertEqual(card.preferred_input(neural), "live")
                    card.store.APP = {"royale_emulator": "none"}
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
                    card.store.APP = {"royale_emulator": "none"}            # no supported device: recording only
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
