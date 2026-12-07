"""Own elixir from the meter.

The released reader counted bright-pink pixels along the meter. The elixir digit is drawn over the start of the
meter and the segment dividers are darker, so the count read about half an elixir low (recorded Hog 2.6 match, 522
battle frames with a read digit: mean -0.56, inside the digit's range on 11 %). The fill's right edge is where the
game draws the level: mean -0.02, inside the digit's range on 63 %; the rest sit on a divider (4.0 read as 3.9) or
on the frame where the digit has just turned. The digit, when it is read, bounds the level: the game shows the whole
elixir in hand.
"""
from __future__ import annotations

import os
import sys

import cv2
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


# The elixir digit beside the drop, read by ClashRoyaleBuildABot's elixir_digits.onnx (MIT, see assets/royale/NOTICE.md;
# a CTC digit reader trained on the game's font). It replaced cr-bot's template digit, which on 2412 frames of four
# recorded matches gave nothing for 1 on 123 frames and read 1 as 7 on 22; 36 of 36 disagreements checked by eye were
# BuildABot's reading. It reads a 368-wide screenshot; the hand bar keeps its distance from the bottom on tall phones.
_ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
DIGIT_MODEL = os.path.join(_ROOT, "assets", "royale", "models", "elixir_digits.onnx")
DIGIT_BOX = (100, 618, 132, 646)   # left, top, right, bottom in BuildABot's 368x652 screenshot
DIGIT_MIN_CONFIDENCE = 0.8         # BuildABot's: below it the digit is unreadable, not guessed
_digit_net = None


def _net():
    global _digit_net
    if _digit_net is None:
        if not os.path.exists(DIGIT_MODEL):
            raise FileNotFoundError(f"elixir digit model missing: {DIGIT_MODEL}")
        _digit_net = cv2.dnn.readNetFromONNX(DIGIT_MODEL)
    return _digit_net


def _ctc(probs) -> tuple[str, float]:
    """Best path with repeats merged and blanks (class 0) dropped; confidence = least sure digit's best column."""
    best = probs.argmax(-1)
    text, prev, conf, run = "", 0, 1.0, 0.0
    for c, p in zip(best, probs.max(-1)):
        if c != prev:
            if prev:
                conf = min(conf, run)
            run = 0.0
            if c:
                text += str(int(c) - 1)
        if c:
            run = max(run, float(p))
        prev = c
    if prev:
        conf = min(conf, run)
    return text, conf


def read_digit(img) -> int | None:
    """The elixir number written beside the drop (BGR frame, any phone size), or None when not read for sure."""
    return read_digit_scored(img)[0]


def read_digit_scored(img) -> tuple[int | None, float]:
    """(digit or None, confidence of its least sure character)."""
    from royale.perception.frame_cache import small as reference
    small = reference(img)                            # one copy per frame, shared with the other readers
    bottom = small.shape[0]
    x0, y0, x1, y1 = DIGIT_BOX
    crop = small[bottom - (652 - y0):bottom - (652 - y1), x0:x1, ::-1]       # RGB, as the model was trained
    canvas = np.zeros((1, 32, 32, 3), np.uint8)
    canvas[0, :crop.shape[0], :crop.shape[1]] = crop[:32, :32]
    net = _net()
    net.setInput(canvas)
    text, conf = _ctc(net.forward()[0])
    if not text or conf < DIGIT_MIN_CONFIDENCE or int(text) > 10:
        return None, float(conf)
    return int(text), float(conf)


def reconcile(level: float, digit: int | None) -> float:
    """Keep the meter inside what the visible digit allows; without a digit the meter stands alone."""
    if digit is None:
        return level
    if digit >= 10:
        return 10.0
    return round(min(max(level, float(digit)), digit + 0.9), 1)
