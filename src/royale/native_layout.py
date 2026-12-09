"""
6.9.92: Native Brain on 9:16 emulator screens.

Native's readers (clash-ai battle.py, hand.py, tiles.py) look at fixed places of one 1216x2688 phone, so on a 720x1280
emulator they saw no elixir bar and no card at all. Both screens draw the same arena, cards and bar, only at other
places and sizes: `to_phone` redraws a 9:16 frame with each of the three parts where Native looks for it, and `restore`
takes what it answered back to the emulator's own screen. Nothing is invented: every pixel is the frame's own, and a
part the frame does not show stays black.
"""
import cv2
import numpy as np

SIZE = 578, 1280            # Native's reference picture (the phone's shape at 1280 high)
# 9:16 fraction = scale * 20:9 fraction + offset. Arena: the four princess towers the detector boxes in an LDPlayer
# recording and in a recording of the phone. Hand and elixir bar: where Native's own readers fit an LDPlayer recording
# (every battle frame found, fireball and musketeer recognised in 57 of 58 frames).
ARENA = (.882, .0585), (1.1333, -.0533)
HAND = (1.0, 0.0), (1.25, -.2475)
BAR = (1.0, 0.0), (1.25, -.2455)
ARENA_END = .807                                  # 9:16: below it the hand panel, which is not arena
HAND_TOP, BAR_TOP = .845, .966                    # where each part starts in the 20:9 picture


def applies(width, height):
    from royale.screen_geometry import profile_for
    profile = profile_for(width, height)
    return profile is not None and profile.name == "9:16"


def to_phone(frame):
    """The 9:16 frame laid out as Native's 20:9 phone screen."""
    h, w = frame.shape[:2]
    width, height = SIZE
    out = np.zeros((height, width, 3), np.uint8)
    cuts = 0, round(HAND_TOP * height), round(BAR_TOP * height), height
    for part, top, bottom in zip((ARENA, HAND, BAR), cuts, cuts[1:], strict=False):
        (sx, ox), (sy, oy) = part
        matrix = np.float32([[sx * w / width, 0, ox * w],
                             [0, sy * h / height, (sy * top / height + oy) * h]])
        part_frame = frame[:round(ARENA_END * h)] if part is ARENA else frame
        out[top:bottom] = cv2.warpAffine(part_frame, matrix, (width, bottom - top),
                                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    return out


def arena_point(x, y):
    """20:9 arena fraction -> 9:16 screen fraction."""
    (sx, ox), (sy, oy) = ARENA
    return sx * x + ox, sy * y + oy


def restore(row, width, height):
    """Native's answer for a `to_phone` picture, in the fractions and pixels of the 9:16 frame it came from."""
    from_w, from_h = SIZE
    row["units"] = [unit for unit in row.get("units") or () if unit["box"][3] <= HAND_TOP * from_h]   # not hand cards
    for unit in row["units"]:
        x1, y1, x2, y2 = unit["box"]
        (ax, ay), (bx, by) = arena_point(x1 / from_w, y1 / from_h), arena_point(x2 / from_w, y2 / from_h)
        unit["box"] = (ax * width, ay * height, bx * width, by * height)
    if row.get("decision"):
        row["decision"]["x"], row["decision"]["y"] = arena_point(row["decision"]["x"], row["decision"]["y"])
    row["width"], row["height"] = width, height
    return row
