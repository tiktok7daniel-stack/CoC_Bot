"""Shadow review of a model's placement: validation, the situation, the alternatives each knowledge source offers,
and a verdict, logged next to the decision and never applied to it.

Verdicts (a review never says a tile is better than another without a measurement behind it):
  invalid                 a validation check failed: the layer is named (vision / coordinate / strategy)
  insufficient_info       no source knows this card in this situation: the model's own choice stands (fallback)
  placement_irrelevant    defending: the atlas loses as much tower life with this card on its best tiles as with no
                          card at all, so the tile does not matter: the CARD choice is the question (strategy layer)
  agrees                  the chosen tile is one of the source's tiles (within 1 tile)
  differs_from_simulated  defending: the atlas's best tiles for this card against this threat are elsewhere
  differs_from_common     attacking: players seldom start with this card on this tile
Whether a differing tile is WORSE is measured by scripts/crforge_placement_eval.py, not assumed here.
"""
import time

from royale.perception.board_space import Board, farmer_tile
from royale.spatial import knowledge, tactics, validation

TOWERS = {"king-tower", "queen-tower", "king_tower", "queen_tower", "princess-tower", "princess_tower"}
NEAR = 1.0
THREAT_LINE = 18                       # an enemy at or below this Farmer row is coming at us (bridge and our half)


def units_in_tiles(row):
    """A replay/session row's detected units -> [{name, x, y, enemy}] in Farmer tile floats (feet of the box)."""
    width, height = row.get("width"), row.get("height")
    if not (width and height):
        return []
    board = Board(width, height)
    if not board.supported:
        return []
    out = []
    for u in row.get("units") or ():
        box, name = u.get("box"), u.get("name")
        if not box or not name or name in TOWERS:
            continue
        col, top_row = board.to_board((box[0] + box[2]) / 2 / width, box[3] / height)
        out.append({"name": tactics.norm(name), "x": col, "y": tactics.ROWS - top_row, "enemy": bool(u.get("enemy"))})
    return out


def threat_of(units):
    """The enemy troop deepest into our side, at or past the bridge; None when nothing is coming."""
    coming = [u for u in units if u["enemy"] and u["y"] <= THREAT_LINE
              and tactics.facts(u["name"]).kind in ("troop", "building")]      # a spell in flight is not a threat
    return min(coming, key=lambda u: u["y"]) if coming else None


def _near(tile, tiles):
    return min((tactics.dist(tile, t) for t in tiles), default=None)


class SpatialShadow:
    def __init__(self, mask=None):
        self.mask = mask
        self.timings_ms = []
        from royale import atlas, brain, pro
        brain.cards_db(), pro.data(), atlas.data()           # loaded once here, not inside the first review

    def review(self, row, state_age_s=None, towers_down=()):
        start = time.perf_counter()
        decision = row.get("decision") or {}
        card, cell = decision.get("card"), decision.get("tile")
        if not card or not cell:
            return None
        tile = farmer_tile(*cell)
        units = units_in_tiles(row)
        enemies = [u for u in units if u["enemy"]]
        shape = (row["height"], row["width"]) if row.get("width") and row.get("height") else None
        tap = (decision["x"], decision["y"]) if decision.get("x") is not None else None
        verdict = validation.validate(card, tile, hand=None, state_age_s=state_age_s, frame_shape=shape, tap=tap,
                                      towers_down=towers_down, mask=self.mask, enemies=enemies, board_cell=cell)
        out = {"frame": row.get("frame"), "card": tactics.norm(card), "tile": list(tile), "cell": list(cell),
               "validation": verdict.as_dict(), "decision_changed": False}
        threat = threat_of(units)
        lane = tactics.lane(tile[0])
        none_lost = None
        if threat:
            t_tile = (int(threat["x"]), int(threat["y"]))
            lane = tactics.lane(t_tile[0])
            out["situation"] = {"mode": "defend", "threat": threat["name"], "threat_tile": list(t_tile), "lane": lane}
            simulated = knowledge.atlas_value(card, threat["name"], t_tile, lane)
            none_score, none_lost = knowledge.atlas_none_cost(threat["name"], t_tile, lane)
            out["situation"]["tower_hp_lost_doing_nothing"] = none_lost
            common = knowledge.pro_frequency(card, lane, threat["name"], t_tile[1])
        else:
            out["situation"] = {"mode": "attack_or_free", "lane": lane}
            simulated, common = [], knowledge.pro_frequency(card, lane)
        out["describe"] = tactics.describe(card, *tile, enemies=enemies, threat=threat)
        out["alternatives"] = {
            "simulated": [{"tile": list(a["tile"]), "delay_s": a["delay_s"], "tower_hp_lost": a["tower_hp_lost"]}
                          for a in simulated],
            "frequency": ({"n": common["n"], "tiles": [[list(t), round(s, 3)] for t, s in common["tiles"]]}
                          if common else None)}
        if not verdict.ok:
            out["verdict"] = "invalid"
        elif simulated and none_lost and min(a["tower_hp_lost"] for a in simulated) >= 0.95 * none_lost:
            out["verdict"] = "placement_irrelevant"
        elif simulated:
            gap = _near(tile, [a["tile"] for a in simulated])
            out["verdict"], out["gap_tiles"] = ("agrees" if gap <= NEAR else "differs_from_simulated"), round(gap, 2)
        elif common and common["tiles"]:
            gap = _near(tile, [t for t, _ in common["tiles"]])
            out["verdict"], out["gap_tiles"] = ("agrees" if gap <= NEAR else "differs_from_common"), round(gap, 2)
        else:
            out["verdict"] = "insufficient_info"
        ms = (time.perf_counter() - start) * 1000
        self.timings_ms.append(ms)
        out["review_ms"] = round(ms, 3)
        return out
