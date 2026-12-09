"""
6.9.84: King tower HP from the number on the King's health bar.

The released reader (cr-bot tower_hp_ocr on the detected bar) dropped digits on the own King (recorded Hog 2.6 match:
703 for 7032, 4 for 4212, 386 for 3486; 19 of 261 frames published wrong) and read nothing on the enemy King of the
two recorded Training Camp matches (2044, 1449, 623... on screen; 0 of 256 frames read): the enemy King's number sits
above its bar, outside the crop it reads.

Here ClashRoyaleBuildABot's tower_hp_digits.onnx (MIT, see assets/royale/NOTICE.md) reads BuildABot's 74x32 King box at
its 368-wide screenshot scale, placed from the KataCR king-tower-bar box the telemetry already holds, so it follows
the bar on any screen size; it reads at two scales (20:9 screens draw the HUD a little larger than the 16:9 screenshots
it was trained on) and keeps the surer one. Measured on four recordings (1216x2688, 1080x2400, 624x1400): own King
224 agree / 19 ours wrong / 14 only it read; enemy King 225 frames read where ours read none. Its own two misreads seen
(7 for 1687, 75 for 1752) were dropped digits too, so KingHealth combines both readers and refuses a lone reading far
below the King's last HP.
"""
from __future__ import annotations

import os
import sys

import cv2
import numpy as np

from royale.perception.elixir import _ctc

_ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
MODEL = os.path.join(_ROOT, "assets", "royale", "models", "tower_hp_digits.onnx")
MIN_CONFIDENCE = 0.8       # BuildABot's: below it the number is unreadable, not guessed
BOX = (74, 32)             # BuildABot's King box (badge, bar and HP) at its 368-wide scale
# Box top above the detected bar's top, at the 368-wide scale: the enemy King's number is written above its bar.
TOP = {True: -20, False: -3}
LEFT = -2
SCALES = (1.0, 1.08)
CANVAS = (32, 80)          # the model's input, height x width
_net = None


def _model():
    global _net
    if _net is None:
        if not os.path.exists(MODEL):
            raise FileNotFoundError(f"tower HP digit model missing: {MODEL}")
        _net = cv2.dnn.readNetFromONNX(MODEL)
    return _net


def read_king_hp(img, box, enemy: bool) -> tuple[int | None, float]:
    """(HP or None, confidence) for the King whose detected bar is box = (x1, y1, x2, y2) in img's pixels (BGR)."""
    k = 368 / img.shape[1]
    from royale.perception.frame_cache import small as reference
    small = reference(img, 368, round(img.shape[0] * k))      # one copy per frame, shared with the other readers
    x0, y0 = round(box[0] * k) + LEFT, round(box[1] * k) + TOP[enemy]
    batch = np.zeros((len(SCALES), *CANVAS, 3), np.uint8)
    for canvas, scale in zip(batch, SCALES):
        w, h = round(BOX[0] * scale), round(BOX[1] * scale)
        crop = small[max(0, y0):max(0, y0 + h), max(0, x0):max(0, x0 + w)]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, (round(crop.shape[1] / scale), round(crop.shape[0] / scale)), interpolation=cv2.INTER_AREA)
        crop = crop[:CANVAS[0], :CANVAS[1], ::-1]                       # RGB, as the model was trained
        canvas[:crop.shape[0], :crop.shape[1]] = crop
    net = _model()
    net.setInput(batch)
    reads = [_ctc(probs) for probs in net.forward()]
    text, conf = max(reads, key=lambda read: (bool(read[0]), read[1]))
    if not text or conf < MIN_CONFIDENCE:
        return None, float(conf)
    return int(text), float(conf)


class KingHealth:
    """One King HP per side from two readers. Both readers' misreads seen were dropped digits, so the longer reading
    wins; at the same length the digit model, whose reading was right on every same-length disagreement checked by
    eye. A reading below a fifth of the King's last HP is taken only when both readers give it."""
    FLOOR = 5

    def __init__(self):
        self.last = {}

    def reset(self):
        self.last = {}

    def update(self, side: str, ours: int | None, digits: int | None) -> int | None:
        readings = [value for value in (ours, digits) if value is not None]
        if not readings:
            return None
        agreed = ours is not None and ours == digits
        value = ours if agreed else digits if len(readings) == 1 and ours is None else ours if len(readings) == 1 \
            else max((digits, ours), key=lambda v: len(str(v)))
        last = self.last.get(side)
        if not agreed and last is not None and value * self.FLOOR < last:
            return None
        self.last[side] = value
        return value
