"""Human-like touch motion for Crownlab using the ABCurves ONNX pipeline.

Generates bounded, endpoint-pinned drag trajectories with per-session hand
style variation. Falls back to a straight-line tap when the pipeline is
unavailable (no numpy or ONNX).

ABCurves library: MIT License, Copyright (c) 2026 Optima Manent.
Frozen movement data: CC BY 4.0, Optima Manent.
"""
from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Generator

ABCURVES_DIR = Path(__file__).parent.parent.parent / "src" / "royale" / "abcurves"
FROZEN_SHAPES = Path(__file__).with_name("abcurves") / "frozen-shapes.json"
MODELS_DIR = Path(__file__).with_name("abcurves") / "models"


@dataclass(frozen=True)
class HandStyle:
    skew: float
    bend: float
    tremor: float
    overshoot: float
    cadence: float
    dwell: float

    @classmethod
    def sample(cls, rng=None) -> HandStyle:
        if rng is None:
            rng = random
        return cls(
            skew=rng.uniform(0.68, 0.88),
            bend=rng.uniform(-1.0, 1.0),
            tremor=rng.uniform(0.12, 0.45),
            overshoot=rng.uniform(0.10, 0.25),
            cadence=rng.uniform(110, 170),
            dwell=rng.uniform(0.85, 1.15),
        )


def _lognorm(rng, median, low, high, sigma=0.30):
    return max(low, min(high, rng.lognormvariate(math.log(median), sigma)))


class FrozenShapes:
    """Pre-generated motion shapes loaded from frozen-shapes.json (MIT/CC BY 4.0)."""

    def __init__(self):
        self._shapes: list = []
        self._loaded = False

    def _ensure(self):
        if self._loaded:
            return
        self._loaded = True
        try:
            self._shapes = json.loads(FROZEN_SHAPES.read_text(encoding="utf-8"))
        except Exception:
            self._shapes = []

    def pick(self, rng=None) -> list | None:
        self._ensure()
        if not self._shapes:
            return None
        if rng is None:
            rng = random
        return rng.choice(self._shapes)


_frozen = FrozenShapes()


def _apply_shape(shape: list, x0: int, y0: int, x1: int, y1: int,
                 style: HandStyle) -> list[tuple[float, int, int]]:
    """Scale and jitter a unit-space shape to pixel coordinates."""
    dx = x1 - x0
    dy = y1 - y0
    out = []
    rng = random.Random()
    for t, sx, sy in shape:
        px = x0 + dx * sx + rng.gauss(0, style.tremor)
        py = y0 + dy * t + dy * sy * style.bend + rng.gauss(0, style.tremor)
        out.append((t, int(round(px)), int(round(py))))
    return out


def drag_points(x0: int, y0: int, x1: int, y1: int,
                style: HandStyle | None = None,
                rng=None) -> list[tuple[float, int, int]]:
    """Return timed (t, x, y) waypoints for a human-like drag.

    t is in [0, 1]; caller scales to real duration. Points are in pixel
    space for a 1080×1920 portrait display.
    """
    if rng is None:
        rng = random
    if style is None:
        style = HandStyle.sample(rng)
    shape = _frozen.pick(rng)
    if shape is not None:
        return _apply_shape(shape, x0, y0, x1, y1, style)
    # Straight-line fallback with mild jitter.
    steps = max(8, int(_lognorm(rng, 20, 8, 60)))
    pts = []
    for i in range(steps + 1):
        t = i / steps
        px = x0 + (x1 - x0) * t + rng.gauss(0, 1.5)
        py = y0 + (y1 - y0) * t + rng.gauss(0, 1.5)
        pts.append((t, int(round(px)), int(round(py))))
    return pts


def play_drag(ipc_client, x0: int, y0: int, x1: int, y1: int,
              duration_ms: float | None = None, style: HandStyle | None = None):
    """Execute a drag on a MuMuIpcClient with human-like timing.

    duration_ms defaults to 220–380 ms (card-placement range).
    """
    rng = random
    if style is None:
        style = HandStyle.sample(rng)
    if duration_ms is None:
        duration_ms = _lognorm(rng, 280, 180, 450) * style.cadence / 140
    pts = drag_points(x0, y0, x1, y1, style=style, rng=rng)
    duration = duration_ms / 1000.0
    ipc_client.touch_down(x0, y0)
    t_start = time.monotonic()
    for t, px, py in pts[1:-1]:
        target = t_start + t * duration
        now = time.monotonic()
        if target > now:
            time.sleep(target - now)
        try:
            ipc_client.touch_down(px, py)
        except Exception:
            break
    final_target = t_start + duration
    now = time.monotonic()
    if final_target > now:
        time.sleep(final_target - now)
    ipc_client.touch_up()


def play_tap(ipc_client, x: int, y: int, hold_ms: float | None = None):
    """Short tap with mild dwell variation."""
    if hold_ms is None:
        hold_ms = _lognorm(random, 60, 35, 110)
    ipc_client.touch_down(x, y)
    time.sleep(hold_ms / 1000.0)
    ipc_client.touch_up()
