"""Adjust a deep defensive Log for a late, centered Barrel in 3.0 X-Bow."""
from collections import deque
from statistics import median

from .tower_spells import COMPATIBLE_CONTENT_SHAS


class LogDepth:
    CONTENT_SHA = '062a11e0500c03cc041f123413b1ef1846b539a4'
    # The Season 90 patches change none of 3.0 X-Bow's cards, the Log or the Barrel: one list for both rules.
    COMPATIBLE_CONTENT_SHAS = COMPATIBLE_CONTENT_SHAS

    def __init__(self, metadata):
        self.s = metadata["schema"]
        self.e = {k: i for i, k in enumerate(self.s["entity_fields"])}
        self.h = {}
        for i, k in enumerate(self.s["header_fields"]):
            self.h.setdefault(k, []).append(i)
        self.names = metadata["vocabulary"]["names"]
        self.log = self.names.index("Log")
        self.deck = {self.names.index(k) for k in (
            "Archer", "Knight", "Skeletons", "Fireball", "IceSpirits", "Tesla", "Xbow", "Log")}
        self.confirmations = deque(maxlen=5)

    def note_confirmation(self, elapsed):
        self.confirmations.append(elapsed)

    def apply(self, obs, mask, action):
        if not 1 <= action <= 2304:
            return action
        slot, tile = divmod(action - 1, 576)
        row, col = divmod(tile, 18)
        if row != 2 or col not in (3, 14) or not mask[action]:
            return action
        h, e = self.h, self.e
        if obs[h["hand_card"][slot]] != self.log or obs[h["hand_form"][slot]] != 0:
            return action
        if len(self.confirmations) < 3 or set(obs[h["deck"]]) != self.deck:
            return action
        side = "left" if col == 3 else "right"
        if obs[h["own_" + side + "_hp"][0]] <= 0 or obs[h["entity_overflow"][0]]:
            return action
        x = col * 1000 + 500
        rows = obs[self.s["header_ints"]:].reshape(-1, self.s["entity_ints"])
        flights = []
        for u in rows[:obs[h["entity_count"][0]]]:
            name = self.names[u[e["row"]]]
            if u[e["side"]] == 1:
                if u[e["kind"]] == 3 and name.startswith("GoblinBarrelSpell"):
                    flights.append(u)
                if u[e["kind"]] == 1 and u[e["y"]] < 13000 and abs(u[e["x"]] - x) < 4500:
                    return action
            elif u[e["kind"]] == 3 and name.startswith("LogProjectile"):
                return action
            elif u[e["kind"]] == 1 and u[e["hp"]] > 0 and abs(u[e["x"]] - x) < 4500 and abs(u[e["y"]] - 6500) < 5500:
                return action  # A friendly defender may pull the goblins into a different path.
        if len(flights) != 1 or self.names[flights[0][e["row"]]] != "GoblinBarrelSpell":
            return action
        u = flights[0]
        dx, dy = int(u[e["dx"]]), int(u[e["dy"]])
        if dy >= 0:
            return action
        steps = (6500 - int(u[e["y"]])) / dy  # displacement per five ticks
        if not 0 < steps <= 6 or abs(int(u[e["x"]]) + dx * steps - x) > 100:
            return action
        aim_x, aim_y = int(u[e["aim_x"]]), int(u[e["aim_y"]])
        if aim_x >= 0 and aim_y >= 0 and (abs(aim_x-x) > 100 or abs(aim_y-6500) > 100):
            return action
        if aim_x < 0 or aim_y < 0:
            # Quantized five-tick velocity can mistake a deep, diagonal throw for
            # a centered one. Check accumulated travel from the normal launch
            # point (9, 29) to the princess center, in thousandths of a tile.
            travel_y = 29000 - int(u[e["y"]])
            expected_x = 9000 + (x - 9000) * travel_y / 22500
            if travel_y < 9000 or abs(int(u[e["x"]]) - expected_x) > 2:
                return action
        # Arrival estimate uses five-tick motion. Confirmation latency is a proxy for
        # deployment delay; ignore outlier sessions and keep early, clean rolls intact.
        sim_delay = int(obs[h["play_delay_ticks"][0]])
        delay = median(self.confirmations)
        if not sim_delay <= delay <= 35 or steps * 5 - (delay - sim_delay) > 20:
            return action
        # A further tile forward misses some deep, diagonal trick Barrels.
        target = action + 18
        return target if mask[target] else action
