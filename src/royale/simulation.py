"""One interface to every battle simulator, and headless policy evaluation on it.

A policy gets a SeatView and a random generator and answers with a Play or None (wait). A SeatView holds only what
the player of that seat sees on a real screen: never the opponent's hand and never their real elixir. Their elixir is
estimated from the plays that were visible, as on a phone. Both seats see the arena from their own side: tile x 0..17
from the left, y 0..31 from our back edge.

    python -m royale.simulation status
    python -m royale.simulation bench --engine cpp --battles 20
    python -m royale.simulation evaluate --engine cpp --policy board --opponent random --seeds 10

CRForge is the primary engine and the C++ engine the alternative. The engine is always named by the caller: one that
cannot run says why (EngineUnavailable) and is never replaced by the other. Simulators are not interchangeable: every
report names its backend, and results of two backends are never merged.
"""
import argparse
import json
import math
import os
import random
import sys
import time
import weakref
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "seat-view/1"
WIDTH, HEIGHT = 18, 32
DECISION_TICKS = 10                                   # one decision a second on the C++ engine (10 ticks a second)
ELIXIR_PER_TICK = 0.035                               # the C++ engine's own rate at x1
HAND_DELAY_TICKS = 20                                 # a card that just came into the hand cannot be played yet
CRFORGE = Path(os.environ.get("CLASH_FARMER_CRFORGE", "C:/AI/External-Survey/voonhous_crforge"))
CRFORGE_PYTHON = Path(os.environ.get("CLASH_FARMER_CRFORGE_PYTHON", "C:/AI/crforge-venv/Scripts/python.exe"))
CRFORGE_CACHE = Path(os.environ.get("CLASH_FARMER_CRFORGE_CACHE", "C:/AI/crforge-cache"))
CRFORGE_THREADS = max(1, min(8, (os.cpu_count() or 2) // 2))


# The app puts its own Python's libraries on these (gpu_setup, ort_gpu, trt_engine). Another Python that finds them
# loads a PyTorch built for a different version of Python, and does not start.
OTHER_PYTHON = ("PYTHONPATH", "PYTHONHOME")


class EngineUnavailable(RuntimeError):
    """The engine that was asked for cannot play battles on this PC."""


class SimulationFault(RuntimeError):
    """The engine stopped a battle with no result: never counted as a win, a loss or a draw."""


@dataclass(frozen=True)
class Play:
    slot: int                                         # 0-3 a card of the hand, 4 and 5 a hero's or champion's ability
    x: int
    y: int


@dataclass(frozen=True)
class UnitSeen:
    mine: bool
    card: str
    x: float
    y: float
    life: float
    flying: bool
    building: bool
    deploying: bool
    age: float


@dataclass(frozen=True)
class CardInHand:
    slot: int
    card: str
    cost: int
    ready: bool                                       # enough elixir, and not still coming into the hand


@dataclass(frozen=True)
class SeatView:
    seconds: float
    elixir: float
    opponent_elixir_estimate: float
    hand: tuple
    units: tuple
    our_towers: tuple                                 # life left 0..1: left, right, king
    their_towers: tuple
    legal: object                                     # legal(slot, x, y) -> bool
    tiles: object                                     # tiles(slot) -> the legal tiles as WIDTH * HEIGHT booleans
    schema: str = SCHEMA

    @property
    def playable(self):
        return tuple(c for c in self.hand if c.ready)


class ElixirEstimate:
    """A side's elixir from the clock and the cards it was seen playing."""

    def __init__(self, start=5.0):
        self.value = start

    def advance(self, ticks, multiplier, spent=0.0):
        self.value = max(0.0, self.value - spent)
        for i in range(ticks):
            self.value = min(10.0, self.value + ELIXIR_PER_TICK * multiplier(i))


class Battle:
    """What every engine's battle shares: many of them are opened and stepped together."""

    fault = None                                      # why the engine stopped it with no result

    @classmethod
    def many(cls, jobs):
        """[(decks, seed)] -> battles, None for one the engine refused to start."""
        out = []
        for decks, seed in jobs:
            try:
                out.append(cls(decks, seed))
            except SimulationFault:
                out.append(None)
        return out

    @classmethod
    def step_many(cls, fights, plays, ticks):
        for fight, acts in zip(fights, plays):
            if not fight.done and fight.fault is None:
                fight.step(acts, ticks)


class CppBattle(Battle):
    """A whole battle on the C++ engine (third_party/clash_royale_env, MIT)."""

    backend = "cpp"
    FRAME, DECISION = 2, DECISION_TICKS                # ticks shown as one picture, ticks between decisions

    def __init__(self, decks, seed):
        from royale import engine
        self.E, self.m = engine, engine.module()
        if not engine.selftest():
            raise EngineUnavailable(f"C++ engine: {engine._S['why']}")
        known = engine.card_ids()
        ids = []
        for deck in decks:
            missing = [c for c in deck if c not in known]
            if missing or len(set(deck)) != 8:
                raise ValueError(f"The C++ engine cannot play this deck exactly: {missing or deck}")
            ids.append(engine._deck_ids(self.m, list(deck)))
            if set(ids[-1]) != {known[c][0] for c in deck}:
                raise ValueError(f"The C++ engine changed this deck: {deck}")
        self.names = {i: n for n, t in known.items() for i in t if i is not None}
        engine._set_levels(self.m)                    # the live bot's level difference must not leak in here
        self.env = self.m.ClashRoyaleEnv(ids[0], ids[1], 3600)
        self.env.seed(int(seed))
        self.env.reset()
        self.estimates = [ElixirEstimate(), ElixirEstimate()]
        self.first, self.plays, self.refused, self.done = {}, [0, 0], [0, 0], False
        self.ready_at = [[0] * 4, [0] * 4]

    @property
    def tick(self):
        return self.env.get_current_tick()

    def _point(self, seat, x, y):
        return (float(x), float(y + 1)) if seat == 0 else (float(17 - x), float(32 - y))

    def _life(self, team, slot):
        return max(0.0, min(1.0, self.env.get_tower_hp(team, slot) / max(1, self.env.get_tower_max_hp(team, slot))))

    def view(self, seat):
        env, other, tick = self.env, 1 - seat, self.tick
        units = []
        for u in env.get_units():
            if u.tower or u.team not in (0, 1) or u.card_id not in self.names:
                continue
            born = self.first.setdefault(u.id, tick)
            full = self.E._max_hp(self.m, u.card_id) or max(1.0, u.hp)
            x, y = (u.x + 0.5, u.y - 0.5) if seat == 0 else (17.5 - u.x, 32.5 - u.y)
            units.append(UnitSeen(u.team == seat, self.names[u.card_id], x, y, max(0.0, min(1.0, u.hp / full)),
                                  bool(u.flying), bool(u.building), u.deploy_ticks > 0, (tick - born) / 10.0))
        elixir = env.get_elixir_for_team(seat)
        native = list(env.get_hand_for_team(seat))
        hand = []
        for slot, cid in enumerate(native):
            if cid in self.names:
                cost = int(self.m.get_card_info(cid)["cost"])
                hand.append(CardInHand(slot, self.names[cid], cost, cost <= elixir + 1e-6 and tick >= self.ready_at[seat][slot]))
        left, right = (1, 2) if seat == 0 else (2, 1)

        def legal(slot, x, y):
            return (0 <= slot < len(native) and 0 <= x < WIDTH and 0 <= y < HEIGHT
                    and bool(env.is_valid_placement(native[slot], *self._point(seat, x, y), seat)))
        def tiles(slot):
            return [legal(slot, n % WIDTH, n // WIDTH) for n in range(WIDTH * HEIGHT)]
        return SeatView(tick / 10.0, elixir, self.estimates[other].value, tuple(hand), tuple(units),
                        tuple(self._life(seat, s) for s in (left, right, 0)),
                        tuple(self._life(other, s) for s in (left, right, 0)), legal, tiles)

    def step(self, plays, ticks=DECISION_TICKS):
        """plays: (seat 0's Play or None, seat 1's)."""
        if self.done:
            raise RuntimeError("the battle is over")
        args = []
        for seat, play in enumerate(plays):
            if play is None:
                args += [-1, 0.0, 0.0]
                continue
            x, y = self._point(seat, play.x, play.y)
            # seat 1 gives the engine its own-side y; x stays in world coordinates
            args += [play.slot, x, y if seat == 0 else self.env.BOARD_HEIGHT - 1 - y]
        tick = self.tick
        before = [self.env.get_elixir_spent(t) for t in (0, 1)]
        self.done = bool(self.env.step_self_play_fast(*args, ticks).done)
        for seat in (0, 1):
            spent = self.env.get_elixir_spent(seat) - before[seat]
            self.estimates[seat].advance(self.tick - tick, lambda i: self.m.elixir_multiplier_at_tick(tick + i), spent)
            if plays[seat] is not None:
                (self.plays if spent > 0 else self.refused)[seat] += 1
                if spent > 0:
                    self.ready_at[seat][plays[seat].slot] = tick + HAND_DELAY_TICKS

    def winner(self):
        """0, 1 or None (draw): towers standing, then the lowest tower, as in the game."""
        alive = [self.env.get_towers_alive(t) for t in (0, 1)]
        if alive[0] != alive[1]:
            return 0 if alive[0] > alive[1] else 1
        low = [min(self.env.get_tower_hp(t, s) for s in (0, 1, 2) if self.env.get_tower_hp(t, s) > 0) if alive[t]
               else 0 for t in (0, 1)]
        return None if low[0] == low[1] else 0 if low[0] > low[1] else 1


# A deck is eight of our card names. A card in an evolution or a hero slot carries ":evo" or ":hero", and a ninth entry
# "tower:cannon" names a tower troop other than the princesses.
FORMS = {"evo": 1, "hero": 2}
TOWERS = {"princess": "King_PrincessTowers", "cannon": "King_CannonTowers", "duchess": "King_KnifeTowers",
          "chef": "King_ChefTowers"}
TOWER_TROOPS = {"PrincessTower": 159_000_000, "Cannoneer": 159_000_001, "DaggerDuchess": 159_000_002,
                "ChefTower": 159_000_004}
CHAMPIONS = ("skeleton_king", "archer_queen", "golden_knight", "mighty_miner", "monk", "little_prince", "goblinstein",
             "boss_bandit")


def deck_parts(deck):
    """-> (eight card names, their forms 0/1/2, the tower troop)."""
    tower, cards, forms = "princess", [], []
    for entry in deck:
        name, _, extra = str(entry).partition(":")
        if name == "tower":
            if extra not in TOWERS:
                raise ValueError(f"Unknown tower troop: {extra}")
            tower = extra
            continue
        if extra and extra not in FORMS:
            raise ValueError(f"Unknown card form: {entry}")
        cards.append(name)
        forms.append(FORMS.get(extra, 0))
    if len(cards) != 8:
        raise ValueError(f"A deck has eight cards: {list(deck)}")
    return cards, forms, tower


def cards_of(deck):
    return deck_parts(deck)[0]


def played_card(view, act):
    return "ability" if act.slot >= 4 else next(c.card for c in view.hand if c.slot == act.slot)


def _card_key(name):
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def crforge_tables():
    """The folder of the game tables of the data version this CRForge is built against."""
    lock = CRFORGE / "crforge-data.lock"
    if not lock.is_file():
        return None
    version = next((line[8:].strip() for line in lock.read_text(encoding="utf-8").splitlines()
                    if line.startswith("version=")), "")
    folder = CRFORGE_CACHE / "tables" / version
    return folder if version and (folder / "build.properties").is_file() else None


def data_version(engine):
    """Which version of the game an engine plays, where it says so."""
    folder = crforge_tables() if engine == "crforge" else None
    return folder.name if folder else None


class CRForgeCards:
    """Our card names and CRForge's rows, joined by the game's own card ids, never by guessing at names."""

    def __init__(self, tables):
        from royale.brain import cards_db
        from royale.deck_catalog import EXTRA_CARD_IDS
        ids = {v.get("id") or EXTRA_CARD_IDS.get(_card_key(c)): c for c, v in cards_db().items()}
        self.row, unit_cards, brought = {}, {}, {}
        self.number = {}                               # every card row -> the game's card id
        self.forms, self.form = {}, {}                 # card -> the forms it has; a form's unit -> 1 or 2
        base = {}                                      # a form's row -> its card's row
        for table in ("spells_characters", "spells_buildings", "spells_other"):
            data = json.loads((Path(tables) / f"{table}.json").read_text(encoding="utf-8"))
            for name, row in data["rows"].items():
                number = self.number[name] = data["id"] * 1_000_000 + row["index"]
                for key in ("SummonCharacter", "SummonCharacterSecond", "Projectile", "AreaEffectObject"):
                    if row["columns"].get(key):
                        brought.setdefault(row["columns"][key], []).append((row["columns"].get("ManaCost") or 99, number))
                card = ids.get(data["id"] * 1_000_000 + row["index"])
                for form in row["columns"].get("EvolvedSpells") or ():
                    base[form] = name
                    self.forms.setdefault(card, set()).add(1 if form.endswith("_EV1") else 2)
                if card is None:
                    continue
                self.row[card] = name
                columns = row["columns"]
                for key in ("SummonCharacter", "SummonCharacterSecond"):
                    if columns.get(key):
                        unit_cards.setdefault(columns[key], []).append((columns.get("ManaCost") or 99, card))
        self.card, plain = {name: card for card, name in self.row.items()}, set(brought)
        for table, code in (("spells_evolved", 1), ("spells_hero_form", 2)):
            path = Path(tables) / f"{table}.json"
            rows = json.loads(path.read_text(encoding="utf-8"))["rows"] if path.is_file() else {}
            for name, row in rows.items():
                if base.get(name) not in self.number:
                    continue
                columns, cost = row["columns"], row["columns"].get("ManaCost") or 99
                number = self.number[name] = self.number[base[name]]
                for key in ("SummonCharacter", "SummonCharacterSecond", "Projectile", "AreaEffectObject"):
                    if columns.get(key):
                        brought.setdefault(columns[key], []).append((cost, number))
                if columns.get("SummonCharacter"):
                    unit = columns["SummonCharacter"]
                    self.form.setdefault(unit, code)
                    if base[name] in self.card:
                        unit_cards.setdefault(unit, []).append((cost, self.card[base[name]]))
        # A unit several cards bring (a Skeleton) goes by the cheapest of them.
        self.unit = {unit: min(cards)[1] for unit, cards in unit_cards.items()}
        self.form = {unit: code for unit, code in self.form.items() if unit not in plain}
        self.source = {thing: min(numbers)[1] for thing, numbers in brought.items()}


class CRForgeBattle(Battle):
    """A whole battle on CRForge (Apache-2.0): one environment of a VectorBattle, stepped with the others of it.

    A seat's view is CRForge's own seat observation, which already leaves out what that player's screen does not show.
    """

    backend = "crforge"
    FRAME, DECISION = 5, 20                            # 50 ms ticks: four pictures and one decision a second
    _vectors, _cards, _owner = {}, None, {}

    def __init__(self, decks, seed):
        fight, = self.many([(decks, seed)], self)
        if fight is None:
            raise SimulationFault(self.fault)

    @classmethod
    def many(cls, jobs, only=None):
        vector = cls._vector(len(jobs))
        from crforge_env import SideSetup
        sides = [([], [], []), ([], [], [])]
        for decks, _ in jobs:
            for side, deck in zip(sides, decks):
                for column, value in zip(side, cls.deck(deck)):
                    column.append(value)
        (rows0, slots0, towers0), (rows1, slots1, towers1) = sides
        vector.reset([int(seed) for _, seed in jobs], rows0, rows1, slots0, slots1,
                     [SideSetup(towers=t) for t in towers0], [SideSetup(towers=t) for t in towers1])
        fights = [only or cls.__new__(cls) for _ in jobs]
        for index, fight in enumerate(fights):
            fight._open(vector, index)
        # The vector plays these battles now: one it played before can no longer be read by mistake.
        cls._owner[len(jobs)] = [weakref.ref(f) for f in fights]
        return [f if f.fault is None else None for f in fights]

    @classmethod
    def deck(cls, deck):
        """-> (CRForge's card rows, slot flags, tower row) of one of our decks, or why it cannot be played exactly."""
        vector = cls._vectors.get(1) or next(iter(cls._vectors.values()), None) or cls._vector(1)
        cards, forms, tower = deck_parts(deck)
        missing = [c for c in cards if cls._cards.row.get(c) not in vector.vocabulary]
        if missing or len(set(cards)) != 8:
            raise ValueError(f"CRForge cannot play this deck exactly: {missing or cards}")
        # A champion is a hero of its own accord: it has no second form to put in the slot.
        slots = [0 if f == 2 and c in CHAMPIONS else f for c, f in zip(cards, forms)]
        wrong = [c for c, f in zip(cards, slots) if f and f not in cls._cards.forms.get(c, ())]
        if wrong:
            raise ValueError(f"CRForge has no such form of these cards: {wrong}")
        if sum(f == 2 or c in CHAMPIONS for c, f in zip(cards, slots)) > 2:
            raise ValueError("A deck holds two heroes or champions at most.")
        return [cls._cards.row[c] for c in cards], slots, TOWERS[tower]

    @classmethod
    def _vector(cls, count):
        if count in cls._vectors:
            return cls._vectors[count]
        row = next(r for r in status() if r["key"] == "crforge")
        if not row["battles"]:
            raise EngineUnavailable(f"CRForge: {row['why']}")
        try:
            from crforge_env import LadderConfig, VectorBattle
        except ImportError as error:
            raise EngineUnavailable(f"CRForge runs in its own Python ({CRFORGE_PYTHON}): {error}") from None
        tables = crforge_tables()
        cls._cards = cls._cards or CRForgeCards(tables)
        vector = VectorBattle(count, min(count, CRFORGE_THREADS), install=CRFORGE / "env/build/install/env",
                              engine="ladder", tables=tables,
                              config=LadderConfig(decision_ticks=cls.FRAME, arena="TrainingCamp"))
        vector.set_autoreset(True)                     # a finished battle must not hold up the others of its vector
        cls._vectors[count] = vector
        return vector

    def _open(self, vector, index):
        self.v, self.i, self.s = vector, index, vector.schema
        self.first, self.plays, self.refused, self.done = ({}, {}), [0, 0], [0, 0], False
        self.fault = None
        self.obs, self.masks, self.info = vector.observations[index], vector.masks[index], vector.infos[index]
        self._read_fault()

    def _mine(self):
        owner = self._owner[self.v.count][self.i]()
        if owner is not self:
            raise RuntimeError("CRForge is playing another battle in this one's place")

    def _info(self, name):
        return int(self.info[self.s.info[name]])

    def _read_fault(self):
        if self._info("fault"):
            more = self.v.fault(self.i)
            self.fault = f"CRForge stopped the battle: {more.message if more else self._info('fault')}"

    @property
    def tick(self):
        return self._info("tick")

    def _unit(self, row):
        name = self.v.vocabulary[row]
        return self._cards.unit.get(name) or self._cards.card.get(name) or _card_key(name)

    def view(self, seat):
        self._mine()
        s, obs, mask = self.s, self.obs[seat], self.masks[seat]
        scale, cells = s.scales["elixir_scale"], s.cols * s.rows
        seconds = s.field(obs, "time_ms") / 1000.0

        def tiles(slot):
            return mask[1 + slot * cells:1 + (slot + 1) * cells].astype(bool)
        hand = [CardInHand(slot, self._cards.card.get(self.v.vocabulary[card], _card_key(self.v.vocabulary[card])),
                           int(cost), bool(tiles(slot).any()))
                for slot, (card, cost) in enumerate(zip(s.field(obs, "hand_card"), s.field(obs, "hand_cost")))
                if card >= 0]
        units, flag, born = [], s.flags, self.first[seat]
        fields = [s.entity[n] for n in ("kind", "side", "row", "x", "y", "hp", "max_hp", "flags", "deploy_ms", "id")]
        for kind, side, row, x, y, hp, full, flags, deploy, number in s.entities(obs)[:, fields].tolist():
            if kind != s.kinds["character"] or side not in (0, 1) or row < 0:
                continue
            # no health bar on the screen: the unit is at full health
            life = 1.0 if hp == s.unknown or full <= 0 else max(0.0, min(1.0, hp / full))
            units.append(UnitSeen(side == 0, self._unit(row), x / s.tile_units, y / s.tile_units, life,
                                  bool(flags & flag["air"]), bool(flags & flag["building"]), deploy > 0,
                                  seconds - born.setdefault(number, seconds)))

        def towers(side):
            return tuple(s.field(obs, f"{side}_{t}_hp") / max(1, s.field(obs, f"{side}_{t}_max_hp"))
                         for t in ("left", "right", "king"))

        def legal(slot, x, y):
            if s.hand_slots <= slot < s.hand_slots + s.ability_slots:
                return bool(mask[s.ability(slot - s.hand_slots)])
            return (0 <= slot < s.hand_slots and 0 <= x < s.cols and 0 <= y < s.rows
                    and bool(mask[s.play(slot, x, y)]))
        elixir = (s.field(obs, "elixir") - s.field(obs, "elixir_reserved")) / scale
        return SeatView(seconds, max(0.0, elixir), s.field(obs, "enemy_elixir") / scale, tuple(hand), tuple(units),
                        towers("own"), towers("enemy"), legal, tiles)

    def seat_state(self, seat):
        """What one seat is shown, in the game's own ids and units, for a policy that reads more than a SeatView.

        All of it is CRForge's seat observation; the enemy's deck, hand and elixir are not in it.
        """
        self._mine()
        s, obs, mask, names = self.s, self.obs[seat], self.masks[seat], self.v.vocabulary
        cells, scale, number = s.cols * s.rows, s.scales["elixir_scale"], self._cards.number

        def card(row):
            return number.get(names[row]) if row >= 0 else None

        def group(*fields):
            return list(zip(*(s.field(obs, f).tolist() for f in fields)))
        hand = []
        for slot, (row, cost, form) in enumerate(group("hand_card", "hand_cost", "hand_form")):
            if row >= 0:
                grid = mask[1 + slot * cells:1 + (slot + 1) * cells].astype(bool).reshape(s.rows, s.cols)
                hand.append({"slot": slot, "id": card(row), "cost": cost, "form": form,
                             "tiles": ["".join("1" if c else "0" for c in line) for line in grid.tolist()]})
        entities, tower_ids, targets, awake, troops = [], [], {}, {}, [None, None]
        kinds, columns = {v: k for k, v in s.kinds.items()}, s.entity
        for line in s.entities(obs).tolist():
            e = {f: line[i] for f, i in columns.items()}
            kind = kinds.get(e["kind"])
            if kind == "tower":
                place = "king" if e["flags"] & s.flags["king"] else "left" if e["x"] < s.width_units / 2 else "right"
                tower_ids.append([e["id"], e["side"], place])
                troop = TOWER_TROOPS.get(names[e["row"]]) if e["row"] >= 0 else None
                if e["side"] in (0, 1) and troop:
                    troops[e["side"]] = max(troop, troops[e["side"]] or 0)
                awake[f"{e['side']}/{place}"] = bool(e["flags"] & s.flags["awake"])
                if e["target"] != s.no_target:
                    targets[f"{e['side']}/{place}"] = e["target"]
            elif kind and e["row"] >= 0:
                name = names[e["row"]]
                buffs = [[self.v.buff_names[e[f"buff_{b}"]], e[f"buff_ms_{b}"]] for b in range(s.buff_slots)
                         if e[f"buff_{b}"] >= 0]
                aimed = kind == "projectile" and (e["aim_x"], e["aim_y"]) != (-1, -1)
                entities.append({"row": name, "kind": kind, "card": self._cards.source.get(name) or number.get(name),
                                 "building": bool(e["flags"] & s.flags["building"]), "buffs": buffs,
                                 "form": self._cards.form.get(name, 0),
                                 "aim": [e["aim_x"], e["aim_y"]] if aimed else None,
                                 **{k: e[k] for k in ("id", "side", "x", "y", "dx", "dy", "hp", "max_hp", "shield",
                                                      "target", "deploy_ms")}})
        seen, plays = s.field(obs, "enemy_play_count"), []
        for i, (row, cast, ticks, flags, form) in enumerate(group(
                "enemy_play_card", "enemy_play_cast", "enemy_play_ticks", "enemy_play_flags", "enemy_play_form")):
            if row >= 0 and flags & s.play_flags["card_shown"]:
                plays.append({"number": seen - i, "card": card(row), "cast": card(cast), "ticks": ticks,
                              "form": form if form in (1, 2) else 0,
                              "mirror": bool(flags & s.play_flags["mirror"])})
        abilities = [{"slot": k, "card": self._cards.source.get(names[row]) if row >= 0 else None, "unit": unit,
                      "state": state, "cooldown_ms": cool, "charges": charges, "ticks": ticks,
                      "legal": bool(mask[s.ability(k)])}
                     for k, (row, unit, state, cool, charges, ticks) in enumerate(group(
                         "ability_champion", "ability_unit", "ability_state", "ability_cooldown_ms",
                         "ability_charges", "ability_command_ticks")) if row >= 0]
        return {
            "abilities": abilities, "deck_forms": s.field(obs, "deck_slot").tolist(),
            "evolution": s.field(obs, "deck_evolution").tolist(), "tower_troops": troops,
            "seat": seat, "tick": s.field(obs, "tick"), "elixir": s.field(obs, "elixir") / scale,
            "reserved": s.field(obs, "elixir_reserved") / scale, "full_bar_ms": s.field(obs, "full_bar_ms"),
            "overtime": bool(s.field(obs, "overtime")),
            "crowns": [s.field(obs, "crowns"), s.field(obs, "crowns_enemy")], "hand": hand,
            "deck": [card(c) for c in s.field(obs, "deck")], "queue": [card(c) for c in s.field(obs, "queue") if c >= 0],
            "enemy_seen": [c for c in map(card, s.field(obs, "enemy_seen")) if c], "enemy_plays": plays[::-1],
            "towers": [{w: [s.field(obs, f"{side}_{w}_hp"), s.field(obs, f"{side}_{w}_max_hp")]
                        for w in ("king", "left", "right")} for side in ("own", "enemy")],
            "tower_ids": tower_ids, "tower_targets": targets, "tower_awake": awake, "entities": entities,
            "entity_overflow": s.field(obs, "entity_overflow"),
            "pending": [{"card": card(c), "x": x, "y": y, "ticks": n} for c, x, y, n in
                        group("pending_card", "pending_x", "pending_y", "pending_ticks") if c >= 0]}

    def step(self, plays, ticks=DECISION):
        if self.done:
            raise RuntimeError("the battle is over")
        if self.v.count != 1:
            raise RuntimeError("this battle is stepped with the others of its vector")
        self.step_many([self], [plays], ticks)
        if self.fault:
            raise SimulationFault(self.fault)

    @classmethod
    def step_many(cls, fights, plays, ticks):
        if ticks % cls.FRAME:
            raise ValueError(f"CRForge steps {cls.FRAME} ticks at a time")
        live = [(f, p) for f, p in zip(fights, plays) if not f.done and f.fault is None]
        if not live:
            return
        vector = live[0][0].v
        for fight, _ in live:
            fight._mine()
        for frame in range(ticks // cls.FRAME):
            live = [(f, p) for f, p in live if not f.done and f.fault is None]
            if not live:
                return
            vector.actions[:] = fights[0].s.wait
            before = []
            for fight, acts in live:
                before.append([fight._info(f"illegal_{seat}") for seat in (0, 1)])
                for seat, p in enumerate(acts):
                    if p is not None and not frame:
                        s = fight.s
                        vector.actions[fight.i, seat] = (s.play(p.slot, p.x, p.y) if p.slot < s.hand_slots else
                                                         s.ability(p.slot - s.hand_slots))
            vector.step()
            for (fight, acts), had in zip(live, before):
                if not frame:
                    for seat, p in enumerate(acts):
                        if p is not None:
                            refused = fight._info(f"illegal_{seat}") > had[seat]
                            (fight.refused if refused else fight.plays)[seat] += 1
                fight._read_fault()
                fight.done = fight.fault is None and bool(vector.dones[fight.i])
                if fight.done or fight.fault:          # the next step starts a new battle here: keep how this one ended
                    fight.obs, fight.masks, fight.info = fight.obs.copy(), fight.masks.copy(), fight.info.copy()

    def replay_json(self):
        """The battle just finished as one of CRForge's own replays. Asked before its vector plays on."""
        self._mine()
        return self.v.replay_json(self.i)

    def winner(self):
        won = self._info("winner")
        return won if won in (0, 1) else None


BATTLES = {"crforge": CRForgeBattle, "cpp": CppBattle}
PRIMARY = "crforge"


def spectate(fight):
    """Everything for the person watching, both hands included, seen from seat 0. Never given to a policy."""
    views = [fight.view(0), fight.view(1)]
    return {"engine": fight.backend, "tick": fight.tick, "seconds": round(views[0].seconds, 2),
            "elixir": [round(v.elixir, 2) for v in views],
            "hands": [[{"card": c.card, "cost": c.cost, "ready": c.ready} for c in v.hand] for v in views],
            "towers": [[round(x, 4) for x in t] for t in (views[0].our_towers, views[0].their_towers)],
            "units": [{"side": 0 if u.mine else 1, "card": u.card, "x": round(u.x, 2), "y": round(u.y, 2),
                       "life": round(u.life, 3), "flying": u.flying, "building": u.building,
                       "deploying": u.deploying} for u in views[0].units],
            "balance": round((sum(views[0].our_towers) - sum(views[0].their_towers)) / 3, 4),
            "done": fight.done, "winner": fight.winner() if fight.done else None}


# ------------------------------------------------------------------ policies
class Wait:
    name = "wait"

    def __call__(self, view, rng):
        return None


class RandomLegal:
    """A baseline to measure against, never a policy for a real match."""
    name = "random"

    def __call__(self, view, rng):
        cards = view.playable
        if not cards or rng.random() < 0.5:
            return None
        card = rng.choice(cards)
        for _ in range(20):
            x, y = rng.randrange(WIDTH), rng.randrange(HEIGHT)
            if view.legal(card.slot, x, y):
                return Play(card.slot, x, y)
        return None


class Board:
    """The board network alone (royale.board_net, ONNX), on what its seat sees."""

    def __init__(self, checkpoint=None):
        from royale import exit_train
        self.run = exit_train._run
        self.checkpoint = Path(checkpoint) if checkpoint else exit_train._root() / "assets/royale/board.onnx"
        self.cx = exit_train.Ctx(str(self.checkpoint))
        self.name = f"board:{self.checkpoint.stem}"

    def inputs(self, view):
        from royale import board_net
        tok, ids = board_net.tokens([(u.mine, u.card, u.x, u.y, u.life, u.flying, u.building, u.deploying, u.age)
                                     for u in view.units], self.cx.vocab, self.cx.key)
        t = view.seconds
        glob = [min(t, 300) / 300.0, float(t >= 120), float(t >= 180), view.elixir / 10.0,
                view.opponent_elixir_estimate / 10.0, *view.our_towers[:2], 1.0, *view.their_towers[:2], 1.0]
        hand = sorted(self.cx.vid(c.card) for c in view.hand)[:4]
        return {"glob": glob, "tok": tok, "tokid": ids, "hand": hand + [0] * (4 - len(hand))}

    def __call__(self, view, rng):
        from royale.brain import card, roles
        from royale.exit_train import _top_tiles
        if not view.playable:
            return None
        inp = self.inputs(view)
        play, cards, _ = self.run(self.cx, inp)
        self.confidence = round(1 / (1 + math.exp(-float(play[0]))), 3)      # how sure it is to play now
        if 1 / (1 + math.exp(-float(play[0]))) < 0.5:
            return None
        for c in sorted(view.playable, key=lambda c: -float(cards[0][self.cx.vid(c.card)])):
            anywhere = bool((card(c.card) or {}).get("anywhere")) or "spell" in roles(c.card)
            for x, y in _top_tiles(self.cx, inp, c.card, 3, anywhere)[:12]:
                if view.legal(c.slot, x, y):
                    return Play(c.slot, x, y)
        return None


def policy(name, checkpoint=None):
    if name == "board":
        return Board(checkpoint)
    return {"wait": Wait, "random": RandomLegal}[name]()


# ------------------------------------------------------------------ running battles
def percentiles(values):
    if not values:
        return {}
    ordered = sorted(values)
    return {f"p{p}": round(ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)], 3) for p in (50, 95, 99)}


def wilson(wins, games, z=1.96):
    """The 95 % interval of a win rate."""
    if not games:
        return (0.0, 1.0)
    p, d = wins / games, 1 + z * z / games
    mid = (p + z * z / (2 * games)) / d
    half = z * math.sqrt(p * (1 - p) / games + z * z / (4 * games * games)) / d
    return (round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3))


def play(policies, decks, seed, *, engine, stop=None, decision_ms=None, on_frame=None, on_play=None,
         bind=None):
    """One whole battle on the named engine -> the finished battle, or None when `stop` was set.

    on_frame(fight) is called after every picture's worth of ticks, on_play(fight, seat, Play, card, confidence)
    for every card a policy plays. bind(fight) is called once before anything is played.
    """
    fight = BATTLES[engine](decks, seed)
    rngs = [random.Random(f"{seed}/{seat}") for seat in (0, 1)]
    if bind:
        bind(fight)
    policies = [p.begin(fight, seat) if hasattr(p, "begin") else p for seat, p in enumerate(policies)]
    # A policy may ask to decide more often than the engine's usual.
    periods = [getattr(p, "period", None) or fight.DECISION for p in policies]
    if on_frame:
        on_frame(fight)
    while not fight.done:
        if stop is not None and stop():
            return None
        acts = [None, None]
        for seat in (0, 1):
            if fight.tick % periods[seat]:
                continue
            t = time.perf_counter()
            view = fight.view(seat)
            act = acts[seat] = policies[seat](view, rngs[seat])
            if decision_ms is not None:
                decision_ms[seat].append((time.perf_counter() - t) * 1000)
            if act is not None and on_play:
                on_play(fight, seat, act, played_card(view, act), getattr(policies[seat], "confidence", None))
        if not on_frame:
            fight.step(acts, min(periods))
            continue
        for frame in range(min(periods) // fight.FRAME):
            if fight.done or (stop is not None and stop()):
                break
            fight.step(acts if not frame else (None, None), fight.FRAME)
            on_frame(fight)
    return fight


def evaluate(candidate, opponent, decks, seeds, *, engine, stop=None):
    """Every (deck, opponent deck) pair on every seed, from both seats."""
    result = {"schema": "simulation-result/1", "backend": engine, "view": SCHEMA,
              "candidate": candidate.name, "opponent": opponent.name, "games": 0, "wins": 0, "losses": 0,
              "draws": 0, "faults": 0, "plays": 0, "refused_plays": 0, "stopped": False, "by_deck": {}}
    ms = []
    jobs = [(name, ours, theirs, seed, seat) for name, ours, theirs in decks for seed in seeds for seat in (0, 1)]
    for name, ours, theirs, seed, seat in jobs:
        row = result["by_deck"].setdefault(name, {"wins": 0, "losses": 0, "draws": 0})
        pair, cards, timing = (candidate, opponent), (ours, theirs), [[], []]
        try:
            fight = play(pair if seat == 0 else pair[::-1], cards if seat == 0 else cards[::-1], seed, engine=engine,
                         stop=stop, decision_ms=timing)
        except SimulationFault:
            result["faults"] += 1
            continue
        if fight is None:
            result["stopped"] = True
            break
        won = fight.winner()
        key = "draws" if won is None else "wins" if won == seat else "losses"
        for counts in (result, row):
            counts[key] += 1
        result["games"] += 1
        result["plays"] += fight.plays[seat]
        result["refused_plays"] += fight.refused[seat]
        ms += timing[seat]
    result["win_rate"] = round(result["wins"] / result["games"], 3) if result["games"] else None
    result["win_rate_95"] = wilson(result["wins"], result["games"])
    result["decision_ms"] = percentiles(ms)
    return result


def bench(battles, deck, *, engine):
    """Full battles with both sides playing; the policies' own time is inside the measure."""
    ticks, seconds, started = 0, [], time.perf_counter()
    for seed in range(battles):
        t = time.perf_counter()
        ticks += play((RandomLegal(), RandomLegal()), (deck, deck), seed, engine=engine).tick
        seconds.append((time.perf_counter() - t) * 1000)
    total = time.perf_counter() - started
    return {"backend": engine, "what": "full battles, random play on both sides, one process",
            "battles": battles, "ticks": ticks, "ticks_per_s": round(ticks / total),
            "battles_per_s": round(battles / total, 2), "battle_ms": percentiles(seconds)}


# ------------------------------------------------------------------ which simulators this PC has
def status():
    """Every backend with what it can do here, and why not when it cannot."""
    from royale import engine
    cpp = engine.selftest()
    built = any((CRFORGE / "env/build/install/env/lib").glob("*.jar")) and CRFORGE_PYTHON.is_file()
    tables = crforge_tables() is not None
    return [
        {"key": "cpp", "name": "ClashRoyaleEnv (C++)", "licence": "MIT", "battles": bool(cpp),
         "status": "ready" if cpp else "unavailable", "why": "" if cpp else engine._S["why"]},
        {"key": "crforge", "name": "CRForge", "licence": "Apache-2.0", "battles": built and tables,
         "status": "unavailable" if not built else "ready" if tables else "bridge_only",
         "why": "CRForge is not built on this PC" if not built else "" if tables else
                "its game tables are not on this PC, so it plays no battles"},
    ]


# Decks other projects trained a specialist for, as base cards: to play and train on here, not ready models.
SPECIALIST_DECKS = {
    "x-bow 3.0": ("x-bow", "knight", "archers", "tesla", "skeletons", "electro-spirit", "fireball", "the-log"),
    "furnace graveyard": ("furnace", "knight", "ice-wizard", "barbarian-barrel", "goblin-hut", "graveyard", "poison",
                          "skeletons"),
    "minion giant 2.8": ("cannon", "bats", "ice-wizard", "knight", "minion-giant", "barbarian-barrel", "fireball",
                         "skeletons"),
}


def decks():
    """{name: eight of our card names} both models' decks and the ladder decks shipped with the C++ engine."""
    from royale.brain import cards_db
    from royale.model_manager import HOG, NATIVE
    by = {_card_key(c): c for c in cards_db()}
    out = {"hog": HOG, "native": NATIVE, **SPECIALIST_DECKS}
    path = (Path(__file__).resolve().parents[2]
            / "third_party/clash_royale_env/python_ai/opponents/decks/meta_decks.json")
    if path.is_file():
        for row in json.loads(path.read_text(encoding="utf-8")).get("decks", []):
            if row.get("enabled", True):
                out[row["name"]] = row["cards"]
    out = {n: [by.get(_card_key(c)) for c in cards] for n, cards in out.items()}
    kept = {}
    for n, c in out.items():                              # one card apart is the same deck: the first of them stays
        if None not in c and len(set(c)) == 8 and all(len(set(c) & set(k)) < 7 for k in kept.values()):
            kept[n] = c
    return kept


DECK_NAMES = {"hog": "Hog 2.6 Cycle", "native": "Giant Witch (Clash-AI)", "x-bow 3.0": "X-Bow 3.0 Cycle",
              "furnace graveyard": "Furnace Graveyard", "minion giant 2.8": "Minion Giant 2.8",
              "dart_bait_cycle": "Dart Goblin Bait", "three_musketeers_bridge": "Three Musketeers Bridge",
              "rg_fisherman_cycle": "Royal Giant Fisherman", "miner_poison_control": "Miner Poison Control",
              "royal_hogs_furnace": "Royal Hogs Furnace", "giant_double_dragon": "Giant Double Dragon",
              "pekka_bridge_spam": "P.E.K.K.A Bridge Spam", "wall_breakers_cycle": "Wall Breakers Cycle",
              "golem_beatdown": "Golem Beatdown", "graveyard_control": "Graveyard Control", "lavaloon": "LavaLoon",
              "classic_log_bait_inferno": "Log Bait Inferno", "mega_knight_ram": "Mega Knight Ram",
              "mortar_cycle": "Mortar Cycle"}


def best_decks(model, count=4):
    """[(deck's key, its cards, battles, score)] the decks this model did best with in CRForge, no two alike.

    Measured with each deck against every other, the same model on both sides (assets/royale/deck_eval.json). It says
    which decks this model plays well in the simulator, not which are strongest in the game.
    """
    path = Path(__file__).resolve().parents[2] / "assets/royale/deck_eval.json"
    if not path.is_file():
        return []
    known, rows = decks(), []
    for name, (w, l, d) in json.loads(path.read_text(encoding="utf-8")).get(model, {}).items():
        if name in known and w + l + d:
            rows.append((name, known[name], w + l + d, (w + d / 2) / (w + l + d)))
    out = []
    for row in sorted(rows, key=lambda r: -r[3]):
        if len(out) < count and all(len(set(row[1]) & set(o[1])) < 5 for o in out):
            out.append(row)
    return out


def deck_pairs(names):
    known = decks()
    return [(f"{a} vs {b}", known[a], known[b]) for a in names for b in names]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="royale.simulation")
    sub = parser.add_subparsers(dest="job", required=True)
    sub.add_parser("status")
    b = sub.add_parser("bench")
    b.add_argument("--battles", type=int, default=20)
    e = sub.add_parser("evaluate")
    for p in (b, e):
        p.add_argument("--engine", choices=tuple(BATTLES), default=PRIMARY)
    for side in ("policy", "opponent"):
        e.add_argument(f"--{side}", choices=("board", "random", "wait"), required=True)
        e.add_argument(f"--{side}-checkpoint", type=Path)
    e.add_argument("--seeds", type=int, default=10)
    e.add_argument("--decks", nargs="+", choices=("hog", "native"), default=["hog", "native"])
    e.add_argument("--stop-file", type=Path)
    args = parser.parse_args(argv)
    if args.job == "status":
        out = status()
    elif args.job == "bench":
        out = bench(args.battles, decks()["hog"], engine=args.engine)
    else:
        out = evaluate(policy(args.policy, args.policy_checkpoint), policy(args.opponent, args.opponent_checkpoint),
                       deck_pairs(args.decks), range(args.seeds), engine=args.engine,
                       stop=args.stop_file.exists if args.stop_file else None)
    print(json.dumps(out, indent=1))


def cli():
    try:
        main()
    except EngineUnavailable as error:
        sys.exit(str(error))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from royale import simulation                     # the module itself, not a second copy named __main__
    simulation.cli()
