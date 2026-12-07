"""6.9.92: a 9:16 emulator frame laid out as Native's phone screen, and its answer brought back."""
import sys, unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale import native_layout as L
from royale.screen_geometry import Geometry


class NativeLayout(unittest.TestCase):
    def test_only_9_16_frames(self):
        self.assertTrue(L.applies(720, 1280))
        self.assertTrue(L.applies(576, 1024))          # as the app sends it
        self.assertFalse(L.applies(1080, 2400))

    def test_a_mark_in_the_arena_comes_back_to_its_place(self):
        frame = np.zeros((1280, 720, 3), np.uint8)
        frame[895:905, 355:365] = 255
        out = L.to_phone(frame)
        ys, xs = np.nonzero(out[..., 0] > 128)
        x, y = L.arena_point((xs.mean() + .5) / 578, (ys.mean() + .5) / 1280)
        self.assertAlmostEqual(x, 360 / 720, delta=.003)
        self.assertAlmostEqual(y, 900 / 1280, delta=.003)
        row = L.restore({"units": [{"box": (xs.min(), ys.min(), xs.max(), ys.max())}],
                         "decision": {"x": xs.mean() / 578, "y": ys.mean() / 1280}}, 720, 1280)
        self.assertAlmostEqual(row["units"][0]["box"][0], 355, delta=2)
        self.assertTrue(Geometry(720, 1280).in_arena((row["decision"]["x"], row["decision"]["y"])))

    def test_the_hand_is_not_shown_twice(self):
        frame = np.zeros((1280, 720, 3), np.uint8)
        frame[1060:1220] = 255                         # the four cards
        ys = np.nonzero(L.to_phone(frame)[..., 0].any(axis=1))[0]
        self.assertGreaterEqual(ys.min(), round(L.HAND_TOP * 1280))


if __name__ == "__main__":
    unittest.main()
