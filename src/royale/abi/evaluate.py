"""Strategy of the moment, and a balanced score of what a few seconds of play left on the board.

Units: one princess tower's life = 1.0. A score is the change from the decision to the end of the look-ahead, from
our seat: tower life we kept and took, crowns, elixir in hand, the elixir value of units still standing on each side,
what of ours is past the bridge (counter-attack), and what of theirs is left in the lane we did not answer (the other
lane). Weights depend on the strategy, which depends on towers, time, elixir, the deck and the opponent: late in the
match tower life counts more, a lead is protected, a near-dead tower is finished.

A small gain now that costs a tower later is caught by the look-ahead horizon (long enough for the engagement and
the reply to finish) and by `risk`: the worst fork counts, not only the average.
"""
from dataclasses import dataclass

ELIXIR_TOWER = 0.03            # one elixir in hand ~ 3% of a princess tower (a Hog hit is ~5%)
KING_W = 1.5                   # the king is the match


@dataclass(frozen=True)
class Weights:
    own_tower: float = 1.0
    enemy_tower: float = 0.8
    elixir: float = ELIXIR_TOWER
    own_units: float = ELIXIR_TOWER
    enemy_units: float = ELIXIR_TOWER
    counter: float = 0.01
    other_lane: float = 0.01
    crown: float = 1.0
    risk: float = 0.5          # 0: the mean of the forks, 1: the worst fork


MODES = {
    "urgent_defense": Weights(own_tower=1.4, enemy_tower=0.5, risk=0.7),
    "defend": Weights(own_tower=1.2, enemy_tower=0.6, counter=0.015),
    "counter_attack": Weights(own_tower=1.0, enemy_tower=1.0, counter=0.02),
    "pressure": Weights(enemy_tower=1.1, elixir=0.025),
    "finish": Weights(enemy_tower=1.6, crown=1.5, risk=0.3),
    "protect_lead": Weights(own_tower=1.6, enemy_tower=0.5, risk=0.8),
    "conserve": Weights(elixir=0.045, own_tower=1.1),
    "build": Weights(),
}


def strategy(state, deck_profile=None):
    """-> (mode, why) for the seat's situation now."""
    threats = state.threats()
    deep = [u for u in threats if u.y <= 12]
    value = sum(u.value for u in threats)
    crowns = state.crowns
    late = state.time_left <= 60 or state.overtime
    their = [v for k, v in state.towers.items() if k.startswith("enemy_") and not k.endswith("king") and v > 0]
    reserve = deck_profile.reserve if deck_profile else 3.0
    opp, _ = state.opponent_elixir()
    if deep and value >= 3:
        return "urgent_defense", f"{value:.1f} elixir of enemy units deep in our half"
    if threats:
        return "defend", f"{len(threats)} enemy troops at or past the bridge"
    if late and crowns[0] > crowns[1]:
        return "protect_lead", f"ahead {crowns[0]}-{crowns[1]} with {state.time_left:.0f}s left"
    if their and min(their) <= 0.25:
        return "finish", f"an enemy tower has {min(their):.0%} left"
    own_far = sum(u.value for u in state.own() if u.y >= 15)
    if own_far >= 3:
        return "counter_attack", f"{own_far:.1f} elixir of ours past the bridge"
    if opp is not None and opp <= 3 and state.elixir >= 6:
        return "pressure", f"opponent at ~{opp} elixir, we have {state.elixir:.1f}"
    if state.elixir < reserve:
        return "conserve", f"{state.elixir:.1f} elixir, below the deck's reserve {reserve}"
    return "build", "nothing urgent"


def snapshot(fight, seat):
    """What scoring needs from a CRForge battle, read once (tower life, crowns, elixir, units by side and place)."""
    s = fight.seat_state(seat)
    own, enemy = s["towers"]
    tile = fight.s.tile_units
    units = []
    from royale.abi.cards import name_of
    from royale.brain import card as raw
    for e in s["entities"]:
        if e["kind"] != "character" or e["side"] not in (0, 1) or e["max_hp"] <= 0:
            continue
        name = name_of(e["card"])
        c = raw(name) or {}
        value = (c.get("cost") or 0) * max(0.0, e["hp"]) / e["max_hp"] / max(1, c.get("count") or 1)
        units.append((e["side"] == 1, e["x"] / tile, e["y"] / tile, value))
    return {"towers": {f"{side}_{w}": (v[0] / v[1] if v[1] else 0.0)
                       for side, group in (("own", own), ("enemy", enemy)) for w, v in group.items()},
            "crowns": tuple(s["crowns"]), "elixir": s["elixir"], "units": units,
            "done": bool(fight.done), "winner": fight.winner() if fight.done else None, "seat": seat}


def score(before, after, w=Weights(), lane=None):
    """Change from `before` to `after` (snapshots) from our seat, one number plus its parts."""
    tb, ta = before["towers"], after["towers"]

    def lost(prefix):
        return sum((tb[k] - ta[k]) * (KING_W if k.endswith("king") else 1.0) for k in tb if k.startswith(prefix))
    own_units = sum(v for enemy, x, y, v in after["units"] if not enemy)
    enemy_units = sum(v for enemy, x, y, v in after["units"] if enemy)
    counter = sum(v for enemy, x, y, v in after["units"] if not enemy and y >= 15)
    other = sum(v for enemy, x, y, v in after["units"] if enemy and y <= 18
                and lane is not None and (("left" if x < 9 else "right") != lane))
    crowns = (after["crowns"][0] - before["crowns"][0]) - (after["crowns"][1] - before["crowns"][1])
    parts = {"own_tower": -w.own_tower * lost("own_"), "enemy_tower": w.enemy_tower * lost("enemy_"),
             "elixir": w.elixir * (after["elixir"] - before["elixir"]), "own_units": w.own_units * own_units,
             "enemy_units": -w.enemy_units * enemy_units, "counter": w.counter * counter,
             "other_lane": -w.other_lane * other, "crowns": w.crown * crowns}
    if after.get("done") and after.get("winner") is not None:
        parts["result"] = 5.0 if after["winner"] == after["seat"] else -5.0
    return sum(parts.values()), parts


def combine(values, risk):
    """Forks of one candidate -> one value: the mean pulled towards the worst by `risk`."""
    if not values:
        return float("-inf")
    mean = sum(values) / len(values)
    return (1 - risk) * mean + risk * min(values)
