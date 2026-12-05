import unittest

import numpy as np

from royale.perception.elixir import METER_X, METER_Y, fill_level, reconcile

W, H = 1216, 2688


def meter(level, digit_cover=0):
    """A synthetic meter: pink up to `level`, dark blue after, dark dividers every unit, the digit over its start."""
    img = np.zeros((H, W, 3), np.uint8)
    y = int(METER_Y * H)
    x0, x1 = int(METER_X[0] * W), int(METER_X[1] * W)
    img[y - 3:y + 4, x0:x1] = (120, 20, 10)
    img[y - 3:y + 4, x0:x0 + round(level / 10 * (x1 - x0))] = (230, 60, 230)
    for unit in range(1, 10):
        x = x0 + round(unit / 10 * (x1 - x0))
        img[y - 3:y + 4, x - 3:x + 1] = (90, 30, 90) if unit <= level else (100, 20, 10)
    img[y - 3:y + 4, x0:x0 + digit_cover] = (255, 255, 255)
    return img


class SharedElixirTest(unittest.TestCase):
    def test_fill_edge_is_not_lowered_by_the_digit_or_dividers(self):
        for level in (1.5, 4.5, 7.0, 9.1):
            self.assertAlmostEqual(fill_level(meter(level, digit_cover=60)), level, delta=0.1)

    def test_empty_and_full_meter(self):
        self.assertEqual(fill_level(meter(0)), 0.0)
        self.assertEqual(fill_level(meter(10)), 10.0)

    def test_visible_digit_bounds_the_meter(self):
        self.assertEqual(reconcile(3.9, 4), 4.0)
        self.assertEqual(reconcile(5.4, 4), 4.9)
        self.assertEqual(reconcile(4.6, 4), 4.6)
        self.assertEqual(reconcile(9.6, 10), 10.0)
        self.assertEqual(reconcile(3.9, None), 3.9)


if __name__ == "__main__":
    unittest.main()
