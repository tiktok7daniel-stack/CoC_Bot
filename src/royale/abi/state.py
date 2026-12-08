"""BattleState: the one battle state every component reads, from CRForge's fair seat view or Clash Farmer's vision.

A BattleState is an immutable snapshot (frozen dataclasses, tuples, read-only mappings, a copy of the opponent model
taken when it was made), numbered: `battle_id` names the battle, `revision` counts the snapshots of that battle,
`made_at` is the monotonic clock when it was made. A reader holding one can never see it change, and a result
computed from it can be checked against the newest revision before use (royale.abi.runtime).

Scalar readings (clock, elixir, hand, towers, opponent elixir) are `Fact`s in `facts`: value, source, time,
confidence, kind (observed / estimated / unknown) and how long they stay valid. A reading the source did not give is
UNKNOWN, never a made-up value: the plain attributes (`elixir`, `towers`) keep their old types for the callers, and
`fact(name)` says whether to trust them.

Units carry how they are known (observed this frame, or estimated by the Kalman belief while unseen), their
confidence (falling while unseen), velocity, life, reach and target when the source says so. A unit unseen for longer
than MISS_S leaves the board and becomes `departed`, with the odds that it died (low life, or vanished inside a
tower's reach) rather than left the picture; a unit seen again where the belief expected it keeps its identity.
Two detections of one card on top of each other in one frame are one unit. A gap between frames longer than GAP_S is
recorded (`gap_s`) and every estimate made across it is less sure.
"""
import itertools
from collections import Counter
import math
import time
import uuid
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from royale.abi import cards as cardinfo
from royale.abi.opponent import OpponentModel
from royale.perception.battle_memory import BattleMemory, ESTIMATED, OBSERVED, Fact
from royale.spatial import tactics

REGULAR_S, DOUBLE_AT_S, OVERTIME_S = 180.0, 120.0, 120.0
MISS_S = 1.5                     # a unit unseen this long is dropped (it died or left the picture)
DUPLICATE_TILES = 0.6
UNKNOWN = "unknown"
GAP_S = 1.0                      # frames further apart than this: a gap (estimates across it are less sure)
RESYNC_TILES = 1.5               # a unit seen again this close to where its belief expected it keeps its identity
DEAD_LIFE = 0.25
ELIXIR_SLACK = 1.2               # a reading may rise this much above what the clock allows before it is doubted
TOWER_ORDER = ("own_left", "own_king", "own_right", "enemy_left", "enemy_king", "enemy_right")   # public_tower_hp


def elixir_rate(t):
    """Elixir a second at battle second t: x1, x2 in the last minute, x3 in the last minute of overtime."""
    if t < DOUBLE_AT_S:
        return 1 / 2.8
    if t < REGULAR_S + 60:
        return 2 / 2.8
    return 3 / 2.8


def phase(t):
    return "single" if t < DOUBLE_AT_S else "double" if t < REGULAR_S else "overtime"


@dataclass(frozen=True)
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
    last_seen: float = None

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


@dataclass(frozen=True)
class Departed:
    """A unit that left the board: its last belief and the odds it died rather than left the picture."""
    uid: object
    card: str
    side: str
    x: float
    y: float
    last_seen: float
    p_dead: float
    why: str


@dataclass(frozen=True)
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
    battle_id: str = ""
    revision: int = 0
    made_at: float = 0.0         # time.monotonic() when the snapshot was made
    facts: object = None         # name -> Fact (clock, elixir, hand, towers, opponent_elixir)
    departed: tuple = ()
    gap_s: float = 0.0           # seconds since the previous frame when that was longer than GAP_S, else 0

    def __post_init__(self):
        put = object.__setattr__
        put(self, "units", tuple(self.units))
        put(self, "hand", tuple(tuple(h) for h in self.hand))
        put(self, "queue", tuple(self.queue))
        put(self, "towers", MappingProxyType(dict(self.towers)))
        put(self, "king_active", MappingProxyType(dict(self.king_active or {})))
        put(self, "provenance", MappingProxyType(dict(self.provenance or {})))
        put(self, "facts", MappingProxyType(dict(self.facts or {})))
        put(self, "departed", tuple(self.departed))
        if not self.made_at:
            put(self, "made_at", time.monotonic())

    def fact(self, name):
        """The Fact behind a reading, or None when the source gave no account of it."""
        return self.facts.get(name)

    def known(self, name):
        f = self.facts.get(name)
        return f is not None and f.kind != UNKNOWN and f.valid(self.t)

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
                "opponent_elixir": self.opponent_elixir(), "provenance": dict(self.provenance),
                "battle_id": self.battle_id, "revision": self.revision, "gap_s": self.gap_s,
                "departed": len(self.departed), "facts": {k: f.describe(self.t) for k, f in self.facts.items()}}


class StateTracker:
    """Builds the BattleState snapshots of one battle for one seat, keeping unit beliefs and the opponent model.

    One tracker = one battle (`battle_id`); `revision` grows with every new snapshot. The same frame asked twice gives
    the same snapshot (no second pass over it); a clock that runs backwards starts a new battle."""

    def __init__(self, seat=0, battle_id=None):
        self.seat = seat
        self.battle_id = battle_id or uuid.uuid4().hex[:12]
        self._revisions = itertools.count(1)      # per battle: revision n is this battle's n-th snapshot
        self.memory = BattleMemory()
        self.opponent = OpponentModel()
        self._seen_plays = 0
        self._last = None                # (frame key, snapshot)
        self._last_t = None
        self._elixir = None              # last trusted elixir reading: (value, at)
        self._tower_max = {}
        self._life = {}                  # uid -> last life seen (vision: none; CRForge: hp fraction)
        self._departed = []
        self._names = {}                 # vision: uid -> Counter of the detector's class names (flicker vote)
        from royale.perception.board_space import Board                # one-time loads here, not inside a frame
        from royale.spatial.shadow import TOWERS  # noqa: F401
        cardinfo.card("knight")
        Board(720, 1280)

    def _snapshot(self, key, **kw):
        kw.setdefault("battle_id", self.battle_id)
        kw.setdefault("revision", next(self._revisions))
        kw.setdefault("departed", tuple(self._departed[-12:]))
        state = BattleState(**kw)
        self._last = (key, state)
        return state

    def _clock(self, t):
        """-> seconds of gap before this frame (0 when none); a clock running backwards is a new battle."""
        gap = 0.0
        if self._last_t is not None:
            if t < self._last_t - 1.0:
                self.__init__(self.seat)                  # a new battle: nothing of the old one carries over
            elif t - self._last_t > GAP_S:
                gap = t - self._last_t
        self._last_t = t
        return gap

    def _leave(self, uid, belief, t):
        """A unit unseen for MISS_S: died or left the picture? Low life last seen, or vanishing inside a tower's
        reach, makes death likely; otherwise it is an even guess (occlusion, a missed detection, a spell ending)."""
        x, y = belief.x.x, belief.y.x                     # where it was last believed to be
        life = self._life.pop(uid, None)
        near_tower = any(math.dist((x, y), c) < 7.5 for c in tactics.OWN_TOWERS.values()) if belief.enemy else \
            any(math.dist((x, y), c) < 7.5 for c in tactics.ENEMY_TOWERS.values())
        if life is not None and life <= DEAD_LIFE:
            p, why = 0.9, f"last seen at {life:.0%} life"
        elif near_tower:
            p, why = 0.7, "vanished inside a tower's reach"
        else:
            p, why = 0.5, "vanished away from towers (occlusion or a missed detection is as likely)"
        self._departed.append(Departed(uid, belief.name, "enemy" if belief.enemy else "own", round(x, 2), round(y, 2),
                                       round(belief.seen_at, 2), p, why))

    # ---------------------------------------------------------------- CRForge
    def from_crforge(self, fight):
        key = ("crforge", id(fight), fight.tick)
        if self._last is not None and self._last[0] == key:
            return self._last[1]
        s = fight.seat_state(self.seat)
        view = fight.view(self.seat)
        t = s["tick"] / 20.0
        gap = self._clock(t)
        tile = fight.s.tile_units
        flying = {round(u.x, 3): u.flying for u in view.units}
        units = []
        for e in s["entities"]:
            if e["kind"] != "character" or e["side"] not in (0, 1):
                continue
            name = cardinfo.name_of(e["card"]) or tactics.norm(e["row"])
            pos = (e["x"] / tile, e["y"] / tile)
            self.memory.see_unit(e["id"], name, e["side"] == 1, t, pos)
            belief = self.memory.units[e["id"]]
            hp, full = e["hp"], e["max_hp"]
            life = (hp / full) if full > 0 and hp >= 0 else 1.0
            self._life[e["id"]] = life
            units.append(Unit(e["id"], name, "enemy" if e["side"] == 1 else "own", pos[0], pos[1],
                              belief.x.v, belief.y.v, life, hp if hp >= 0 else None,
                              flying.get(round(pos[0], 3), False), e["building"], e["deploy_ms"] > 0,
                              e["target"] if e["target"] >= 0 else None, last_seen=t))
        for uid, belief in list(self.memory.units.items()):
            if belief.seen_at < t:
                self._leave(uid, belief, t)
                del self.memory.units[uid]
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
        opp = self.opponent.copy()
        oe, spread = opp.elixir(t, elixir_rate)
        facts = {"clock": Fact(t, "crforge", t), "elixir": Fact(view.elixir, "crforge", t),
                 "hand": Fact(tuple(h[1] for h in hand), "crforge", t), "towers": Fact(dict(towers), "crforge", t),
                 "opponent_elixir": Fact(oe, "plays seen + clock", t, confidence=max(0.0, 1 - spread / 5),
                                         kind=ESTIMATED, max_age_s=0.5)}
        prov = {"units": "crforge seat view (observed)", "elixir": "observed", "hand": "observed",
                "towers": "observed", "opponent_elixir": "estimated from plays seen and the clock",
                "opponent_hand": "estimated (cycle rule + pro.json guesses)"}
        return self._snapshot(key, source="crforge", t=t, elixir=view.elixir, hand=hand, queue=queue, units=units,
                              towers=towers, king_active={"own": awake.get(f"{self.seat}/king", False),
                                                          "enemy": awake.get(f"{1 - self.seat}/king", False)},
                              crowns=tuple(s["crowns"]), overtime=bool(s["overtime"]), opponent=opp, provenance=prov,
                              legal=view.legal, seat=self.seat, facts=facts, gap_s=gap)

    # ---------------------------------------------------------------- vision (replay / live rows)
    def _vision_units(self, row):
        """Detected units in Farmer tiles WITH their tracker ids (towers left out), double detections merged."""
        from royale.perception.board_space import Board
        from royale.spatial.shadow import TOWERS
        width, height = row.get("width"), row.get("height")
        if not (width and height):
            return []
        board = Board(width, height)
        if not board.supported:
            return []
        out = []
        for u in row.get("units") or ():
            box, name = u.get("box"), u.get("name")
            if not box or not name or name in TOWERS or u.get("coasted"):
                continue
            col, top_row = board.to_board((box[0] + box[2]) / 2 / width, box[3] / height)
            v = {"name": tactics.norm(name), "x": col, "y": tactics.ROWS - top_row, "enemy": bool(u.get("enemy")),
                 "track": u.get("track_id"), "conf": u.get("conf")}
            if not (0 <= v["x"] <= tactics.COLS and 0 <= v["y"] <= tactics.ROWS):
                continue                                         # off the arena: not a unit on the board
            if any(o["name"] == v["name"] and o["enemy"] == v["enemy"]
                   and math.dist((o["x"], o["y"]), (v["x"], v["y"])) < DUPLICATE_TILES for o in out):
                continue                                         # a double detection of one unit
            out.append(v)
        return out

    def _resync(self, u, t):
        """The identity of a detection: its tracker id, or an unseen belief of the same card that expected it here."""
        if u["track"] is not None and u["track"] in self.memory.units:
            return u["track"]
        best, near = None, RESYNC_TILES
        for uid, b in self.memory.units.items():
            if b.name == u["name"] and b.enemy == u["enemy"] and b.seen_at < t:
                d = math.dist(b.where(t).value, (u["x"], u["y"]))
                if d < near:
                    best, near = uid, d
        if best is not None:
            return best
        return u["track"] if u["track"] is not None else f"{u['name']}@{t:.2f}:{u['x']:.1f},{u['y']:.1f}"

    def from_vision(self, row):
        """A Clash Farmer replay/live row -> BattleState. Missing readings are UNKNOWN facts, never invented."""
        key = ("vision", row.get("frame"), row.get("elapsed_s"))
        if self._last is not None and self._last[0] == key and key[1] is not None:
            return self._last[1]
        t = float(row.get("elapsed_s") or 0.0)
        gap = self._clock(t)
        for u in self._vision_units(row):
            uid = self._resync(u, t)
            self.memory.see_unit(uid, u["name"], u["enemy"], t, (u["x"], u["y"]))
            self._names.setdefault(uid, Counter())[u["name"]] += 1
        units = []
        for uid, belief in list(self.memory.units.items()):
            if t - belief.seen_at > MISS_S:
                self._leave(uid, belief, t)
                del self.memory.units[uid]
                self._names.pop(uid, None)
                continue
            fact = belief.where(t)
            x, y = fact.value
            conf = fact.confidence * (0.5 if gap and fact.kind == ESTIMATED else 1.0)
            votes = self._names.get(uid)            # the detector's class can flicker on one track (bat / bat_evolution)
            name = votes.most_common(1)[0][0] if votes else belief.name
            units.append(Unit(uid, name, "enemy" if belief.enemy else "own", x, y, belief.x.v, belief.y.v,
                              confidence=conf, known=fact.kind, last_seen=belief.seen_at))
        facts = {"clock": Fact(t, "recording clock" if row.get("offline") else "capture clock", t)}
        # elixir: a reading, checked against what the clock allows since the last trusted one
        reading = row.get("elixir")
        if isinstance(reading, (int, float)):
            if self._elixir is not None and reading > self._elixir[0] + elixir_rate(t) * (t - self._elixir[1]) \
                    + ELIXIR_SLACK and not gap:
                facts["elixir"] = Fact(float(reading), "elixir reader", t, confidence=0.3, kind=ESTIMATED,
                                       max_age_s=0.5)       # rose faster than the game fills it: doubted
            else:
                facts["elixir"] = Fact(float(reading), "elixir reader", t, max_age_s=0.5)
                self._elixir = (float(reading), t)
            elixir = float(reading)
        elif self._elixir is not None and t - self._elixir[1] <= 3.0:
            value = min(10.0, self._elixir[0] + elixir_rate(t) * (t - self._elixir[1]))
            facts["elixir"] = Fact(round(value, 2), "last reading + regeneration", t,
                                   confidence=max(0.0, 1 - (t - self._elixir[1]) / 3.0), kind=ESTIMATED, max_age_s=0.5)
            elixir = value                                     # an upper bound: plays since may have spent some
        else:
            facts["elixir"] = Fact(None, "no reading", t, confidence=0.0, kind=UNKNOWN)
            elixir = 0.0
        hand = []
        for i, slot in enumerate(row.get("slots") or ()):
            name = (slot or {}).get("card") if isinstance(slot, dict) else slot
            if name:
                cost = cardinfo.card(name).cost
                ready = slot.get("ready") if isinstance(slot, dict) and "ready" in slot else \
                    facts["elixir"].kind == OBSERVED and cost <= elixir
                hand.append((i, tactics.norm(name), cost, bool(ready)))
        facts["hand"] = Fact(tuple(h[1] for h in hand), "card reader", t, kind=OBSERVED if hand else UNKNOWN,
                             confidence=1.0 if hand else 0.0)
        towers = {}
        hp = row.get("public_tower_hp")
        if isinstance(hp, dict):
            hp = [hp.get(k) for k in TOWER_ORDER]
        for name, value in zip(TOWER_ORDER, hp or ()):
            if isinstance(value, (int, float)) and value >= 0:
                top = self._tower_max[name] = max(self._tower_max.get(name, 0), value)
                towers[name] = value / top if top else 0.0
        facts["towers"] = Fact(dict(towers), "tower HP reader (life = HP / most HP read)", t,
                               kind=ESTIMATED if towers else UNKNOWN, confidence=0.8 if towers else 0.0)
        opp = self.opponent.copy()
        oe, spread = opp.elixir(t, elixir_rate)
        facts["opponent_elixir"] = Fact(oe, "plays seen + clock", t, confidence=max(0.0, 1 - spread / 5),
                                        kind=ESTIMATED, max_age_s=0.5)
        prov = {"units": "detector + Kalman belief (estimated when unseen)",
                "elixir": facts["elixir"].kind, "hand": facts["hand"].kind, "towers": facts["towers"].kind}
        return self._snapshot(key, source="vision", t=t, elixir=elixir, hand=hand, queue=[], units=units, towers=towers,
                              king_active={}, opponent=opp, provenance=prov, seat=self.seat, facts=facts, gap_s=gap)
