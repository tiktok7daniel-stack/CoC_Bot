"""The game's 18x32 board in each coordinate space, and CR-Bot's board on 9:16 emulator frames.

Spaces (every name below is used in this sense across the module and its tests):
  frame pixels    x, y in the captured picture (width x height)
  frame fraction  frame pixels / (width, height)
  viewport        the game's own rectangle inside the frame (royale.screen_geometry; the whole frame on LDPlayer/MuMu)
  board           (col, row) floats of the game's 18x32 tile grid; col 0 at the left, row 0 at the TOP (their side),
                  integer parts are the cell, +0.5 its centre. CR-Bot's cells (col, row) use this convention.
  farmer tile     Clash Farmer's own (tx, ty) with ty counted from OUR side (royale.eyes.tile_xy): ty = 31 - row.

Why CR-Bot needs this layer (2026-12-07, branch local/advanced-battle-intelligence):
  clashai.neural reads every unit's place and turns every chosen cell into a tap through clashai.tiles.PHONE, the grid
  measured on the user's 20:9 REDMAGIC phone. On a 9:16 emulator frame that grid is ~0.65 columns off at the lanes and
  25% short vertically (princess tower to princess tower 23.75 of its rows instead of the game's 19), measured on 5865
  frames of tower detections in 8 recorded LDPlayer sessions, while royale.screen_geometry's 9:16 profile fits them to
  0.03 columns and 19.13 rows. All 426 recorded 9:16 CR-Bot plays were sent to another cell than the one chosen.
  CrBotBoard puts a 9:16 frame's units where PHONE expects them (so the policy sees the board it was given on the
  phone) and its cells back on the 9:16 board; on any other screen it changes nothing.
"""
from dataclasses import replace

from royale.screen_geometry import Geometry

COLS, ROWS = 18, 32


class Board:
    """The board of one frame shape from its measured layout profile; None-safe: `supported` is False without one."""

    def __init__(self, width, height, viewport=None):
        self.geometry = Geometry(width, height, viewport)
        self.width, self.height = width, height

    @property
    def supported(self):
        return self.geometry.supported

    @property
    def profile(self):
        return self.geometry.profile.name if self.supported else None

    def _grid(self):
        x0, y0, x1, y1 = self.geometry.arena()          # frame fractions of the whole tile grid
        return x0, y0, (x1 - x0) / COLS, (y1 - y0) / ROWS

    def to_board(self, fx, fy):
        """frame fraction -> board (col, row) floats (not clamped: outside the grid gives <0 or >=18/32)."""
        x0, y0, tw, th = self._grid()
        return (fx - x0) / tw, (fy - y0) / th

    def to_frame(self, col, row):
        """board (col, row) floats -> frame fraction."""
        x0, y0, tw, th = self._grid()
        return x0 + col * tw, y0 + row * th

    def cell_centre(self, col, row):
        if not (type(col) is int and type(row) is int and 0 <= col < COLS and 0 <= row < ROWS):
            raise ValueError(f"cell outside the 18x32 board: {col}, {row}")
        return self.to_frame(col + 0.5, row + 0.5)

    def cell_of(self, fx, fy):
        """frame fraction -> the (col, row) cell it lies in, or None outside the board."""
        col, row = self.to_board(fx, fy)
        if 0 <= col < COLS and 0 <= row < ROWS:
            return int(col), int(row)
        return None


def farmer_tile(col, row):
    """board cell -> royale.eyes tile (ty from our side)."""
    return col, ROWS - 1 - row


class CrBotBoard:
    """CR-Bot's PHONE grid made right for the frame in hand. `active` only on the 9:16 profile: there the measured board
    replaces PHONE; on 20:9 (the phone PHONE was measured on) and unknown screens every method is the identity."""

    def __init__(self, width, height, phone=None):
        if phone is None:
            from clashai.tiles import PHONE as phone
        self.phone = phone
        self.board = Board(width, height)
        self.width, self.height = width, height
        self.active = self.board.profile == "9:16"

    def policy_fraction(self, fx, fy):
        """A frame fraction as CR-Bot's PHONE grid must see it to find the cell the game shows there."""
        if not self.active:
            return fx, fy
        col, row = self.board.to_board(fx, fy)
        return self.phone.x0 + col * self.phone.tw, self.phone.y0 + row * self.phone.th

    def policy_box(self, box):
        """frame-pixel box -> frame-pixel box in PHONE's layout (each axis is affine, so centre and feet map exactly)."""
        if not self.active:
            return tuple(box)
        x1, y1, x2, y2 = box
        (ax, ay), (bx, by) = (self.policy_fraction(x1 / self.width, y1 / self.height),
                              self.policy_fraction(x2 / self.width, y2 / self.height))
        return ax * self.width, ay * self.height, bx * self.width, by * self.height

    def policy_units(self, units):
        """Units (dataclasses with .box in frame pixels) laid out for CR-Bot's observation; others are untouched."""
        if not self.active:
            return list(units)
        return [replace(unit, box=self.policy_box(unit.box)) for unit in units]

    def cell_point(self, col, row):
        """CR-Bot's chosen cell -> the frame fraction to tap (its centre on this frame's own board)."""
        if not self.active:
            return self.phone.center(col, row)
        return self.board.cell_centre(col, row)


class PhoneLayout:
    """The opponent-card tracker's picture: clashai.neural_telemetry stretches every frame to 1080x2400 and finds the
    arena there with PHONE (`_tracker_arena`), for its boxes AND for the frame pixels it crops (impact and projectile
    checks). On a 9:16 source this redraws the stretched frame so the board lies where PHONE expects it, and moves boxes
    by the same per-axis affine map, so pixels and boxes stay together. Identity (`active` False) on other sources."""

    SIZE = 1080, 2400

    def __init__(self, source_width, source_height, phone=None):
        crbot = CrBotBoard(source_width, source_height, phone)
        self.active = crbot.active
        self.ax = self.bx = self.ay = self.by = None
        if self.active:
            x0, y0, tw, th = crbot.board._grid()          # fractions: identical in the source and the stretched frame
            p = crbot.phone
            w, h = self.SIZE
            self.ax, self.ay = p.tw / tw, p.th / th
            self.bx, self.by = w * (p.x0 - x0 * self.ax), h * (p.y0 - y0 * self.ay)

    def x(self, value):
        return self.ax * value + self.bx if self.active else value

    def y(self, value):
        return self.ay * value + self.by if self.active else value

    def frame(self, stretched):
        """A 1080x2400 stretched frame -> the same picture in PHONE's layout (outside the source: black)."""
        if not self.active:
            return stretched
        import cv2
        import numpy as np

        inverse = np.float32([[1 / self.ax, 0, -self.bx / self.ax], [0, 1 / self.ay, -self.by / self.ay]])
        return cv2.warpAffine(stretched, inverse, self.SIZE, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)

    def box(self, box):
        """A tracker box dict (x1, y1, x2, y2, center_x, center_y in stretched pixels) -> a moved copy."""
        if not self.active:
            return box
        moved = dict(box, x1=self.x(box["x1"]), x2=self.x(box["x2"]), y1=self.y(box["y1"]), y2=self.y(box["y2"]))
        moved.update(center_x=(moved["x1"] + moved["x2"]) / 2, center_y=(moved["y1"] + moved["y2"]) / 2)
        return moved

    def detection(self, detection):
        """A cr_bot Detection (same fields as `box`) -> a moved copy."""
        if not self.active or detection is None:
            return detection
        x1, x2, y1, y2 = self.x(detection.x1), self.x(detection.x2), self.y(detection.y1), self.y(detection.y2)
        return replace(detection, x1=x1, x2=x2, y1=y1, y2=y2, center_x=(x1 + x2) / 2, center_y=(y1 + y2) / 2)


def phone_layout_tracker(tracker, layout):
    """Install the layout on a CR-Bot EnemyCardTracker (once per tracker). layout() -> the PhoneLayout of the frame being
    read, or None. Every update's frame, troop and bar boxes and clock boxes go through it."""
    if getattr(tracker, "farmer_phone_layout", None) is not None:
        tracker.farmer_phone_layout = layout
        return
    tracker.farmer_phone_layout = layout
    update = tracker.update

    def update_in_layout(time_left_s, matches, clock_boxes=None, now_s=None, *args, frame=None, **options):
        current = tracker.farmer_phone_layout()
        if current is not None and current.active:
            from cr_bot.domain.game_state import Match

            matches = [Match(current.detection(m.troop), current.detection(m.bar)) for m in matches]
            clock_boxes = [current.box(box) for box in clock_boxes or ()]
            frame = current.frame(frame) if frame is not None else None
        return update(time_left_s, matches, clock_boxes, now_s, *args, frame=frame, **options)

    tracker.update = update_in_layout
