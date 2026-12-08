"""Projectile and spell intelligence (SHADOW): what is flying at us, where it can land, when, and when to answer.

Input, per frame: the opponent's projectiles and spell areas, in Farmer tiles of our seat (x from the left, y from our
back edge; our towers at (3.5, 6.5), (14.5, 6.5), king (9, 3)): from CRForge's seat view (``from_crforge``, which
never reads the hidden aim) or from vision's spell detections (``observe``).

Kinds, from how the game moves them (measured in CRForge 17.456, scripts/projectile_eval.py):
  thrown   (Goblin Barrel, Fireball, Rocket, Arrows, Snowball): leave the enemy king tower, fly a straight line at
           constant speed and land where they were aimed. The aim is not seen: where it lands is a set of
           hypotheses along the flight line (a tower of ours it passes near = "normal", past that tower = "deep",
           short of it at the bridge = "short" (a decoy), off every tower = "side"). A hypothesis the projectile
           has flown past is dropped, so the set narrows as it flies; when it vanishes, the landing is where it was
           heading at that moment.
  area     (Tornado, Lightning, Poison, Freeze, Earthquake...): appear on their target: landing known at once.
  rolling  (The Log, Barbarian Barrel): roll from the drop point towards our back edge for their range.
  flying troop (Skeleton Barrel): a slow balloon to the nearest building; it drops its load where it dies.

Every output carries its confidence; nothing here plays a card. ``answer`` proposes a counter and the moment to tap
it, for the decision layer and the Action Contract to accept or not (gates in docs; SHADOW by default).
"""
import math
from collections import deque
from dataclasses import dataclass, field

FPS = 20.0
OUR_TOWERS = {"left": (3.5, 6.5), "right": (14.5, 6.5), "king": (9.0, 3.0)}
ENEMY_KING = (9.0, 29.0)
BRIDGE_Y = 15.0
TOWER_HIT = 2.2                         # tiles off the line that still count as aimed at the tower
DEEP_PAST = 3.0                         # a deep barrel lands about this far past the tower's centre
GATE = 2.5                              # tiles: a new sighting this close to a track's prediction is that track
LOST_S = 0.35                           # a track unseen this long has landed (or was destroyed)
FRAME_S = 0.25                          # CRForge's picture interval (vision: about the same at 4 fps decisions)

THROWN = {"goblin_barrel", "fireball", "rocket", "arrows", "giant_snowball", "goblin_barrel_evo"}
AREA = {"tornado", "lightning", "poison", "freeze", "earthquake", "zap", "rage", "graveyard", "clone", "void"}
ROLLING = {"the_log", "barbarian_barrel"}
FLYING_TROOP = {"skeleton_barrel"}
GROUPED = {"arrows"}                    # many small projectiles in waves: one sighting at their centre per frame
ROWS = {"GoblinBarrelSpell": "goblin_barrel", "FireballSpell": "fireball", "RocketSpell": "rocket",
        "ArrowsSpell": "arrows", "SnowballSpell": "giant_snowball", "Tornado": "tornado", "Lightning": "lightning",
        "Poison": "poison", "Freeze": "freeze", "Earthquake": "earthquake", "Zap": "zap", "LogProjectileRolling":
        "the_log", "BarbLogProjectileRolling": "barbarian_barrel", "SkeletonBalloon": "skeleton_barrel",
        "DarkMagic": "void"}
# measured flight speed in tiles a second (CRForge 17.456), used until a track has its own two sightings
SPEED = {"goblin_barrel": 8.0, "fireball": 12.0, "rocket": 7.0, "arrows": 22.0, "giant_snowball": 16.0}
# how a hypothesis kind is believed before the projectile tells more; updated from results (``learn``)
PRIOR = {"normal": 6.0, "deep": 2.0, "short": 1.0, "side": 1.0}
# our answers to a thrown barrel: (card, its own wait before acting, its flight speed from our king or None)
COUNTERS = {"goblin_barrel": (("the_log", 0.40, None), ("barbarian_barrel", 0.40, None), ("zap", 0.0, None),
                              ("arrows", 0.0, 22.0), ("giant_snowball", 0.0, 16.0), ("fireball", 0.0, 12.0)),
            "skeleton_barrel": (("zap", 0.0, None), ("arrows", 0.0, 22.0), ("the_log", 0.4, None))}
TAP_S = 0.15                            # our tap to the card leaving the hand


def card_facts(name):
    """(radius tiles, damage, duration s) from the one card knowledge base, None where it has no number."""
    try:
        from royale import card_intel
        row = card_intel.get(name) or {}
    except FileNotFoundError:
        row = {}
    proj = row.get("projectile") or {}
    radius = row.get("radius_tiles") or (proj.get("radius") / 1000.0 if proj.get("radius") else None)
    dur = row.get("duration_ms")
    return radius, row.get("damage") or proj.get("damage"), (dur / 1000.0 if dur else None)


@dataclass
class Hypothesis:
    kind: str                           # normal / deep / short / side / known / path
    x: float
    y: float
    tower: str = None
    probability: float = 0.0
    eta_s: float = None                 # seconds until it lands, from now


@dataclass
class Track:
    tid: int
    name: str
    kind: str
    samples: deque = field(default_factory=lambda: deque(maxlen=12))
    first_seen: float = 0.0
    last_seen: float = 0.0
    origin: tuple = None
    landed: tuple = None
    closed: bool = False

    def velocity(self):
        """Least squares over the sightings: (vx, vy) tiles a second, or None with fewer than two."""
        if len(self.samples) < 2:
            return None
        ts = [s[0] for s in self.samples]
        tm = sum(ts) / len(ts)
        den = sum((t - tm) ** 2 for t in ts)
        if den <= 0:
            return None
        xm = sum(s[1] for s in self.samples) / len(ts)
        ym = sum(s[2] for s in self.samples) / len(ts)
        return (sum((t - tm) * (s[1] - xm) for t, s in zip(ts, self.samples)) / den,
                sum((t - tm) * (s[2] - ym) for t, s in zip(ts, self.samples)) / den)

    def position(self, t):
        t0, x, y = self.samples[-1]
        v = self.velocity()
        if not v and self.kind == "thrown" and self.name in SPEED:   # one sighting: it flies away from their king
            dx, dy = x - ENEMY_KING[0], y - ENEMY_KING[1]
            n = math.hypot(dx, dy)
            ux, uy = (dx / n, dy / n) if n > 0.3 else (0.0, -1.0)
            return x + ux * SPEED[self.name] * (t - t0), y + uy * SPEED[self.name] * (t - t0)
        if not v:
            return x, y
        dt = t - self.samples[-1][0]
        return x + v[0] * dt, y + v[1] * dt


@dataclass
class Prediction:
    tid: int
    name: str
    kind: str
    x: float
    y: float
    vx: float
    vy: float
    speed: float
    direction_deg: float
    hypotheses: list
    landing: tuple
    impact_s: float
    radius: float
    damage: float
    confidence: float
    answer: dict = None

    @property
    def target(self):
        return self.hypotheses[0] if self.hypotheses else None


def _towers_up(towers):
    """Our standing towers from a BattleState-style {own_left: life, ...} (all, when not given)."""
    if not towers:
        return dict(OUR_TOWERS)
    return {k: xy for k, xy in OUR_TOWERS.items() if (towers.get(f"own_{k}") is None or towers[f"own_{k}"] > 0)}


class ProjectileIntel:
    def __init__(self, prior=None):
        self.prior = dict(prior or PRIOR)
        self.tracks = {}
        self._ids = 0
        self.events = []                # (t, "landed", track id, name, (x, y))

    # ------------------------------------------------------------------ input
    def observe(self, t, sightings, towers=None):
        """sightings: [(name, x, y)] of the opponent's projectiles / spells this frame -> [Prediction]."""
        used = set()
        merged = {}
        for name, x, y in sightings:
            name = ROWS.get(name, name)
            merged.setdefault(name if name in GROUPED else (name, x, y), []).append((name, x, y))
        sightings = [(g[0][0], sum(p[1] for p in g) / len(g), sum(p[2] for p in g) / len(g)) for g in merged.values()]
        for name, x, y in sightings:
            best, gap = None, None
            for tr in self.tracks.values():
                if tr.closed or tr.name != name or tr.tid in used:
                    continue
                px, py = tr.position(t)
                d = math.hypot(px - x, py - y)
                limit = GATE + 0.5 * SPEED.get(name, 0.0) * max(0.0, t - tr.last_seen)
                if d < limit and (gap is None or d < gap):
                    best, gap = tr, d
            if best is None:
                self._ids += 1
                kind = ("thrown" if name in THROWN else "area" if name in AREA else "rolling" if name in ROLLING
                        else "flying_troop" if name in FLYING_TROOP else "other")
                best = Track(self._ids, name, kind, first_seen=t, origin=(x, y))
                self.tracks[best.tid] = best
            best.samples.append((t, float(x), float(y)))
            best.last_seen = t
            used.add(best.tid)
        for tr in self.tracks.values():
            if not tr.closed and tr.last_seen < t and t - tr.last_seen >= LOST_S:
                tr.closed = True
                tr.landed = self._landing_at_loss(tr)
                self.events.append((t, "landed", tr.tid, tr.name, tr.landed))
        self.tracks = {k: v for k, v in self.tracks.items() if not v.closed or t - v.last_seen < 3.0}
        return [self.predict(tr, t, towers) for tr in self.tracks.values() if not tr.closed]

    def from_crforge(self, fight, seat=0):
        """The opponent's projectiles and spell areas of a CRForge battle (positions only; the aim is not read)."""
        s = fight.seat_state(seat)
        tile = fight.s.tile_units
        rows = [(e["row"], e["x"] / tile, e["y"] / tile) for e in s["entities"]
                if e["side"] == 1 - seat and (e["kind"] in ("projectile", "area") or e["row"] in ROWS)]
        own = s["towers"][0]
        towers = {f"own_{w}": (v[0] / v[1] if v[1] else 0.0) for w, v in own.items()}
        return self.observe(s["tick"] / FPS, rows, towers)

    # ------------------------------------------------------------------ where and when
    def _landing_at_loss(self, tr):
        """A thrown projectile that vanished landed where it was heading: its last place plus half a frame."""
        if tr.kind == "thrown":
            v = tr.velocity()
            _, x, y = tr.samples[-1]
            if v:                                                     # it lands within the next frame
                return x + v[0] * FRAME_S / 2, y + v[1] * FRAME_S / 2
            return x, y
        _, x, y = tr.samples[-1]
        return x, y

    def predict(self, tr, t, towers=None):
        x, y = tr.position(t)
        v = tr.velocity()
        radius, damage, duration = card_facts(tr.name)
        if tr.kind == "area":
            hyp = [Hypothesis("known", x, y, probability=1.0, eta_s=0.0)]
            return self._prediction(tr, x, y, (0.0, 0.0), hyp, radius, damage, 1.0)
        if tr.kind == "rolling":
            vv = v or (0.0, -1.0)
            sp = math.hypot(*vv) or 1.0
            reach = 10.0 - math.hypot(x - tr.origin[0], y - tr.origin[1])
            end = (x + vv[0] / sp * max(0.0, reach), y + vv[1] / sp * max(0.0, reach))
            hyp = [Hypothesis("path", *end, probability=0.8, eta_s=max(0.0, reach) / sp if v else None)]
            return self._prediction(tr, x, y, vv, hyp, radius, damage, 0.8 if v else 0.4)
        if tr.kind == "flying_troop":
            up = _towers_up(towers)
            name, (bx, by) = min(up.items(), key=lambda kv: math.hypot(kv[1][0] - x, kv[1][1] - y))
            sp = math.hypot(*v) if v else 1.5
            hyp = [Hypothesis("normal", bx, by + 1.0, name, 1.0, math.hypot(bx - x, by + 1.0 - y) / max(sp, 0.1))]
            return self._prediction(tr, x, y, v or (0.0, 0.0), hyp, radius, damage, 0.6 if v else 0.3)
        # thrown: the flight line from the enemy king (or its first sighting) through where it is now
        if v and math.hypot(*v) > 0.5:
            dx, dy = v
        else:
            dx, dy = x - ENEMY_KING[0], y - ENEMY_KING[1]
            if math.hypot(dx, dy) < 0.5:
                return self._prediction(tr, x, y, (0.0, 0.0), [], radius, damage, 0.0)
        sp_obs = math.hypot(dx, dy)
        ux, uy = dx / sp_obs, dy / sp_obs
        speed = sp_obs if v and sp_obs > 0.5 else SPEED.get(tr.name, 8.0)
        hyp = self._hypotheses(x, y, ux, uy, speed, towers)
        conf = min(1.0, 0.35 + 0.15 * len(tr.samples)) if v else 0.3
        return self._prediction(tr, x, y, (ux * speed, uy * speed), hyp, radius, damage, conf)

    def _hypotheses(self, x, y, ux, uy, speed, towers):
        """Landing places along the flight line ahead, most likely first; those already behind are dropped."""
        out = []
        for name, (tx, ty) in _towers_up(towers).items():
            s = (tx - x) * ux + (ty - y) * uy                          # how far ahead along the line
            off = abs((tx - x) * uy - (ty - y) * ux)                    # how far off the line
            if off > TOWER_HIT:
                continue
            fit = math.exp(-(off / 1.2) ** 2)
            if s > -0.5:
                px, py = x + ux * s, y + uy * s
                out.append(Hypothesis("normal", px, py, name, self.prior["normal"] * fit, max(0.0, s) / speed))
            sd = s + DEEP_PAST
            if sd > 0:
                out.append(Hypothesis("deep", x + ux * sd, y + uy * sd, name, self.prior["deep"] * fit, sd / speed))
        if uy < -0.2 and y > BRIDGE_Y - 1:                              # still above the bridge: a short decoy
            sb = (y - (BRIDGE_Y - 2.0)) / -uy
            out.append(Hypothesis("short", x + ux * sb, BRIDGE_Y - 2.0, None, self.prior["short"], sb / speed))
        if not any(h.kind in ("normal", "deep") for h in out):         # off every tower: somewhere on the line
            se = (y - 1.0) / -uy if uy < -0.2 else 4.0
            sm = se / 2
            out.append(Hypothesis("side", x + ux * sm, y + uy * sm, None, self.prior["side"] + 1.0, sm / speed))
        total = sum(h.probability for h in out) or 1.0
        for h in out:
            h.probability = round(h.probability / total, 3)
        return sorted(out, key=lambda h: -h.probability)

    def _prediction(self, tr, x, y, v, hyp, radius, damage, conf):
        top = hyp[0] if hyp else None
        sp = math.hypot(*v)
        return Prediction(tr.tid, tr.name, tr.kind, round(x, 2), round(y, 2), round(v[0], 2), round(v[1], 2),
                          round(sp, 2), round(math.degrees(math.atan2(v[1], v[0])), 1) if sp else None, hyp,
                          (round(top.x, 2), round(top.y, 2)) if top else None,
                          round(top.eta_s, 2) if top and top.eta_s is not None else None, radius, damage,
                          round(conf * (top.probability if top else 0.0), 3))

    # ------------------------------------------------------------------ answering and learning
    def answer(self, p, hand):
        """The counter in `hand` (card names) for prediction `p` and when to tap it -> dict or None.

        For a barrel: the spell must hit as the goblins appear. tap_in_s = time to landing - (our tap + the spell's
        own wait + its flight from our king tower); negative means it is already late (play now)."""
        options = COUNTERS.get(p.name)
        if not options or not p.target or p.impact_s is None:
            return None
        h = p.target
        for card, wait, speed in options:
            if card not in hand:
                continue
            flight = math.hypot(OUR_TOWERS["king"][0] - h.x, OUR_TOWERS["king"][1] - h.y) / speed if speed else 0.0
            need = TAP_S + wait + flight
            tile = (round(h.x), round(h.y + (1 if card in ROLLING else 0)))
            p.answer = {"card": card, "tile": tile, "tap_in_s": round(p.impact_s - need, 2),
                        "hypothesis": h.kind, "probability": h.probability, "confidence": p.confidence}
            return p.answer
        return None

    def learn(self, kind, weight=1.0):
        """A landing of this kind was seen (simulation or a reviewed replay): the prior leans that way."""
        if kind in self.prior:
            self.prior[kind] += weight


def classify(landing, towers=None):
    """What kind of throw a landing was, for ``learn`` and for the evaluation: normal / deep / short / side."""
    lx, ly = landing
    if ly > BRIDGE_Y - 3.5:
        return "short"
    for name, (tx, ty) in _towers_up(towers).items():
        if math.hypot(lx - tx, ly - ty) <= 2.0:
            return "normal"
        if abs(lx - tx) <= 2.5 and ly < ty - 1.0:
            return "deep"
    return "side"
