"""6.9.97: what CR-Bot is given when something on the screen is not read, by CR-Bot's own live rules.

Until 6.9.96 one unread field rejected the whole look: in a real battle (2026-12-07) 191 of 205 looks, and the policy's
memory was cleared before 12 of its 13 next answers. CR-Bot's authors do not run it so (third_party/cr-bot):
  - app/match_session.py: a match starts at the first visible clock, not only at 3:00, and every look after it is used
  - physical_lab/policy_bridge.py: a hand slot that is not read is given as no card, and nothing can be played from it
  - features/global_features.py: a next card that is not read is given as no card
  - trackers/tower_hp_filter.py: a tower whose HP is not read keeps its last HP
  - vision/units.py: a unit with no health bar is given as unhurt (the game draws the bar from the first damage on)
  - rl/shadow.py: the memory is kept through looks that were not used; it is cleared between matches
Each use is written in the look's row (farmer_unread), so a log says what was read and what was not.
"""

MEMORY_GAP_S = 5.0          # the policy's memory outlives looks that were not used for this long
ELIXIR_PER_S = 1.1          # the fastest the game ever fills (triple elixir, 1 per 0.93 s)
ELIXIR_SLACK = 1.4          # the meter is often read at whole elixirs only


class ElixirGuard:
    """Elixir rises no faster than the game fills it. A reading that does (the meter read as 10 right after a play) is
    believed only when the next look reads it too."""

    def __init__(self):
        self.last = self.doubt = None          # (value, elapsed)

    def accept(self, value, elapsed):
        if self._follows(self.last, value, elapsed) or (
                self.doubt is not None and abs(value - self.doubt[0]) <= 1 and 0 < elapsed - self.doubt[1] <= 1):
            self.last, self.doubt = (value, elapsed), None
            return True
        self.doubt = value, elapsed
        return False

    @staticmethod
    def _follows(last, value, elapsed):
        return last is None or value - last[0] <= ELIXIR_PER_S * max(0.0, elapsed - last[1]) + ELIXIR_SLACK


class LastSeen:
    """The last HP seen of each tower and each tracked unit."""

    def __init__(self):
        self.towers, self.units = [None] * 6, {}

    def fill_towers(self, hp):
        """-> (hp with the unread ones as last seen, the indexes so filled)"""
        filled = [i for i, value in enumerate(hp) if value is None and self.towers[i] is not None]
        self.towers = [old if value is None else value for value, old in zip(hp, self.towers)]
        return [self.towers[i] if i in filled else value for i, value in enumerate(hp)], filled

    def fill_units(self, units, hp):
        """units: (track, name, enemy) -> (hp with the last seen added, {track: where its HP came from})"""
        out, source, seen = dict(hp), {}, {}
        for track, name, enemy in units:
            key, who = str(track), (name, enemy)
            if key in hp:
                seen[key] = who, hp[key]
            elif key in self.units and self.units[key][0] == who:
                seen[key] = self.units[key]
                out[key], source[key] = seen[key][1], "last_seen"
            else:
                source[key] = "no_bar_unhurt"
        self.units = seen
        return out, source


def known_unit(name, cards, aliases):
    """The name CR-Bot has for a detected unit (an evolved troop is its base troop to it), or None."""
    for candidate in (name, name.removesuffix("-evolution").removesuffix("-ev1")):
        if aliases.get(candidate, candidate) in cards:
            return candidate
    return None
