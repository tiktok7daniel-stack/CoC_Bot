"""Battle memory with provenance, a first belief state for units, and the life of one action.

Fact          one value with where it came from, when it was seen, how sure the source was, whether it was OBSERVED
              on the screen or ESTIMATED from other facts, and how long it stays usable. A fact past its age is not
              deleted: it is reported as stale, so a decision can see it is deciding on old information.
BattleMemory  the latest fact per key, plus opponent plays (with the tracker's own uncertainty about where they
              were dropped) and a belief per tracked unit.
UnitBelief    the simplest belief that beats "where it was last seen": constant velocity with a Kalman filter per
              axis (board tiles). Measured against last-seen on recorded tracks before anything heavier (GRU/RSSM) is
              considered: scripts/royale_belief_eval.py.
Action        Proposed -> Validated -> (Planned ->) Executed -> Confirmed, or Failed (with the failing layer:
              perception, coordinate, strategy, execution) / Cancelled; any other move is refused, and a
              confirmation needs evidence from the game state, so sending a command never counts as success.
"""
from dataclasses import dataclass, field

OBSERVED, ESTIMATED = "observed", "estimated"


@dataclass(frozen=True)
class Fact:
    value: object
    source: str
    at: float                     # battle clock (s) when it was seen or estimated
    confidence: float = 1.0
    kind: str = OBSERVED
    max_age_s: float = 1.0

    def age(self, now):
        return max(0.0, now - self.at)

    def valid(self, now):
        return self.age(now) <= self.max_age_s

    def describe(self, now):
        return {"value": self.value, "source": self.source, "kind": self.kind, "confidence": round(self.confidence, 3),
                "age_s": round(self.age(now), 3), "valid": self.valid(now)}


class Axis:
    """One axis of a constant-velocity Kalman filter (position, velocity)."""

    def __init__(self, position, q=0.5, r=0.15):
        self.x, self.v = float(position), 0.0
        self.p = [[r, 0.0], [0.0, 4.0]]
        self.q, self.r = q, r

    def predict(self, dt):
        (a, b), (c, d) = self.p
        q = self.q
        self.x += self.v * dt
        self.p = [[a + dt * (b + c) + dt * dt * d + q * dt ** 3 / 3, b + dt * d + q * dt * dt / 2],
                  [c + dt * d + q * dt * dt / 2, d + q * dt]]

    def update(self, z):
        (a, b), (c, d) = self.p
        s = a + self.r
        k0, k1 = a / s, c / s
        y = z - self.x
        self.x += k0 * y
        self.v += k1 * y
        self.p = [[(1 - k0) * a, (1 - k0) * b], [c - k1 * a, d - k1 * b]]

    def at(self, dt):
        return self.x + self.v * dt


@dataclass
class UnitBelief:
    name: str
    enemy: bool
    seen_at: float
    x: Axis
    y: Axis

    @classmethod
    def start(cls, name, enemy, at, position):
        return cls(name, enemy, at, Axis(position[0]), Axis(position[1]))

    def observe(self, at, position):
        dt = max(0.0, at - self.seen_at)
        self.x.predict(dt), self.y.predict(dt)
        self.x.update(position[0]), self.y.update(position[1])
        self.seen_at = at

    def where(self, now):
        """-> Fact of the believed position: observed on the frame it was seen, estimated after."""
        dt = max(0.0, now - self.seen_at)
        kind = OBSERVED if dt == 0 else ESTIMATED
        return Fact((round(self.x.at(dt), 3), round(self.y.at(dt), 3)), "kalman_cv", now,
                    confidence=max(0.0, 1.0 - dt / 2.0), kind=kind, max_age_s=2.0)


@dataclass
class OpponentPlay:
    card: str
    at: float
    tile: tuple = None            # Farmer tile
    tile_kind: str = "drop_or_first_seen"   # the tracker does not say whether it saw the deploy clock


class BattleMemory:
    def __init__(self):
        self.facts = {}
        self.units = {}
        self.opponent = []

    def put(self, key, fact):
        old = self.facts.get(key)
        if old is None or fact.at >= old.at:
            self.facts[key] = fact

    def get(self, key, now):
        """-> (value, Fact) with the fact even when stale, or (None, None)."""
        fact = self.facts.get(key)
        return (fact.value if fact and fact.valid(now) else None), fact

    def see_unit(self, track_id, name, enemy, at, position):
        unit = self.units.get(track_id)
        if unit is None or unit.name != name:
            self.units[track_id] = UnitBelief.start(name, enemy, at, position)
        else:
            unit.observe(at, position)

    def forget_units(self, now, after_s=2.0):
        for key in [k for k, u in self.units.items() if now - u.seen_at > after_s]:
            del self.units[key]

    def opponent_played(self, card, at, tile=None):
        if not any(p.card == card and abs(p.at - at) < 1.0 for p in self.opponent):
            self.opponent.append(OpponentPlay(card, at, tile))

    def snapshot(self, now):
        return {"facts": {k: f.describe(now) for k, f in self.facts.items()},
                "units": {k: {"name": u.name, "enemy": u.enemy, **u.where(now).describe(now)}
                          for k, u in self.units.items()},
                "opponent": [vars(p) for p in self.opponent]}


PROPOSED, VALID, PLANNED, EXECUTED, CONFIRMED, FAILED, CANCELLED = (
    "proposed", "validated", "planned", "executed", "confirmed", "failed", "cancelled")
VALIDATED = VALID
MOVES = {PROPOSED: {VALID, FAILED, CANCELLED}, VALID: {PLANNED, EXECUTED, CANCELLED, FAILED},
         PLANNED: {EXECUTED, CANCELLED, FAILED}, EXECUTED: {CONFIRMED, FAILED},
         CONFIRMED: set(), FAILED: set(), CANCELLED: set()}
LAYERS = ("perception", "coordinate", "strategy", "execution")


@dataclass
class Action:
    card: str
    tile: tuple
    at: float
    state: str = PROPOSED
    history: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    layer: str = None            # the layer that failed, for a failed action

    def move(self, state, at, why=""):
        if state not in MOVES[self.state]:
            raise ValueError(f"an action {self.state} cannot become {state}")
        self.history.append((self.state, state, at, why))
        self.state = state
        return self

    def fail(self, at, layer, why):
        if layer not in LAYERS:
            raise ValueError(f"unknown layer {layer}")
        self.layer = layer
        return self.move(FAILED, at, why)

    def confirm(self, at, evidence):
        """Executed -> confirmed only with evidence from the game state (hand, elixir, a unit seen), never on sending."""
        if not evidence:
            raise ValueError("a confirmation needs evidence from the game state")
        self.evidence = list(evidence)
        return self.move(CONFIRMED, at, "; ".join(evidence))

    @property
    def done(self):
        return not MOVES[self.state]
