"""A deploy clock belongs to a troop that arrived with it, not to one already on the field.

The opponent-card tracker lets a troop claim an opponent deploy clock it stands over. On the clock path it reads from
the current frame it does not ask how long the troop has been on the field (only its remembered-clock path does, with a
0.5 s window). Recorded Hog 2.6 match, f12206: the opponent's Witch, already on the field and hit by our Fireball at
f12130, walked over the clock of a Skeleton Army landing beside it. The Witch took the clock, so the history got a
second Witch play and no Skeleton Army.

`ClockAges` remembers when each opponent clock first appeared and keeps a clock from any troop first seen more than
`OLDER_S` before it. It knows no deck and no card names.

Measured on two recorded matches (2026-12-03, 24 clock-confirmed opponent plays, looks every 0.25 s): all 20 genuine
plays had their troop first seen 0.00 to +1.52 s after the clock's first look; all 4 wrong claims had it seen before
(-0.50 to -0.78 s: an old Witch, our Musketeer, and two Witch skeletons taking a Mega Knight's clock). OLDER_S sits
below one look.
"""
from __future__ import annotations

OLDER_S = 0.2   # a troop first seen this long (under one look) before a clock was there before that card landed
MATCH_PX = 30   # a clock seen again within this distance is the same clock
FORGET_S = 3.0  # a clock not seen for this long is gone


class ClockAges:
    def __init__(self):
        self.clocks = []   # [first_seen, last_seen, x, y]

    def first_seen(self, clock):
        x, y = clock["center_x"], clock["center_y"]
        for first, _, cx, cy in self.clocks:
            if abs(cx - x) <= MATCH_PX and abs(cy - y) <= MATCH_PX:
                return first
        return None

    def remember(self, clock_boxes, now_s):
        if now_s is None:
            return
        self.clocks = [clock for clock in self.clocks if now_s - clock[1] <= FORGET_S]
        for box in clock_boxes:
            if box["confidence"] < 0.5 or box["team"] != "enemy":
                continue
            seen = next((clock for clock in self.clocks if abs(clock[2] - box["center_x"]) <= MATCH_PX
                         and abs(clock[3] - box["center_y"]) <= MATCH_PX), None)
            if seen is None:
                self.clocks.append([now_s, now_s, box["center_x"], box["center_y"]])
            else:
                seen[1:] = [now_s, box["center_x"], box["center_y"]]

    def born(self, memory, born_at=None):
        born = born_at(memory.track_id) if born_at is not None else None
        return born if born is not None else getattr(memory, "first_seen_now_s", None)

    def allows(self, born, x, y):
        first = self.first_seen(dict(center_x=x, center_y=y))
        return born is None or first is None or born >= first - OLDER_S

    def younger(self, memory, clock_boxes, born_at=None):
        """The clocks this troop may claim: those not older than the troop by more than OLDER_S.
        born_at(track id): when the troop was first seen on either side. The card tracker's own memory starts when it
        first sees the troop as the opponent's, which is late for a track that was ours before."""
        born = born_at(memory.track_id) if born_at is not None else None
        if born is None:
            born = getattr(memory, "first_seen_now_s", None)
        if born is None:
            return clock_boxes
        return [box for box in clock_boxes
                if (first := self.first_seen(box)) is None or born >= first - OLDER_S]


def guard_clock_claims(tracker, born_at=None):
    """Install ClockAges on a CR-Bot EnemyCardTracker's clock tracker (once per tracker).
    born_at(track id) -> first time seen on either side (identity.SpawnIdentity.born_at), or None."""
    clocks = tracker.clocks
    if getattr(clocks, "farmer_ages", None) is not None:
        clocks.farmer_ages.born_at = born_at
        return clocks.farmer_ages
    ages = clocks.farmer_ages = ClockAges()
    ages.born_at = born_at
    remember, confirm = clocks.remember, clocks.confirm

    def remember_aged(clock_boxes, now_s):
        ages.remember(clock_boxes, now_s)
        return remember(clock_boxes, now_s)

    def confirm_aged(memory, troop, clock_boxes, now_s=None):
        # Both claim paths: clocks on this frame, and clocks remembered for half a second (the tracker opens that path
        # to troops it first saw as the opponent's within half a second, which a track that was ours before passes).
        allowed = ages.younger(memory, clock_boxes, ages.born_at)
        born = ages.born(memory, ages.born_at)
        remembered = clocks.recent
        clocks.recent = [clock for clock in remembered if ages.allows(born, clock.center_x, clock.center_y)]
        hidden = [clock for clock in remembered if clock not in clocks.recent]
        try:
            claimed = confirm(memory, troop, allowed, now_s=now_s)
        finally:
            clocks.recent = clocks.recent + hidden   # keep clocks added during the claim
        if not claimed and (hidden or len(allowed) < len(clock_boxes)):
            memory.last_clock_reject_reason = "troop on the field before the clock"
        return claimed

    clocks.remember, clocks.confirm = remember_aged, confirm_aged
    return ages
