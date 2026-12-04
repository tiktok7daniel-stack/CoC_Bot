"""Shared evidence envelopes for display and adapter admission.

Missing samples stay missing. A model's private input schema and coordinate
system remain its responsibility.
"""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class BattleEvidence:
    source: str
    frame: int
    phase: str | None = None
    clock_s: int | None = None
    elixir: float | None = None
    hand: tuple = ()
    next_card: str | int | None = None
    towers: tuple = ()
    history: str | None = None

    def summary(self):
        return {
            "source": self.source, "frame": self.frame, "phase": self.phase,
            "clock_s": self.clock_s, "elixir": self.elixir, "hand": self.hand,
            "next_card": self.next_card, "towers": self.towers, "history": self.history,
        }


def screen_evidence(row, source):
    hand = tuple((slot.get("card"), slot.get("ready")) for slot in row.get("slots", ()))
    return BattleEvidence(source, row["frame"], row.get("public_phase"),
                          row.get("public_time_left_s"), row.get("elixir"),
                          hand, row.get("next_card"), tuple(row.get("public_tower_hp") or ()),
                          row.get("public_history_status"))


def firstlight_evidence(raw, actor):
    player = next(player for player in raw["players"] if player["owner"] == actor)
    return BattleEvidence("reviewed_v4", raw["tick"], raw["phase"],
                          elixir=player["elixir_exact"],
                          hand=tuple((card, None) for card in player["hand"]),
                          next_card=player.get("next_card"),
                          towers=tuple(tower["hitpoints"] for tower in raw["towers"]))


def proposal_target(point, space):
    """Validate a declared target without converting it into another runtime's space."""
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        return None
    x, y = point
    if not all(type(value) in (float, int) and math.isfinite(value) for value in (x, y)):
        return None
    if space == "farmer_tile" and all(type(value) is int for value in (x, y)) and 0 <= x < 18 and 0 <= y < 32:
        return x, y
    if space == "screen_fraction" and 0 <= x <= 1 and 0 <= y <= 1:
        return x, y
    return None


def visible_hand_match(hand, deck):
    """Report only the observed four hand slots, never infer a complete eight-card deck."""
    from royale.deck_catalog import variant_key

    def key(card):
        value = variant_key(card)
        return "thelog" if value == "log" else value

    expected = {key(card) for card in deck}
    if len(expected) != 8 or not isinstance(hand, (tuple, list)) or len(hand) != 4:
        return None
    observed = [key(slot[0]) for slot in hand if isinstance(slot, (tuple, list))
                and len(slot) == 2 and isinstance(slot[0], str) and slot[0].strip()]
    matched = len(set(observed) & expected)
    outside = tuple(sorted(set(observed) - expected))
    return matched, outside
