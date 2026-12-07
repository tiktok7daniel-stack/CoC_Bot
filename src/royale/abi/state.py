"""BattleState: the board as one seat knows it, from CRForge's fair seat view or from Clash Farmer's vision rows.

Every unit carries how it is known (observed this frame, or estimated by the belief while unseen for a moment),
its confidence, a velocity from the belief (tiles/s), its reach and what it is aiming at when the source says so.
The tracker keeps beliefs between frames, so a unit that is not detected for a moment is carried forward as
estimated (up to MISS_S), and two detections of one card on top of each other in one frame are one unit.
"""
import math
from dataclasses import dataclass, field

from royale.abi import cards as cardinfo
from royale.abi.opponent import OpponentModel
from royale.perception.battle_memory import BattleMemory, ESTIMATED, OBSERVED
from royale.spatial import tactics

REGULAR_S, DOUBLE_AT_S, OVERTIME_S = 180.0, 120.0, 120.0
MISS_S = 1.5                     # a unit unseen this long is dropped (it died or left the picture)
DUPLICATE_TILES = 0.6


def elixir_rate(t):
    """Elixir a second at battle second t: x1, x2 in the last minute, x3 in the last minute of overtime."""
    if t < DOUBLE_AT_S:
        return 1 / 2.8
    if t < REGULAR_S + 60:
        return 2 / 2.8
    return 3 / 2.8


def phase(t):
    return "single" if t < DOUBLE_AT_S else "double" if t < REGULAR_S else "overtime"


@dataclass
class Unit:
    uid: object
    card: str
    side: str                    # own / enemy
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    life: float = 1.0            # 0..1
    hp: float = None
    flying: bool = False
    building: bool = False
    deploying: bool = False
    target: object = None
    confidence: float = 1.0
    known: str = OBSERVED

    @property
    def lane(self):
        return tactics.lane(int(self.x))

    def at(self, dt):
        return self.x + self.vx * dt, self.y + self.vy * dt

    @property
    def value(self):
        """Elixir still standing on the board: the card's cost times the life left, split over its group size."""
        c = cardinfo.card(self.card)
        from royale.brain import card as raw
        count = max(1, (raw(self.card) or {}).get("count") or 1)
        return c.cost * self.life / count


@dataclass
class BattleState:
    source: str
    t: float
    elixir: float
    hand: list                   # [(slot, card, cost, ready)]
    queue: list                  # our next cards, when the source shows them
    units: list
    towers: dict                 # own_left/own_right/own_king/enemy_* -> life 0..1
    king_active: dict
    crowns: tuple = (0, 0)
    overtime: bool = False
    opponent: OpponentModel = None
    provenance: dict = field(default_factory=dict)
    legal: object = None         # legal(slot, x, y) -> bool when the source can say
    seat: int = 0

    @property
    def phase(self):
        return "overtime" if self.overtime else phase(self.t)

    @property
    def time_left(self):
        return max(0.0, (REGULAR_S + OVERTIME_S if self.overtime else REGULAR_S) - self.t)

    def enemies(self):
        return [u for u in self.units if u.side == "enemy"]

    def own(self):
        return [u for u in self.units if u.side == "own"]

    def towers_down(self):
        return tuple(k for k, v in self.towers.items() if v <= 0)

    def threats(self, line=18.0):
        """Enemy troops at or past the bridge (spells in flight and buildings are not threats), deepest first."""
        out = [u for u in self.enemies() if u.y <= line and not u.building and not u.deploying
               and cardinfo.card(u.card).kind in ("troop", "unknown")]
        return sorted(out, key=lambda u: u.y)

    def lane_pressure(self):
        """Elixir value of enemy units per lane on our side of their half, and of ours on theirs."""
        out = {"enemy_left": 0.0, "enemy_right": 0.0, "own_left": 0.0, "own_right": 0.0}
        for u in self.units:
            if u.side == "enemy" and u.y <= 20 or u.side == "own" and u.y >= 12:
                out[f"{u.side}_{u.lane}"] += u.value
        return {k: round(v, 2) for k, v in out.items()}

    def playable(self):
        return [h for h in self.hand if h[3] and h[2] <= self.elixir + 1e-6]

    def opponent_elixir(self):
        return self.opponent.elixir(self.t, elixir_rate) if self.opponent else (None, None)

    def summary(self):
        return {"source": self.source, "t": round(self.t, 2), "phase": self.phase, "elixir": round(self.elixir, 2),
                "hand": [h[1] for h in self.hand], "units": len(self.units),
                "estimated_units": sum(u.known == ESTIMATED for u in self.units),
                "towers": {k: round(v, 3) for k, v in self.towers.items()}, "threats": [u.card for u in self.threats()],
                "opponent_elixir": self.opponent_elixir(), "provenance": self.provenance}


class StateTracker:
    """Builds BattleStates frame after frame for one seat, keeping unit beliefs and the opponent model."""

    def __init__(self, seat=0):
        self.seat = seat
        self.memory = BattleMemory()
        self.opponent = OpponentModel()
        self._seen_plays = 0

    # ---------------------------------------------------------------- CRForge
    def from_crforge(self, fight):
        s = fight.seat_state(self.seat)
        view = fight.view(self.seat)
        t = s["tick"] / 20.0
        tile = fight.s.tile_units
        observed = set()
        units = []
        for e in s["entities"]:
            if e["kind"] != "character" or e["side"] not in (0, 1):
                continue
            name = cardinfo.name_of(e["card"]) or tactics.norm(e["row"])
            pos = (e["x"] / tile, e["y"] / tile)
            self.memory.see_unit(e["id"], name, e["side"] == 1, t, pos)
            observed.add(e["id"])
            belief = self.memory.units[e["id"]]
            hp, full = e["hp"], e["max_hp"]
            units.append(Unit(e["id"], name, "enemy" if e["side"] == 1 else "own", pos[0], pos[1],
                              belief.x.v, belief.y.v, (hp / full) if full > 0 and hp >= 0 else 1.0,
                              hp if hp >= 0 else None, False, e["building"], e["deploy_ms"] > 0,
                              e["target"] if e["target"] >= 0 else None))
        flying = {round(u.x, 3): u.flying for u in view.units}
        for u in units:
            u.flying = flying.get(round(u.x, 3), u.flying)
        for p in s["enemy_plays"]:
            name = cardinfo.name_of(p["card"])
            if name:
                self.opponent.saw(name, t - p["ticks"] / 20.0)
        own, enemy = s["towers"]
        towers = {f"{side}_{w}": (v[0] / v[1] if v[1] else 0.0)
                  for side, group in (("own", own), ("enemy", enemy)) for w, v in group.items()}
        awake = s["tower_awake"]
        hand = [(c.slot, c.card, c.cost, c.ready) for c in view.hand]
        queue = [cardinfo.name_of(c) for c in s["queue"]]
        prov = {"units": "crforge seat view (observed)", "elixir": "observed", "hand": "observed",
                "towers": "observed", "opponent_elixir": "estimated from plays seen and the clock",
                "opponent_hand": "estimated (cycle rule + pro.json guesses)"}
        return BattleState("crforge", t, view.elixir, hand, queue, units, towers,
                           {"own": awake.get(f"{self.seat}/king", False),
                            "enemy": awake.get(f"{1 - self.seat}/king", False)},
                           tuple(s["crowns"]), bool(s["overtime"]), self.opponent, prov, view.legal, self.seat)

    # ---------------------------------------------------------------- vision (replay / live rows)
    def from_vision(self, row):
        """A Clash Farmer replay/live row -> BattleState. Missing readings stay missing (None), never invented."""
        from royale.spatial.shadow import units_in_tiles
        t = float(row.get("elapsed_s") or 0.0)
        units, seen_now = [], []
        for i, u in enumerate(units_in_tiles(row)):
            if any(v["name"] == u["name"] and v["enemy"] == u["enemy"]
                   and math.dist((v["x"], v["y"]), (u["x"], u["y"])) < DUPLICATE_TILES for v in seen_now):
                continue                                         # a double detection of one unit
            seen_now.append(u)
        raw = {id(u): u for u in seen_now}
        tracks = [u.get("track_id") for u in row.get("units") or () if u.get("name") not in
                  ("king-tower", "queen-tower", "princess-tower")]
        for i, u in enumerate(seen_now):
            uid = tracks[i] if i < len(tracks) and tracks[i] is not None else f"{u['name']}:{i}"
            self.memory.see_unit(uid, u["name"], u["enemy"], t, (u["x"], u["y"]))
        for uid, belief in list(self.memory.units.items()):
            fact = belief.where(t)
            if t - belief.seen_at > MISS_S:
                continue
            x, y = fact.value
            units.append(Unit(uid, belief.name, "enemy" if belief.enemy else "own", x, y, belief.x.v, belief.y.v,
                              confidence=fact.confidence, known=fact.kind))
        self.memory.forget_units(t, MISS_S)
        del raw
        elixir = row.get("elixir")
        hand = []
        for i, slot in enumerate(row.get("slots") or ()):
            name = (slot or {}).get("card") if isinstance(slot, dict) else slot
            if name:
                cost = cardinfo.card(name).cost
                hand.append((i, tactics.norm(name), cost, elixir is not None and cost <= elixir))
        towers = {}
        hp = row.get("public_tower_hp") or {}
        if isinstance(hp, dict):
            for k, v in hp.items():
                if isinstance(v, (int, float)):
                    towers[k] = float(v)
        prov = {"units": "detector + Kalman belief (estimated when unseen)",
                "elixir": "observed" if elixir is not None else "missing", "hand": "observed" if hand else "missing",
                "towers": "observed" if towers else "missing"}
        return BattleState("vision", t, float(elixir) if elixir is not None else 0.0, hand, [], units, towers,
                           {}, opponent=self.opponent, provenance=prov, seat=self.seat)
