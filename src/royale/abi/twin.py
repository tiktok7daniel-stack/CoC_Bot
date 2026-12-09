"""Digital twin (Phase C): a CRForge battle rebuilt mid-match from what OUR seat saw, never from game memory.

Input is what the screen gives: our deck, the plays seen on the board (ours and the enemy's: card, tile in our seat's
frame, the second the card appeared) and, when read, our hand. Output: CRForge battles started at that moment
(`VectorBattle.start_from_replays`, Apache-2.0), one per hypothesis about what the screen cannot say, each with the
checks that say how well it matches what was seen. A twin is a hypothesis, not the truth: it is used only when its
checks pass, and its deviations are measured (scripts/twin_fidelity.py), never assumed away.

How a replay document is made (probed on CRForge 17.456, see docs/digital-twin.md):
  - setup (rndSeed, arena, levels, towers) is the twin vector's own reset of the hypothesis decks; the deck order
    `sp` is chosen so that CRForge's shuffle (a permutation fixed by seed and seat, the same for any cards) deals the
    cycle the plays imply: our observed hand first, the enemy's order from their play sequence (cycle rule).
  - one command a play: `t2` = the tick the card appeared, `t` = t2 - 20 (the game runs every command 20 ticks after
    it is given; CRForge refuses anything else), px/py = game units of the tile (mirrored for seat 1),
    `sel.os` = the game's card id, `sel.pd` = cost << 28 | (deck index + 1) << 22 | level field << 10, with the level
    field = deck level + the rarity's RelativeLevel (CRForge's ScenarioItems layout).
  - a command whose card is not in the hand at its tick is DROPPED SILENTLY by CRForge, so every twin is checked
    after it starts (plays run, our hand, elixir) and refused when a check fails.

Not reconstructed (refused with the reason, never approximated): evolution/hero slots, Mirror and variant cards,
champion abilities. Unseen enemy cards and the enemy's level are hypotheses; a card not in CRForge's catalog
refuses the hypothesis.
"""
import copy
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from royale.abi.runtime import ensure_crforge

TICKS_PER_S = 20
COMMAND_DELAY = 20
TILE = 1000
WIDTH_UNITS, HEIGHT_UNITS = 18000, 32000
MAX_NODES = 20000                    # cycle search bound: past it the order is called undetermined
ELIXIR_TOLERANCE = 1.0


class TwinError(RuntimeError):
    pass


@dataclass(frozen=True)
class SeenPlay:
    side: str                        # own / enemy
    card: str                        # our card name
    x: float                         # tiles in OUR seat's frame (BattleState / StateTracker): x 0..18 from the left,
    y: float                         # y 0..32 from our side
    t: float                         # battle second the card appeared on the board (the game ran the command)
    source: str = "vision"


@dataclass(frozen=True)
class Hypothesis:
    label: str
    enemy_deck: tuple                # eight of our card names: the seen ones and guesses
    shift_ticks: int = 0             # every seen time moved by this many ticks (the screen's timing error)
    why: str = ""


@dataclass
class Twin:
    hypothesis: Hypothesis
    ok: bool
    why: str
    tick: int = 0
    checks: dict = field(default_factory=dict)
    doc: dict = None
    fight: object = None             # the CRForge battle at the moment (fork it, never step the real one)
    ms: float = 0.0


def seen_plays(opponent=None, own_actions=(), only_drop=False):
    """-> ([SeenPlay], [why a play was left out]) from what the live path keeps: the opponent model's plays (card,
    first-seen second, Farmer tile) and our confirmed actions (battle_memory.Action: card, tile, when confirmed).

    A play whose tile was never read is left out with the reason, never placed at a guessed tile; the twin's checks
    then see the missing play (its plays-run count) and refuse the twin. `only_drop` keeps only enemy plays whose
    tile is the drop point (tile_kind "drop"), not where the unit was first seen after moving."""
    out, left = [], []
    for p in getattr(opponent, "plays", ()) or ():
        if p.tile is None:
            left.append(f"enemy {p.card} at {p.t:.1f}s: tile not read")
        elif only_drop and p.tile_kind != "drop":
            left.append(f"enemy {p.card} at {p.t:.1f}s: tile is {p.tile_kind}")
        else:
            out.append(SeenPlay("enemy", p.card, p.tile[0] + 0.5, p.tile[1] + 0.5, p.t, f"vision:{p.tile_kind}"))
    for a in own_actions:
        if getattr(a, "state", None) != "confirmed":
            continue
        if not a.tile:
            left.append(f"own {a.card}: tile not recorded")
            continue
        when = next((at for _, to, at, _ in getattr(a, "history", ()) if to == "confirmed"), None)
        if when is None:
            left.append(f"own {a.card}: confirmation time not recorded")
            continue
        out.append(SeenPlay("own", a.card, a.tile[0] + 0.5, a.tile[1] + 0.5, when, "own command"))
    out.sort(key=lambda p: p.t)
    return out, left


def tile_units(seat, x, y):
    """Tile (our seat's frame) -> CRForge's absolute game units (seat 0 at the bottom)."""
    gx = min(WIDTH_UNITS - 1, max(0, int(round(x * TILE))))
    gy = min(HEIGHT_UNITS - 1, max(0, int(round(y * TILE))))
    return (gx, gy) if seat == 0 else (WIDTH_UNITS - 1 - gx, HEIGHT_UNITS - 1 - gy)


def legal_spot(side, card, x, y):
    """A play that RAN was placed legally, so a troop read on the river rows (15-16 of the placing side's frame, no
    deploy zone in any game state) is a reading error: -> moved to the nearest legal row (14.5 own half, 17.5
    pocket), and whether it moved. Only the river is corrected: tower footprints differ between the screen's zones and
    CRForge (the board net plays behind its King Tower and CRForge runs it), so they are left as read. Spells and
    cards that go anywhere are never moved. Tiles in our seat's frame."""
    from royale.spatial import tactics
    if tactics.facts(card).anywhere:
        return x, y, False
    row = y if side == "own" else 32.0 - y              # the placing side's own frame
    if not 15.0 <= row < 17.0:
        return x, y, False
    row = 14.5 if row < 16.0 else 17.5
    return x, (row if side == "own" else 32.0 - row), True


def cycle_order(plays, deck, hand=None):
    """-> one initial cycle (hand slots 0-3, then the queue) of `deck` under which every play in `plays` (card names,
    in order) was in the hand when played, or None when none is. `hand` fixes the first four when they were read.

    Rule: a played card leaves its slot, the queue's first card takes the slot, the played card goes to the queue's
    end. Unknown places are placeholders until a play names them; places no play names are filled from the rest of
    the deck in deck order (which of them sits where cannot be seen, and the twin is checked, not trusted)."""
    deck = list(deck)
    if len(deck) != 8 or len(set(deck)) != 8:
        raise TwinError(f"a deck holds eight different cards: {deck}")
    if any(p not in deck for p in plays):
        return None
    start = list(hand) + [f"?{k}" for k in range(4, 8)] if hand else [f"?{k}" for k in range(8)]
    if hand and (len(hand) != 4 or any(c not in deck for c in hand)):
        return None
    nodes = [0]
    result = _search(start, plays, nodes)
    if result is None:
        return None
    rest = [c for c in deck if c not in result]
    return [c if not c.startswith("?") else rest.pop(0) for c in result]


def _search(start, plays, nodes):
    """DFS over which unknown hand place each first-seen card held. -> the start with names filled, or None."""
    def play(cycle, card):
        slots = cycle[:4]
        if card not in slots:
            return None
        k = slots.index(card)
        q = cycle[4:]
        return slots[:k] + [q[0]] + slots[k + 1:] + q[1:] + [card]

    def go(cycle, names, i):
        nodes[0] += 1
        if nodes[0] > MAX_NODES:
            raise TwinError("cycle order undetermined (search bound reached)")
        if i == len(plays):
            return names
        card = plays[i]
        if card in cycle[:4]:
            return go(play(cycle, card), names, i + 1)
        if card in cycle:                                     # known, but not in the hand: impossible here
            return None
        for token in [n for n in cycle[:4] if n.startswith("?")]:
            c2 = [card if n == token else n for n in cycle]
            n2 = [card if n == token else n for n in names]
            out = go(play(c2, card), n2, i + 1)
            if out is not None:
                return out
        return None

    return go(list(start), list(start), 0)


def _twin_class():
    from royale.simulation import CRForgeBattle

    class TwinBattle(CRForgeBattle):
        """Battles of the twin's own vector (kept apart from played battles and from the look-ahead's forks)."""
        _vectors, _owner = {}, {}
    return TwinBattle


class DigitalTwin:
    def __init__(self, width=4, seed=7):
        why = ensure_crforge()
        if why:
            raise TwinError(why)
        from royale.simulation import crforge_tables
        self.Battle = _twin_class()
        self.width, self.seed = width, seed
        tables = Path(crforge_tables())
        self._rows = {}
        for table in ("spells_characters", "spells_buildings", "spells_other"):
            data = json.loads((tables / f"{table}.json").read_text(encoding="utf-8"))
            for name, row in data["rows"].items():
                self._rows[data["id"] * 1_000_000 + row["index"]] = row["columns"]
        rarity = json.loads((tables / "rarities.json").read_text(encoding="utf-8"))
        self._relative = {n: r["columns"].get("RelativeLevel") or 0 for n, r in rarity["rows"].items()}
        self.version = tables.name

    # ------------------------------------------------------------------------------------------------ pieces
    def card_id(self, name):
        cards = self.Battle._cards
        row = cards.row.get(name) if cards else None
        number = cards.number.get(row) if row else None
        if number is None:
            raise TwinError(f"card {name!r} is not in CRForge's catalog ({self.version})")
        columns = self._rows.get(number, {})
        if columns.get("Mirror") or columns.get("CustomClassType"):
            raise TwinError(f"card {name!r}: Mirror / variant cards are not reconstructed")
        return number

    def item(self, card_id, index, level):
        columns = self._rows[card_id]
        field_ = level + self._relative.get(columns.get("Rarity"), 0)
        return (int(columns["ManaCost"]) << 28) | ((index + 1) << 22) | (field_ << 10)

    @staticmethod
    def _shuffle(fight, seat, sp):
        """-> CRForge's deal for this seed and seat: cycle place k holds sp[perm[k]]."""
        s = fight.seat_state(seat)
        cycle = [h["id"] for h in s["hand"]] + list(s["queue"])
        ids = [e["d"] for e in sp]
        if sorted(cycle) != sorted(ids):
            raise TwinError("the dealt cycle is not the deck (CRForge changed how it deals)")
        return [ids.index(c) for c in cycle]

    # ------------------------------------------------------------------------------------------------ build
    def build(self, seat, own_deck, plays, t, hypotheses, own_hand=None, own_hand_now=None, elixir_now=None):
        """-> [Twin] one per hypothesis (at most `width`), each started at battle second `t` and checked.

        seat: ours in the twin (0 or 1). own_hand: our four cards at the start (slot order) when read.
        own_hand_now / elixir_now: what the screen shows at `t`, compared with the twin (None = not checked)."""
        hypotheses = list(hypotheses)[: self.width]
        if not hypotheses:
            return []
        tick = int(t * TICKS_PER_S) // self.Battle.FRAME * self.Battle.FRAME
        if tick <= COMMAND_DELAY:
            raise TwinError("too early in the battle for a twin")
        jobs = []
        for h in hypotheses:
            decks = (list(own_deck), list(h.enemy_deck)) if seat == 0 else (list(h.enemy_deck), list(own_deck))
            jobs.append((decks, self.seed))
        out = [Twin(h, False, "") for h in hypotheses]
        good = []
        for k, (h, (decks, _)) in enumerate(zip(hypotheses, jobs)):
            try:
                for d in decks:
                    if any(":" in str(c) and not str(c).startswith("tower:") for c in d):
                        raise TwinError("evolution / hero slots are not reconstructed")
                    self.Battle.deck(d)                       # catalog check: CRForge plays this deck exactly
                good.append(k)
            except (TwinError, ValueError) as error:
                out[k].why = str(error)
        if not good:
            return out
        fights = self.Battle.many([jobs[k] for k in good])
        for k, fight in zip(good, fights):
            started = time.perf_counter()
            twin = out[k]
            try:
                if fight is None:
                    raise TwinError("CRForge refused the hypothesis decks")
                twin.doc = self._document(fight, seat, own_deck, twin.hypothesis, plays, tick, own_hand)
                fight.v.start_from_replays([fight.i], [twin.doc], [tick])
                fight._read_fault()
                twin.fight, twin.tick = fight, tick
                twin.checks = self._check(fight, seat, plays, tick, own_hand_now, elixir_now, twin.hypothesis)
                bad = [n for n, c in twin.checks.items() if c.get("ok") is False]
                twin.ok = not bad
                twin.why = "all checks pass" if twin.ok else "failed: " + ", ".join(bad)
            except (TwinError, ValueError) as error:
                twin.why = str(error)
            twin.ms = round((time.perf_counter() - started) * 1000, 1)
        return out

    def _document(self, fight, seat, own_deck, h, plays, tick, own_hand):
        doc = json.loads(fight.replay_json())
        sides = {seat: ("own", list(own_deck)), 1 - seat: ("enemy", list(h.enemy_deck))}
        index = {}
        for s, (side, deck) in sides.items():
            sp = doc["battle"][f"deck{s}"]["sp"]
            seq = [p.card for p in plays if p.side == side]
            order = cycle_order(seq, deck, own_hand if side == "own" else None)
            if order is None:
                raise TwinError(f"no {side} deck order lets every {side} play happen (cycle rule)")
            perm = self._shuffle(fight, s, sp)
            by_id = {e["d"]: e for e in sp}
            new = [None] * 8
            for place, name in enumerate(order):
                new[perm[place]] = by_id[self.card_id(name)]
            doc["battle"][f"deck{s}"]["sp"] = new
            index[s] = {e["d"]: (i, e["l"]) for i, e in enumerate(new)}
        cmds = []
        for p in plays:
            who = seat if p.side == "own" else 1 - seat
            run = int(round(p.t * TICKS_PER_S)) + h.shift_ticks
            given = max(0, run - COMMAND_DELAY)
            if given >= tick:
                continue                                     # not given yet at the twin's moment
            cid = self.card_id(p.card)
            if cid not in index[who]:
                raise TwinError(f"{p.side} play of {p.card!r} is not in the hypothesis deck")
            i, level = index[who][cid]
            px, py = tile_units(seat, *legal_spot(p.side, p.card, p.x, p.y)[:2])
            cmds.append({"ct": 153, "c": {"t": given, "t2": given + COMMAND_DELAY, "idHi": who, "idLo": 0,
                                           "px": px, "py": py, "sid": -1,
                                           "sel": {"os": cid, "pd": self.item(cid, i, level)}}})
        cmds.sort(key=lambda c: (c["c"]["t"], c["c"]["idHi"]))
        doc["cmd"] = cmds
        doc["endTick"] = tick + self.Battle.FRAME
        doc["evt"], doc["srq"], doc["srs"] = [], [], []
        return doc

    def _check(self, fight, seat, plays, tick, own_hand_now, elixir_now, h):
        s = fight.seat_state(seat)
        checks = {}
        # every play the twin was given must have run: CRForge drops a play whose card is not in the hand (or not
        # affordable) without a word. Each seat numbers the other's plays it saw: that count is the plays that ran.
        # a play that runs ON the start tick has not run yet (it is in flight, in the real battle too)
        given = [p for p in plays if max(COMMAND_DELAY, int(round(p.t * TICKS_PER_S)) + h.shift_ticks) < tick]
        other = fight.seat_state(1 - seat)
        for side, state in (("enemy", s), ("own", other)):
            want = sum(p.side == side for p in given)
            run = max((p["number"] for p in state["enemy_plays"]), default=0)   # the list keeps the last 8, numbered
            checks[f"{side}_plays_run"] = {"given": want, "run": run, "ok": run == want}
        if own_hand_now is not None:
            names = {v: k for k, v in self._ids().items()}
            twin_hand = sorted(names.get(x["id"], str(x["id"])) for x in s["hand"])
            checks["own_hand"] = {"seen": sorted(own_hand_now), "twin": twin_hand,
                                  "ok": twin_hand == sorted(own_hand_now)}
        if elixir_now is not None:
            checks["elixir"] = {"seen": elixir_now, "twin": round(s["elixir"], 2),
                                "ok": abs(s["elixir"] - elixir_now) <= ELIXIR_TOLERANCE}
        checks["tick"] = {"twin": s["tick"], "ok": s["tick"] == tick}
        return checks

    def _ids(self):
        if not hasattr(self, "_name_ids"):
            from royale.brain import cards_db
            self._name_ids = {n: self.card_id(n) for n in cards_db() if self._safe(n)}
        return self._name_ids

    def _safe(self, name):
        try:
            self.card_id(name)
            return True
        except TwinError:
            return False
