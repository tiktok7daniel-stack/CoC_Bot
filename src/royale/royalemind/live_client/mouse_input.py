"""Windows mouse input backend for the dedicated MuMu window.

Replaces ADB shell taps, swipes, and the Android continuous touch helper with
direct Win32 SendInput events mapped to MuMu's calibrated 1080x1920 render
viewport. Enforces window identity (PID + handle), visibility, 9:16 aspect
ratio, unoccluded hit-testing, and safe return-to-hand-slot drag cancellation.
"""
from __future__ import annotations

import argparse
from contextlib import suppress, contextmanager
import ctypes
from dataclasses import dataclass
import json
import math
import os
import random
import threading
import time

if os.name == 'nt':
    from ctypes import wintypes

from .touch_stream import TouchCancelled

LOGICAL_WIDTH = 1080
LOGICAL_HEIGHT = 1920
EXPECTED_ASPECT = LOGICAL_WIDTH / LOGICAL_HEIGHT
ASPECT_TOLERANCE = 0.03
MIN_VIEWPORT_WIDTH = 180
MIN_VIEWPORT_HEIGHT = 320
HAND_X = (335, 540, 740, 945)
HAND_Y = 1700

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def parse_hwnd(value) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            parsed = int(text, 16)
        except ValueError:
            return 0
        return parsed if parsed > 0 else 0
    return 0


def parse_logical_xy(x, y) -> tuple[int, int]:
    coords = []
    for value in (x, y):
        if isinstance(value, bool):
            raise ValueError('Invalid logical coordinate')
        if isinstance(value, int):
            coords.append(value)
        elif isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal():
            coords.append(int(value.strip()))
        else:
            raise ValueError('Invalid logical coordinate')
    ix, iy = coords
    if not (0 <= ix < LOGICAL_WIDTH and 0 <= iy < LOGICAL_HEIGHT):
        raise ValueError(f'Logical coordinate outside 1080x1920 display: ({ix}, {iy})')
    return ix, iy


@dataclass(frozen=True)
class WindowRect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def aspect(self) -> float:
        return self.width / self.height if self.height > 0 else 0.0

    def validate(self) -> None:
        if self.width < MIN_VIEWPORT_WIDTH or self.height < MIN_VIEWPORT_HEIGHT:
            raise ValueError(
                f'MuMu viewport is too small or hidden ({self.width}x{self.height}); '
                'restore RoyalMind-Official before using mouse control.'
            )
        if abs(self.aspect - EXPECTED_ASPECT) > ASPECT_TOLERANCE:
            raise ValueError(
                f'MuMu viewport aspect ratio mismatch ({self.width}x{self.height}, '
                f'ratio {self.aspect:.4f}; expected 9:16). Keep portrait 1080x1920 calibration.'
            )

    def map_logical(self, x: int, y: int) -> tuple[int, int]:
        ix, iy = parse_logical_xy(x, y)
        self.validate()
        sx = self.left + int(round((ix + 0.5) * self.width / LOGICAL_WIDTH))
        sy = self.top + int(round((iy + 0.5) * self.height / LOGICAL_HEIGHT))
        sx = max(self.left, min(self.right - 1, sx))
        sy = max(self.top, min(self.bottom - 1, sy))
        return sx, sy

    def as_dict(self) -> dict:
        return dict(left=self.left, top=self.top, width=self.width, height=self.height)


# The cursor used to jump straight to its target in a single event. It now travels there on an
# eased, gently curved path (slow start, fast middle, slow arrival) at a steady update rate, scaled
# by distance and the viewport's physical size so speeds stay consistent across window sizes.
# Combat clicks & drags stay crisp (like a fast human player reacting to a Hog Rider or spell),
# while menus, emotes, idle hovers, and held previews stay leisurely and unhurried.
GLIDE_MIN_SECONDS = 0.020
GLIDE_MAX_SECONDS = 0.065        # ROYALMIND_MOUSE_GLIDE_MS overrides the cap; 0 turns gliding off
GLIDE_PIXELS_PER_SECOND = 9000.0
GLIDE_BATTLE_SPEED_RANGE = (8000.0, 12000.0)   # logical px/s for crisp in-battle clicks
GLIDE_MENU_SPEED_RANGE = (700.0, 1200.0)      # logical px/s for relaxed menu/lobby/emote clicks
GLIDE_MENU_MAX_SECONDS = 0.56
DRAG_PLAY_APPROACH_MAX = 0.040                 # max glide to grab card before dragging
DRAG_PLAY_SPEED_RANGE = (7500.0, 11000.0)      # logical px/s for active combat card drag-to-place
# Live check on MuMu: a 35-55 ms drag saved about 6 ms a play but lost 2 of 45 drags (0.62% before), so travel
# stays at 70-105 ms. The finer clock already removes the old stretch on top of it.
DRAG_PLAY_MIN_SECONDS = 0.070
DRAG_PLAY_MAX_SECONDS = 0.105
IPC_DRAG_FRAME_SECONDS = 1 / 60
# Official PC battle taps (2026-12-08): a normal tap-select/tap-place took 175 ms p50 (two 20-65 ms glides) while the
# urgent path (no glide, 16-22 ms between the taps) took 68 ms in live games. A battle tap on the PC game now glides a
# fixed 16 ms: still a visible move, and with the 4-9 ms settle it keeps at least one 60 fps frame between the card's
# release and the arena press, so the game renders the selection first. Press dwell is unchanged (10-18 ms).
PC_BATTLE_GLIDE_SECONDS = 0.016
# MuMu cursor-free (IPC) battle taps: a move with the button up is never sent to Android (only stored), so the old
# 4-9 ms "settle" waited for nothing. The press is still held 10-14 ms (Android delivers DOWN and UP as separate
# events, never coalesced) and memory_play keeps a 16-20 ms gap between the card tap and the arena tap.
IPC_TAP_SETTLE_RANGE = (0.001, 0.002)
IPC_TAP_HOLD_RANGE = (0.010, 0.014)
IPC_DRAG_PRE_RANGE = (0.001, 0.002)            # IPC drag: nothing to settle before the press either
DRAG_SPEED_RANGE = (950.0, 1450.0)            # logical px/s for unhurried wait-time drag previews
DRAG_MIN_SECONDS = 0.16
DRAG_MAX_SECONDS = 0.36
GLIDE_UPDATES_PER_SECOND = 120


def ease_in_out(fraction: float) -> float:
    f = max(0.0, min(1.0, fraction))
    return f * f * f * (f * (6.0 * f - 15.0) + 10.0)


IDLE_PIXELS_PER_SECOND = (130.0, 270.0)   # logical px/s: idle wandering is unhurried; only a real press needs to be quick
IDLE_MAX_SECONDS = 3.6


def idle_glide_limits(distance: float, travel: float, rng, scale: float = 1.0) -> tuple[float, float]:
    """(max_seconds, pixels/second) for an idle move. The time is set by the distance at a leisurely speed;
    the planned travel time is only a floor, so a long wander is never squeezed into a short, fast dash."""
    speed = rng.uniform(*IDLE_PIXELS_PER_SECOND) * max(0.2, scale)
    return min(IDLE_MAX_SECONDS, max(travel, distance / speed)), speed


CURVE_SIDEWAYS_FRACTION = 0.055   # how far a path may bow off the straight line, as a share of its length
CURVE_SIDEWAYS_MAX = 24.0         # ...and never more than this many logical px
CURVE_MIN_DISTANCE = 80           # shorter hops stay straight


def curve_point(start, end, fraction: float, bends: list[float]) -> tuple[float, float]:
    """A point on a smooth curve from start to end that bows sideways by `bends` (Catmull-Rom through the
    bent nodes). The idea (a spline through slightly offset nodes) is from sarperavci/human_mouse (MIT); it
    is kept sideways-only and small so a card press never ends up somewhere odd."""
    sx, sy = start
    ex, ey = end
    dx, dy = ex - sx, ey - sy
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    count = len(bends) + 1
    nodes = [(sx, sy)] + [
        (sx + dx * (i + 1) / count + nx * b, sy + dy * (i + 1) / count + ny * b) for i, b in enumerate(bends)
    ] + [(ex, ey)]
    segment = min(len(nodes) - 2, int(fraction * (len(nodes) - 1)))
    local = fraction * (len(nodes) - 1) - segment
    p0 = nodes[max(0, segment - 1)]
    p1, p2 = nodes[segment], nodes[segment + 1]
    p3 = nodes[min(len(nodes) - 1, segment + 2)]
    out = []
    for axis in (0, 1):
        a, b, c, d = p0[axis], p1[axis], p2[axis], p3[axis]
        out.append(0.5 * (2 * b + (-a + c) * local + (2 * a - 5 * b + 4 * c - d) * local ** 2 + (-a + 3 * b - 3 * c + d) * local ** 3))
    return out[0], out[1]


def glide_waypoints(
    start: tuple[int, int], end: tuple[int, int], max_seconds: float = GLIDE_MAX_SECONDS,
    speed: float = GLIDE_PIXELS_PER_SECOND, rng=None, scale: float = 1.0,
    min_seconds: float = GLIDE_MIN_SECONDS,
) -> list[tuple[int, int, float]]:
    """(x, y, seconds-from-start) points along an eased path. The last point is exact.

    Straight by default; with an `rng` a longer path bows gently to one side or the other (never a zigzag)."""
    sx, sy = start
    ex, ey = end
    distance = ((ex - sx) ** 2 + (ey - sy) ** 2) ** 0.5
    if max_seconds <= 0 or distance < 3:
        return [(ex, ey, 0.0)]
    duration = min(max_seconds, max(min(min_seconds, max_seconds), distance / max(1.0, speed)))
    steps = max(5, int(duration * GLIDE_UPDATES_PER_SECOND))
    points: list[tuple[int, int, float]] = []
    bends: list[float] = []
    s = max(0.2, scale)
    if rng is not None and distance >= CURVE_MIN_DISTANCE * s:
        reach = min(CURVE_SIDEWAYS_MAX * s, distance * CURVE_SIDEWAYS_FRACTION)
        side = rng.choice((-1.0, 1.0))
        # one or two nodes, all bowing the same way, so the path is an arc and not an S or a shake
        bends = [side * rng.uniform(0.35, 1.0) * reach for _ in range(rng.choice((1, 2)))]
    for i in range(1, steps):
        f = i / steps
        e = ease_in_out(f)
        if bends:
            fx, fy = curve_point((sx, sy), (ex, ey), e, bends)
            x, y = int(round(fx)), int(round(fy))
        else:
            x, y = int(round(sx + (ex - sx) * e)), int(round(sy + (ey - sy) * e))
        if not points or (x, y) != points[-1][:2]:
            points.append((x, y, duration * f))
    points.append((ex, ey, duration))
    return points


# Cards used to be pressed at the exact centre of the slot every time. The point now varies a little
# inside the card's face (a card is ~190 wide and ~240 tall; slots are 205 apart), clustered near the
# middle like a real press. Only hand-slot presses move; buttons and arena tiles stay exact.
CARD_JITTER_X = 38
CARD_JITTER_Y = 48


def jitter_card_point(x: int, y: int, rng, spread_x: int = CARD_JITTER_X, spread_y: int = CARD_JITTER_Y) -> tuple[int, int]:
    """A point near the centre of hand slot (x, y); anything that is not a hand slot is returned as is."""
    if y != HAND_Y or x not in HAND_X or (spread_x <= 0 and spread_y <= 0):
        return x, y

    def offset(spread: int) -> int:
        if spread <= 0:
            return 0
        return int(round(max(-spread, min(spread, rng.gauss(0.0, spread / 2.2)))))

    return x + offset(spread_x), y + offset(spread_y)


# Arena presses used to hit the exact centre of the chosen tile. The tile is still the model's choice;
# only the pixel inside it varies. A tile is ~51 wide and ~41 tall (logical px), so these offsets keep
# the press at least ~9.5 px (x) away from the tile's side edges.
TILE_JITTER_X = 16
# Vertical spread on rows 1+ is kept small (was 13 until 2026-11-29; row 0 keeps its own band below).
TILE_JITTER_Y = 4
# Measured 2026-11-29 (J-108 / G-395, clash-royale-rl runs/trem-live-20261129/tile_offset.py), own placements on
# rows 1+ whose unit spawned on a tile centre: one tile lower than the model chose on Trem 54 of 420 (12.9%), on the
# main PC 43 of 746 (5.8%); one tile higher 0 on both; of those low misses 51 (Trem) and 24 (main PC) had dx == 0.
# A Goblin Hut meant for the Hog-pull tile landed one tile short. Inferred, not measured (the logs hold the requested
# centre and the spawned unit, not the release pixel): the game's lower tile seam sits higher than this grid, and the
# old +/-13 px vertical jitter crossed it. Presses now spread only +/-4 px, and on the rows where low misses were
# measured on both PCs (ARENA_AIM_UP_ROWS) they also aim ARENA_AIM_UP_Y higher inside the chosen tile. Other rows
# (1-3, 5, 12, the river, the enemy side) stay centred until their upper seam is measured (Astra, 2026-11-29).
# Windows mouse input only; ADB taps keep the plain centre.
ARENA_AIM_UP_Y = 10
ARENA_AIM_UP_ROWS = frozenset({4, 6, 7, 8, 9, 10, 11, 13, 14})
# Live Clash Royale drops touches below y ~= 1471 on row 0 (screen_xy centre 1467, bottom edge 1488).
# Keep row 0 clicks in [1454..1464]: still strictly below the row 0/1 seam (1446.6) and safely above the drop border.
ARENA_TOUCH_MAX_Y = 1464
ROW0_SAFE_Y = 1459
ROW0_JITTER_Y = 5
# Mirrors memory_play.screen_xy (the test suite checks they agree): tile centres of the 18 x 32 arena grid.
TILE_CENTRES = frozenset(
    (round(80 + (col + .5) * 920 / 18), round(1488 - (row + .5) * 41.4))
    for row in range(32) for col in range(18)
)


def aim_up(y: int) -> int:
    """How far above a tile centre on screen row y (a TILE_CENTRES y) presses aim: ARENA_AIM_UP_Y on the measured rows."""
    row = round((1488 - y) / 41.4 - .5)
    return ARENA_AIM_UP_Y if row in ARENA_AIM_UP_ROWS else 0


def jitter_tile_point(x: int, y: int, rng, spread_x: int = TILE_JITTER_X, spread_y: int = TILE_JITTER_Y) -> tuple[int, int]:
    """A point near the centre of the arena tile whose centre is exactly (x, y); anything else is unchanged."""
    if (x, y) not in TILE_CENTRES:
        return x, y
    if spread_x <= 0 and spread_y <= 0:
        return x, (min(y, ARENA_TOUCH_MAX_Y) if y > ARENA_TOUCH_MAX_Y else y - aim_up(y))

    def offset(spread: int) -> int:
        if spread <= 0:
            return 0
        return int(round(max(-spread, min(spread, rng.gauss(0.0, spread / 1.65)))))

    if y > ARENA_TOUCH_MAX_Y:
        # Row 0 keeps its reviewed band [1454..1464] whenever vertical jitter is on, whatever the rows-1+ spread.
        ny = min(ARENA_TOUCH_MAX_Y, ROW0_SAFE_Y + offset(ROW0_JITTER_Y if spread_y > 0 else 0))
    else:
        ny = min(ARENA_TOUCH_MAX_Y, y - aim_up(y) + offset(spread_y))
    return x + offset(spread_x), ny


# Reviewed UI buttons: each entry maps the canonical logical button centre to a safe (spread_x, spread_y)
# well inside its reviewed hit box so Battle, OK, Play Again, Emotes, Profile/Clan, and Ability never click
# the exact same pixel twice while staying comfortably inside the button face.
BUTTON_JITTER: dict[tuple[int, int], tuple[int, int]] = {
    (540, 1500): (95, 38),    # Lobby Battle button (box 380..700, 1420..1580)
    (370, 1750): (68, 24),    # Result Play Again button (box 240..500, 1695..1795)
    (540, 1680): (65, 20),    # Classic / Challenge Result OK button
    (710, 1750): (68, 24),    # Ranked / Seasonal Result OK button (box 575..845, 1685..1810)
    (540, 1845): (85, 24),    # Promotion dismiss / Clan chat back button
    (540, 960): (140, 180),   # Lucky Chest / reward reveal middle-of-screen tap
    (105, 1640): (18, 10),    # In-battle Emote / Chat button (box 64..145, 1605..1655)
    (350, 1660): (55, 12),    # Emote panel: Good Luck! (box 235..475, 1635..1685)
    (350, 1760): (55, 12),    # Emote panel: Thanks! (box 235..475, 1735..1785)
    (635, 1660): (55, 12),    # Emote panel: Well Played! / text reply (box 520..755, 1635..1685)
    (635, 1760): (55, 12),    # Emote panel: Good Game! (box 520..755, 1735..1785)
    (920, 1660): (50, 12),    # Emote panel: Wow! (box 805..1030, 1635..1685)
    (280, 1270): (24, 14),    # Emote panel: friendly fist emote (box 225..345, 1235..1300)
    (1020, 60): (24, 18),     # Close emote panel tap
    (980, 1440): (22, 22),    # Hero / Champion ability button
    (300, 250): (60, 24),     # Lobby Profile banner
    (995, 190): (16, 16),     # Profile close X
    (810, 1825): (38, 22),    # Social tab (Tab 4 on 5-tab bar, box 720..900)
    (980, 1825): (38, 22),    # Social tab fallback (rightmost slot on 4-tab / alternate layouts)
    (450, 1825): (44, 22),    # Battle tab
    (840, 350): (55, 30),     # Clan chat button
}
# Non-urgent menu / lobby / emote controls that can glide at a relaxed human pace instead of battle speed.
MENU_BUTTONS = frozenset(BUTTON_JITTER) - {(980, 1440)}


def jitter_button_point(x: int, y: int, rng, enabled: bool = True) -> tuple[int, int]:
    """A point near the centre of a known UI button; unknown points or disabled jitter stay unchanged."""
    if not enabled:
        return x, y
    spread = BUTTON_JITTER.get((x, y))
    if spread is None:
        return x, y
    sx, sy = spread

    def offset(span: int) -> int:
        if span <= 0:
            return 0
        return int(round(max(-span, min(span, rng.gauss(0.0, span / 2.2)))))

    nx = max(0, min(LOGICAL_WIDTH - 1, x + offset(sx)))
    ny = max(0, min(LOGICAL_HEIGHT - 1, y + offset(sy)))
    return nx, ny


def _configured_button_jitter() -> bool:
    return os.environ.get('ROYALMIND_BUTTON_JITTER', '').strip().lower() not in ('0', 'off', 'false', 'no')


# Idle cursor movement: while the model is only waiting, the pointer now drifts like a person's hand
# would (hovering over cards, eyeing a placement on the arena, wandering over the board, wiggling gently
# over a selected card). These are moves only. Nothing here presses a button, picks a card or tile, or
# changes a decision.
FIDGET_KINDS = ('hover', 'aim', 'wander', 'wiggle')


def fidget_plan(
    kind: str, rng, anchor: tuple[int, int] | None = None,
    leaning_slot: int | None = None, preview_point: tuple[int, int] | None = None,
) -> list[tuple[tuple[int, int], float, float]]:
    """[(logical point, travel seconds at most, linger seconds)] for one idle movement."""
    if kind == 'hover':
        slots = list(range(len(HAND_X)))
        rng.shuffle(slots)
        # If the model is leaning toward a card, hover over it first about half the time so idle movement stays varied.
        if leaning_slot is not None and 0 <= leaning_slot < len(HAND_X) and rng.random() < 0.50:
            slots = [leaning_slot] + [s for s in slots if s != leaning_slot]
        return [
            (jitter_card_point(HAND_X[slot], HAND_Y, rng), rng.uniform(0.45, 0.95), rng.uniform(0.45, 1.35))
            for slot in slots[: rng.choice((1, 1, 2, 2, 3))]
        ]
    if kind == 'aim':
        # Hover the card we are leaning toward (or a card in hand), then drift up to eye a placement area.
        slot = leaning_slot if (leaning_slot is not None and 0 <= leaning_slot < len(HAND_X)) else rng.randrange(len(HAND_X))
        steps = [
            (jitter_card_point(HAND_X[slot], HAND_Y, rng), rng.uniform(0.32, 0.65), rng.uniform(0.22, 0.60)),
        ]
        if preview_point is not None:
            px, py = preview_point
            ax = int(max(120, min(960, px + rng.gauss(0.0, 42.0))))
            ay = int(max(360, min(1460, py + rng.gauss(0.0, 42.0))))
        else:
            ax, ay = int(rng.uniform(180, 900)), int(rng.uniform(900, 1420))
        steps.append(((ax, ay), rng.uniform(0.38, 0.70), rng.uniform(0.22, 0.80)))
        return steps
    if kind == 'wander':
        return [
            ((int(rng.uniform(140, 940)), int(rng.uniform(760, 1500))), rng.uniform(0.35, 0.70), rng.uniform(0.15, 0.55))
            for _ in range(rng.randint(2, 4))
        ]
    if kind == 'wiggle':
        # A slow settle over the selected card, not a shake: one or two unhurried drifts that keep heading the
        # same way (never back and forth), each a handful of pixels, with a pause after each.
        ax, ay = anchor if anchor is not None else (540, 1500)
        angle = rng.uniform(0, 6.283185307)
        steps = []
        x, y = float(ax), float(ay)
        for _ in range(rng.choice((1, 1, 2))):
            reach = rng.uniform(7, 22)
            x += reach * math.cos(angle)
            y += reach * math.sin(angle)
            angle += rng.uniform(-0.6, 0.6)
            point = (int(max(0, min(LOGICAL_WIDTH - 1, x))), int(max(0, min(LOGICAL_HEIGHT - 1, y))))
            steps.append((point, rng.uniform(0.35, 0.68), rng.uniform(0.30, 0.85)))
        return steps
    raise ValueError('Unknown idle movement')


def _configured_fidget() -> bool:
    return os.environ.get('ROYALMIND_MOUSE_FIDGET', '').strip().lower() not in ('0', 'off', 'false', 'no')


def _configured_tile_jitter() -> tuple[int, int]:
    raw = os.environ.get('ROYALMIND_TILE_JITTER', '').strip().lower()
    if raw in ('0', 'off', 'false', 'no'):
        return 0, 0
    return TILE_JITTER_X, TILE_JITTER_Y


def _configured_card_jitter() -> tuple[int, int]:
    raw = os.environ.get('ROYALMIND_CARD_JITTER', '').strip().lower()
    if raw in ('0', 'off', 'false', 'no'):
        return 0, 0
    return CARD_JITTER_X, CARD_JITTER_Y


def _configured_glide_seconds() -> float:
    raw = os.environ.get('ROYALMIND_MOUSE_GLIDE_MS', '').strip()
    if raw:
        try:
            return max(0.0, min(2000.0, float(raw))) / 1000.0
        except ValueError:
            pass
    return GLIDE_MAX_SECONDS


def virtual_desktop_coords(
    sx: int, sy: int, vleft: int, vtop: int, vwidth: int, vheight: int
) -> tuple[int, int]:
    if vwidth <= 0 or vheight <= 0:
        raise RuntimeError('Virtual screen dimensions are unavailable')
    vx = int(((sx - vleft) + 0.5) * 65536.0 / vwidth)
    vy = int(((sy - vtop) + 0.5) * 65536.0 / vheight)
    return max(0, min(65535, vx)), max(0, min(65535, vy))


if os.name == 'nt':
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ('dx', wintypes.LONG),
            ('dy', wintypes.LONG),
            ('mouseData', wintypes.DWORD),
            ('dwFlags', wintypes.DWORD),
            ('time', wintypes.DWORD),
            ('dwExtraInfo', ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ('wVk', wintypes.WORD),
            ('wScan', wintypes.WORD),
            ('dwFlags', wintypes.DWORD),
            ('time', wintypes.DWORD),
            ('dwExtraInfo', ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ('uMsg', wintypes.DWORD),
            ('wParamL', wintypes.WORD),
            ('wParamH', wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ('mi', _MOUSEINPUT),
            ('ki', _KEYBDINPUT),
            ('hi', _HARDWAREINPUT),
        ]

    class _INPUT(ctypes.Structure):
        _fields_ = [
            ('type', wintypes.DWORD),
            ('union', _INPUT_UNION),
        ]


class Win32MouseDriver:
    """Thin Win32 user32 wrapper for MuMu window verification and SendInput."""

    _dpi_initialized = False

    def __init__(self):
        if os.name != 'nt':
            raise RuntimeError('Windows mouse control is supported on Windows only')
        self.user32 = ctypes.WinDLL('user32', use_last_error=True)
        self._configure_prototypes()
        if not Win32MouseDriver._dpi_initialized:
            try:
                # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
                self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                pass
            Win32MouseDriver._dpi_initialized = True

    def _configure_prototypes(self):
        u = self.user32
        u.IsWindow.argtypes = [wintypes.HWND]
        u.IsWindow.restype = wintypes.BOOL
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsWindowVisible.restype = wintypes.BOOL
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsIconic.restype = wintypes.BOOL
        u.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
        u.IsChild.restype = wintypes.BOOL
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.GetClientRect.restype = wintypes.BOOL
        u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        u.ClientToScreen.restype = wintypes.BOOL
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = wintypes.HWND
        u.GetSystemMetrics.argtypes = [ctypes.c_int]
        u.GetSystemMetrics.restype = ctypes.c_int
        u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        u.SendInput.restype = wintypes.UINT
        u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        u.GetCursorPos.restype = wintypes.BOOL
        u.GetForegroundWindow.argtypes = []
        u.GetForegroundWindow.restype = wintypes.HWND
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.SetForegroundWindow.restype = wintypes.BOOL
        try:
            u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        except AttributeError:
            pass

    def is_window(self, hwnd: int) -> bool:
        return bool(hwnd and self.user32.IsWindow(wintypes.HWND(hwnd)))

    def is_visible(self, hwnd: int) -> bool:
        return bool(hwnd and self.user32.IsWindowVisible(wintypes.HWND(hwnd)))

    def is_minimized(self, hwnd: int) -> bool:
        return bool(hwnd and self.user32.IsIconic(wintypes.HWND(hwnd)))

    def is_child_or_same(self, parent: int, child: int) -> bool:
        if not parent or not child:
            return False
        if parent == child:
            return True
        return bool(self.user32.IsChild(wintypes.HWND(parent), wintypes.HWND(child)))

    def window_pid(self, hwnd: int) -> int:
        pid = wintypes.DWORD(0)
        self.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)

    def client_screen_rect(self, hwnd: int) -> WindowRect:
        rect = wintypes.RECT()
        if not self.user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            raise RuntimeError('Could not read MuMu render viewport geometry')
        origin = wintypes.POINT(0, 0)
        if not self.user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(origin)):
            raise RuntimeError('Could not map MuMu render viewport to screen coordinates')
        return WindowRect(
            left=int(origin.x),
            top=int(origin.y),
            width=int(rect.right - rect.left),
            height=int(rect.bottom - rect.top),
        )

    def window_at_point(self, sx: int, sy: int) -> int:
        return int(self.user32.WindowFromPoint(wintypes.POINT(int(sx), int(sy))) or 0)

    def virtual_screen(self) -> tuple[int, int, int, int]:
        u = self.user32
        return (
            int(u.GetSystemMetrics(SM_XVIRTUALSCREEN)),
            int(u.GetSystemMetrics(SM_YVIRTUALSCREEN)),
            int(u.GetSystemMetrics(SM_CXVIRTUALSCREEN)),
            int(u.GetSystemMetrics(SM_CYVIRTUALSCREEN)),
        )

    def _send(self, sx: int, sy: int, extra_flags: int = 0) -> None:
        vleft, vtop, vwidth, vheight = self.virtual_screen()
        vx, vy = virtual_desktop_coords(sx, sy, vleft, vtop, vwidth, vheight)
        item = _INPUT(
            type=INPUT_MOUSE,
            union=_INPUT_UNION(
                mi=_MOUSEINPUT(
                    dx=vx,
                    dy=vy,
                    mouseData=0,
                    dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | extra_flags,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        sent = int(self.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(_INPUT)))
        if sent != 1:
            err = ctypes.get_last_error()
            raise RuntimeError(
                f'Windows blocked SendInput mouse event (error {err}). '
                'Ensure RoyaleMind and MuMu run in the same interactive Windows session.'
            )

    def cursor_pos(self) -> tuple[int, int] | None:
        """Where the real cursor is now, so a move can start there instead of jumping."""
        point = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            return None
        return int(point.x), int(point.y)

    def foreground_window(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def focus_window(self, hwnd: int) -> bool:
        if not hwnd:
            return False
        return bool(self.user32.SetForegroundWindow(wintypes.HWND(hwnd)))

    def move_abs(self, sx: int, sy: int) -> None:
        self._send(sx, sy, 0)

    def left_down(self, sx: int, sy: int) -> None:
        self._send(sx, sy, MOUSEEVENTF_LEFTDOWN)

    def left_up(self, sx: int, sy: int) -> None:
        self._send(sx, sy, MOUSEEVENTF_LEFTUP)


class MuMuWindow:
    """Verified handle and coordinate mapper for the selected MuMu instance."""

    def __init__(self, device, driver=None, info_fn=None):
        self.device = device
        self.driver = driver if driver is not None else Win32MouseDriver()
        self._info_fn = info_fn
        self.main_wnd = 0
        self.render_wnd = 0
        self.pid = 0
        self._load_identity(getattr(device, 'identity', None) or {})

    def _load_identity(self, identity: dict) -> None:
        self.main_wnd = parse_hwnd(identity.get('main_wnd'))
        self.render_wnd = parse_hwnd(identity.get('render_wnd'))
        pid = identity.get('pid')
        self.pid = int(pid) if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else 0

    def refresh(self) -> None:
        from .device import info as mumu_info
        fetcher = self._info_fn or mumu_info
        identity = fetcher(self.device.index, self.device.name, getattr(self.device, 'directory', None))
        if not identity.get('is_android_started'):
            raise ValueError('Selected MuMu device is no longer running.')
        self.device.identity = identity
        self._load_identity(identity)

    def _ensure_handles(self) -> None:
        if not self.main_wnd or not self.render_wnd or not self.driver.is_window(self.render_wnd):
            self.refresh()
        if not self.main_wnd or not self.render_wnd:
            raise ValueError(
                'MuMu window handles are unavailable. Make sure RoyalMind-Official is visible (not headless).'
            )
        if not self.driver.is_window(self.main_wnd) or not self.driver.is_window(self.render_wnd):
            raise ValueError('MuMu window handle is no longer valid; no mouse input sent.')
        if self.pid:
            main_pid = self.driver.window_pid(self.main_wnd)
            render_pid = self.driver.window_pid(self.render_wnd)
            if main_pid != self.pid or render_pid != self.pid:
                raise ValueError(
                    'MuMu window process identity changed; refusing to send mouse input to another window.'
                )

    def _point_belongs_to_mumu(self, sx: int, sy: int) -> bool:
        hit = self.driver.window_at_point(sx, sy)
        if not hit:
            return False
        if hit == self.render_wnd or hit == self.main_wnd:
            return True
        if self.driver.is_child_or_same(self.main_wnd, hit):
            return True
        if self.pid and self.driver.window_pid(hit) == self.pid:
            return True
        return False

    def verify(self, logical_point: tuple[int, int] | None = None) -> tuple[WindowRect, tuple[int, int] | None]:
        self._ensure_handles()
        if self.driver.is_minimized(self.main_wnd) or not self.driver.is_visible(self.main_wnd) or not self.driver.is_visible(self.render_wnd):
            raise ValueError(
                'MuMu window is minimized or hidden. Keep RoyalMind-Official visible on screen for mouse control.'
            )
        rect = self.driver.client_screen_rect(self.render_wnd)
        rect.validate()
        if logical_point is None:
            cx, cy = rect.map_logical(LOGICAL_WIDTH // 2, LOGICAL_HEIGHT // 2)
            if not self._point_belongs_to_mumu(cx, cy):
                raise ValueError(
                    'MuMu window is covered by another window. Bring RoyalMind-Official into view for mouse control.'
                )
            return rect, None
        sx, sy = rect.map_logical(*logical_point)
        if not self._point_belongs_to_mumu(sx, sy):
            raise ValueError(
                'MuMu target point is covered by another window; refusing to click another app.'
            )
        return rect, (sx, sy)

    def verify_ready(self) -> dict:
        self._ensure_handles()
        if self.driver.is_minimized(self.main_wnd) or not self.driver.is_visible(self.main_wnd) or not self.driver.is_visible(self.render_wnd):
            raise ValueError(
                'MuMu window is minimized or hidden. Keep RoyalMind-Official visible on screen for mouse control.'
            )
        rect = self.driver.client_screen_rect(self.render_wnd)
        rect.validate()
        cx, cy = rect.map_logical(LOGICAL_WIDTH // 2, LOGICAL_HEIGHT // 2)
        if not self._point_belongs_to_mumu(cx, cy):
            raise ValueError(
                'MuMu window is covered by another window. Bring RoyalMind-Official into view for mouse control.'
            )
        for pt in ((540, 960), *((hx, HAND_Y) for hx in HAND_X)):
            sx, sy = rect.map_logical(*pt)
            if (sx, sy) == (cx, cy):
                continue
            if not self._point_belongs_to_mumu(sx, sy):
                raise ValueError(
                    'MuMu target point is covered by another window; refusing to click another app.'
                )
        return dict(
            main_wnd=f'0x{self.main_wnd:08X}',
            render_wnd=f'0x{self.render_wnd:08X}',
            pid=self.pid,
            rect=rect.as_dict(),
        )


WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001


class WindowMessageDriver:
    """Cursor-free input: posts the mouse messages to MuMu's window instead of moving the real cursor.

    Measured 2026-11-28 on MuMu 12 (a blank instance): messages posted to the top-level window or to the display
    (nemuwin, owned by a separate render process) are ignored; the same tap and drag posted to the Qt window between
    them, which is the instance's render_wnd, opened and scrolled Android Settings while the real cursor stayed on
    another screen and MuMu was not the foreground window. MuMu turns them into touches as it does for a real click,
    so the paths and timings stay those of mouse mode. Window queries go to the wrapped driver.
    """

    def __init__(self, base, window):
        self.base = base
        self.window = window
        self._pos: tuple[int, int] | None = None
        self._last_client: tuple[int, int, int] | None = None   # (window, client x, client y) last posted
        self.button_down = False
        self.release_owed = False
        u = getattr(base, 'user32', None)
        if u is not None:
            u.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
            u.ScreenToClient.restype = wintypes.BOOL
            u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            u.PostMessageW.restype = wintypes.BOOL

    def __getattr__(self, name):
        if name == 'base':
            raise AttributeError(name)
        return getattr(self.base, name)

    # The two Win32 calls, kept apart so tests can replace them.
    def screen_to_client(self, hwnd: int, sx: int, sy: int) -> tuple[int, int]:
        point = wintypes.POINT(int(sx), int(sy))
        if not self.base.user32.ScreenToClient(wintypes.HWND(hwnd), ctypes.byref(point)):
            raise RuntimeError('Could not map the touch point into the MuMu window')
        return int(point.x), int(point.y)

    def post(self, hwnd: int, message: int, wparam: int, lparam: int) -> None:
        if not self.base.user32.PostMessageW(wintypes.HWND(hwnd), message, wparam, lparam):
            raise RuntimeError(f'Windows refused the MuMu touch message (error {ctypes.get_last_error()}).')

    def target_window(self) -> int:
        """The window that takes MuMu's mouse input: the instance's render_wnd, checked to be MuMu's own."""
        target = self.window.render_wnd
        if not target or not self.base.is_window(target):
            raise ValueError('MuMu input window is unavailable; no touch sent.')
        if not self.base.is_child_or_same(self.window.main_wnd, target):
            raise ValueError('MuMu input window is not inside the verified MuMu window; no touch sent.')
        pid = getattr(self.window, 'pid', 0)
        if pid and self.base.window_pid(target) != pid:
            raise ValueError('MuMu window process identity changed; refusing to send input to another window.')
        return target

    def _send(self, message: int, wparam: int, sx: int, sy: int) -> None:
        target = self.target_window()
        cx, cy = self.screen_to_client(target, sx, sy)
        self.post(target, message, wparam, ((cy & 0xFFFF) << 16) | (cx & 0xFFFF))
        self._pos = (int(sx), int(sy))
        self._last_client = (target, cx, cy)

    def _release_at_last(self) -> None:
        """Post the release at the client point of the last message, so a moved window cannot shift it to another tile."""
        target, cx, cy = self._last_client
        if self.target_window() != target:
            raise ValueError('MuMu input window changed; the held touch cannot be released there.')
        self.post(target, WM_LBUTTONUP, 0, ((cy & 0xFFFF) << 16) | (cx & 0xFFFF))
        self.button_down = False
        self.release_owed = False

    def move_abs(self, sx: int, sy: int) -> None:
        self._settle_owed_release()
        self._send(WM_MOUSEMOVE, MK_LBUTTON if self.button_down else 0, sx, sy)

    def left_down(self, sx: int, sy: int) -> None:
        self._settle_owed_release()
        self._send(WM_LBUTTONDOWN, MK_LBUTTON, sx, sy)
        self.button_down = True

    def left_up(self, sx: int, sy: int) -> None:
        try:
            self._send(WM_LBUTTONUP, 0, sx, sy)
        except Exception:
            self.release_owed = True          # still held in MuMu: released before the next move or press, or on close
            raise
        self.button_down = False
        self.release_owed = False

    def _settle_owed_release(self) -> None:
        if self.release_owed and self._last_client is not None:
            self._release_at_last()

    def release_if_held(self) -> bool:
        """Release whatever MuMu may still hold, where the press last was (session cleanup)."""
        if not (self.button_down or self.release_owed) or self._last_client is None:
            return False
        self.release_owed = True              # cleared only once the release is posted; else retried before the next input
        self._release_at_last()
        return True

    def cursor_pos(self) -> tuple[int, int] | None:
        """LarryZero's own touch point, where its next glide starts. The real cursor belongs to the user."""
        return self._pos

    def real_cursor_pos(self) -> tuple[int, int] | None:
        return self.base.cursor_pos()

    def focus_window(self, hwnd: int) -> bool:
        return False      # never take Windows focus from the user


class MuMuIpcDriver:
    """Cursor-free input via MuMu 12's native external_renderer_ipc.dll.

    Injects Android touch events directly over local renderer IPC instead of posting
    Win32 WM_LBUTTONDOWN/WM_MOUSEMOVE messages to MuMu's Qt window, so hovering or
    moving the real Windows cursor over MuMu never interferes with presses or drags,
    and input continues working even while MuMu is covered or minimized.
    """

    def __init__(self, base, window, ipc):
        self.base = base
        self.window = window
        self.ipc = ipc
        self._pos: tuple[int, int] | None = None
        self.button_down = False
        self.release_owed = False

    def __getattr__(self, name):
        if name == 'base':
            raise AttributeError(name)
        return getattr(self.base, name)

    def _settle_owed_release(self) -> None:
        if self.release_owed:
            self.ipc.touch_up()
            self.button_down = False
            self.release_owed = False

    def move_abs(self, dx: int, dy: int) -> None:
        self._settle_owed_release()
        pt = (int(dx), int(dy))
        self._pos = pt
        if self.button_down:
            self.ipc.touch_down(pt[0], pt[1])

    def left_down(self, dx: int, dy: int) -> None:
        self._settle_owed_release()
        pt = (int(dx), int(dy))
        self.ipc.touch_down(pt[0], pt[1])
        self._pos = pt
        self.button_down = True

    def left_up(self, dx: int, dy: int) -> None:
        try:
            self.ipc.touch_up()
        except Exception:
            self.release_owed = True
            raise
        self._pos = (int(dx), int(dy))
        self.button_down = False
        self.release_owed = False

    def release_if_held(self) -> bool:
        if not (self.button_down or self.release_owed):
            return False
        self.release_owed = True
        self.ipc.touch_up()
        self.button_down = False
        self.release_owed = False
        return True

    def cursor_pos(self) -> tuple[int, int] | None:
        return self._pos

    def real_cursor_pos(self) -> tuple[int, int] | None:
        return self.base.cursor_pos()

    def focus_window(self, hwnd: int) -> bool:
        return False

    def close(self) -> None:
        try:
            self.release_if_held()
        except Exception:
            pass
        if getattr(self.window, '_mumu_ipc', None) is self.ipc:
            self.window._mumu_ipc = None
        try:
            self.ipc.close()
        except Exception:
            pass


class BackgroundMuMuWindow:
    """The MuMu window for cursor-free input.

    Prefers MuMu 12's native external_renderer_ipc.dll when available (completely immune
    to hovering the real mouse over MuMu and works even when minimized), falling back to
    Win32 WindowMessageDriver (PostMessageW) when IPC is unavailable.
    """

    def __init__(self, base: MuMuWindow, *, ipc=None):
        self.base = base
        resolved_ipc = ipc
        if resolved_ipc is None and isinstance(base.driver, Win32MouseDriver):
            dev = getattr(base, 'device', None)
            mumu_dir = getattr(dev, 'directory', None)
            index = getattr(dev, 'index', None)
            if mumu_dir is not None and index is not None:
                from .mumu_ipc import MuMuIpcClient
                candidate = MuMuIpcClient.try_connect(mumu_dir, index)
                if candidate is not None:
                    try:
                        w, h = candidate.display_size()
                        WindowRect(0, 0, w, h).validate()
                        resolved_ipc = candidate
                    except Exception:
                        candidate.close()
        self.ipc = resolved_ipc
        if self.ipc is not None:
            base._mumu_ipc = self.ipc
            self.driver = MuMuIpcDriver(base.driver, base, self.ipc)
        else:
            self.driver = WindowMessageDriver(base.driver, base)

    def __getattr__(self, name):
        if name == 'base':
            raise AttributeError(name)
        return getattr(self.base, name)

    def pointer_on_game(self) -> bool:
        """True only on Win32 WindowMessageDriver when the user's pointer sits on MuMu's display.

        With MuMu IPC active, touches bypass Win32 mouse messages entirely so hovering the
        real cursor over MuMu never interferes and never blocks plays.
        """
        if self.ipc is not None:
            return False
        try:
            pos = self.driver.real_cursor_pos()
            if pos is None:
                return True
            rect = self.base.driver.client_screen_rect(self.base.render_wnd)
            x, y = pos
            if not (rect.left <= x < rect.right and rect.top <= y < rect.bottom):
                return False
            base = self.base
            hit = base.driver.window_at_point(x, y)    # one lookup, classified once
            if not hit:
                return True                   # unknown: only a window positively seen on top lets a play go ahead
            if hit in (base.render_wnd, base.main_wnd) or base.driver.is_child_or_same(base.main_wnd, hit):
                return True
            return bool(base.pid and base.driver.window_pid(hit) == base.pid)
        except Exception:
            return True

    def verify(self, logical_point: tuple[int, int] | None = None) -> tuple[WindowRect, tuple[int, int] | None]:
        base = self.base
        base._ensure_handles()
        if self.ipc is not None:
            w, h = self.ipc.display_size()
            rect = WindowRect(0, 0, w, h)
            rect.validate()
            if logical_point is None:
                return rect, None
            return rect, rect.map_logical(*logical_point)
        if base.driver.is_minimized(base.main_wnd) or not base.driver.is_visible(base.main_wnd) or not base.driver.is_visible(base.render_wnd):
            raise ValueError(
                'MuMu window is minimized or hidden. Cursor-free input needs it open; it may sit behind other windows.'
            )
        rect = base.driver.client_screen_rect(base.render_wnd)
        rect.validate()
        if logical_point is None:
            return rect, None
        return rect, rect.map_logical(*logical_point)

    def verify_ready(self) -> dict:
        rect, _ = self.verify()
        if self.ipc is not None:
            return dict(
                main_wnd=f'0x{self.base.main_wnd:08X}',
                render_wnd=f'0x{self.base.render_wnd:08X}',
                pid=self.base.pid,
                rect=rect.as_dict(),
                input='cursor-free',
                transport='mumu-ipc',
            )
        self.driver.target_window()
        return dict(
            main_wnd=f'0x{self.base.main_wnd:08X}',
            render_wnd=f'0x{self.base.render_wnd:08X}',
            pid=self.base.pid,
            rect=rect.as_dict(),
            input='cursor-free',
            transport='window-message',
        )


class MouseController:
    """Synchronous tap and swipe controller over the visible game Windows viewport.

    background=True is cursor-free input on MuMu: the same presses and drags, posted to MuMu's window
    (BackgroundMuMuWindow) so the real cursor stays the user's. Idle pointer movement is off there."""

    def __init__(self, device, driver=None, info_fn=None, sleep=time.sleep, window=None, clock=time.perf_counter,
                 glide_seconds: float | None = None, rng=None, card_jitter: tuple[int, int] | None = None,
                 tile_jitter: tuple[int, int] | None = None, fidget: bool | None = None,
                 button_jitter: bool | None = None, background: bool = False, ipc=None,
                 motion: str | None = None, motion_config=None):
        self.clock = clock
        self.rng = rng if rng is not None else random.Random()
        self.card_jitter = _configured_card_jitter() if card_jitter is None else card_jitter
        self.tile_jitter = _configured_tile_jitter() if tile_jitter is None else tile_jitter
        self.button_jitter = _configured_button_jitter() if button_jitter is None else bool(button_jitter)
        self.glide_seconds = _configured_glide_seconds() if glide_seconds is None else max(0.0, float(glide_seconds))
        if window is not None:
            self.window = window
        elif getattr(device, 'kind', 'mumu') == 'pc':
            if getattr(device, 'window', None) is not None:
                self.window = device.window
            else:
                from .pc_window import PCGameWindow
                self.window = PCGameWindow(driver=driver)
        else:
            self.window = MuMuWindow(device, driver=driver, info_fn=info_fn)
        self.background = bool(background)
        if self.background:
            if getattr(device, 'kind', 'mumu') == 'pc' or not isinstance(self.window, MuMuWindow):
                raise ValueError('Cursor-free input works with MuMu only.')
            self.window = BackgroundMuMuWindow(self.window, ipc=ipc)
            fidget = False
        self.driver = self.window.driver
        self.sleep = sleep
        self.lock = threading.RLock()
        self.fidget_enabled = _configured_fidget() if fidget is None else bool(fidget)
        self.held = False                 # a button is down (a held card): never move the pointer for show
        self._anchor: tuple[int, int] | None = None
        self._next_fidget = 0.0
        self._fidget_stop = threading.Event()
        self._fidget_thread: threading.Thread | None = None
        self.urgent = False
        # Official PC: battle taps glide a short fixed time (PC_BATTLE_GLIDE_SECONDS) instead of up to 65 ms.
        self.fast_battle_taps = getattr(device, 'kind', 'mumu') == 'pc'
        self.motion = None
        # Packaged or local configuration enables the new planner. Background/ADB
        # input retains its existing behaviour regardless of the motion setting.
        if not self.background:
            from .mouse_motion import MotionPlanner, load_config
            configured, config = load_config(motion)
            mode = configured if motion is None else motion
            if mode not in ('classic', 'math', 'ml'):
                raise ValueError('Mouse motion must be classic, math or ml')
            if mode != 'classic':
                self.motion = MotionPlanner(self.rng, mode, config if motion_config is None else motion_config)

    @contextmanager
    def priority(self, urgent):
        previous = self.urgent
        self.urgent = bool(urgent)
        try:
            yield
        finally:
            self.urgent = previous

    def _landing_box(self, raw, rect):
        """Only reviewed hit areas may overshoot or drift at release. Unknowns stay exact."""
        from .mouse_motion import SafeBox
        x, y = raw
        if raw in TILE_CENTRES:
            dx, dy = self.tile_jitter
            cy = ROW0_SAFE_Y if y > ARENA_TOUCH_MAX_Y and dy > 0 else min(y, ARENA_TOUCH_MAX_Y) - aim_up(y)
            dy = ROW0_JITTER_Y if y > ARENA_TOUCH_MAX_Y and dy > 0 else dy
        elif y == HAND_Y and x in HAND_X:
            dx, dy = self.card_jitter
            cy = y
        elif self.button_jitter and raw in BUTTON_JITTER:
            dx, dy = BUTTON_JITTER[raw]
            cy = y
        else:
            return None
        if dx <= 0 and dy <= 0:
            return None
        a = rect.map_logical(max(0, x-dx), max(0, cy-dy))
        b = rect.map_logical(min(LOGICAL_WIDTH-1, x+dx), min(LOGICAL_HEIGHT-1, cy+dy))
        return SafeBox(a[0], a[1], b[0], b[1])

    def _waypoints(self, start, end, cap, *, speed=GLIDE_PIXELS_PER_SECOND,
                   scale=1., minimum=GLIDE_MIN_SECONDS, rect=None, landing=None,
                   fixed_duration=None, learned=True):
        if self.motion is None:
            return glide_waypoints(start, end, cap, speed=speed, rng=self.rng,
                                   scale=scale, min_seconds=minimum)
        from .mouse_motion import SafeBox
        viewport = SafeBox(rect.left, rect.top, rect.right-1, rect.bottom-1) if rect else None
        return self.motion.waypoints(start, end, cap, minimum=minimum, speed=speed,
            scale=scale, viewport=viewport, landing=landing, urgent=self.urgent,
            fixed_duration=fixed_duration, learned=learned)

    def _release_point(self, point, landing, urgent=False):
        return self.motion.release(point, landing, enabled=not (urgent or self.urgent)) if self.motion else point

    def _move_checked(self, x, y, rect):
        # Hit-test gesture endpoints only; an overlay crossed in transit must not abort play.
        self.driver.move_abs(x, y)

    def _ipc_drag(self, start, end, send):
        """Send a single forward path at display cadence without replaying overdue points in a burst."""
        distance = math.dist(start, end)
        if not distance:
            return
        duration = (3 * IPC_DRAG_FRAME_SECONDS if self.urgent else
                    min(DRAG_PLAY_MAX_SECONDS, max(DRAG_PLAY_MIN_SECONDS, distance / GLIDE_PIXELS_PER_SECOND)))
        steps = max(1, round(duration / IPC_DRAG_FRAME_SECONDS))
        interval = duration / steps
        previous = start
        for step in range(1, steps + 1):
            fraction = ease_in_out(step / steps)
            point = tuple(round(origin + (target - origin) * fraction) for origin, target in zip(start, end))
            if point != previous:
                # Relative waits let IPC and scheduler delays stretch travel instead of bunching updates.
                self.sleep(interval)
                send(*point)
                previous = point

    def verify_ready(self) -> dict:
        with self.lock:
            info = self.window.verify_ready()
            if self.motion:
                info['motion'] = self.motion.status()
            return info

    def pointer_on_game(self) -> bool:
        """Cursor-free only: the user's own pointer is on MuMu's display, so a press now could mix with it."""
        return self.background and self.window.pointer_on_game()

    # ---- idle movement -------------------------------------------------------------------------
    def _fidget_running(self) -> bool:
        thread = self._fidget_thread
        return thread is not None and thread.is_alive()

    def stop_fidget(self) -> None:
        """Any real press or swipe pre-empts an idle movement, which gives way within one step."""
        self._fidget_stop.set()

    def maybe_fidget(
        self, selected: bool = False, leaning_slot: int | None = None, preview_point: tuple[int, int] | None = None,
    ) -> bool:
        """Start an idle movement now and then. Called while the model waits; rate limited."""
        if not self.fidget_enabled or self.held or self._fidget_running():
            return False
        now = self.clock()
        if now < self._next_fidget:
            return False
        weights = (0.28, 0.24, 0.16, 0.32) if selected else (0.38, 0.32, 0.22, 0.08)
        kind = self.rng.choices(FIDGET_KINDS, weights)[0]
        self._next_fidget = now + self.rng.uniform(1.3, 4.2)
        return self.fidget(kind, leaning_slot=leaning_slot, preview_point=preview_point)

    def fidget(
        self, kind: str, anchor: tuple[int, int] | None = None,
        leaning_slot: int | None = None, preview_point: tuple[int, int] | None = None,
    ) -> bool:
        if self.held or self._fidget_running():
            return False
        plan = fidget_plan(kind, self.rng, anchor or self._anchor, leaning_slot=leaning_slot, preview_point=preview_point)
        if not plan:
            return False
        self._fidget_stop.clear()
        thread = threading.Thread(target=self._run_fidget, args=(plan,), daemon=True, name='mouse-fidget')
        self._fidget_thread = thread
        thread.start()
        return True

    def _run_fidget(self, plan) -> None:
        try:
            for point, travel, linger in plan:
                if not self._fidget_move(point, travel):
                    return
                if self._fidget_stop.wait(linger):
                    return
        except Exception:
            return      # a covered or moved window just ends the idle movement; it is only for show
        finally:
            # The rest between idle moves counts from when this one ended, so slower moves do not run back to back.
            self._next_fidget = max(self._next_fidget, self.clock() + self.rng.uniform(1.3, 4.2))

    def _fidget_move(self, point, travel: float) -> bool:
        if not self.lock.acquire(timeout=0.05):
            return False
        try:
            if self._fidget_stop.is_set() or self.held:
                return False
            rect, target = self.window.verify(point)
            reader = getattr(self.driver, 'cursor_pos', None)
            start = reader() if callable(reader) else None
        finally:
            self.lock.release()
        if start is None:
            return False
        scale = rect.height / LOGICAL_HEIGHT if rect is not None else 1.0
        limit, speed = idle_glide_limits(math.hypot(target[0] - start[0], target[1] - start[1]), travel, self.rng, scale=scale)
        began = self.clock()
        for x, y, at in self._waypoints(start, target, limit, speed=speed, scale=scale, rect=rect):
            if not self.lock.acquire(timeout=0.05):
                return False
            try:
                if self._fidget_stop.is_set() or self.held:
                    return False
                self._move_checked(x, y, rect)
            finally:
                self.lock.release()
            wait = at - (self.clock() - began)
            if wait > 0 and self._fidget_stop.wait(wait):
                return False
        return True

    def glide_to(
        self, sx: int, sy: int, *, rect: WindowRect | None = None, relaxed: bool = False,
        max_cap: float | None = None, landing=None,
    ) -> None:
        """Move the cursor to (sx, sy) along an eased, curved path from where it really is. Caller holds the lock.

        Falls back to a single move when gliding is off or the driver cannot report the cursor.
        """
        reader = getattr(self.driver, 'cursor_pos', None)
        start = None
        if self.glide_seconds > 0 and callable(reader):
            try:
                start = reader()
            except Exception:
                start = None
        if start is None:
            self.driver.move_abs(sx, sy)
            return
        scale = rect.height / LOGICAL_HEIGHT if rect is not None else 1.0
        if relaxed:
            speed = self.rng.uniform(*GLIDE_MENU_SPEED_RANGE) * max(0.2, scale)
            cap = self.glide_seconds * (GLIDE_MENU_MAX_SECONDS / GLIDE_MAX_SECONDS)
            min_s = min(0.16, cap)
        else:
            speed = self.rng.uniform(*GLIDE_BATTLE_SPEED_RANGE) * max(0.2, scale)
            cap = self.glide_seconds if max_cap is None else min(self.glide_seconds, max_cap)
            min_s = min(GLIDE_MIN_SECONDS, cap)
        began = self.clock()
        for x, y, at in self._waypoints(start, (sx, sy), cap, speed=speed, scale=scale,
                                       minimum=min_s, rect=rect, landing=landing,
                                       fixed_duration=None if relaxed else min(cap,max(min_s,math.hypot(sx-start[0],sy-start[1])/speed))):
            wait = at - (self.clock() - began)
            if wait > 0:
                self.sleep(wait)
            self._move_checked(x, y, rect)

    def card_press_point(self, x: int, y: int) -> tuple[int, int]:
        """Where inside the card to press for hand slot (x, y)."""
        return jitter_card_point(x, y, self.rng, *self.card_jitter)

    def tile_press_point(self, x: int, y: int) -> tuple[int, int]:
        """Where inside the chosen arena tile to press; the tile itself never changes."""
        return jitter_tile_point(x, y, self.rng, *self.tile_jitter)

    def button_press_point(self, x: int, y: int) -> tuple[int, int]:
        """Where inside a reviewed UI button to press (Battle, OK, Emote, Ability, etc.)."""
        return jitter_button_point(x, y, self.rng, self.button_jitter)

    def _ensure_window_focused(self) -> bool:
        """Activate the verified game window if another app currently holds Windows focus.

        Prevents MuMu/Qt from swallowing the first click on WM_MOUSEACTIVATE instead of forwarding
        it to Clash Royale. Returns True if a focus switch was requested.
        """
        get_fg = getattr(self.driver, 'foreground_window', None)
        set_fg = getattr(self.driver, 'focus_window', None)
        main_wnd = getattr(self.window, 'main_wnd', 0)
        render_wnd = getattr(self.window, 'render_wnd', 0)
        if not (callable(get_fg) and callable(set_fg) and main_wnd):
            return False
        try:
            fg = int(get_fg() or 0)
        except Exception:
            return False
        if fg:
            if fg == main_wnd or (render_wnd and fg == render_wnd):
                return False
            if self.driver.is_child_or_same(main_wnd, fg):
                return False
            pid = getattr(self.window, 'pid', 0)
            render_pid = getattr(self.window, 'render_pid', 0)
            fg_pid = self.driver.window_pid(fg)
            if fg_pid and (fg_pid == pid or (render_pid and fg_pid == render_pid)):
                return False
        try:
            return bool(set_fg(main_wnd))
        except Exception:
            return False

    def tap(self, x, y, *, relaxed: bool | None = None, before_click=None, urgent: bool = False) -> str:
        raw_x, raw_y = parse_logical_xy(x, y)
        if relaxed is None:
            relaxed = (raw_x, raw_y) in MENU_BUTTONS
        else:
            relaxed = bool(relaxed)
        ix, iy = self.card_press_point(raw_x, raw_y)
        ix, iy = self.tile_press_point(ix, iy)
        ix, iy = self.button_press_point(ix, iy)
        self.stop_fidget()
        self._anchor = (ix, iy)
        with self.lock:
            rect, point = self.window.verify((ix, iy))
            sx, sy = point
            landing = self._landing_box((raw_x, raw_y), rect) if self.motion else None
            if self._ensure_window_focused():
                self.sleep(0.08)
            if urgent or self.urgent:
                relaxed = False
                self.driver.move_abs(sx, sy)
            elif (
                not relaxed
                and isinstance(self.driver, MuMuIpcDriver)
                and not self.driver.button_down
                and not self.driver.release_owed
            ):
                # Button-up hover updates only MuMuIpcDriver's private coordinates; skip 20-65 ms unsent glide.
                self.driver.move_abs(sx, sy)
            elif not relaxed and self.fast_battle_taps:
                self.glide_to(sx, sy, rect=rect, relaxed=False, landing=landing, max_cap=PC_BATTLE_GLIDE_SECONDS)
            else:
                self.glide_to(sx, sy, rect=rect, relaxed=relaxed, landing=landing)
            if self.motion and self.glide_seconds > 0 and relaxed:
                settle = self.motion.dwell('settle', urgent or self.urgent)
                hold = self.motion.dwell('hold', urgent or self.urgent)
            elif self.glide_seconds > 0 and not relaxed and isinstance(self.driver, MuMuIpcDriver):
                settle = self.rng.uniform(*IPC_TAP_SETTLE_RANGE)
                hold = self.rng.uniform(*IPC_TAP_HOLD_RANGE)
            elif self.glide_seconds > 0:
                settle = self.rng.uniform(0.024, 0.052) if relaxed else self.rng.uniform(0.004, 0.009)
                hold = self.rng.uniform(0.036, 0.075) if relaxed else self.rng.uniform(0.010, 0.018)
            else:
                settle, hold = 0.012, 0.028
            self.sleep(settle)
            if before_click is not None:
                before_click()
            self.driver.left_down(sx, sy)
            try:
                self.sleep(hold)
            finally:
                self.driver.left_up(*self._release_point((sx, sy), landing, urgent=urgent))
            return 'windows-mouse'

    def drag_play(self, hand_x, hand_y, target_x, target_y) -> str:
        """Play a card by smoothly dragging it from its hand slot onto the target arena tile."""
        hx, hy = parse_logical_xy(hand_x, hand_y)
        tx, ty = parse_logical_xy(target_x, target_y)
        raw_target = (tx, ty)
        hx, hy = self.card_press_point(hx, hy)
        tx, ty = self.tile_press_point(tx, ty)
        self.stop_fidget()
        self._anchor = (tx, ty)
        with self.lock:
            rect, start_pt = self.window.verify((hx, hy))
            _, end_pt = self.window.verify((tx, ty))
            sx1, sy1 = start_pt
            sx2, sy2 = end_pt
            landing = self._landing_box(raw_target, rect) if self.motion else None
            if self._ensure_window_focused():
                self.sleep(0.08)
            scale = rect.height / LOGICAL_HEIGHT if rect is not None else 1.0
            ipc_ready = (
                isinstance(self.driver, MuMuIpcDriver)
                and not self.driver.button_down
                and not self.driver.release_owed
            )
            if ipc_ready:
                self.driver.move_abs(sx1, sy1)
            else:
                self.glide_to(sx1, sy1, rect=rect, relaxed=False, max_cap=DRAG_PLAY_APPROACH_MAX)
            self.sleep(self.rng.uniform(*IPC_DRAG_PRE_RANGE) if ipc_ready and self.glide_seconds > 0 else
                       self.rng.uniform(0.004, 0.008) if self.glide_seconds > 0 else 0.005)
            self.driver.left_down(sx1, sy1)
            self.held = True
            last_x, last_y = sx1, sy1
            try:
                # About one 60 fps frame over the hand slot before dragging so the pickup registers.
                self.sleep(self.rng.uniform(0.014, 0.020) if self.glide_seconds > 0 else 0.016)
                if ipc_ready and self.glide_seconds > 0:
                    def move(mx, my):
                        nonlocal last_x, last_y
                        self._move_checked(mx, my, rect)
                        last_x, last_y = mx, my
                    self._ipc_drag(start_pt, end_pt, move)
                elif self.glide_seconds > 0:
                    speed = self.rng.uniform(*DRAG_PLAY_SPEED_RANGE) * max(0.2, scale)
                    cap = min(DRAG_PLAY_MAX_SECONDS, max(DRAG_PLAY_MIN_SECONDS, self.glide_seconds))
                    began = self.clock()
                    for mx, my, at in self._waypoints(
                        (sx1, sy1), (sx2, sy2), cap, speed=speed, scale=scale,
                        minimum=DRAG_PLAY_MIN_SECONDS, rect=rect, landing=landing,
                        fixed_duration=min(cap, max(DRAG_PLAY_MIN_SECONDS, math.hypot(sx2-sx1,sy2-sy1)/speed))
                    ):
                        wait = at - (self.clock() - began)
                        if wait > 0:
                            self.sleep(wait)
                        self._move_checked(mx, my, rect)
                        last_x, last_y = mx, my
                else:
                    self.driver.move_abs(sx2, sy2)
                    last_x, last_y = sx2, sy2
                # About one 60 fps frame over the target before lifting, as for a held-card release.
                self.sleep(self.rng.uniform(0.014, 0.020) if self.glide_seconds > 0 else 0.016)
                if self.window.verify((tx, ty))[1] != end_pt:
                    raise ValueError('Game viewport changed during card drag')
                last_x, last_y = self._release_point((last_x, last_y), landing)
            except Exception:
                # An interrupted path may be over a different legal tile. Return
                # to the original card before lifting whenever the window is available.
                with suppress(Exception):
                    _, hand = self.window.verify((hx, hy))
                    self.driver.move_abs(*hand)
                    last_x, last_y = hand
                raise
            finally:
                try:
                    self.driver.left_up(last_x, last_y)
                finally:
                    self.held = False
            return 'windows-mouse-drag-play'

    def swipe(self, x1, y1, x2, y2, duration_ms=550, steps=18) -> str:
        ix1, iy1 = parse_logical_xy(x1, y1)
        ix2, iy2 = parse_logical_xy(x2, y2)
        if isinstance(duration_ms, str) and duration_ms.strip().isdecimal():
            duration_ms = int(duration_ms.strip())
        if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)) or not (50 <= duration_ms <= 5000):
            raise ValueError('Invalid swipe duration')
        steps = max(4, min(60, int(steps)))
        if self.button_jitter:
            ix1 = max(20, min(LOGICAL_WIDTH - 21, ix1 + int(round(self.rng.gauss(0.0, 22.0)))))
            iy1 = max(20, min(LOGICAL_HEIGHT - 21, iy1 + int(round(self.rng.gauss(0.0, 26.0)))))
            ix2 = max(20, min(LOGICAL_WIDTH - 21, ix2 + int(round(self.rng.gauss(0.0, 22.0)))))
            iy2 = max(20, min(LOGICAL_HEIGHT - 21, iy2 + int(round(self.rng.gauss(0.0, 26.0)))))
            duration_ms = max(120.0, min(4800.0, float(duration_ms) * self.rng.uniform(0.88, 1.15)))
        self.stop_fidget()
        with self.lock:
            rect, start = self.window.verify((ix1, iy1))
            _, end = self.window.verify((ix2, iy2))
            sx1, sy1 = start
            sx2, sy2 = end
            if self._ensure_window_focused():
                self.sleep(0.08)
            scale = rect.height / LOGICAL_HEIGHT if rect is not None else 1.0
            self.glide_to(sx1, sy1, rect=rect, relaxed=True)
            self.sleep(self.motion.dwell('settle', self.urgent) if self.motion and self.glide_seconds > 0 else
                       self.rng.uniform(0.025, 0.055) if self.glide_seconds > 0 else 0.012)
            self.driver.left_down(sx1, sy1)
            last_x, last_y = sx1, sy1
            try:
                if self.motion and self.glide_seconds > 0:
                    duration = float(duration_ms) / 1000.
                    began = self.clock()
                    for mx, my, at in self._waypoints(start, end, duration, minimum=duration,
                            fixed_duration=duration, rect=rect, scale=scale, learned=False):
                        delay = at - (self.clock() - began)
                        if delay > 0:
                            self.sleep(delay)
                        self._move_checked(mx, my, rect)
                        last_x, last_y = mx, my
                    self.sleep(duration / steps)
                    return 'windows-mouse-swipe'
                step_delay = (float(duration_ms) / 1000.0) / steps
                bends: list[float] = []
                if self.glide_seconds > 0 and self.button_jitter:
                    dist = math.hypot(sx2 - sx1, sy2 - sy1)
                    if dist >= CURVE_MIN_DISTANCE * max(0.2, scale):
                        reach = min(CURVE_SIDEWAYS_MAX * max(0.2, scale), dist * CURVE_SIDEWAYS_FRACTION)
                        bends = [self.rng.choice((-1.0, 1.0)) * self.rng.uniform(0.35, 1.0) * reach]
                for i in range(1, steps + 1):
                    frac = ease_in_out(i / steps) if self.glide_seconds > 0 else i / steps
                    if bends:
                        fx, fy = curve_point((sx1, sy1), (sx2, sy2), frac, bends)
                        cur_x, cur_y = int(round(fx)), int(round(fy))
                    else:
                        cur_x = int(round(sx1 + (sx2 - sx1) * frac))
                        cur_y = int(round(sy1 + (sy2 - sy1) * frac))
                    self.driver.move_abs(cur_x, cur_y)
                    last_x, last_y = cur_x, cur_y
                    self.sleep(step_delay)
            finally:
                self.driver.left_up(last_x, last_y)
            return 'windows-mouse-swipe'

    def close(self) -> None:
        self.stop_fidget()
        if self.motion:
            self.motion.close()
        if self.background:
            with self.lock:
                try:
                    self.driver.release_if_held()
                except Exception:
                    pass
                closer = getattr(self.driver, 'close', None)
                if callable(closer):
                    try:
                        closer()
                    except Exception:
                        pass


@contextmanager
def input_priority(mouse, urgent):
    """Scope fast reaction timing to this play; test doubles and ADB are unchanged."""
    if isinstance(mouse, MouseController):
        with mouse.priority(urgent):
            yield
    else:
        yield


class MouseTouchStream:
    """Continuous Windows mouse drag stream matching TouchStream/2 safety semantics.

    One left-button hold per gesture. Explicit cancel, watchdog timeout (750 ms),
    and close() all move the pointer back into the original calibrated hand slot
    before releasing the button so the game never drops an abandoned preview.
    """

    WATCHDOG_SECONDS = 0.75
    WATCHDOG_POLL_SECONDS = 0.05

    def __init__(self, mouse: MouseController, watchdog: bool = True, clock=time.perf_counter, sleep=time.sleep):
        self.mouse = mouse
        self.driver = mouse.driver
        self.window = mouse.window
        self.clock = clock
        self.sleep = sleep
        self.lock = threading.Lock()
        self.active = False
        self.closed = False
        self.hand_point: tuple[int, int] | None = None
        # Tile centre -> the spot inside that tile chosen for this gesture, so the preview and the
        # release land on the same pixel instead of the held card wobbling between spots.
        self._tile_points: dict[tuple[int, int], tuple[int, int]] = {}
        self.current_logical: tuple[int, int] | None = None
        self.current_screen: tuple[int, int] | None = None
        self.heartbeat = 0.0
        self._watchdog_cancelled = False
        self._stop_watchdog = threading.Event()
        self._watchdog_thread = None
        if watchdog:
            self._watchdog_thread = threading.Thread(
                target=self._watch, daemon=True, name='mouse-touch-watchdog'
            )
            self._watchdog_thread.start()

    def _watch(self):
        while not self._stop_watchdog.wait(self.WATCHDOG_POLL_SECONDS):
            with self.lock:
                if self.closed:
                    return
                if self.active and (self.clock() - self.heartbeat) > self.WATCHDOG_SECONDS:
                    self._cancel_locked(from_watchdog=True)

    def _move_interpolated_locked(
        self, target_logical: tuple[int, int], steps: int = 4, smooth: bool = False,
        landing=None, cancel=False, ipc_release=False,
    ) -> tuple[int, int]:
        rect, target_screen = self.window.verify(target_logical)
        tx, ty = target_screen
        if self.current_screen is None:
            self.driver.move_abs(tx, ty)
        else:
            sx, sy = self.current_screen
            ipc = isinstance(self.driver, MuMuIpcDriver)
            if ipc and (sx, sy) == (tx, ty):
                pass  # A stationary contact needs no repeated IPC touch event.
            elif ipc and ipc_release and self.mouse.glide_seconds > 0:
                def move(mx, my):
                    self.driver.move_abs(mx, my)
                    self.current_screen = (mx, my)
                    self.heartbeat = self.clock()
                self.mouse._ipc_drag((sx, sy), (tx, ty), move)
                if self.window.verify(target_logical)[1] != target_screen:
                    raise ValueError('Game viewport changed during card drag')
            elif smooth and self.mouse.glide_seconds > 0:
                # A held card travels smoothly along a gently curved arc at human drag speed
                # while refreshing the heartbeat so the 750 ms watchdog stays calm.
                scale = rect.height / LOGICAL_HEIGHT if rect is not None else 1.0
                speed = self.mouse.rng.uniform(*DRAG_SPEED_RANGE) * max(0.2, scale)
                legacy_cap = min(DRAG_MAX_SECONDS, max(DRAG_MIN_SECONDS, self.mouse.glide_seconds))
                combat_move = self.mouse.motion is not None and not cancel
                cap = legacy_cap
                if self.mouse.motion:
                    cap = .090 if cancel else legacy_cap
                minimum = .035 if cancel else DRAG_MIN_SECONDS
                # A held preview may become real combat input. Preserve the
                # previous release's complete duration, including short moves
                # and custom glide settings, rather than sampling a longer cap.
                fixed_duration = None
                if combat_move:
                    fixed_duration = min(cap, max(minimum, math.hypot(tx-sx, ty-sy)/speed))
                began = self.clock()
                for mx, my, at in self.mouse._waypoints(
                    (sx, sy), (tx, ty), cap, speed=speed, scale=scale, minimum=minimum,
                    rect=rect, landing=landing, learned=not cancel, fixed_duration=fixed_duration,
                ):
                    if self.mouse.motion is None:
                        # Keep the classic/Cursor-free stream's original order.
                        self.driver.move_abs(mx, my)
                        self.current_screen = (mx, my)
                        self.heartbeat = self.clock()
                    wait = at - (self.clock() - began)
                    if wait > 0:
                        self.sleep(wait)
                    if self.mouse.motion is not None:
                        self.mouse._move_checked(mx, my, rect)
                        self.current_screen = (mx, my)
                        self.heartbeat = self.clock()
            else:
                delay = 0.005
                for i in range(1, max(1, steps) + 1):
                    frac = i / max(1, steps)
                    mx = int(round(sx + (tx - sx) * frac))
                    my = int(round(sy + (ty - sy) * frac))
                    self.driver.move_abs(mx, my)
                    self.current_screen = (mx, my)
                    if i < steps:
                        self.sleep(delay)
        self.current_logical = target_logical
        self.current_screen = (tx, ty)
        return tx, ty

    def _release_where_held(self) -> None:
        """Release at the last held point. Cursor-free: the recorded client point, so a moved MuMu cannot shift it."""
        if getattr(self.mouse, 'background', False):
            self.driver.release_if_held()
        elif self.current_screen is not None:
            self.driver.left_up(*self.current_screen)

    def _tile_spot(self, point: tuple[int, int]) -> tuple[int, int]:
        spot = self._tile_points.get(point)
        if spot is None:
            spot = self.mouse.tile_press_point(*point)
            self._tile_points[point] = spot
        return spot

    def _cancel_locked(self, from_watchdog: bool = False) -> None:
        if not self.active:
            return
        hand = self.hand_point
        released = False
        try:
            with self.mouse.lock:
                if hand is not None:
                    try:
                        # Return to the original calibrated hand slot FIRST before releasing.
                        # Cursor-free: one move straight there and release, the fewest messages under a user's pointer.
                        quick = getattr(self.mouse, 'background', False)
                        animated = self.mouse.motion is not None and not from_watchdog and not self.mouse.urgent
                        hx, hy = self._move_interpolated_locked(hand,
                            steps=1 if quick or from_watchdog else 2, smooth=animated, cancel=animated)
                        if not quick:
                            self.sleep(0.008)
                        self.driver.left_up(hx, hy)
                        released = True
                    except Exception:
                        # If the window moved/disappeared during cancel, still release
                        # the left button at the last known coordinate so the OS
                        # mouse button never stays stuck down.
                        try:
                            self._release_where_held()
                            released = True
                        except Exception:
                            pass
                if not released:
                    try:
                        self._release_where_held()
                    except Exception:
                        pass
        finally:
            self.active = False
            self.mouse.held = False
            self.hand_point = None
            self._tile_points = {}
            self.current_logical = None
            self.current_screen = None
            if from_watchdog:
                self._watchdog_cancelled = True

    def motion(self, kind: str, point) -> str:
        if kind not in ('DOWN', 'MOVE', 'UP', 'CANCEL', 'PING', 'STATUS'):
            raise ValueError('Unknown touch operation')
        if not isinstance(point, (tuple, list)) or len(point) != 2:
            raise ValueError('Invalid touch coordinate')
        x, y = point
        if any(type(v) is not int for v in (x, y)) or not (0 <= x < LOGICAL_WIDTH and 0 <= y < LOGICAL_HEIGHT):
            raise ValueError('Invalid touch coordinate')

        with self.lock:
            if self.closed:
                raise ValueError('Continuous mouse touch stream closed')
            if self._watchdog_cancelled:
                self._watchdog_cancelled = False
                if kind == 'CANCEL':
                    return 'windows-mouse-drag'
                raise TouchCancelled('Held card was cancelled by the mouse touch watchdog')
            if kind == 'STATUS':
                self.window.verify()
                return 'windows-mouse-drag'
            if kind == 'CANCEL':
                self._cancel_locked(from_watchdog=False)
                return 'windows-mouse-drag'
            if kind == 'DOWN':
                self.mouse.stop_fidget()
                if self.active:
                    raise ValueError('A touch is already held')
                if y != HAND_Y or x not in HAND_X:
                    raise ValueError('Card touch must start in a calibrated hand slot')
                with self.mouse.lock:
                    # Press somewhere inside the card, not always its exact centre. Cancel returns here.
                    x, y = self.mouse.card_press_point(x, y)
                    rect, (sx, sy) = self.window.verify((x, y))
                    if self.mouse._ensure_window_focused():
                        self.sleep(0.08)
                    self.mouse.glide_to(sx, sy, rect=rect, relaxed=False)
                    self.sleep(self.mouse.motion.dwell('grab', self.mouse.urgent) if self.mouse.motion and self.mouse.glide_seconds > 0 else
                               self.mouse.rng.uniform(0.020, 0.042) if self.mouse.glide_seconds > 0 else 0.008)
                    self.driver.left_down(sx, sy)
                    self.active = True
                    self.mouse.held = True
                    self.mouse._anchor = (x, y)
                    self.hand_point = (x, y)
                    self._tile_points = {}
                    self.current_logical = (x, y)
                    self.current_screen = (sx, sy)
                    self.heartbeat = self.clock()
                return 'windows-mouse-drag'
            if not self.active:
                raise ValueError('No held touch')
            if kind == 'PING':
                self.heartbeat = self.clock()
                return 'windows-mouse-drag'
            if kind == 'MOVE':
                with self.mouse.lock:
                    rect, _ = self.window.verify((x,y))
                    landing = self.mouse._landing_box((x,y), rect) if self.mouse.motion else None
                    in_hand = abs(y - HAND_Y) <= CARD_JITTER_Y
                    self._move_interpolated_locked(self._tile_spot((x, y)), steps=2 if in_hand else 4, smooth=not in_hand, landing=landing)
                    self.heartbeat = self.clock()
                return 'windows-mouse-drag'
            # kind == 'UP'
            with self.mouse.lock:
                try:
                    try:
                        # Cursor-free IPC follows the same paced path as a direct drag. Other transports use three steps.
                        tx, ty = self._move_interpolated_locked(self._tile_spot((x, y)), steps=3, ipc_release=True)
                    except Exception:
                        with suppress(Exception):
                            self._move_interpolated_locked(self.hand_point, steps=1)
                        with suppress(Exception):
                            self._release_where_held()
                        raise
                    release = (tx,ty)
                    try:
                        if self.mouse.motion:
                            with suppress(Exception):
                                rect, _ = self.window.verify((x,y))
                                landing = self.mouse._landing_box((x,y), rect)
                                release = self.mouse._release_point(release, landing)
                        self.sleep(self.mouse.rng.uniform(0.014, 0.020) if self.mouse.glide_seconds > 0 else 0.016)
                    finally:
                        self.driver.left_up(*release)
                finally:
                    self.active = False
                    self.mouse.held = False
                    self.hand_point = None
                    self._tile_points = {}
                    self.current_logical = None
                    self.current_screen = None
            return 'windows-mouse-drag'

    def cancel(self):
        with self.lock:
            if self.active or self._watchdog_cancelled:
                self._watchdog_cancelled = False
                self._cancel_locked(from_watchdog=False)
                return 'windows-mouse-drag'
        return None

    def poll_cancelled(self) -> bool:
        with self.lock:
            if self._watchdog_cancelled:
                self._watchdog_cancelled = False
                return True
            return False

    def close(self) -> None:
        self._stop_watchdog.set()
        with self.lock:
            if self.closed:
                return
            try:
                self._cancel_locked(from_watchdog=False)
            finally:
                self.closed = True
        if self._watchdog_thread is not None and self._watchdog_thread.is_alive():
            self._watchdog_thread.join(timeout=0.5)


def main():
    parser = argparse.ArgumentParser(description='Read-only MuMu Windows mouse viewport check (sends no clicks).')
    parser.add_argument('--check', action='store_true', default=True, help='Verify MuMu window geometry and hit-testing')
    parser.parse_args()
    from .device import Device
    device = Device()
    mouse = MouseController(device)
    info = mouse.verify_ready()
    rect = WindowRect(**info['rect'])
    info['mapped_hand_slots'] = [list(rect.map_logical(hx, HAND_Y)) for hx in HAND_X]
    info['mapped_arena_center'] = list(rect.map_logical(540, 960))
    print(json.dumps(info, indent=2))


if __name__ == '__main__':
    main()
