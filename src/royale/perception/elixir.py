"""Own elixir from the meter.

The released reader counted bright-pink pixels along the meter. The elixir digit is drawn over the start of the
meter and the segment dividers are darker, so the count read about half an elixir low (recorded Hog 2.6 match, 522
battle frames with a read digit: mean -0.56, inside the digit's range on 11 %). The fill's right edge is where the
game draws the level: mean -0.02, inside the digit's range on 63 %; the rest sit on a divider (4.0 read as 3.9) or
on the frame where the digit has just turned. The digit, when it is read, bounds the level: the game shows the whole
elixir in hand.
"""
from __future__ import annotations

import numpy as np

METER_Y = 0.981           # meter row, fraction of frame height (as the released reader)
METER_X = (0.285, 0.955)  # graduated part of the meter, fraction of frame width
PINK_RED = 150            # filled meter is pink (red channel > 200), empty meter dark blue (red near 0)


def fill_level(img) -> float:
    """0-10 from the right edge of the pink fill."""
    h, w = img.shape[:2]
    y = int(METER_Y * h)
    x0, x1 = int(METER_X[0] * w), int(METER_X[1] * w)
    red = img[y - 2:y + 3, x0:x1].astype(int).mean(axis=0)[:, 2]
    pink = np.flatnonzero(red > PINK_RED)
    if not len(pink):
        return 0.0
    return round(min(10.0, 10 * (pink[-1] + 1) / (x1 - x0)), 1)


def reconcile(level: float, digit: int | None) -> float:
    """Keep the meter inside what the visible digit allows; without a digit the meter stands alone."""
    if digit is None:
        return level
    if digit >= 10:
        return 10.0
    return round(min(max(level, float(digit)), digit + 0.9), 1)
