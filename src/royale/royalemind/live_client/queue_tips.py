"""Taps Clash Royale's matchmaking tips while LarryZero waits for an opponent.

While the "Searching for opponent" screen is up, the game shows a light-blue Tip panel under the red
Cancel button; tapping the panel shows the next tip. A person waiting in the queue taps it now and
then, never at the same spot or the same beat, so this does the same:

- **Screen check first.** A tap is only sent on a fresh frame that shows all three parts of the
  searching screen at once: the orange "Searching for opponent" header, the red Cancel button, and
  the light-blue Tip panel beneath it. The battle, lobby, loading and result screens have none of
  them together, so a tap can never land on a card, a menu or the arena.
- **Never near Cancel.** Points stay inside the panel, at least ``CANCEL_CLEARANCE`` pixels below the
  Cancel button's lowest red row and away from the panel's rounded edges.
- **Every tap different.** Each queue gets its own resting spot for the thumb, each tap scatters
  around it (sometimes anywhere in the panel), and a point closer than ``MIN_SEPARATION`` to any
  earlier tap in the session is drawn again, so no two taps share a spot.
- **Every beat different.** The first tap waits a moment after the screen appears; later ones come
  after uneven pauses (now and then a longer "reading" pause, or a quick second tap to skip a tip),
  with a per-queue cap so a long queue is not tapped endlessly.

Frames are 1080 x 1920 logical pixels (others are scaled to it); taps are in the same logical space.
"""
from __future__ import annotations

import math
import os
import random
from dataclasses import dataclass

import numpy as np

LOGICAL_W, LOGICAL_H = 1080, 1920
PANEL_RGB = (154, 205, 255)       # the Tip panel's fill on every reviewed capture (challenge, 2026-11-29/30)
PANEL_TOLERANCE = 22
PANEL_MIN_ROW_PIXELS = 700        # a full panel row covers ~1000 of the 1080 columns
PANEL_MIN_TEXT_ROW_PIXELS = 280   # a row through a line of tip text keeps ~350+ panel pixels
PANEL_MIN_HEIGHT = 120            # the panel is ~195 rows tall
PANEL_SEARCH_TOP = 1400
CANCEL_MIN_RED = 20000            # the Cancel face holds ~54k strongly red pixels
HEADER_MIN_ORANGE = 18000         # "Searching for opponent" holds ~29k orange pixels; lobbies ~6-9k, profile ~24k
CANCEL_CLEARANCE = 95             # minimum rows between Cancel's lowest red row and a tap
EDGE_MARGIN_X = 70
EDGE_MARGIN_TOP = 40
EDGE_MARGIN_BOTTOM = 32
MIN_SEPARATION = 14               # pixels between any two taps in a session
MIN_CONSECUTIVE_SEPARATION = 28   # preferred spacing between back-to-back taps so each click visibly shifts
HISTORY = 400


def _reserved_points() -> frozenset[tuple[int, int]]:
    """Exact coordinates that MouseController jitters as cards/buttons; skip them so tip taps never shift."""
    try:
        from .mouse_input import BUTTON_JITTER, HAND_X, HAND_Y
        return frozenset(BUTTON_JITTER) | frozenset((x, HAND_Y) for x in HAND_X)
    except Exception:
        return frozenset()


_RESERVED_POINTS: frozenset[tuple[int, int]] | None = None


def _is_reserved(pt: tuple[int, int]) -> bool:
    global _RESERVED_POINTS
    if _RESERVED_POINTS is None:
        _RESERVED_POINTS = _reserved_points()
    return pt in _RESERVED_POINTS


@dataclass(frozen=True)
class TipPanel:
    left: int
    top: int
    right: int
    bottom: int
    cancel_bottom: int

    def zone(self) -> tuple[int, int, int, int] | None:
        """The rectangle taps may use, or None when the panel is too small to tap safely."""
        x0 = self.left + EDGE_MARGIN_X
        x1 = self.right - EDGE_MARGIN_X
        y0 = max(self.top + EDGE_MARGIN_TOP, self.cancel_bottom + CANCEL_CLEARANCE)
        y1 = self.bottom - EDGE_MARGIN_BOTTOM
        if x1 - x0 < 300 or y1 - y0 < 40:
            return None
        return x0, y0, x1, y1


def _logical(rgb) -> np.ndarray:
    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError('Expected an RGB frame')
    a = a[..., :3]
    if a.shape[0] != LOGICAL_H or a.shape[1] != LOGICAL_W:
        from PIL import Image
        a = np.asarray(Image.fromarray(a.astype(np.uint8)).resize((LOGICAL_W, LOGICAL_H), Image.BILINEAR))
    return a


def find_tip_panel(rgb) -> TipPanel | None:
    """The searching screen's Tip panel when the frame shows the whole searching screen, else None."""
    a = _logical(rgb)
    header = a[120:330, 250:1000]
    hr, hg, hb = header[..., 0], header[..., 1], header[..., 2]
    if int(((hr > 225) & (hg > 115) & (hg < 195) & (hb < 70)).sum()) < HEADER_MIN_ORANGE:
        return None
    lower = a[PANEL_SEARCH_TOP:].astype(np.int16)
    pr, pg, pb = lower[..., 0], lower[..., 1], lower[..., 2]
    panel = ((np.abs(pr - PANEL_RGB[0]) <= PANEL_TOLERANCE) & (np.abs(pg - PANEL_RGB[1]) <= PANEL_TOLERANCE)
             & (np.abs(pb - PANEL_RGB[2]) <= PANEL_TOLERANCE))
    rows_fill = panel.sum(axis=1)
    rows = np.where(rows_fill >= PANEL_MIN_TEXT_ROW_PIXELS)[0]
    if len(rows) == 0:
        return None
    # The longest run of consecutive panel rows. A row crossing a line of tip text still keeps the
    # panel's fill on both sides of the words (~350+ of 1080 columns); full rows cover ~1000.
    runs = np.split(rows, np.where(np.diff(rows) > 3)[0] + 1)
    run = max(runs, key=len)
    top, bottom = int(run[0]) + PANEL_SEARCH_TOP, int(run[-1]) + PANEL_SEARCH_TOP
    if bottom - top < PANEL_MIN_HEIGHT:
        return None
    full = run[rows_fill[run] >= PANEL_MIN_ROW_PIXELS]
    if len(full) < 0.4 * len(run):
        return None
    cols = np.where(panel[full].sum(axis=0) >= len(full) * 0.6)[0]
    if len(cols) == 0:
        return None
    left, right = int(cols[0]), int(cols[-1])
    if right - left < 800:
        return None
    above = slice(max(0, top - 330), top)
    band = a[above]
    red = (band[..., 0] > 200) & (band[..., 1] < 115) & (band[..., 2] < 115)
    if int(red.sum()) < CANCEL_MIN_RED:
        return None
    red_rows = np.where(red.sum(axis=1) >= 60)[0]
    if len(red_rows) == 0:
        return None
    cancel_bottom = int(red_rows[-1]) + above.start
    if cancel_bottom >= top:
        return None
    return TipPanel(left, top, right, bottom, cancel_bottom)


def enabled() -> bool:
    return os.environ.get('ROYALMIND_QUEUE_TIPS', '').strip().lower() not in ('0', 'off', 'false', 'no')


class QueueTips:
    """Decides when and where to tap the Tip panel. Holds no device; the caller sends the tap."""

    def __init__(self, rng: random.Random | None = None):
        self.rng = rng if rng is not None else random.Random(random.SystemRandom().getrandbits(64))
        self.history: list[tuple[int, int]] = []
        self.last_point: tuple[int, int] | None = None
        self.taps = 0
        self.begin_queue()

    def begin_queue(self) -> None:
        """A new queue: a new resting spot, pace, and tap budget, with no tap scheduled yet."""
        self.seen_at: float | None = None
        self.next_at: float | None = None
        self.last_panel: TipPanel | None = None
        self.queue_taps = 0
        self.queue_cap = self.rng.choice((3, 4, 4, 5, 5, 6, 7))
        self.pace = self.rng.uniform(0.80, 1.25)
        self.rest = (self.rng.uniform(0.22, 0.78), self.rng.uniform(0.25, 0.80))   # fractions of the zone
        self.spread = (self.rng.uniform(0.07, 0.16), self.rng.uniform(0.12, 0.28))

    def _first_delay(self) -> float:
        return min(5.0, max(0.7, self.rng.lognormvariate(math.log(1.9), 0.45) * self.pace))

    def _next_delay(self) -> float:
        roll = self.rng.random()
        if roll < 0.12:
            return self.rng.uniform(0.32, 0.85)            # a quick second tap to skip a tip
        if roll < 0.27:
            return min(12.5, max(5.5, self.rng.uniform(6.0, 11.5) * self.pace))    # reading a longer tip
        return min(9.5, max(1.3, self.rng.lognormvariate(math.log(3.1), 0.38) * self.pace))

    def due(self, now: float) -> bool:
        """True when the searching screen has been seen and the next tap's moment has come."""
        return (self.seen_at is not None and self.next_at is not None and now >= self.next_at
                and self.queue_taps < self.queue_cap)

    @staticmethod
    def panels_match(a: TipPanel | None, b: TipPanel | None) -> bool:
        return a is not None and b is not None and all(
            abs(u - v) <= 4 for u, v in ((a.top, b.top), (a.bottom, b.bottom), (a.left, b.left), (a.right, b.right)))

    def saw_panel(self, now: float, panel: TipPanel) -> bool:
        """Notes a frame showing the searching screen. True when the panel has settled: it sits where the
        previous frame had it (the panel slides up into place as the screen opens)."""
        if self.seen_at is None:
            self.seen_at = now
            self.next_at = now + self._first_delay()
        previous, self.last_panel = self.last_panel, panel
        return self.panels_match(previous, panel)

    def lost_panel(self) -> None:
        """A frame without the searching screen: the next sighting must settle again before a tap."""
        self.last_panel = None

    def point(self, panel: TipPanel) -> tuple[int, int] | None:
        """A fresh point inside the panel's safe zone, unlike any earlier tap; None if the panel is unsafe."""
        zone = panel.zone()
        if zone is None:
            return None
        x0, y0, x1, y1 = zone
        w, h = x1 - x0, y1 - y0
        for attempt in range(60):
            if self.rng.random() < 0.72:
                fx = self.rng.gauss(self.rest[0], self.spread[0])
                fy = self.rng.gauss(self.rest[1], self.spread[1])
            else:
                fx = self.rng.betavariate(1.6, 1.6)
                fy = self.rng.betavariate(1.4, 1.4)
            x = int(round(x0 + min(1.0, max(0.0, fx)) * w))
            y = int(round(y0 + min(1.0, max(0.0, fy)) * h))
            if _is_reserved((x, y)):
                continue
            if attempt < 35 and self.last_point is not None:
                lx, ly = self.last_point
                if (x - lx) ** 2 + (y - ly) ** 2 < MIN_CONSECUTIVE_SEPARATION ** 2:
                    continue
            if all((x - px) ** 2 + (y - py) ** 2 >= MIN_SEPARATION ** 2 for px, py in self.history):
                return x, y
        return None

    def tapped(self, point: tuple[int, int], now: float) -> None:
        self.history.append(point)
        del self.history[:-HISTORY]
        self.last_point = point
        self.taps += 1
        self.queue_taps += 1
        # Drift the resting spot a little after each tap, as a thumb does.
        self.rest = (min(0.92, max(0.08, self.rest[0] + self.rng.gauss(0, 0.05))),
                     min(0.92, max(0.08, self.rest[1] + self.rng.gauss(0, 0.07))))
        self.next_at = now + self._next_delay()

    def skipped(self, now: float) -> None:
        """No safe point or the tap was refused: try again after a short, uneven pause."""
        self.next_at = now + self.rng.uniform(0.6, 1.6)
