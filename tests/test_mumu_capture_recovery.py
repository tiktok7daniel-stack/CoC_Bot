"""Capture transport failures and Stop, with only emulator boundaries mocked."""
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from royale.mumu_capture import capture_mumu


class CaptureRecovery(unittest.TestCase):
    def frames(self, ipc, stop, stream):
        runtime = Mock(adb="adb", manager=Path("manager.exe"))
        runtime.info.return_value = dict(is_android_started=True, adb_port=16448, name="selected")
        patches = [patch("royale.mumu_capture.MuMuRuntime", return_value=runtime),
                   patch("royale.mumu_capture.royale_activity", return_value=True),
                   patch("royale.mumu_capture.subprocess.run", return_value=SimpleNamespace(stdout=b"device"))]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        return capture_mumu("manager.exe", "2", stop, Mock(), 2, 0,
                            stream=stream, screenshots=False, ipc_factory=lambda *_: ipc)

    def test_runtime_error_falls_back_and_closes_ipc(self):
        ipc = Mock()
        ipc.capture_rgb.side_effect = RuntimeError("renderer disconnected")
        image = np.full((800, 480, 3), 30, dtype=np.uint8)
        frames = self.frames(ipc, threading.Event(), lambda *a: iter([(image, 1, 0, time.perf_counter())]))
        self.addCleanup(frames.close)
        self.assertIs(next(frames)[0], image)
        ipc.close.assert_called_once()

    def test_stop_during_capture_does_not_publish_frame(self):
        stop, ipc = threading.Event(), Mock()
        def capture():
            stop.set()
            return np.full((800, 480, 3), 30, dtype=np.uint8)
        ipc.capture_rgb.side_effect = capture
        self.assertEqual(list(self.frames(ipc, stop, Mock())), [])
        ipc.close.assert_called_once()

    def test_closing_generator_releases_ipc(self):
        ipc = Mock()
        ipc.capture_rgb.return_value = np.full((800, 480, 3), 30, dtype=np.uint8)
        frames = self.frames(ipc, threading.Event(), Mock())
        next(frames)
        frames.close()
        ipc.close.assert_called_once()

    def test_black_ipc_frame_uses_recovery(self):
        ipc = Mock()
        ipc.capture_rgb.return_value = np.zeros((800, 480, 3), dtype=np.uint8)
        image = np.full((800, 480, 3), 30, dtype=np.uint8)
        frames = self.frames(ipc, threading.Event(), lambda *a: iter([(image, 1, 0, time.perf_counter())]))
        self.addCleanup(frames.close)
        self.assertIs(next(frames)[0], image)
        ipc.close.assert_called_once()
