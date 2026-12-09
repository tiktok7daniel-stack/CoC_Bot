"""CR-Bot screen layout (royale.screen_geometry): 9:16 and 20:9 profiles, viewport mapping, a real 9:16 battle frame."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from royale.screen_geometry import Geometry, PROFILES, profile_for


class ProfileTest(unittest.TestCase):
    def test_profiles_by_size(self):
        for size, name in (((720, 1280), "9:16"), ((900, 1600), "9:16"), ((1080, 1920), "9:16"),
                           ((1080, 2400), "20:9"), ((720, 1600), "20:9")):
            with self.subTest(size=size):
                self.assertEqual(profile_for(*size).name, name)
        for size in ((1080, 2340), (1080, 2160), (1080, 2520), (1920, 1080), (0, 0), (1080, 1080)):
            with self.subTest(size=size):
                self.assertIsNone(profile_for(*size))          # no measured layout: never guessed

    def test_9_16_is_the_original_bots_layout(self):
        from royale.eyes import card_xy, tile_xy
        g = Geometry(900, 1600)
        for slot in range(4):
            for a, b in zip(g.card(slot), card_xy(slot)):
                self.assertAlmostEqual(a, b, places=6)
        for tile in ((0, 0), (3, 13), (17, 31), (8, 15)):
            for a, b in zip(g.tile(*tile), tile_xy(*tile)):
                self.assertAlmostEqual(a, b, places=6)
        self.assertTrue(g.profile.verified)

    def test_20_9_from_katacr_constants(self):
        p = profile_for(1080, 2400)
        self.assertFalse(p.verified)                           # dry until confirmed on the user's phone
        self.assertAlmostEqual(p.cards[0][1], 0.850 + 0.150 * 0.3725, places=4)
        self.assertAlmostEqual(p.cards[0][0], 0.222 + 0.185 / 2, places=4)
        # the arena has the same real shape on both screens (Clash Royale only scales it)
        shape = [(q.grid[3] - q.grid[1]) * q.aspect / (q.grid[2] - q.grid[0]) for q in PROFILES]
        self.assertAlmostEqual(shape[0], shape[1], delta=0.01)
        # hand slots keep their x within 1 % of the width; the 20:9 row sits lower
        for a, b in zip(PROFILES[0].cards, p.cards):
            self.assertLess(abs(a[0] - b[0]), 0.01)
            self.assertGreater(b[1], a[1])

    def test_viewport_inside_frame(self):
        g = Geometry(1080, 2520, viewport=(0, 60, 1080, 2460))   # 20:9 game under a 60 px status bar
        self.assertEqual(g.profile.name, "20:9")
        x, y = g.card(0)
        self.assertAlmostEqual(y, (60 + 0.9059 * 2400) / 2520, places=3)
        self.assertTrue(g.in_arena(g.tile(8, 15)))
        self.assertFalse(g.in_arena(g.card(2)))                # the hand row is never a deploy target
        self.assertFalse(g.in_arena((0.5, 0.02)))              # top bar

    def test_every_tile_inside_and_ordered(self):
        for size in ((900, 1600), (1080, 2400)):
            g = Geometry(*size)
            self.assertTrue(all(g.in_arena(g.tile(x, y), margin=0) for x in range(18) for y in range(32)))
            self.assertLess(g.tile(0, 31)[1], g.river_y())
            self.assertLess(g.river_y(), g.tile(0, 0)[1])
            self.assertLess(g.tile(0, 0)[1], g.card(0)[1])


class RealScreenshotTest(unittest.TestCase):
    def test_real_720x1280_battle_frame_landmarks(self):
        import numpy as np
        from PIL import Image
        from crbot_geometry_check import landmarks
        rgb = np.asarray(Image.open(ROOT / "assets/royale/health_frame.jpg").convert("RGB"))
        report = landmarks(rgb, Geometry(rgb.shape[1], rgb.shape[0]))
        self.assertEqual(report["river"], "PASS", report)
        for side in ("left", "right"):
            self.assertEqual(report["bridges"][side]["status"], "PASS", report)
            self.assertLess(abs(report["bridges"][side]["measured"] - report["bridges"][side]["predicted"]), 0.006)


if __name__ == "__main__":
    unittest.main()
