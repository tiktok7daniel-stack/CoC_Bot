"""6.9.98: the model's plays do not wait for the window, and go through an open touch channel."""
import json
import os
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale import touch
from royale.autoplay import MatchLoop


class TouchTest(unittest.TestCase):
    def test_the_message_is_scrcpys(self):
        data = touch.touch(touch.DOWN, 100, 200, 720, 1280)
        self.assertEqual(len(data), 32)
        self.assertEqual(struct.unpack(">BBqiiHHHii", data), (2, 0, 0, 100, 200, 720, 1280, 0xFFFF, 0, 0))
        self.assertEqual(struct.unpack(">BBqiiHHHii", touch.touch(touch.UP, 1, 2, 3, 4))[7], 0)

    def taps(self, channel):
        taps = touch.FastTaps("adb", "x", opener=lambda: channel)
        taps.size, taps.slow = (720, 1280), []
        taps._call = lambda *words, **kw: taps.slow.append(words)
        return taps

    def test_an_open_channel_takes_the_play_and_a_closed_one_is_not_waited_for(self):
        class Channel:
            open, sent = True, []
            def send(self, points, size): self.sent.append((points, size))
            def close(self): self.open = False
        channel = Channel()
        taps = self.taps(channel)
        taps((0.5, 0.9), (0.5, 0.5))                      # not opened yet: the old way, and it opens
        taps._opening.join(5)
        self.assertEqual(len(taps.slow), 1)
        taps((0.5, 0.9), (0.5, 0.5))
        self.assertEqual(channel.sent, [([(360, 1151), (360, 640)], (720, 1280))])
        channel.open = False
        taps((0.5, 0.9), (0.5, 0.5))
        self.assertEqual(len(taps.slow), 2)

    def test_a_session_that_ended_opens_no_channel(self):
        taps = self.taps(object())
        taps.close()
        taps.warm()
        self.assertIsNone(taps._opening)


class PlayProcessTest(unittest.TestCase):
    def test_lines_reach_the_hook_while_the_window_is_busy(self):
        from PySide6.QtCore import QProcess, QProcessEnvironment
        from PySide6.QtWidgets import QApplication
        from qt_ui.play_process import PlayProcess
        app = QApplication.instance() or QApplication([])
        lines, ended = [], []
        p = PlayProcess(line_hook=lambda line: lines.append((line.strip(), threading.current_thread().name)))
        p.setProcessEnvironment(QProcessEnvironment.systemEnvironment())
        p.finished.connect(lambda code, _: ended.append(code))
        p.start(sys.executable, ["-u", "-c", "import sys\nfor l in sys.stdin: print('got', l.strip())"])
        self.assertEqual(p.state(), QProcess.Running)
        p.write(b"one\n")
        deadline = time.monotonic() + 10
        while not lines and time.monotonic() < deadline:  # no event loop runs here: the window is "busy"
            time.sleep(.01)
        self.assertEqual(lines, [(b"got one", "model-out")])
        self.assertEqual(p.bytesToWrite(), 0)
        p.closeWriteChannel()
        while not ended and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        self.assertEqual((ended, p.state()), ([0], QProcess.NotRunning))
        self.assertIn(b"got one", p.readAllStandardOutput())

    def test_a_program_that_is_not_there_says_so(self):
        from qt_ui.play_process import PlayProcess
        errors, p = [], PlayProcess()
        p.errorOccurred.connect(errors.append)
        p.start("C:/nothing/here.exe", [])
        self.assertEqual(len(errors), 1)
        self.assertTrue(p.errorString())


class JoinTest(unittest.TestCase):
    """Start pressed inside a battle."""

    def loop(self, trainer):
        class Player: enabled = False
        self.t, self.enabled, player = 0.0, [], Player()
        battle = lambda rgb: self.t < 20
        def sleep(s):
            self.t += s
            self.enabled.append((self.t, player.enabled))
            if self.t > 40:
                loop.stop("test over")
        import numpy as np
        loop = MatchLoop(lambda: (np.zeros((1280, 720, 3), np.uint8), self.t, None), lambda rgb: (), lambda p: None, battle,
                         player, clock=lambda: self.t, sleep=sleep, verify_deck=lambda rgb: (), choose=lambda: None,
                         trainer_battle=lambda rgb: trainer)
        loop.run()
        return loop

    def test_a_training_camp_battle_is_played_at_once(self):
        loop = self.loop(True)
        self.assertTrue(all(on for t, on in self.enabled if 0 < t < 19))
        self.assertFalse(any(on for t, on in self.enabled if t > 23))
        self.assertFalse(loop.player.enabled)

    def test_a_battle_against_a_player_is_not_touched(self):
        loop = self.loop(False)
        self.assertFalse(any(on for _, on in self.enabled))
        self.assertIn("a battle is already running", loop.reason)


if __name__ == "__main__":
    unittest.main()
