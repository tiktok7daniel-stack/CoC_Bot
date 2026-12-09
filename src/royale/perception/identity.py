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

Team is a second sign, for a unit that never disappeared. Recorded match (2026-12-03, f8497-f8573): our Ice Golem
died on the spot where the opponent's Mega Knight landed a moment later; the tracker gave the Mega Knight the Ice
Golem's identity, so the play was recorded as an opponent "ice-golem". A track seen on the other side in the looks
just before an opponent clock, now standing on that clock on the clock's side, is another unit.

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
OTHER_SIDE_S = 2.0      # looks on the other side this long before the clock count as the team sign
OTHER_SIDE_LOOKS = 2    # and at least this many of them (one flickering look is not enough)


def _centre(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class SpawnIdentity:
    def __init__(self):
        self.clocks = []          # [first_seen, x, y, enemy, claimed, [looks ours, looks theirs]]
        self.born = {}            # tracker id -> first time seen
        self.visible = {}         # tracker id -> last time seen (not coasted)
        self.alias = {}           # tracker id -> identity given from the split on
        self.sides = {}           # tracker id -> [(time, enemy)] of its recent looks
        self.next_id = FIRST_ID

    def born_at(self, identity):
        """When this identity (a tracker id, or one given by a split) was first seen, on either side."""
        return self.born.get(identity)

    def _other_side(self, track, clock):
        looks = [t for t, enemy in self.sides.get(track, ()) if enemy != clock[3]
                 and clock[0] - OTHER_SIDE_S <= t < clock[0]]
        return len(looks) >= OTHER_SIDE_LOOKS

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
        # A clock's side is voted over its looks: one look of our blue clock read as red (recorded match f13762, next
        # to the opponent's red level badges) must not make it the opponent's.
        for enemy, box in clocks:
            x, y = _centre(box)
            seen = next((c for c in self.clocks if abs(c[1] - x) <= MATCH_PX and abs(c[2] - y) <= MATCH_PX), None)
            if seen is None:
                seen = [elapsed, x, y, enemy, False, [0, 0]]
                self.clocks.append(seen)
            seen[5][bool(enemy)] += 1
            seen[3] = seen[5][1] > seen[5][0]

        live = [unit for unit in units if unit.track_id >= 0 and not unit.coasted]
        splits = []
        for clock in self.clocks:
            if clock[4] or not clock[3]:
                continue
            standing = [unit for unit in live if unit.enemy == clock[3] and self._on_clock(unit, clock, scale)]
            if any(self.born.get(unit.track_id, elapsed) > clock[0] - OLDER_S for unit in standing):
                clock[4] = True   # a newborn already stands on it: the clock is accounted for
                continue
            # A unit present on the clock's first frame was already there when the card landed.
            stale = [unit for unit in standing if unit.track_id not in self.alias and clock[0] < elapsed
                     and (self.visible.get(unit.track_id, elapsed) < clock[0]
                          or self._other_side(unit.track_id, clock))]
            if len(stale) != 1:
                continue
            track = stale[0].track_id
            self.alias[track] = self.next_id
            self.next_id += 1
            clock[4] = True
            self.born[self.alias[track]] = elapsed
            splits.append((track, self.alias[track]))

        for unit in live:
            self.born.setdefault(unit.track_id, elapsed)
            self.visible[unit.track_id] = elapsed
            looks = self.sides.setdefault(unit.track_id, [])
            looks.append((elapsed, unit.enemy))
            del looks[:-12]
        return [replace(unit, track_id=self.alias[unit.track_id]) if unit.track_id in self.alias else unit
                for unit in units], splits
