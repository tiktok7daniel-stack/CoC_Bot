"""crforge's card placement mask (training's "legal spots", mask rule 2), ported to pure Python.

Training (crforge ``LadderEnv.mask``, ``Schema.MASK_LANDING_TILES``) opens, for each hand slot whose
card passes the client's try, only the tiles the card lands on unmoved:

    PlacementSearch.landingTiles(map, card, PlacementSearch.mask(map, card, seat, field))

read through ``LadderEnv.gameTiles`` into the seat's frame. This module is a line-by-line port of
``DeployMask.build`` (row limits, tower / building boxes, full-lane filter), ``MapCheck.cellOk``,
``PlacementSearch.legal / landingTiles / mask`` (snap, footprint, margins) and the seat-frame
mapping (``Schema.gameX/gameY``), with Java's truncating integer division kept where it matters.
The data (arena cell map, card and building rows) comes from
``live_client/data/placement-16.635.8.json``, made by ``live_client/tools/extract_placement.py``.
Parity with the Java original is checked by ``live_client/test_crforge_mask.py``.

Frames. Everything here is in the SEAT frame the network uses: x to the right of the player's
screen (0..17999), y away from the player's own back line (0..31999); a tile is row-major,
row 0 = own back line, so a play action is ``1 + slot*576 + row*18 + col``. Game units relate by
``Schema.toSeatX/toSeatY``: seat 0 mirrors x (18000 - x) and keeps y, seat 1 keeps x and mirrors y
(32000 - y); both are their own inverse (the app's ``Encoder.canonical`` is the same mapping).

The field. ``field`` lists what the player sees of the alive buildings and king / princess towers:
``dict(name=<row name>, side=0 own / 1 enemy, x=<seat-frame units>, y=<seat-frame units>,
alive=bool)``. Training reads every alive character whose row is a building or a king tower
(``DeployMask.reads``), the live list and the queued ones, of either side, except an enemy
character still WAITING_TO_DEPLOY (``SeatView.sees``); an own building counts from the moment it is
queued. Rows that are not buildings or kings may be passed and are ignored, as training ignores
them; a dead tower may be passed with ``alive=False`` or left out. Positions are exact game units
(the boxes divide them by 1000 truncating), so pass the units the game holds, not tile centres.

The seat. ``landing_tiles`` takes the seat (the game side the player plays, the app's ``own``),
because even-footprint buildings snap to a tile's lowest-coordinate corner in GAME units, which is
not symmetric between the two seats' frames; the parity test covers both seats.

Forms. ``form`` is 0 plain, 1 evolved, 2 hero (the app's ``hand_form``). A play is searched as the
card's row in that form (``MatchCard.formRow``): ``Archer_EV1`` / ``Archer_hero`` etc.; a form the
card has no row for falls back to the plain row, as ``formRow`` does (a hero-slot card with no hero
row plays plain). The Mirror is searched as the card it repeats (``mirror_search_row``), the Merge
Maiden as the option the elixir picks (``variant_option``).

The client's try (``PlayerCommands.tryCard`` via ``LadderMatch.gate``), which decides whether a slot
is open at all, is ``client_try`` / ``client_try_ok``; see its docstring for the exact rules.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from .data_files import data_path
from .schema_tables import BASE_SCHEMA, normalize_schema, placement_data

DATA_FILE = data_path("placement-16.635.8.json")

FORM_PLAIN, FORM_EVOLVED, FORM_HERO = 0, 1, 2

# MapCheck's cell bits.
_WATER = 0x20
_NOT_PLACEABLE = 0x50


def _jdiv(a: int, b: int) -> int:
    """Java's int division: truncates toward zero."""
    if a >= 0 and b > 0:
        return a // b
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


@lru_cache(maxsize=4)
def _data_for_schema(norm_schema: str) -> dict:
    if norm_schema == BASE_SCHEMA:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return placement_data(norm_schema)


def data(schema: str | None = None) -> dict:
    """The extracted crforge data (cached by normalized schema id)."""
    return _data_for_schema(normalize_schema(schema))


class _Arena:
    def __init__(self, d: dict):
        tm = d["tilemap"]
        self.w = int(tm["width"])
        self.h = int(tm["height"])
        self.bits = list(tm["bits"])
        self.hw = self.w >> 1
        self.hh = self.h >> 1
        s = d["schema"]
        self.cols, self.rows = int(s["cols"]), int(s["rows"])
        self.tiles = self.cols * self.rows
        self.width_units, self.height_units = int(s["width_units"]), int(s["height_units"])
        self.tile_units = int(s["tile_units"])
        self.game_tiles = {seat: self._game_tiles(seat) for seat in (0, 1)}
        ext = d.get("game_tiles")
        if ext is not None:
            for seat in (0, 1):
                if list(self.game_tiles[seat]) != list(ext[str(seat)]):
                    raise ValueError("seat-frame mapping disagrees with crforge's Schema.gameX/gameY")
        self._cell_ok: dict[tuple[bool, bool], list[bool]] = {}

    def to_seat_x(self, seat: int, x: int) -> int:
        return self.width_units - x if seat == 0 else x

    def to_seat_y(self, seat: int, y: int) -> int:
        return y if seat == 0 else self.height_units - y

    def _game_tiles(self, seat: int) -> np.ndarray:
        out = np.zeros(self.tiles, dtype=np.int64)
        tu = self.tile_units
        for row in range(self.rows):
            for col in range(self.cols):
                gx = self.to_seat_x(seat, col * tu + tu // 2)
                gy = self.to_seat_y(seat, row * tu + tu // 2)
                out[row * self.cols + col] = _jdiv(gy, tu) * self.cols + _jdiv(gx, tu)
        return out

    def cell_ok(self, water_ok: bool, buildings_ok: bool) -> list[bool]:
        """MapCheck.cellOk for every 500-unit cell, for a card's two flags."""
        key = (water_ok, buildings_ok)
        got = self._cell_ok.get(key)
        if got is None:
            got = []
            for bits in self.bits:
                if bits & _WATER:
                    got.append(water_ok)
                else:
                    got.append((bits & _NOT_PLACEABLE) == 0 or buildings_ok)
            self._cell_ok[key] = got
        return got


@lru_cache(maxsize=1)
def arena() -> _Arena:
    return _Arena(data())


# -- the card: which row a play is searched as ---------------------------------------------------

def card_entry(card_name: str, *, schema: str | None = None) -> dict:
    cards = data(schema)["cards"]
    if card_name not in cards:
        raise KeyError(f"no deck card row {card_name!r} in the crforge tables")
    return cards[card_name]


def form_row(card_name: str, form: int, *, schema: str | None = None) -> str:
    """The row a play of a deck card in a form is placed as (``MatchCard.formRow``): the card's row
    in that form, else the card itself."""
    entry = card_entry(card_name, schema=schema)
    if form not in (0, 1, 2):
        raise ValueError(f"form is 0, 1 or 2, not {form!r}")
    if form == 0:
        return card_name
    row = entry["forms"].get(str(form))
    return row or card_name


def form_cost(card_name: str, form: int, *, schema: str | None = None) -> int:
    """The cost the client's try reads for a plain/evolved/hero play: the cost of the row it is
    cast as (``EvolutionItem.cost``), e.g. an evolved row may cost other than the card."""
    entry = card_entry(card_name, schema=schema)
    row = form_row(card_name, form, schema=schema)
    if row == card_name:
        return int(entry["cost"])
    return int(entry["form_costs"][str(form)])


def variant_option(card_name: str, free_elixir: int, full_bar_ms: int) -> dict:
    """The option a variant card (the Merge Maiden) is played as (``SpellVariant.pick``): the first
    whose trigger the free elixir reaches, else the last.

    :param free_elixir: the king's elixir less the promised costs (``promised * 10000``), in
        ten-thousandths, as ``LadderMatch.pickOption`` reads it
    :param full_bar_ms: the milliseconds a full bar takes now (28000 at 1x, 14000 at 2x, 9300 at 3x; the env header's full_bar_ms)
    """
    entry = card_entry(card_name)
    v = entry.get("variant")
    if not v:
        raise ValueError(f"{card_name} is not a variant card")
    max_mana = int(data()["client_try"]["max_mana"])
    scale = int(data()["client_try"]["elixir_scale"])
    free = 0 if free_elixir <= 0 else min(free_elixir, max_mana * scale) // 100
    free *= 100
    ms_per_elixir = _jdiv(full_bar_ms, max_mana)
    options = v["options"]
    for opt in options[:-1]:
        mana = free
        if v["use_projected_time_summon"] and ms_per_elixir != 0 and opt["precast_pending_time_ms"] >= 1:
            mana += _jdiv(opt["precast_pending_time_ms"], ms_per_elixir)
        if mana >= opt["trigger"]:
            return opt
    return options[-1]


def mirror_search_row(last_card: str | None, last_field: int = 0, mirror_evolved: bool = False,
                      last_option_row: str | None = None, excluded_evolutions: Iterable[str] = ()) -> str | None:
    """The row the screen's search places a Mirror as (``LadderMatch.mirrorItem(...).repeats()``):
    None when the king has no last card (the Mirror's slot is then closed, refusal NO_TILE).

    :param last_card: the deck card row of the side's last play that was not a Mirror
    :param last_field: the form that play was given with (0 plain, 1 evolved, 2 hero)
    :param mirror_evolved: whether this Mirror's own play would be evolved (an evolution-slot
        Mirror whose count has reached its evolved row's DarkElixirCost)
    :param last_option_row: for a last card that is a variant card, the option row it was played as
    :param excluded_evolutions: evolved rows the side's player data excludes (empty in training)

    Training also intersects (logical AND) the tiles of a second row when the Mirror's item repeats
    an own play still waiting to run that is not the king's last card (``PlayerCommands.tryCard``'s
    ``itemCard``); pass both rows to :func:`landing_tiles_rows` then.
    """
    if last_card is None:
        return None
    entry = card_entry(last_card)
    root = bool(entry["mirror_uses_root_spell"])
    evolved = entry["forms"].get("1")
    if mirror_evolved and evolved and evolved not in set(excluded_evolutions):
        if not root:
            raise ValueError(f"an evolved Mirror of {last_card} (MirrorUsesRootSpell false): not modelled by crforge")
        return evolved
    if last_field == FORM_HERO:
        return form_row(last_card, FORM_HERO)
    if entry.get("variant"):
        if root:
            raise ValueError(f"a Mirror of the variant card {last_card} as itself: not modelled by crforge")
        if last_option_row is None:
            raise ValueError(f"a Mirror of {last_card} needs the option row it was played as")
        return last_option_row
    if not root and last_field != 0:
        raise ValueError(f"a Mirror of the evolved play of {last_card} as its evolved row: not modelled by crforge")
    return last_card


def search_rows(card_name: str, form: int, *, mirror_repeats: Sequence[str] | None = None,
                variant_free_elixir: int | None = None, full_bar_ms: int | None = None,
                schema: str | None = None) -> list[str]:
    """The rows the screen's placement search is handed for a play (``PlayerCommands.searchCards``),
    whose landing tiles are ANDed: the card's row in its form; a Mirror's repeated row(s); a variant
    card's picked option."""
    entry = card_entry(card_name, schema=schema)
    if entry.get("mirror"):
        if not mirror_repeats:
            raise ValueError("a Mirror is searched as the card it repeats: pass mirror_repeats "
                             "(see mirror_search_row); with no last card its slot is closed")
        return list(mirror_repeats)
    if entry.get("variant"):
        opts = entry["variant"]["options"]
        if variant_free_elixir is None or full_bar_ms is None:
            rows = [o["spell"] for o in opts]
            tiles = [_deploy(r, schema=schema) for r in rows]
            if all(_placement_key(t) == _placement_key(tiles[0]) for t in tiles):
                return [rows[0]]  # every option is placed alike: the pick does not matter
            raise ValueError(f"{card_name}'s options place differently: pass variant_free_elixir and full_bar_ms")
        return [variant_option(card_name, variant_free_elixir, full_bar_ms)["spell"]]
    return [form_row(card_name, form, schema=schema)]


def _deploy(row: str, *, schema: str | None = None) -> dict:
    d = data(schema)["deploy"].get(row)
    if d is None:
        raise KeyError(f"no placeable card row {row!r}")
    if "error" in d:
        raise ValueError(f"crforge refuses {row}: {d['error']}")
    return d


def _placement_key(d: dict) -> tuple:
    return tuple(d[k] for k in ("character_snap", "search_footprint", "snap_building_even", "deploy_w_tile_margin",
                                "can_deploy_on_enemy_side", "can_place_on_buildings", "can_place_on_water",
                                "full_lane_deploy", "deploy_start_y", "deploy_end_y"))


# -- the field -----------------------------------------------------------------------------------

def _mask_entities(field: Iterable[dict], seat: int) -> list[tuple]:
    """The field as MaskEntity tuples in GAME units: (alive, side, x, y, summonerTower, king,
    building, noDeployW, noDeployH, footprint); entities the mask does not read are dropped."""
    a = arena()
    units = data()["mask_units"]
    others = _other_units()
    out = []
    for e in field:
        name = e["name"]
        u = units.get(name)
        if u is None:
            if name not in others:
                raise KeyError(f"unknown unit row {name!r} in the field")
            continue
        if not e.get("alive", True):
            continue
        rel = int(e["side"])
        if rel not in (0, 1):
            raise ValueError("field side is 0 (own) or 1 (enemy)")
        side = seat if rel == 0 else 1 - seat
        gx = a.to_seat_x(seat, int(e["x"]))
        gy = a.to_seat_y(seat, int(e["y"]))
        out.append((True, side, gx, gy, u["summoner_tower"], u["king"], u["building"],
                    u["no_deploy_w"], u["no_deploy_h"], u["footprint"]))
    return out


@lru_cache(maxsize=1)
def _other_units() -> frozenset:
    return frozenset(data()["other_units"]) | frozenset(data().get("unit_errors", {}))


# -- DeployMask.build ----------------------------------------------------------------------------

def deploy_mask(d: dict, side: int, entities: Sequence[tuple]) -> list[bool]:
    """``PlacementSearch.mask`` -> ``DeployMask.build``: one flag per 1000-unit game tile, row-major
    (18 x 32), True for open. ``entities`` as :func:`_mask_entities` gives them, in game units."""
    a = arena()
    stride, rows = a.hw, a.hh
    own_team0 = (side & 1) == 0
    enemy_ok = bool(d["can_deploy_on_enemy_side"])
    on_buildings = bool(d["can_place_on_buildings"])
    touchdown = False
    full_lane = bool(d["full_lane_deploy"])
    start_y, end_y = int(d["deploy_start_y"]), int(d["deploy_end_y"])
    grid = [True] * max(stride * rows, 0)
    # rowLimits
    if end_y != start_y:
        if start_y >= 1 and stride >= 1:
            for r in range(min(start_y, rows)):
                grid[r * stride:(r + 1) * stride] = [False] * stride
        first = rows if end_y == 0 else end_y
        if rows - first > 0 and stride >= 1:
            for r in range(first, rows):
                grid[r * stride:(r + 1) * stride] = [False] * stride
    same_rows = start_y == end_y
    for e in entities:
        alive, eside, x, y, summoner_tower, summoner, building, ndw, ndh, fp = e
        if not (alive and (building or summoner)):  # DeployMask.reads
            continue
        team = 2 if eside == 100 else eside & 1
        enemy = (team == 0) != own_team0
        box = None
        decided = False
        if on_buildings:
            to_box = (same_rows and enemy) if summoner else (same_rows and enemy and summoner_tower)
            if to_box and not enemy_ok:
                box = (ndw, ndh - 12 if touchdown else ndh)
                decided = True
            elif building or ndw > 0:
                decided = True  # no box
        if not decided:
            if same_rows and enemy and ndw >= 1 and not enemy_ok:
                box = (ndw, ndh - 12 if touchdown else ndh)
            else:
                box = (fp, fp)
        if box is None:
            continue
        bw, bh = box
        if bw == 0:
            continue
        r0 = _jdiv(y - 500 * bh, 1000)
        r1 = _jdiv(y + 500 * bh, 1000)
        c0 = _jdiv(x - 500 * bw, 1000)
        c1 = _jdiv(x + 500 * bw, 1000)
        if r0 >= r1 or c0 >= c1:
            continue
        for r in range(r0, r1):
            if r < 0 or r >= rows:
                continue
            for c in range(c0, c1):
                if 0 <= c < stride:
                    grid[r * stride + c] = False
    if full_lane:
        for r in range(rows):
            if not all(grid[r * stride:(r + 1) * stride]):
                grid[r * stride:(r + 1) * stride] = [False] * stride
    return grid


# -- PlacementSearch.landingTiles ----------------------------------------------------------------

def _snapped(d: dict, v: int) -> int:
    if d["character_snap"]:
        t = _jdiv(v, 1000) * 1000
        return t if d["snap_building_even"] else t + 500
    return _jdiv(v, 1000) * 1000 + 500


def _legal(d: dict, mask: list[bool], cell_ok: list[bool], fp: int, margin: int, px: int, py: int,
           hw: int | None = None, hh: int | None = None, w: int | None = None) -> bool:
    if hw is None or hh is None or w is None:
        a = arena()
        hw, hh, w = a.hw, a.hh, a.w
    half = 500 * fp
    lo_x = px - half
    hi_x = px + half
    lo_y = py - half
    hi_y = py + half
    xlo = lo_x // 1000 if lo_x >= 0 else -((-lo_x) // 1000)
    xhi = hi_x // 1000 if hi_x >= 0 else -((-hi_x) // 1000)
    ylo = lo_y // 1000 if lo_y >= 0 else -((-lo_y) // 1000)
    yhi = hi_y // 1000 if hi_y >= 0 else -((-hi_y) // 1000)
    if xlo >= xhi:
        return True
    available = max(hh, ylo) - ylo
    for col in range(xlo, xhi):
        if ylo >= yhi:
            continue
        if col < margin or col >= hw - margin:
            return False
        if lo_y < -999:
            return False
        left = available
        c2 = col << 1
        for row in range(ylo, yhi):
            if left == 0:
                return False
            if not mask[row * hw + col]:
                return False
            r2w = (row << 1) * w + c2
            if not (cell_ok[r2w] and cell_ok[r2w + 1]
                    and cell_ok[r2w + w] and cell_ok[r2w + w + 1]):
                return False
            left -= 1
    return True


def game_landing_tiles(row: str, side: int, entities: Sequence[tuple], *, schema: str | None = None) -> list[bool]:
    """``PlacementSearch.landingTiles(map, card, PlacementSearch.mask(map, card, side, field))`` for
    one card row, in the GAME frame (row-major, 18 x 32), entities in game units."""
    norm = normalize_schema(schema)
    key = (row, side, tuple(entities), norm)
    try:
        hash(key)
    except TypeError:
        return _game_landing_tiles(row, side, key[2], schema=norm)
    # Store immutable results; callers may edit their own mask without changing future reads.
    return list(_game_landing_tiles_cached(*key))


@lru_cache(maxsize=512)
def _game_landing_tiles_cached(row: str, side: int, entities: tuple, schema: str = BASE_SCHEMA) -> tuple:
    return tuple(_game_landing_tiles(row, side, entities, schema=schema))


@lru_cache(maxsize=512)
def _seat_landing_tiles_cached(row: str, seat: int, entities: tuple, schema: str = BASE_SCHEMA) -> np.ndarray:
    a = arena()
    arr = np.asarray(_game_landing_tiles_cached(row, seat, entities, schema), dtype=np.bool_)[a.game_tiles[seat]]
    arr.flags.writeable = False
    return arr


def _game_landing_tiles(row: str, side: int, entities: Sequence[tuple], *, schema: str | None = None) -> list[bool]:
    d = _deploy(row, schema=schema)
    a = arena()
    mask = deploy_mask(d, side, entities)
    cell_ok = a.cell_ok(bool(d["can_place_on_water"]), bool(d["can_place_on_buildings"]))
    fp = int(d["search_footprint"])
    margin = int(d["deploy_w_tile_margin"])
    hw, hh, w = a.hw, a.hh, a.w
    lands = [False] * (hw * hh)
    xs = [_snapped(d, col * 1000 + 500) for col in range(hw)]
    for r in range(hh):
        sy = _snapped(d, r * 1000 + 500)
        row_off = r * hw
        for c in range(hw):
            lands[row_off + c] = _legal(d, mask, cell_ok, fp, margin, xs[c], sy, hw, hh, w)
    return lands


def landing_tiles_rows_prepared(rows: Sequence[str], entities: tuple, seat: int = 0, *, schema: str | None = None) -> np.ndarray:
    """Seat-frame landing tiles for pre-filtered game-unit MaskEntity tuples (read-only when cached)."""
    if seat not in (0, 1):
        raise ValueError("seat is 0 or 1")
    norm = normalize_schema(schema)
    a = arena()
    if not rows:
        return np.zeros(a.tiles, dtype=np.bool_)
    if len(rows) == 1:
        try:
            hash(entities)
        except TypeError:
            own = np.asarray(_game_landing_tiles(rows[0], seat, entities, schema=norm), dtype=np.bool_)
            return own[a.game_tiles[seat]]
        return _seat_landing_tiles_cached(rows[0], seat, entities, norm)
    lands = None
    for row in rows:
        own = np.asarray(game_landing_tiles(row, seat, entities, schema=norm), dtype=np.bool_)
        lands = own if lands is None else (lands & own)
    return lands[a.game_tiles[seat]]


def landing_tiles_rows(rows: Sequence[str], field: list[dict], seat: int = 0, *, schema: str | None = None) -> np.ndarray:
    """The seat-frame landing tiles of a play whose search is handed ``rows`` (a tile is open when
    every row lands on it, ``LadderEnv.landingTiles``): bool[576]."""
    if seat not in (0, 1):
        raise ValueError("seat is 0 or 1")
    entities = tuple(_mask_entities(field, seat))
    out = landing_tiles_rows_prepared(rows, entities, seat, schema=schema)
    return out.copy() if not out.flags.writeable else out


def landing_tiles(card_name: str, form: int, field: list[dict], seat: int = 0, *, schema: str | None = None, **kw) -> np.ndarray:
    """Training's legal tiles for a play of a deck card in a form against the field the seat sees:
    a numpy bool array of 576 (32 rows x 18 cols) in the SEAT frame, row-major, row 0 = the player's
    own back line, x to the right of the player's screen; True where the card lands unmoved.

    :param card_name: the deck card's row name (the vocabulary name, e.g. ``Archer``, ``BarbLog``)
    :param form: 0 plain, 1 evolved, 2 hero (the app's ``hand_form``)
    :param field: alive buildings and king/princess towers the player sees, see the module doc
    :param seat: the game side the player plays (the app's ``own``), 0 or 1
    :param kw: ``mirror_repeats`` for the Mirror, ``variant_free_elixir``/``full_bar_ms`` for the
        Merge Maiden when its options place differently (see :func:`search_rows`)

    It does not apply the client's try: a slot whose try refuses is closed whole (``client_try_ok``).
    """
    return landing_tiles_rows(search_rows(card_name, form, schema=schema, **kw), field, seat, schema=schema)


def opening_field(seat: int = 0) -> list[dict]:
    """The six towers of a fresh battle (the default princess towers) as a seat's ``field``."""
    a = arena()
    out = []
    for t in data()["opening_field"]:
        out.append(dict(name=t["name"], side=0 if t["side"] == seat else 1,
                        x=a.to_seat_x(seat, t["x"]), y=a.to_seat_y(seat, t["y"]), alive=True))
    return out


# -- the client's try ----------------------------------------------------------------------------

START_COOLDOWN_TICKS = None  # filled from the data on first use (90 for 16.635.8)


def client_try(elixir: int, tick: int, cost: int, *, promised: int = 0, card_pending: bool = False,
               in_hand: bool = True, king_alive: bool = True, match_over: bool = False) -> str:
    """The client's try of a card play (``PlayerCommands.tryCard`` with ``LadderMatch.gate``), in its
    order; returns ``"NONE"`` when the slot is offered, else the refusal's name.

    1. ``NOT_IN_HAND``: the slot is empty.
    2. ``CARD_PENDING``: a play of this deck card given from the seat is still waiting to run
       (given and not yet run: within ``play_delay_ticks`` = 20 ticks of its stamp). The screen
       does not offer it again.
    3. ``MATCH_OVER``: the match is decided.
    4. ``KING_DEAD``: the side's king tower is dead.
    5. ``START_COOLDOWN``: ``tick < start_cooldown_ticks`` (90 ticks = 4500 ms, the global
       LOGIC_BATTLE_START_COOLDOWN, Ladder's row leaves it empty). ``tick`` is crforge's battle tick
       counter (``battle.getTick()``, the number of the next step; 20 ticks a second). The env's
       mask makes the same test before it looks at any slot: ``tick >= start_cooldown_ticks``.
    6. ``NOT_ENOUGH_ELIXIR``: ``max(elixir // 10000 - promised, 0) >= cost`` must hold, with
       ``elixir`` the king's elixir in ten-thousandths (``MatchSide.wholeElixir`` truncates to whole
       elixir FIRST), ``promised`` the whole elixir of the seat's own plays given and not yet run
       (and of plays refused at their run, for 60 ticks), ``cost`` the whole cost of the row the
       play is cast as (an evolved / hero row's own ManaCost, ``form_cost``; a Mirror's item cost
       is the Mirror's cost plus the repeated card's, capped at 10; the Merge Maiden's the picked
       option's). There is no fractional margin: 3.0000 elixir passes a 3-cost card, 2.9999 fails.
    7. ``NO_TILE``: a Mirror whose king has no last card.

    Training also refuses, as "not modelled", a few rare plays the battle core does not model (a
    Mirror and another play given in one tick, a second play of an evolution slot's card due before
    the first runs, ...); those are not ported.
    """
    global START_COOLDOWN_TICKS
    ct = data()["client_try"]
    if START_COOLDOWN_TICKS is None:
        START_COOLDOWN_TICKS = int(ct["start_cooldown_ticks"])
    if not in_hand:
        return "NOT_IN_HAND"
    if card_pending:
        return "CARD_PENDING"
    if match_over:
        return "MATCH_OVER"
    if not king_alive:
        return "KING_DEAD"
    if tick < START_COOLDOWN_TICKS:
        return "START_COOLDOWN"
    whole = _jdiv(int(elixir), int(ct["elixir_scale"]))
    if max(whole - int(promised), 0) < int(cost):
        return "NOT_ENOUGH_ELIXIR"
    return "NONE"


def client_try_ok(elixir: int, tick: int, cost: int, **kw) -> bool:
    """Whether the client's try passes (see :func:`client_try`)."""
    return client_try(elixir, tick, cost, **kw) == "NONE"


@lru_cache(maxsize=None)
def row_cost(row: str) -> int:
    """The ManaCost of any card row a play can be cast as: a deck card, a form row, a variant option."""
    for name, entry in data()["cards"].items():
        if name == row:
            return int(entry["cost"])
        for form, r in entry["forms"].items():
            if r == row and entry["form_costs"].get(form) is not None:
                return int(entry["form_costs"][form])
        for opt in (entry.get("variant") or {}).get("options", []):
            if opt["spell"] == row:
                return int(opt["cost"])
    raise KeyError(f"no cost for card row {row!r}")


def mirror_cost(repeated_row: str | None) -> int:
    """A Mirror play's item cost (``LadderMatch.mirrorItem``): the Mirror's cost plus the repeated
    row's, never more than MAX_MANA (10); the Mirror's own cost when there is no last card."""
    own = int(card_entry("Mirror")["cost"])
    if repeated_row is None:
        return own
    return min(own + row_cost(repeated_row), int(data()["client_try"]["max_mana"]))


def play_cost(card_name: str, form: int, *, mirror_repeats: Sequence[str] | None = None,
              variant_free_elixir: int | None = None, full_bar_ms: int | None = None) -> int:
    """The whole-elixir cost the client's try checks for a play of a hand slot's card."""
    entry = card_entry(card_name)
    if entry.get("mirror"):
        return mirror_cost(mirror_repeats[0] if mirror_repeats else None)
    if entry.get("variant"):
        if variant_free_elixir is None or full_bar_ms is None:
            raise ValueError("a variant card's cost is its picked option's: pass variant_free_elixir and full_bar_ms")
        return int(variant_option(card_name, variant_free_elixir, full_bar_ms)["cost"])
    return form_cost(card_name, form)


def slot_mask(card_name: str, form: int, field: list[dict], seat: int, *, elixir: int, tick: int,
              promised: int = 0, card_pending: bool = False, **kw) -> np.ndarray:
    """One hand slot's 576 play actions as training opens them: all closed unless the client's try
    passes, then the landing tiles. ``promised`` is whole elixir; ``kw`` as :func:`landing_tiles`.
    The variant pick reads ``elixir - promised * 10000``."""
    if card_entry(card_name).get("variant") and "variant_free_elixir" not in kw:
        kw["variant_free_elixir"] = elixir - promised * int(data()["client_try"]["elixir_scale"])
    cost = play_cost(card_name, form, **kw)
    closed = np.zeros(arena().tiles, dtype=np.bool_)
    if not client_try_ok(elixir, tick, cost, promised=promised, card_pending=card_pending):
        return closed
    if card_entry(card_name).get("mirror") and not kw.get("mirror_repeats"):
        return closed  # NO_TILE: a Mirror with no last card
    return landing_tiles(card_name, form, field, seat, **kw)
