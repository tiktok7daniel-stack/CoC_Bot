"""Spatial action validation: can this placement be made, now, where the model meant it, and which layer failed if not.

Four layers are kept apart, because each has a different owner and a different fix:
  vision      the state the decision was made on is wrong or stale (card not in the hand seen, old frame)
  coordinate  the tile and the tap disagree (conversion, grid, off the board)
  strategy    the model asked for something the game cannot take, or that does nothing it could want
  execution   the tap was right and legal but the game did not take it (touch, timing: the first account's layer)

A placement that passes every check is only a placement the game can take where the model meant it. Whether it was
a GOOD placement is not decided here (royale.spatial.shadow and the simulators look at that).
"""
from dataclasses import dataclass, field

from royale.perception.board_space import Board, farmer_tile
from royale.spatial import tactics

VISION, COORDINATE, STRATEGY, EXECUTION = "vision", "coordinate", "strategy", "execution"
LAYERS = (VISION, COORDINATE, STRATEGY, EXECUTION)
MAX_STATE_AGE_S = 1.0
VERIFIED_PROFILES = ("9:16",)                 # grids checked against recorded tower positions


@dataclass
class Check:
    name: str
    ok: bool
    layer: str
    detail: str = ""


@dataclass
class Verdict:
    checks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return all(c.ok for c in self.checks)

    @property
    def layer(self):
        """The first layer that failed, in pipeline order (a vision fault explains what follows it)."""
        failed = {c.layer for c in self.checks if not c.ok}
        return next((layer for layer in LAYERS if layer in failed), None)

    def as_dict(self):
        return {"ok": self.ok, "layer": self.layer,
                "failed": [f"{c.name}: {c.detail}" for c in self.checks if not c.ok], "warnings": list(self.warnings)}


def farmer_legal(x, y, card, towers_down=()):
    """The game's deploy zones in Farmer tiles, as royale.brain.Brain.legal draws them, with the enemy towers that are
    down given explicitly (tests hold the two to the same answer on every tile)."""
    f = tactics.facts(card)
    if not (0 <= x < tactics.COLS and 0 <= y < tactics.ROWS):
        return False
    if f.anywhere:
        return True
    if 2 <= x <= 4 and 4 <= y <= 6 or 13 <= x <= 15 and 4 <= y <= 6:
        return False
    if 7 <= x <= 10 and 0 <= y <= 3:
        return False
    if y <= 14:
        return True
    return f"enemy_{tactics.lane(x)}" in towers_down and 17 <= y <= 20


def validate(card, tile, *, hand=None, state_age_s=None, frame_shape=None, tap=None, towers_down=(), mask=None,
             enemies=(), board_cell=None):
    """One placement. tile: Farmer (x, y). board_cell: the model's own (col, row from the top) if it has one, to check
    the conversion. tap: the frame fraction that will be touched. mask(card, down_dict) -> [row][col] booleans
    (CR-Bot's own deploy mask) or None for Farmer's zones. enemies: [{name, x, y}] in Farmer tiles."""
    v = Verdict()
    x, y = tile
    if hand is not None:
        names = {tactics.norm(h) for h in hand if h}
        v.checks.append(Check("card_in_hand_seen", tactics.norm(card) in names, VISION,
                              f"{card} not among {sorted(names)}"))
    if state_age_s is not None:
        v.checks.append(Check("state_fresh", state_age_s <= MAX_STATE_AGE_S, VISION,
                              f"decided on a state {state_age_s:.2f}s old (limit {MAX_STATE_AGE_S}s)"))
    on_board = 0 <= x < tactics.COLS and 0 <= y < tactics.ROWS
    v.checks.append(Check("tile_on_board", on_board, COORDINATE, f"tile {tile} outside 18x32"))
    if board_cell is not None:
        back = farmer_tile(*board_cell)
        v.checks.append(Check("cell_to_tile", tuple(back) == (x, y), COORDINATE, f"cell {board_cell} is tile {back}"))
    if tap is not None and frame_shape is not None:
        board = Board(frame_shape[1], frame_shape[0])
        if board.supported:
            landed = board.cell_of(*tap)
            landed_tile = farmer_tile(*landed) if landed else None
            detail = f"tap {tuple(round(t, 4) for t in tap)} lands on tile {landed_tile}"
            if board.profile in VERIFIED_PROFILES:
                v.checks.append(Check("tap_in_tile", landed_tile == (x, y), COORDINATE, detail))
            elif landed_tile != (x, y):
                # 20:9: the profile and CR-Bot's PHONE disagree by 1-2 rows and neither fits the recorded towers
                # (docs/advanced-battle-intelligence.md, section 9): not proof either way
                v.warnings.append(f"{detail} on the unverified {board.profile} grid")
    if on_board:
        down = set(towers_down)
        if mask is not None:
            grid = mask(card.replace("_", "-"), {t: (t in down) for t in
                                                 ("own_left", "own_right", "enemy_left", "enemy_right")})
            legal = bool(grid[tactics.ROWS - 1 - y][x])
            source = "CR-Bot mask"
        else:
            legal, source = farmer_legal(x, y, card, down), "Farmer zones"
        v.checks.append(Check("deploy_zone", legal, STRATEGY, f"{card} cannot be placed on {tile} ({source})"))
        f = tactics.facts(card)
        if not f.known:
            v.warnings.append(f"{card} not in cards.json: target checks skipped")
        elif f.kind == "spell" and enemies:
            radius = max(f.splash, 1.0) + 1.0
            hit = [e["name"] for e in enemies if tactics.dist(tactics.centre(x, y), (e["x"], e["y"])) <= radius]
            towers = [n for n, at in tactics.ENEMY_TOWERS.items() if tactics.dist(tactics.centre(x, y), at) <= radius + 1]
            if not hit and not towers:
                v.warnings.append(f"{card} on {tile} reaches no enemy unit or tower seen")
    return v


def layer_of_diagnosis(play):
    """royale.action_diagnosis.Play -> (layer, cause) of its first fault, or (None, None) for a clean play."""
    from royale import action_diagnosis as d
    order = ((d.OFF_BOARD, COORDINATE), (d.COORDINATE, COORDINATE), (d.LANDED_ILLEGAL, COORDINATE),
             (d.CHOSE_ILLEGAL, STRATEGY), (d.NOT_TAKEN, EXECUTION), (d.UNCONFIRMED, EXECUTION))
    for cause, layer in order:
        if cause in play.causes:
            return layer, cause
    return None, None
