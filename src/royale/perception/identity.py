"""Births on a deploy clock keep their own identity.

A deploy clock marks where a card has just been played. When the tracker loses a unit and later hands that
lost identity to the unit standing on a fresh clock, everything voted on the old unit (its name, its team, the fact
that its card was already counted) leaks onto the newborn. Seen in a recorded match: a firecracker lost for half a
second gave its identity to a Mega Knight landing beside it; the Mega Knight was then called "firecracker" for 42
frames and its play never reached the opponent's history.

`SpawnIdentity` gives such a unit a fresh identity from this frame on. It only acts when every sign agrees: the
clock is fresh, it sits under the unit (the same geometry the card tracker uses to claim clocks), the identity was
born well before the clock and was not visible while the clock appeared, and no younger unit stands on that clock.
It knows no deck and no card names.

Only opponent clocks count. Our own troops appear during the card-name banner, before their clock is found, so on
our side "born before the clock" does not mean "another unit" (six of six such splits in the recorded match were the
same troop). The opponent's troop appears together with its clock, and the opponent history is what a swap corrupts.
"""
from __future__ import annotations

from dataclasses import replace

CLOCK_S = 1.5           # a clock counts as fresh this long after it first appeared
OLDER_S = 0.5           # the identity was born at least this long before the clock
MATCH_PX = 30           # a clock seen again within this distance is the same clock
REFERENCE_WIDTH = 1080  # the claim geometry below is in a 1080-wide frame, as in the card tracker
HORIZONTAL_PX = 90
BELOW_PX = (10, 140)
FIRST_ID = 1_000_000


def _centre(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class SpawnIdentity:
    def __init__(self):
        self.clocks = []          # [first_seen, x, y, enemy, claimed]
        self.born = {}            # tracker id -> first time seen
        self.visible = {}         # tracker id -> last time seen (not coasted)
        self.alias = {}           # tracker id -> identity given from the split on
        self.next_id = FIRST_ID

    def _on_clock(self, unit, clock, scale):
        x, y = _centre(unit.box)
        gap_x = abs(clock[1] - x) * scale
        below = (clock[2] - y) * scale
        return gap_x <= HORIZONTAL_PX and BELOW_PX[0] <= below <= BELOW_PX[1]

    def update(self, elapsed, units, clocks, width):
        """units: tracker units (track_id, enemy, box, coasted); clocks: [(enemy, box)] seen on this frame.
        Returns the units with split identities renamed, and the splits made now as [(tracker id, new id)]."""
        scale = REFERENCE_WIDTH / width
        self.clocks = [clock for clock in self.clocks if elapsed - clock[0] <= CLOCK_S]
        for enemy, box in clocks:
            if not enemy:
                continue
            x, y = _centre(box)
            if not any(c[3] == enemy and abs(c[1] - x) <= MATCH_PX and abs(c[2] - y) <= MATCH_PX
                       for c in self.clocks):
                self.clocks.append([elapsed, x, y, enemy, False])

        live = [unit for unit in units if unit.track_id >= 0 and not unit.coasted]
        splits = []
        for clock in self.clocks:
            if clock[4]:
                continue
            standing = [unit for unit in live if unit.enemy == clock[3] and self._on_clock(unit, clock, scale)]
            if any(self.born.get(unit.track_id, elapsed) > clock[0] - OLDER_S for unit in standing):
                clock[4] = True   # a newborn already stands on it: the clock is accounted for
                continue
            # A unit present on the clock's first frame was already there when the card landed.
            stale = [unit for unit in standing if unit.track_id not in self.alias and clock[0] < elapsed
                     and self.visible.get(unit.track_id, elapsed) < clock[0]]
            if len(stale) != 1:
                continue
            track = stale[0].track_id
            self.alias[track] = self.next_id
            self.next_id += 1
            clock[4] = True
            splits.append((track, self.alias[track]))

        for unit in live:
            self.born.setdefault(unit.track_id, elapsed)
            self.visible[unit.track_id] = elapsed
        return [replace(unit, track_id=self.alias[unit.track_id]) if unit.track_id in self.alias else unit
                for unit in units], splits
