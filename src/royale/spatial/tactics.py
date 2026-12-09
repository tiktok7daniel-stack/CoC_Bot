"""Geometry of one board, in Farmer tiles (x 0..17 from the left, y 0..31 from our back edge; a tile's centre is +0.5).

Card numbers come from assets/royale/cards.json through royale.brain.card (ranges and sights in tiles); tower
footprints are royale.brain.Brain.legal's. Nothing here decides a play: it describes a tile so that a decision, a
review or a report can say WHY a tile is good or bad (in reach of which enemy, covered by which tower, whether a
building there pulls the threat) rather than how often it was used.

The pull test walks the threat down its lane and asks which building it locks onto first. It is a geometric
approximation (no body blocking, no retargeting delays, no other units): royale.sim and CRForge measure the real
outcome; this explains it.
"""
import math
from dataclasses import dataclass

COLS, ROWS = 18, 32
PRINCESS_RANGE, KING_RANGE = 7.5, 7.0
# Tower centres from the footprints royale.brain.Brain.legal forbids (cols 2-4 / 13-15 rows 4-6; king cols 7-10 rows 0-3)
OWN_TOWERS = {"own_left": (3.5, 5.5), "own_right": (14.5, 5.5), "own_king": (9.0, 2.0)}
ENEMY_TOWERS = {"enemy_left": (3.5, 26.5), "enemy_right": (14.5, 26.5), "enemy_king": (9.0, 30.0)}
BRIDGES = {"left": (3.5, 16.0), "right": (14.5, 16.0)}


ALIASES = {"log": "the_log"}                          # CR-Bot's class names that are not the card's name


def norm(name):
    """Any card spelling (CR-Bot 'hog-rider', Farmer 'hog_rider', 'Hog Rider') -> cards.json's key."""
    key = str(name or "").strip().lower().replace("-", "_").replace(" ", "_").replace(".", "")
    return ALIASES.get(key, key)


@dataclass(frozen=True)
class Facts:
    name: str
    kind: str                     # troop / building / spell / unknown
    range: float
    sight: float
    hits_air: bool
    hits_ground: bool
    air: bool
    buildings_only: bool
    splash: float
    speed: float                  # cards.json speed units (60 = medium, 1 tile/s)
    anywhere: bool

    @property
    def known(self):
        return self.kind != "unknown"


def facts(name):
    from royale.brain import card
    c = card(norm(name)) or {}
    return Facts(norm(name), c.get("kind") or "unknown", float(c.get("range") or 0.0),
                 float(c.get("sight") or c.get("range") or 0.0), bool(c.get("hits_air")),
                 bool(c.get("hits_ground", c.get("kind") == "spell")), bool(c.get("air")),
                 bool(c.get("buildings_only")), float(c.get("splash") or 0.0), float(c.get("speed") or 0.0),
                 bool(c.get("anywhere")) or c.get("kind") == "spell")


def lane(x):
    return "left" if x < COLS / 2 else "right"


def mirror(x):
    """A tile of one lane -> the same tile of the other lane."""
    return COLS - 1 - x


def centre(x, y):
    return x + 0.5, y + 0.5


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def tower_cover(x, y, towers_down=(), king_active=False, side="own"):
    """The towers of a side that shoot at a unit standing on this tile."""
    towers = OWN_TOWERS if side == "own" else ENEMY_TOWERS
    out = []
    for name, at in towers.items():
        if name in towers_down or (name.endswith("king") and not king_active):
            continue
        if dist(centre(x, y), at) <= (KING_RANGE if name.endswith("king") else PRINCESS_RANGE) + 0.5:
            out.append(name)
    return out


def in_reach(x, y, placed, enemies):
    """Enemies (dicts with name, x, y in tiles) that can hit what `placed` puts on this tile: in range (+1 tile for
    their body and the time to walk in) and able to hit it (air or ground)."""
    me = facts(placed)
    out = []
    for e in enemies:
        f = facts(e["name"])
        if not f.known or f.buildings_only and me.kind != "building":
            continue
        if (me.air and not f.hits_air) or (not me.air and not f.hits_ground):
            continue
        if dist(centre(x, y), (e["x"], e["y"])) <= max(f.range, 0.5) + 1.0:
            out.append(e["name"])
    return out


def threat_path(start, side):
    """Where a ground threat dropped at `start` walks: to its lane's bridge, then to our princess tower of that lane."""
    bridge = BRIDGES[side]
    tower = OWN_TOWERS["own_left" if side == "left" else "own_right"]
    points, at = [], start
    for goal in ((bridge if start[1] > bridge[1] else at), tower):
        d = dist(at, goal)
        steps = max(1, int(d / 0.25))
        points += [(at[0] + (goal[0] - at[0]) * i / steps, at[1] + (goal[1] - at[1]) * i / steps)
                   for i in range(1, steps + 1)]
        at = goal
    return points


def pulls(building_tile, threat, threat_xy, towers_down=()):
    """Does a building on this tile take a ground threat away from our tower, walking down its lane?
    -> (pulls, where the threat turned, its distance then from the lane's princess tower) or (False, None, None).
    A threat that targets anything (not buildings only) is pulled only if nothing else is nearer: the same rule."""
    f = facts(threat)
    if not f.known or f.air:
        return False, None, None
    side = lane(int(threat_xy[0]))
    me = centre(*building_tile)
    tower_name = "own_left" if side == "left" else "own_right"
    targets = {n: at for n, at in OWN_TOWERS.items() if n not in towers_down and not n.endswith("king")}
    sight = max(f.sight, 5.5)
    for point in threat_path(threat_xy, side):
        seen = {n: dist(point, at) for n, at in targets.items() if dist(point, at) <= sight + 1.5}
        building = dist(point, me)
        if building <= sight and (not seen or building < min(seen.values())):
            tower = targets.get(tower_name)
            return True, (round(point[0], 2), round(point[1], 2)), (round(dist(point, tower), 2) if tower else None)
        if seen:
            return False, None, None
    return False, None, None


def describe(card, x, y, enemies=(), towers_down=(), king_active=False, threat=None):
    """Everything this module knows about putting `card` on tile (x, y), for a log line or a report."""
    f = facts(card)
    row = {"card": norm(card), "tile": [x, y], "lane": lane(x), "half": "own" if y <= 14 else "river" if y <= 16
           else "enemy", "covered_by": tower_cover(x, y, towers_down, king_active),
           "enemy_cover": tower_cover(x, y, (), True, side="enemy") if y >= 15 else [],
           "in_reach_of": in_reach(x, y, card, enemies), "known_card": f.known}
    if threat and f.kind == "building":
        pulled, where, gap = pulls((x, y), threat["name"], (threat["x"], threat["y"]), towers_down)
        row.update(pulls_threat=pulled, turn_point=where, turn_gap_to_tower=gap)
    return row
