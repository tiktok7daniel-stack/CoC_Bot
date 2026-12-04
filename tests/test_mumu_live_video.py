import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qt_ui.live_tracker import LiveTracker
from qt_ui.live_video import MuMuLiveVideo


class MuMuLiveTests(unittest.TestCase):
    def test_select_latest_frame_after_sync_delay_and_never_repeat(self):
        video = MuMuLiveVideo()
        older = object()
        newer = object()
        video.frames.extend(((4, older, 9.83), (5, newer, 9.98)))
        video.sample = (5, object(), 9.98)
        with patch("qt_ui.live_video.time.monotonic", return_value=10):
            self.assertEqual(video.picture(0, .1)[:2], (4, older))
            self.assertIsNone(video.picture(4, .1))
            self.assertEqual(video.picture(4, 0)[:2], (5, newer))

    def test_old_frames_are_hidden_and_discarded_on_stop(self):
        video = MuMuLiveVideo()
        video.frames.append((1, object(), 9))
        video.sample = (1, object(), 9)
        with patch("qt_ui.live_video.time.monotonic", return_value=10):
            self.assertIsNone(video.picture(0, 0))
            self.assertIsNone(video.latest_array())
        video.stop()
        self.assertFalse(video.frames)
        self.assertIsNone(video.sample)

    def test_overlay_only_available_for_its_source_sequence(self):
        tracker = LiveTracker(exact_frames=True)
        boxes = ({"n": "knight", "b": [.1, .2, .3, .4]},)
        tracker._frame_boxes[13] = boxes
        self.assertEqual(tracker.boxes_for(13), boxes)
        self.assertEqual(tracker.boxes_for(12), ())
        self.assertEqual(tracker.boxes_for(14), ())
