"""Selected-model Start routing and shared frame transport regressions."""
from io import BytesIO
from concurrent.futures import Future
import sys
from threading import Event
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import QProcess
from PySide6.QtNetwork import QAbstractSocket

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tracked_configs import tracked_configs


class LiveStartTests(unittest.TestCase):
    def setUp(self):
        from royale.live_session import SESSION
        clock = patch.object(SESSION, "clock", return_value=10.125)
        clock.start()
        self.addCleanup(clock.stop)
        self.addCleanup(SESSION.stop)

    def begin_session(self, context):
        from royale.live_session import SESSION
        SESSION.begin(context, "test", "record", [])

    def test_phone_launch_routes_selected_model_and_ignores_cancelled_requests(self):
        with tracked_configs():
            from qt_ui.window import MainWindow
            request = object()
            window = SimpleNamespace(
                _phone_launch_pending=request, ui_game=lambda: "royale",
                store=SimpleNamespace(account="main", APP={"royale_live_source": "usb"}),
                start_selected_royale_model=Mock(return_value=True), show_screen=Mock(), toast=Mock(),
            )
            MainWindow._phone_launched(window, (object(), "main", "usb", "", None), {"model": "Test phone"})
            window.start_selected_royale_model.assert_not_called()
            self.assertIs(window._phone_launch_pending, request)
            MainWindow._phone_launched(window, (request, "main", "usb", "", None), {"model": "Test phone"})
            window.start_selected_royale_model.assert_called_once_with()
            window.show_screen.assert_not_called()
            self.assertIsNone(window._phone_launch_pending)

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
                                      _phone_serial=source, _phone_sent=(0, 0), _phone_times={}, autoplay=None,
                                      stop_analysis=Mock(), training_frames={}, native_feed=False, player=Mock())
            manager._write_feed_frame = lambda *args: RoyaleModelManager._write_feed_frame(manager, *args)
            self.begin_session(context)
            frame = (9, np.full((8, 4, 3), 26, dtype=np.uint8), 10.0)
            with (patch("royale.fine_clock.now", return_value=10.125),
                  patch("qt_ui.components.royale_model_manager.time.perf_counter", return_value=100.25)):
                RoyaleModelManager.offer_phone_frame(manager, frame, source)
            self.assertEqual(worker.write.call_count, 2)
            self.assertEqual(HEADER.unpack(worker.write.call_args_list[0].args[0]), (9, 100.125, 4, 8))
            self.assertEqual(manager._phone_times, {9: (10.0, 4, 8, None)})   # time, size, game viewport
            worker.reset_mock()
            RoyaleModelManager.offer_phone_frame(manager, frame, ("mumu", "manager.exe", "2"))
            manager.stop_analysis.assert_called_once()
            worker.write.assert_not_called()

    def test_native_inference_downsizes_only_its_shared_frame(self):
        with tracked_configs():
            from qt_ui.components.royale_model_manager import RoyaleModelManager, encode_native_frame
            from royale.phone_feed import pipe_frames
            worker = Mock()
            worker.state.return_value = QProcess.Running
            socket = Mock()
            socket.state.return_value = QAbstractSocket.ConnectedState
            socket.bytesToWrite.return_value = 0
            manager = SimpleNamespace(phone_feed=True, native_feed=True, stopping=False, worker=worker,
                                      feed_context="usb", live_context=lambda: "usb", _phone_serial="phone",
                                      _phone_sent=(0, 0), training_frames={}, native_pending=None,
                                      native_encoder=Mock(), native_socket=socket, native_inflight=None,
                                      autoplay=None, _phone_times={}, player=Mock())
            self.begin_session("usb")
            ready = Future()
            manager.native_encoder.submit.return_value = ready
            manager._write_feed_frame = lambda *args: RoyaleModelManager._write_feed_frame(manager, *args)
            rgb = np.zeros((2688, 1216, 3), dtype=np.uint8)
            rgb[:, :, 0] = 26
            with patch("royale.fine_clock.now", return_value=10.125):
                RoyaleModelManager.offer_phone_frame(manager, (9, rgb, 10.0), "phone")
                RoyaleModelManager.offer_phone_frame(manager, (9, rgb, 10.0), "phone")
                socket.write.assert_not_called()
                manager.native_encoder.submit.assert_called_once()
                ready.set_result(encode_native_frame(rgb))
                RoyaleModelManager.offer_phone_frame(manager, (9, rgb, 10.0), "phone")
                RoyaleModelManager.offer_phone_frame(manager, (10, rgb, 10.3), "phone")
            self.assertEqual(socket.write.call_count, 2)
            self.assertEqual(manager.native_inflight, 9)
            worker.write.assert_not_called()
            data = b"".join(call.args[0] for call in socket.write.call_args_list)
            frame, number, _, _ = next(pipe_frames(BytesIO(data), Event()))
            self.assertEqual((number, frame.shape), (9, (1273, 576, 3)))
            self.assertEqual(rgb.shape, (2688, 1216, 3))
            self.assertEqual(tuple(frame[0, 0]), (0, 0, 26))

    def test_mumu_start_uses_shared_worker_not_a_second_capture(self):
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from royale.model_manager import HOG
            manager = Mock()
            manager._auto_pending = False
            manager.worker.state.return_value = QProcess.NotRunning
            manager.engine.value.return_value = SimpleNamespace(key="cr-bot", name="CR-Bot", mode="replay")
            manager.input.value.return_value = "live"
            manager.store = SimpleNamespace(APP={"royale_emulator": "mumu"}, account="main")
            context = ("main", "mumu", "manager.exe", "1")
            manager.live_context.return_value = context
            manager.source = manager.evidence = manager.review = None
            manager.training_frames = {}
            manager.deck.currentData.return_value = HOG
            manager.device.value.return_value = "cuda"
            manager.device.currentText.return_value = "GPU"
            with patch("gui_server.emu_setup.account_copy",
                       return_value=({"emulator": "mumu"}, "manager.exe", {"index": "1"})), patch.object(
                           ui, "analysis_command", return_value=("python", ["worker"])) as command, patch(
                           "royale.session_log.SessionLog"):        # 6.9.87: no session folder in the user's home
                try:
                    ui.RoyaleModelManager.run(manager)
                    self.assertTrue(command.call_args.kwargs["phone_feed"])
                    self.assertIsNone(command.call_args.kwargs["mumu"])
                    self.assertEqual(manager.feed_context, context)
                    self.assertEqual(manager._phone_serial, ("mumu", "manager.exe", "1"))
                    manager.worker.start.assert_called_once()
                    manager.worker.closeWriteChannel.assert_not_called()
                finally:
                    if manager.session:
                        manager.session.cleanup()

    def test_native_uses_the_same_shared_live_sources_and_retains_recording(self):
        with tracked_configs():
            from qt_ui.components.royale_model_manager import RoyaleModelManager
            from royale.model_manager import Model, NATIVE
            native = Model("native", "Native Brain", "tactical", cards=NATIVE, mode="replay")
            for transport, expected in (("mumu", "live"), ("usb", "live"), ("wifi", "live"),
                                        ("ldplayer", "live"), ("bluestacks", "live"),   # 6.9.63: every emulator
                                        ("none", "recording")):
                with self.subTest(transport=transport):
                    widget = SimpleNamespace(configured_transport=lambda: transport)
                    self.assertEqual(RoyaleModelManager.preferred_input(widget, native), expected)

    def test_native_worker_only_accepts_live_through_the_shared_feed(self):
        from tempfile import TemporaryDirectory

        with tracked_configs(), TemporaryDirectory() as tmp:
            from royale import model_manager as catalogue
            path = Path(tmp) / "model.pt"
            path.touch()
            native = catalogue.Model("native", "Native Brain", "tactical", checkpoint=path,
                                     cards=catalogue.NATIVE, mode="replay")
            with patch.object(catalogue, "clash_ai_runtime", return_value=(path,)):
                _, command = catalogue.analysis_command(native, catalogue.NATIVE, "cuda", None, None,
                                                       Path(tmp), live=True, phone_feed=True)
                self.assertIn("--phone-feed", command)
                self.assertNotIn("--scrcpy", command)
                self.assertNotIn("--mumu-instance", command)
                with self.assertRaisesRegex(ValueError, "shared Live source"):
                    catalogue.analysis_command(native, catalogue.NATIVE, "cuda", None, None, Path(tmp),
                                               live=True, mumu=("manager.exe", 1))

    def test_setup_start_routes_current_selected_model(self):
        with tracked_configs():
            from qt_ui.screens.setup_wizard_dialog import SetupWizard
            window = Mock()
            window.royale_phone_selected.return_value = False
            window.start_selected_royale_model.return_value = True
            wizard = SimpleNamespace(data={"accounts": [{"id": "main", "emulator": "mumu",
                                                         "game_mode": "royale", "link": "1"}]},
                                     ctx=SimpleNamespace(window=window, store=SimpleNamespace(account="main")),
                                     ready=lambda _: True, close_wizard=Mock())
            SetupWizard.do(wizard, "start", "main")
            window.start_selected_royale_model.assert_called_once()
            window.account_action.assert_not_called()
            wizard.close_wizard.assert_called_once()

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
