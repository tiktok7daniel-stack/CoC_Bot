"""royale.perception.frame_cache: one reference copy per frame, exactly the copy each reader made before."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import cv2  # noqa: E402

from royale.perception import frame_cache  # noqa: E402


def frame(seed=0, h=1280, w=720):
    return np.random.default_rng(seed).integers(0, 255, (h, w, 3), dtype=np.uint8)


class FrameCacheTest(unittest.TestCase):
    def setUp(self):
        frame_cache.clear()

    def test_same_pixels_as_the_readers_own_resize(self):
        for h, w in ((1280, 720), (2688, 1216), (2400, 1080)):
            img = frame(1, h, w)
            mine = cv2.resize(img, (368, round(h * 368 / w)), interpolation=cv2.INTER_AREA)
            self.assertTrue(np.array_equal(frame_cache.small(img), mine))

    def test_one_copy_per_frame_and_read_only(self):
        img = frame()
        before = dict(frame_cache.stats)
        a, b = frame_cache.small(img), frame_cache.small(img)
        self.assertIs(a, b)
        self.assertEqual(frame_cache.stats["made"] - before["made"], 1)
        with self.assertRaises(ValueError):
            a[0, 0, 0] = 1

    def test_another_frame_or_size_or_changed_pixels_is_recomputed(self):
        img = frame()
        a = frame_cache.small(img)
        self.assertIsNot(frame_cache.small(frame(2)), a)
        self.assertEqual(frame_cache.small(img, 368, 600).shape[0], 600)
        img2 = frame(3)
        first = frame_cache.small(img2).copy()
        img2[:] = 0                                   # the same array, drawn over
        self.assertFalse(np.array_equal(frame_cache.small(img2), first))

    def test_card_form_embedding_cache_gives_the_same_vector(self):
        from royale.perception.card_forms import CardForms
        try:
            forms = CardForms()
        except FileNotFoundError:
            self.skipTest("card form model not in this checkout")
        face = frame(4, 80, 64)[..., ::-1]
        self.assertTrue(np.array_equal(forms._embed(face), forms._embed_now(face)))
        self.assertIs(forms._embed(face), forms._embed(face))


if __name__ == "__main__":
    unittest.main()
