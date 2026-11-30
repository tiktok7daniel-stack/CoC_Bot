"""RESEARCH VARIANT B (Mission 016): the unchanged baseline royale.sim, sub-stepped at <= 0.05 s.
Not used by the bot. Same physics as the baseline; only the step size the caller asks for is capped."""
import math
from royale import sim as _base

SUB = 0.05
U, step, cards_db = _base.U, _base.step, getattr(_base, "cards_db", None)


class Arena(_base.Arena):
    def run_to(self, t, dt=0.4):
        if not (isinstance(dt, (int, float)) and math.isfinite(dt) and dt > 0):
            raise ValueError(f"run_to: dt must be a finite positive number, got {dt!r}")
        if not (isinstance(t, (int, float)) and math.isfinite(t)):
            raise ValueError(f"run_to: t must be finite, got {t!r}")
        _base.Arena.run_to(self, t, dt=min(dt, SUB))
