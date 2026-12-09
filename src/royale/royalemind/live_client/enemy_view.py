"""What LarryZero's player sees of the enemy, ported from crforge's training environment.

A pure-Python port (numpy only for writing into the observation array) of the rules crforge's
``LadderEnv`` and ``SeatView`` (crforge rev 69277c1, ``env/src/main/java/org/crforge/env``) use to
write a seat's view of the other side: "what the seat's player sees on the screen" (Schema's class
comment). It reads nothing of the enemy's hidden state: not its hand, cycle, real elixir or commands
not yet run. Ported:

- **Enemy elixir** (``H_ENEMY_ELIXIR``; ``ElixirCount``, ``LadderEnv.EnemyElixir``/``CountedTick``,
  ``countElixir``): the timeline's starting elixir, then each tick that stepped the entities the
  regeneration of the clock's rate (``MAX * 500000 // full_bar_ms`` ten-thousandths, held to the
  maximum, a play's production stop holding it), less the cost of each enemy play placed (the row
  it was cast as; a Mirror's own cost plus the repeated card's, held to the maximum) and of each
  enemy champion ability that ran, plus each elixir gain the game shows (a collector's payout, a
  death that pays). Per tick, in the battle's order: plays, abilities, gains, regeneration. A play
  whose card is not shown at its run (a tunnelling card) is left out until its card shows and then
  counted as of its run, the count worked out again from where it stood before (as a player who
  learns the card counts back), so the count never tells the card by its cost.
- **Enemy plays** (``H_ENEMY_PLAYS``, ``H_ENEMY_PLAY_COUNT``, ``H_ENEMY_SEEN``,
  ``H_ENEMY_SEEN_EVOLUTION(_NEED)``; ``trackPlays``/``place``/``follow``/``showCard``): the last 8
  plays, newest first, each entering on its run with what the screen shows then: troops, buildings,
  area and thrown spells show card and placed point at the run; a spell launched from the king
  shows its card at the run and its point when its projectile lands; a tunnelling card shows a
  trail, and its card and the point where the unit surfaces only then. An evolution slot's card
  played in its base form shows the evolution diamond once card and point are shown and the
  row's EvoInfoDelay (+ distance from the king tower at EvoInfoSpeed) ran; the diamonds count the
  enemy's evolution progress, an evolved play resets it, a hero play of a marked card too.
- **Entity visibility** (``SeatView``): an enemy unit waiting its turn to deploy is not listed; an
  enemy ground unit travelling underground (tunnelling, or routing underground where its ability
  sent it) is shown as a trail: position, state, ``alive|hidden|underground`` flags, row, hit
  points, maximum, shield and level unknown (-1); an enemy character's hit points and shield are
  shown only where its health bar shows (``Bars``): always for most rows, from its first damage on
  for rows that hide the bar but build one on damage, never for the rest; hidden while a
  HideHealthbarWhileRolling action runs. A king-launched enemy spell's projectile aim is hidden
  until its play's point shows.

Units: elixir in ten-thousandths (10000 = 1 elixir, the schema's); ticks are the game's, 20 a
second (50 ms); positions in game units of the battle's own frame (x 0..18000, y 0..32000, y growing
from side 0 to side 1, as the live client reads them); outputs in the seat's frame (Schema.toSeatX /
toSeatY: side 0 mirrors x, side 1 mirrors y).

**Tick convention.** An event's ``tick`` is the battle tick of the first observation that can show
it: the header's ``tick`` (``H_TICK``) after the step it happened in. A play that runs in step s
(crforge's ``play.tick()``) has event tick s + 1; its row then reads ``ticks`` = header tick - s.

**Inputs and what the live app lacks (2026-11-18).** The app reads its own hand and elixir, and
the board's characters and towers (name, owner, object id, card id, x, y, hp, max hp, shield,
level, native state, deploy timer, target) every ~0.25 s; it does not read projectiles, area
effects, the elixir popups, the enemy's champion buttons, running actions or a unit's underground
flag. Each input below has a fallback for when it is missing; the fallbacks named in ``infer``
(by default all of ``FALLBACKS``, the live app as of today) are used, the others left off so a
given input is never second-guessed:

=====================  =================================  =============================================
input                  rule it feeds                      fallback when missing (``infer`` name)
=====================  =================================  =============================================
``play()`` events      every enemy row, seen, count,      none: the app must report each enemy play
                       elixir costs                       (from new units on the board / its deploy
                                                          queue once the play has run, never before);
                                                          its run tick (command tick + 20) keeps the
                                                          rows' timings exact, a snapshot tick makes
                                                          them up to 4 ticks late
``play(diamond=)``     evolution diamond, progress        (``diamond``) a card is taken as an
                                                          evolution slot card once it was seen played
                                                          evolved (its earlier diamonds are missed)
``point_shown()``      launched spell's point (landing)   (``landing``) the run tick plus the distance
                                                          from the king tower over the projectile's
                                                          speed (exact for 88% of measured flights,
                                                          else 1 to 2 ticks late, Arrows mostly)
``point_shown()``      tunnel's card+point (surfacing)    ``advance(units=...)``: the play's ``units``
                                                          read out of the tunnel state, or gone (the
                                                          Goblin Drill's digger morphs), at the read
``ability()``          enemy champion ability cost        (``abilities``) an enemy champion read
                                                          entering the casting state (10); Ice Wizard,
                                                          Valkyrie and Berserker heroes do not cast so
``gain()``             collector payout, paying deaths    (``gains``) from ``units``: a collector's
                                                          period from its first read out of deploy, a
                                                          paying unit's disappearance
``unticked()``         no regeneration on a step that     every tick taken as ticked (differs only on
                       ticks no entities                  the end screen's last step and tiebreaker)
``full_bar_ms()``      regeneration rate                  the Ladder timeline by tick (2:00 single,
                                                          2:00 double, then triple; exact)
unit ``state``         waiting to deploy (11), tunnel     the app's ``native_state``, assumed to be
                       (6), ability routing (7), casting  crforge's numbering (only 0/1/2/4 verified
                       (10)                               on the live client)
unit ``rolling``       Barb Log hero's bar while rolling  taken as not rolling
unit ``shield_max``    a shield change marks damage       the row's shield column, else shield > 0
``watch()`` per tick   damage of rows shown once hurt     the reads given (a unit hurt and healed back
                                                          to full between two reads is missed)
=====================  =================================  =============================================

The parity of each with training, measured on 46 crforge battles, is in ``test_enemy_view.py``
(run it as a module for the table).

Data: ``live_client/data/enemy-view-16.635.8.json`` (made by ``tools/extract_enemy_view.py``),
keyed by the network vocabulary's row names; ``card_ids`` maps game card ids (26000001 ...) to them.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

try:
    from .data_files import data_path
    DATA_PATH = data_path("enemy-view-16.635.8.json")
except ImportError:   # run outside the package
    DATA_PATH = Path(__file__).resolve().parent / "data" / "enemy-view-16.635.8.json"

UNKNOWN = -1
# Play kinds (Schema.PLAY_*), flags (PLAY_*), forms (FORM_*), entity flags (F_*), states.
PLAY_TROOP, PLAY_AREA, PLAY_LAUNCHED, PLAY_THROWN, PLAY_TUNNEL = 1, 2, 3, 4, 5
PLAY_CARD_SHOWN, PLAY_POINT_SHOWN, PLAY_MIRROR, PLAY_EVOLUTION_DIAMOND = 1, 2, 4, 8
FORM_PLAIN, FORM_EVOLVED, FORM_HERO = 0, 1, 2
F_ALIVE, F_HIDDEN, F_UNDERGROUND = 1, 2, 8
# Rows with ShieldHitpoints > 0 whose OnStartingAction clears the shield to 0 at spawn
# (KnightHero: Knight_hero_SetShieldZero). Starting at shield=0 is undamaged for them.
SHIELD_STARTS_ZERO = frozenset(("KnightHero",))
SPAWN_PATHFIND, INGAME_PATHFIND, WAITING_TO_DEPLOY = 6, 7, 11
FALLBACKS = ("landing", "diamond", "gains", "abilities")
CASTING = 10
ENEMY_PLAY_FIELDS = ("enemy_play_card", "enemy_play_cast", "enemy_play_form", "enemy_play_ticks",
                     "enemy_play_x", "enemy_play_y", "enemy_play_kind", "enemy_play_flags",
                     "enemy_play_point_ticks")

_DATA_CACHE: dict[str, dict] = {}


def load_data(path: str | Path = DATA_PATH) -> dict:
    """The enemy-view data file, read once per path."""
    key = str(path)
    if key not in _DATA_CACHE:
        _DATA_CACHE[key] = json.loads(Path(path).read_text(encoding="utf-8"))
    return _DATA_CACHE[key]


@dataclass
class EnemyPlay:
    """One enemy play that ran, as the live app reports it once it has run.

    ``tick``: the first observation tick that can show it (the run step + 1). ``card``: the deck card
    played (row name, or its game card id). ``x``, ``y``: the placed point, in game units of the
    battle's frame (where the units / area appear; a launched spell's landing point; a tunnelling
    card's own placed point is never shown, only where its unit surfaces). ``cast``: the row it was
    cast as (its evolved or hero row, a variant's option, the card a Mirror repeated); None for the
    card itself (for a Mirror: nothing repeated). ``form``: 0 plain, 1 evolved, 2 hero. ``mirror``:
    a Mirror's play. ``diamond``: True when the play shows the evolution cycle diamond (an evolution
    slot card played in its base form), False when it shows none, None when the app cannot tell.
    ``diamond_tick``: the tick the diamond showed, when observed (else computed from the data).
    ``units``: the object ids of the units the play made (a tunnelling play's surface is found from
    them). ``landed_tick``: for a king-launched spell, the tick its projectile landed, when known.
    """

    tick: int
    card: str | int
    x: int
    y: int
    cast: str | int | None = None
    form: int = 0
    mirror: bool = False
    diamond: bool | None = None
    diamond_tick: int | None = None
    units: Sequence[int] = ()
    landed_tick: int | None = None
    defer_landing: bool = False  # live projectile: require observed impact, no timing fallback
    withhold: bool = False  # its point is never shown (a Mirror whose repeated card is not known for sure)


class _Count:
    """crforge ElixirCount, line for line (ten-thousandths, Java int arithmetic)."""

    __slots__ = ("elixir", "stop_ms", "scale")

    def __init__(self, elixir: int = 0, stop_ms: int = 0, scale: int = 10000):
        self.elixir = elixir
        self.stop_ms = stop_ms
        self.scale = scale

    def copy(self) -> "_Count":
        return _Count(self.elixir, self.stop_ms, self.scale)

    def set(self, other: "_Count") -> None:
        self.elixir = other.elixir
        self.stop_ms = other.stop_ms

    def regenerate(self, full_bar_ms: int, max_elixir: int) -> None:
        if full_bar_ms == 0:
            return
        if self.stop_ms >= 1:
            self.stop_ms = max(self.stop_ms, 50) - 50
            return
        step = max_elixir * 500000 // full_bar_ms
        if step >= 1:
            self.elixir = min(self.elixir + step, max_elixir * self.scale)

    def play(self, cost: int, production_stop_ms: int) -> None:
        self.spend(cost * self.scale if cost > 0 else 0)
        if production_stop_ms >= 1:
            self.stop_ms = production_stop_ms

    def gain(self, amount: int, max_elixir: int) -> None:
        if amount >= 1:
            self.elixir = min(self.elixir + amount, max_elixir * self.scale)

    def spend(self, amount: int) -> None:
        self.elixir -= min(amount, self.elixir)


class _Seen:
    """LadderEnv.SeenPlay: a placed enemy play and what the screen has shown of it."""

    __slots__ = ("index", "card_name", "cast_name", "cast_field", "card", "cast", "form", "tick", "placed_x",
                 "placed_y", "kind", "mirror", "cost", "stop_ms", "evolution_need", "diamond_tick", "units",
                 "landed_tick", "surface", "card_shown", "point_shown", "x", "y", "point_tick", "diamond_shown",
                 "evolved_need", "withhold")

    def settled(self) -> bool:
        return self.card_shown and self.point_shown and (self.diamond_tick < 0 or self.diamond_shown)


class _CountedTick:
    """LadderEnv.CountedTick."""

    __slots__ = ("plays", "spend", "gain", "full_bar_ms")

    def __init__(self, plays: list[_Seen], spend: int, gain: int, full_bar_ms: int):
        self.plays, self.spend, self.gain, self.full_bar_ms = plays, spend, gain, full_bar_ms

    def withholds(self) -> bool:
        return any(not p.card_shown for p in self.plays)

    def count(self, count: _Count, max_elixir: int) -> bool:
        left = False
        for p in self.plays:
            if p.card_shown:
                count.play(p.cost, p.stop_ms)
            else:
                left = True
        count.spend(self.spend)
        count.gain(self.gain, max_elixir)
        count.regenerate(self.full_bar_ms, max_elixir)
        return left


class _EnemyElixir:
    """LadderEnv.EnemyElixir: the count, recounted from before a withheld play once its card shows."""

    def __init__(self, scale: int):
        self.count = _Count(scale=scale)
        self.before: _Count | None = None
        self.since: list[_CountedTick] = []

    def start(self, elixir: int) -> None:
        self.count.elixir = elixir
        self.count.stop_ms = 0
        self.before = None
        self.since = []

    def add(self, tick: _CountedTick, max_elixir: int) -> None:
        if self.before is None and not tick.withholds():
            tick.count(self.count, max_elixir)
            return
        if self.before is None:
            self.before = self.count.copy()
        if tick.plays or tick.spend or tick.gain or tick.full_bar_ms:
            self.since.append(tick)
        again = self.before.copy()
        left = False
        for counted in self.since:
            left |= counted.count(again, max_elixir)
        self.count.set(again)
        if not left:
            self.before = None
            self.since = []


class EnemyView:
    """One seat's view of the enemy, as crforge's training environment writes it.

    Feed it, in tick order: the enemy's plays (:meth:`play`), the points the screen shows later
    (:meth:`point_shown`), the enemy's champion abilities (:meth:`ability`), the elixir gains the
    game shows the enemy (:meth:`gain`), then :meth:`advance` to the observation's tick (with the
    board's units, when read). Events may be given for ticks up to the tick advanced to; one given
    late (for a tick already advanced past) is applied at the next advance with its own tick kept
    for the row's timings. Read :meth:`header` / :meth:`write_header` and :meth:`entity` after.

    :param seat: the game side LarryZero plays (the live client's ``own``), 0 or 1
    :param data: the data dict or file (default ``data/enemy-view-16.635.8.json``)
    :param vocabulary: the network's vocabulary names (``metadata['vocabulary']['names']``), for
        the ids written; default: ids are not available and :meth:`header` gives names
    :param infer: the fallbacks to use, for the inputs the app does not give (``FALLBACKS``:
        ``landing``, a launched spell's landing estimated; ``diamond``, the evolution diamond taken
        from the cards seen played evolved; ``gains``, elixir gains inferred from the units;
        ``abilities``, enemy champion abilities inferred from a unit read casting);
        True for all, False or () for none
    """

    def __init__(self, seat: int, data: Mapping[str, Any] | str | Path | None = None,
                 vocabulary: Sequence[str] | None = None, infer: bool | Iterable[str] = True):
        if seat not in (0, 1):
            raise ValueError("seat is the game side, 0 or 1")
        self.seat = seat
        self.enemy = 1 - seat
        self.data = load_data(data if isinstance(data, (str, Path)) else DATA_PATH) if not isinstance(data, Mapping) else data
        c = self.data["constants"]
        self.scale = int(c["elixir_scale"])
        self.max_elixir = int(c["max_elixir"])
        self.ms_per_tick = int(c["ms_per_tick"])
        self.width = int(c["width_units"])
        self.height = int(c["height_units"])
        self.rows = int(c["enemy_play_rows"])
        self.deck_size = int(c["deck_size"])
        self.trail_names_card = bool(c.get("trail_names_card", False))
        self.cards: dict[str, dict] = self.data["cards"]
        self.units: dict[str, dict] = self.data["units"]
        self.card_ids: dict[str, str] = self.data["card_ids"]
        self.hide_while_running = frozenset(self.data.get("hide_while_running_actions", ()))
        self.vocabulary = list(vocabulary) if vocabulary is not None else None
        self.ids = {n: i for i, n in enumerate(self.vocabulary)} if self.vocabulary is not None else None
        tl = self.data["timeline"]
        self._rate_ends = []
        acc = 0
        for length in tl["rate_length_s"]:
            acc += int(length) * 1000
            self._rate_ends.append(acc)
        self._bar_ms = [int(x) for x in tl["full_bar_ms"]]
        king = self.data["kings"][str(self.enemy)]
        self.enemy_king = (int(king[0]), int(king[1]))
        self.infer = frozenset(FALLBACKS if infer is True else () if infer is False else infer)
        unknown = self.infer - set(FALLBACKS)
        if unknown:
            raise ValueError(f"no fallback named {sorted(unknown)}; they are {FALLBACKS}")
        self.reset()

    # -- episode ---------------------------------------------------------------------------------

    def reset(self, start_elixir: int | None = None, tick: int = 0) -> None:
        """Starts a battle: the enemy's elixir at the timeline's starting elixir (every player knows
        it), nothing seen. ``tick``: the battle tick of the first observation (0)."""
        start = int(self.data["timeline"]["starting_elixir"]) * self.scale if start_elixir is None else int(start_elixir)
        self.elixir = _EnemyElixir(self.scale)
        self.elixir.start(start)
        self.tick = int(tick)
        self.placed: list[_Seen] = []       # last plays placed, oldest first, at most 8
        self.all_plays: list[_Seen] = []    # every play placed, by deploy index
        self.open: list[_Seen] = []
        self.now: list[_Seen] = []
        self.placed_count = 0
        self.seen: list[str] = []
        self.evolution: dict[str, list[int]] = {}
        self.evolution_cards: set[str] = set()  # fallback: cards seen played evolved
        self._runs: dict[int, list[EnemyPlay]] = {}
        self._late_runs: list[EnemyPlay] = []
        self._spend: dict[int, int] = {}
        self._gains: dict[int, int] = {}
        self._points: list[tuple[int, int, int | None, int | None]] = []
        self._unticked: set[int] = set()
        self._full_bar_at: dict[int, int] = {}
        # Bars: units of DAMAGED rows marked damaged, and the shield each had when last watched.
        self.damaged: set[int] = set()
        self.shields: dict[int, int] = {}
        # Fallback state: last units seen, collectors' timers.
        self._last_units: dict[int, dict] = {}
        self._collectors: dict[int, int] = {}
        self._unit_play: dict[int, _Seen] = {}
        self._last_pos: dict[int, tuple[int, int]] = {}
        self._last_states: dict[int, int] = {}
        self._last_whirlwind: dict[int, bool] = {}
        self._seen_ids: set[int] = set()

    # -- inputs ----------------------------------------------------------------------------------

    def name_of(self, card: str | int | None) -> str | None:
        """A card or unit row name from a row name or a game card id."""
        if card is None or isinstance(card, str):
            return card
        name = self.card_ids.get(str(int(card)))
        if name is None:
            raise KeyError(f"no row with game id {card}")
        return name

    def play(self, play: EnemyPlay) -> int:
        """An enemy play that ran (after its run only). Returns its deploy index (the enemy's plays
        placed before it), which :meth:`point_shown` names it by."""
        if play.tick <= self.tick:
            self._late_runs.append(play)
        else:
            self._runs.setdefault(int(play.tick), []).append(play)
        return self.placed_count + sum(len(v) for v in self._runs.values()) + len(self._late_runs) - 1

    def point_shown(self, index: int, tick: int, x: int | None = None, y: int | None = None) -> None:
        """The screen showed the point of the enemy play with deploy ``index`` at ``tick``: a
        launched spell's projectile landed (x, y: None for the placed point), or a tunnelling unit
        surfaced at (x, y), game units."""
        self._points.append((int(index), int(tick), x, y))

    def ability(self, tick: int, unit: str | None = None, cost: int | None = None) -> None:
        """An enemy champion's ability ran (both players see it cast): ``unit`` its row (cost from
        the data, the ability's ManaCost) or ``cost`` in whole elixir."""
        if cost is None:
            cost = int(self.units.get(self.name_of(unit) or "", {}).get("ability_mana_cost", 0))
        if cost >= 1:
            self._spend[int(tick)] = self._spend.get(int(tick), 0) + int(cost) * self.scale

    def gain(self, tick: int, amount: int) -> None:
        """An elixir gain the game showed for the enemy (a popup), in ten-thousandths."""
        self._gains[int(tick)] = self._gains.get(int(tick), 0) + int(amount)

    def unticked(self, ticks: Iterable[int]) -> None:
        """Ticks whose step ticked no entities (no regeneration): the end screen's last step and
        the tiebreaker's steps."""
        self._unticked.update(int(t) for t in ticks)

    def full_bar_ms(self, tick: int, ms: int) -> None:
        """The elixir rate's full-bar time from ``tick`` on, when the app reads it."""
        self._full_bar_at[int(tick)] = int(ms)

    def timeline_full_bar_ms(self, tick: int) -> int:
        """The Ladder timeline's full-bar time the count reads at a header tick (Timeline.advanceRate):
        the step to header tick t advances the timeline to the battle tick t - 1 before the kings
        regenerate, so the rate moves on the tick after each rate length ends (2401, 4801)."""
        ms = max(int(tick) - 1, 0) * self.ms_per_tick
        rate = 0
        while rate < len(self._rate_ends) - 1 and ms >= self._rate_ends[rate]:
            rate += 1
        return self._bar_ms[rate]

    # -- stepping --------------------------------------------------------------------------------

    def advance(self, tick: int, *, units: Sequence[Mapping[str, Any]] | None = None,
                ticked: bool | None = None, full_bar_ms: int | None = None) -> None:
        """Counts every tick up to ``tick`` (the observation's battle tick) with the events given.
        ``units``: the board's characters and towers read at ``tick`` (live-client entity dicts:
        object_id, name, owner, x, y, hp, max_hp, shield, state or native_state; optional
        shield_max, rolling) for the health-bar watch, tunnel surfacing and the fallbacks.
        ``ticked``: False when every step of this batch ticked no entities. ``full_bar_ms``: the
        rate for this batch."""
        tick = int(tick)
        if tick < self.tick:
            # Only resync_clock accepts a backward clock. A stale sample must leave pending events alone.
            return
        if units is not None:
            self.watch(units)
        if tick == self.tick:
            if units is not None:
                self._surface_from_units(units, tick)
            late = self._late_runs
            self._late_runs = []
            self._step(tick, late)
            return
        if ticked is False:
            self._unticked.update(range(self.tick + 1, tick + 1))
        if full_bar_ms is not None:
            for t in range(self.tick + 1, tick + 1):
                self._full_bar_at.setdefault(t, int(full_bar_ms))
        late = self._late_runs
        self._late_runs = []
        for t in range(self.tick + 1, tick + 1):
            if t == tick and units is not None:
                # The plays up to the last tick placed, their units read at it: tunnels surfaced,
                # and the gains inferred, counted in this tick's order (plays, abilities, gains).
                self._surface_from_units(units, tick)
                # Fallback inference compares consecutive observations. Replaying an observed
                # interval would count a collector timer or a casting transition twice.
                if tick > getattr(self, "_infer_tick", -1):
                    if "gains" in self.infer:
                        self._infer_gains(units, tick)
                    if "abilities" in self.infer:
                        self._infer_abilities(units, tick)
                    self._infer_tick = tick
            self._step(t, late)
            late = []

    def resync_clock(self, tick: int) -> None:
        """Align monotonic tick state after a confirmed lockstep clock rollback."""
        tick = int(tick)
        if tick >= self.tick:
            return
        old = self.tick
        # Passive elixir for (tick+1..old) was already regenerated before the rollback;
        # mark those ticks unticked so replaying them counts plays/abilities/gains without double-regen.
        self._unticked.update(range(tick + 1, old + 1))
        self.tick = tick
        step = max(0, tick - 1)
        for p in self.all_plays:
            if p.tick > step:
                p.tick = step
            if p.point_shown and p.point_tick > step:
                p.point_tick = step
            if p.diamond_shown and p.diamond_tick > step:
                p.diamond_tick = step

    def _full_bar(self, t: int) -> int:
        if t in self._unticked:
            return 0
        if self._full_bar_at:
            keys = sorted(self._full_bar_at)
            i = bisect.bisect_right(keys, t)
            if i:
                return self._full_bar_at[keys[i - 1]]
        return self.timeline_full_bar_ms(t)

    def _step(self, t: int, late: list[EnemyPlay]) -> None:
        """One battle tick, header tick ``t`` (step t - 1): LadderEnv.advance's trackPlays then
        countElixir."""
        step = max(0, t - 1)
        for p in late + self._runs.pop(t, []):
            self._place(p, step)
        self._apply_points(t)
        for p in list(self.open):
            self._follow(p, step)
            if p.settled():
                self.open.remove(p)
        spend = self._spend.pop(t, 0)
        gain = self._gains.pop(t, 0)
        # Additional observations at the same tick can reveal plays and their costs.
        # Only a new tick contributes passive regeneration.
        counted = _CountedTick(list(self.now), spend, gain, self._full_bar(t) if t > self.tick else 0)
        self.now = []
        self.elixir.add(counted, self.max_elixir)
        self.tick = max(self.tick, t)

    def _place(self, ev: EnemyPlay, step: int) -> None:
        """LadderEnv.place for the enemy's play."""
        card = self.name_of(ev.card)
        info = self.cards.get(card)
        if info is None:
            raise KeyError(f"no card row {card}")
        cast = self.name_of(ev.cast)
        form = int(ev.form or 0)
        if ev.mirror:
            form = 0
            source = self.cards.get(cast) if cast is not None else None
            if source is None:
                cost, stop = int(info["cost"]), 0
            else:
                cost = min(int(info["cost"]) + int(source["cost"]), self.max_elixir)
                stop = int(source["production_stop_ms"])
            cast_name = cast if cast is not None else card
        else:
            cast_name = cast if cast is not None else card
            row = self.cards.get(cast_name, info)
            cost, stop = int(row["cost"]), int(row["production_stop_ms"])
        kind = int(self.cards.get(cast_name, {}).get("kind", 0))
        s = _Seen()
        s.index = self.placed_count
        self.placed_count += 1
        s.card_name, s.cast_field, s.cast_name = card, (cast if ev.mirror else cast_name), cast_name
        s.card = self._id(card)
        s.cast = self._id(cast_name)
        s.form = form
        s.tick = step if ev.tick > self.tick else int(ev.tick) - 1
        s.placed_x, s.placed_y = int(ev.x), int(ev.y)
        s.kind = kind
        s.mirror = bool(ev.mirror)
        s.cost, s.stop_ms = cost, stop
        s.evolved_need = int(info.get("evolution_need", 0))
        s.evolution_need = 0
        s.diamond_tick = -1
        # Only a deck card's own play (an EvolutionItem: not a Mirror's, not a variant's) in its
        # base form shows the diamond.
        item = not ev.mirror and "variant_options" not in info
        diamond = ev.diamond
        if diamond is None and "diamond" in self.infer and item and form == FORM_PLAIN:
            diamond = card in self.evolution_cards
        if diamond and item and form == FORM_PLAIN:
            s.evolution_need = s.evolved_need
            if ev.diamond_tick is not None:
                s.diamond_tick = int(ev.diamond_tick) - 1
            else:
                s.diamond_tick = s.tick + self._diamond_delay(card, s.placed_x, s.placed_y)
        s.units = tuple(int(u) for u in ev.units)
        s.landed_tick = None if ev.landed_tick is None else int(ev.landed_tick)
        s.withhold = bool(ev.withhold)
        if s.landed_tick is None and kind == PLAY_LAUNCHED and "landing" in self.infer and not ev.defer_landing:
            s.landed_tick = self.estimate_landing_tick(cast_name, s.tick, s.placed_x, s.placed_y)
        s.surface = None
        s.card_shown = s.point_shown = s.diamond_shown = False
        s.x = s.y = 0
        s.point_tick = -1
        for u in s.units:
            self._unit_play[u] = s
        if len(self.placed) == self.rows:
            self.placed.pop(0)
        self.placed.append(s)
        self.all_plays.append(s)
        self.open.append(s)
        self.now.append(s)
        self._apply_points(step + 1)
        self._follow(s, s.tick)
        if s.settled():
            self.open.remove(s)

    def _diamond_delay(self, card: str, x: int, y: int) -> int:
        """LadderEnv.diamondTick less the run: EvoInfoDelay in ticks, plus the distance from the
        playing side's king tower to the placed point over EvoInfoSpeed."""
        info = self.cards.get(card, {})
        ticks = int(info.get("evo_info_delay_ms", 0)) // self.ms_per_tick
        speed = int(info.get("evo_info_speed", 0))
        if speed >= 1:
            ticks += _guarded_distance(x - self.enemy_king[0], y - self.enemy_king[1]) // speed
        return ticks

    def estimate_landing_tick(self, cast: str, step: int, x: int, y: int) -> int:
        """Fallback for a launched spell's landing when the app does not see its projectile: the
        observation tick of the run plus the distance from the playing side's king tower to the
        placed point over the projectile's speed (ProjectileData.speed, game units a 50 ms step),
        truncated; measured against crforge's projectile flights (the parity fixture's
        ``landing``)."""
        info = self.cards.get(cast, {})
        speed = int(info.get("projectile_speed", 0))
        if speed < 1:
            return step + 1
        return step + 1 + _guarded_distance(x - self.enemy_king[0], y - self.enemy_king[1]) // speed

    def _apply_points(self, t: int) -> None:
        keep = []
        for index, tick, x, y in self._points:
            if index < len(self.all_plays):
                p = self.all_plays[index]
                if p.kind == PLAY_TUNNEL:
                    if p.surface is None or tick < p.surface[0]:
                        p.surface = (tick, int(x), int(y))
                else:
                    if x is not None and y is not None:
                        # A live observed impact can supply its own public point.
                        p.placed_x,p.placed_y=int(x),int(y)
                    p.landed_tick = tick if p.landed_tick is None else min(p.landed_tick, tick)
            else:
                keep.append((index, tick, x, y))
        self._points = keep

    def _follow(self, p: _Seen, step: int) -> None:
        """LadderEnv.follow: card, point and diamond shown by a tick."""
        if not p.point_shown and not p.withhold:
            if p.kind == PLAY_TUNNEL:
                if p.surface is not None and p.surface[0] <= step + 1:
                    self._show_point(p, p.surface[1], p.surface[2], min(step, p.surface[0] - 1))
            elif p.kind == PLAY_LAUNCHED:
                if p.landed_tick is not None and p.landed_tick <= step + 1:
                    self._show_point(p, p.placed_x, p.placed_y, min(step, max(p.tick, p.landed_tick - 1)))
            else:
                self._show_point(p, p.placed_x, p.placed_y, step)
        if not p.card_shown and (p.kind != PLAY_TUNNEL or self.trail_names_card):
            self._show_card(p)
        if p.point_shown and not p.card_shown:
            self._show_card(p)
        if p.diamond_tick >= 0 and not p.diamond_shown and p.card_shown and p.point_shown and step >= p.diamond_tick:
            p.diamond_shown = True
            progress = self.evolution.get(p.card_name)
            if progress is None:
                progress = [0, p.evolution_need]
                self.evolution[p.card_name] = progress
            progress[0] = min(progress[0] + 1, progress[1])

    @staticmethod
    def _show_point(p: _Seen, x: int, y: int, step: int) -> None:
        p.point_shown = True
        p.x, p.y = x, y
        p.point_tick = step

    def _show_card(self, p: _Seen) -> None:
        """LadderEnv.showCard: the card enters the cards seen (a Mirror's with the repeated card);
        an evolved play marks the card with no diamond counted; a hero play of a marked card resets
        its count."""
        p.card_shown = True
        self._see(p.card_name)
        if p.mirror and p.cast_field is not None:
            self._see(p.cast_field)
        if p.form == FORM_EVOLVED and not p.mirror:
            self.evolution[p.card_name] = [0, p.evolved_need]
            self.evolution_cards.add(p.card_name)
        elif p.form == FORM_HERO and p.card_name in self.evolution:
            self.evolution[p.card_name][0] = 0

    def _see(self, card: str) -> None:
        if card not in self.seen and len(self.seen) < self.deck_size:
            self.seen.append(card)

    # -- units: health bars, surfacing, inferred gains -------------------------------------------

    def _state(self, u: Mapping[str, Any]) -> int:
        s = u.get("native_state", u.get("state", -1))
        return int(s) if s is not None else -1

    def _rule(self, name: str) -> str:
        return self.units.get(name, {}).get("health_bar", "always")

    def is_tower(self, u: Mapping[str, Any]) -> bool:
        if "tower" in u:
            return bool(u["tower"])
        return bool(self.units.get(u["name"], {}).get("tower", False))

    def watch(self, units: Iterable[Mapping[str, Any]]) -> None:
        """SeatView.Bars.watch over the board's units read at one tick: a unit of a row shown from
        its first damage on is marked damaged, for its life, once its hit points are below its
        maximum or its shield changed while it has a shield (or its shield is already below
        ``shield_max`` on first observation). Exact when called every tick; at a coarser cadence
        a unit hurt and healed back to full between two reads is missed."""
        for u in units:
            if self.is_tower(u) or self._rule(u["name"]) != "damaged":
                continue
            uid = int(u["object_id"])
            if uid in self.damaged:
                continue
            shield = int(u.get("shield", 0))
            last = self.shields.get(uid)
            changed = False
            shield_max = u.get("shield_max")
            if last is None:
                self.shields[uid] = shield
                if (u["name"] not in SHIELD_STARTS_ZERO
                        and shield_max is not None and int(shield_max) >= 1 and shield < int(shield_max)):
                    changed = True
            else:
                has_shield = (int(shield_max) >= 1) if shield_max is not None else (
                    bool(self.units.get(u["name"], {}).get("has_shield")) or shield > 0 or last > 0)
                if has_shield and last != shield:
                    changed = True
                    self.shields[uid] = shield
            if changed or int(u["hp"]) != int(u["max_hp"]):
                self.damaged.add(uid)

    def _surface_from_units(self, units: Sequence[Mapping[str, Any]], tick: int) -> None:
        """A tunnelling play's units read out of the tunnel state: its card and point show, at the
        unit's position. A unit that morphs as it surfaces (the Goblin Drill's digger becomes the
        drill, a new object) is found gone instead: the point is then the new enemy unit nearest
        to where the digger was last read (within 3 tiles), else that last position."""
        now = {int(u["object_id"]): u for u in units}
        fresh = [u for uid, u in now.items() if uid not in self._seen_ids and int(u["owner"]) == self.enemy]
        for p in self.open:
            if p.kind != PLAY_TUNNEL or p.surface is not None or p.point_shown or not p.units:
                continue
            for uid in p.units:
                u = now.get(uid)
                if u is not None and self._state(u) != SPAWN_PATHFIND:
                    p.surface = (tick, int(u["x"]), int(u["y"]))
                    break
            if p.surface is not None:
                continue
            if any(uid in now for uid in p.units):
                continue
            last = [self._last_pos[uid] for uid in p.units if uid in self._last_pos]
            if not last:
                continue  # not read yet
            lx, ly = last[0]
            best = None
            for u in fresh:
                d = abs(int(u["x"]) - lx) + abs(int(u["y"]) - ly)
                if d <= 3000 and (best is None or d < best[0]):
                    best = (d, int(u["x"]), int(u["y"]))
            p.surface = (tick, best[1], best[2]) if best else (tick, lx, ly)
        self._seen_ids.update(now)
        for uid, u in now.items():
            if int(u["owner"]) == self.enemy:
                self._last_pos[uid] = (int(u["x"]), int(u["y"]))

    def _infer_abilities(self, units: Sequence[Mapping[str, Any]], tick: int) -> None:
        """Fallback for the enemy champion abilities the app does not see used: an enemy unit of a
        row with a paid ability read in the casting state (10) after a read out of it counts one
        use at its row's cost. Most champions and heroes cast so (Mighty Miner, Knight, Mini
        P.E.K.K.A, Barbarian Barrel, Electro Wizard, Mega Minion, Bowler, Musketeer heroes);
        Hero Valkyrie does not enter CASTING, so we detect her Whirlwind rising edge via
        ``valk_whirlwind`` (words[42] & 1024) and bill her 3-elixir ability cost."""
        for u in units:
            if int(u["owner"]) != self.enemy:
                continue
            uid = int(u["object_id"])
            state = self._state(u)
            last = self._last_states.get(uid)
            self._last_states[uid] = state
            if state == CASTING and last is not None and last != CASTING:
                cost = int(self.units.get(u["name"], {}).get("ability_mana_cost", 0))
                if cost >= 1:
                    self.ability(tick, cost=cost)
            elif u.get("name") == "ValkyrieHero":
                whirl = bool(u.get("valk_whirlwind"))
                prev_whirl = self._last_whirlwind.get(uid)
                self._last_whirlwind[uid] = whirl
                if whirl and prev_whirl is False:
                    cost = int(self.units.get("ValkyrieHero", {}).get("ability_mana_cost", 0)) or 3
                    self.ability(tick, cost=cost)

    def _infer_gains(self, units: Sequence[Mapping[str, Any]], tick: int) -> None:
        """Fallback for gains the app does not read as popups: an enemy unit whose row pays on
        death (ManaOnDeath) leaving the board pays the enemy; one of LarryZero's units whose row pays
        its killer (ManaOnDeathForOpponent) leaving pays the enemy; an enemy collector pays its
        amount each period from its first read out of its deploy."""
        now = {int(u["object_id"]): u for u in units}
        dt = max(0, tick - getattr(self, "_infer_tick", tick))
        for uid, u in self._last_units.items():
            if uid in now:
                continue
            row = self.units.get(u["name"], {})
            if int(u["owner"]) == self.enemy and row.get("mana_on_death", 0) >= 1:
                self.gain(tick, int(row["mana_on_death"]))
            if int(u["owner"]) == self.seat and row.get("mana_on_death_for_opponent", 0) >= 1:
                self.gain(tick, int(row["mana_on_death_for_opponent"]))
            self._collectors.pop(uid, None)
        for uid, u in now.items():
            row = self.units.get(u["name"], {})
            amount = int(row.get("mana_collect_amount", 0))
            if int(u["owner"]) != self.enemy or amount < 1 or int(u["hp"]) <= 0:
                continue
            state = self._state(u)
            if state in (4, WAITING_TO_DEPLOY):  # still deploying
                self._collectors.pop(uid, None)
                continue
            period = int(row.get("mana_generate_time_ms", 0))
            # Its timer runs from the end of its deploy; first read out of it, it starts at 0.
            timer = self._collectors[uid] + dt * self.ms_per_tick if uid in self._collectors else 0
            if timer >= period >= 1:
                # The collector holds its payout while its side's real elixir is too full, which
                # the player cannot see; paying into a full count changes nothing, so it pays.
                timer -= period
                self.gain(tick, amount * self.scale)
            self._collectors[uid] = timer
        self._last_units = now

    # -- outputs ---------------------------------------------------------------------------------

    def to_seat_x(self, x: int) -> int:
        return self.width - x if self.seat == 0 else x

    def to_seat_y(self, y: int) -> int:
        return y if self.seat == 0 else self.height - y

    def _id(self, name: str | None) -> int | str | None:
        if name is None:
            return None
        if self.ids is None:
            return name
        return self.ids[name]

    def header(self) -> dict[str, Any]:
        """LadderEnv.enemyRows for the seat at the last tick advanced to: ``enemy_play_count``,
        ``enemy_elixir`` (ten-thousandths), ``enemy_plays`` (8 rows of the 9 ENEMY_PLAY_FIELDS,
        newest first; unused rows -1, -1, 0...), ``enemy_seen`` (8), ``enemy_seen_evolution`` (8),
        ``enemy_seen_evolution_need`` (8). Card fields are vocabulary ids when a vocabulary was
        given, else row names."""
        tick = self.tick
        rows = []
        for r in range(self.rows):
            if r >= len(self.placed):
                rows.append([-1, -1, 0, 0, 0, 0, 0, 0, 0])
                continue
            p = self.placed[len(self.placed) - 1 - r]
            flags = (PLAY_CARD_SHOWN if p.card_shown else 0) | (PLAY_POINT_SHOWN if p.point_shown else 0)
            flags |= PLAY_MIRROR if p.mirror and p.card_shown else 0
            flags |= PLAY_EVOLUTION_DIAMOND if p.diamond_shown else 0
            rows.append([
                p.card if p.card_shown else UNKNOWN,
                p.cast if p.card_shown else UNKNOWN,
                p.form if p.card_shown else UNKNOWN,
                tick - p.tick,
                self.to_seat_x(p.x) if p.point_shown else UNKNOWN,
                self.to_seat_y(p.y) if p.point_shown else UNKNOWN,
                p.kind,
                flags,
                tick - p.point_tick if p.point_shown else UNKNOWN,
            ])
        seen = [self._id(n) for n in self.seen] + [-1] * (self.deck_size - len(self.seen))
        evo, need = [], []
        for k in range(self.deck_size):
            marked = self.evolution.get(self.seen[k]) if k < len(self.seen) else None
            evo.append(UNKNOWN if marked is None else marked[0])
            need.append(0 if marked is None else marked[1])
        return dict(tick=tick, enemy_play_count=self.placed_count, enemy_elixir=self.elixir.count.elixir,
                    enemy_plays=rows, enemy_seen=seen, enemy_seen_evolution=evo, enemy_seen_evolution_need=need)

    def write_header(self, raw, fields: Mapping[str, Sequence[int]]) -> None:
        """Writes :meth:`header` into an observation array ``raw`` by the schema's header field
        indices (``fields``: name -> indices, as live_client.memory_policy.Encoder.h). Needs a
        vocabulary."""
        if self.ids is None:
            raise ValueError("write_header needs the vocabulary")
        h = self.header()
        raw[fields["enemy_play_count"][0]] = h["enemy_play_count"]
        raw[fields["enemy_elixir"][0]] = h["enemy_elixir"]
        for r, row in enumerate(h["enemy_plays"]):
            for f, name in enumerate(ENEMY_PLAY_FIELDS):
                raw[fields[name][r]] = row[f]
        for name in ("enemy_seen", "enemy_seen_evolution", "enemy_seen_evolution_need"):
            for k, v in enumerate(h[name]):
                raw[fields[name][k]] = v

    def sees(self, u: Mapping[str, Any]) -> bool:
        """SeatView.sees: its own, every tower, every enemy character but one waiting its turn to
        deploy. Also the rule for a row's target: a target not seen is written as no target."""
        if int(u["owner"]) == self.seat or self.is_tower(u):
            return True
        return self._state(u) != WAITING_TO_DEPLOY

    def underground(self, u: Mapping[str, Any]) -> bool:
        """CharacterEntity.underground: tunnelling (spawn pathfind) or routing where its ability
        sent it (in-game pathfind) unless its row stays visible there."""
        if "underground" in u:
            return bool(u["underground"])
        if self.is_tower(u):
            return False
        state = self._state(u)
        return state == SPAWN_PATHFIND or (state == INGAME_PATHFIND and not self.units.get(u["name"], {}).get(
            "ingame_pathfind_visible", False))

    def trail(self, u: Mapping[str, Any]) -> bool:
        """SeatView.trail: an enemy ground unit travelling underground, shown as its trail alone."""
        return (int(u["owner"]) != self.seat and not self.is_tower(u) and self.underground(u)
                and int(self.units.get(u["name"], {}).get("flying_height", 0)) == 0)

    def bar_shown(self, u: Mapping[str, Any]) -> bool:
        """SeatView.Bars.shown: hit points and shield shown for its own and towers; for an enemy
        character, while its health bar shows and it is not underground."""
        if int(u["owner"]) == self.seat or self.is_tower(u):
            return True
        if self.underground(u):
            return False
        rule = self._rule(u["name"])
        if rule == "damaged":
            return int(u["object_id"]) in self.damaged and not self._rolling(u)
        return rule == "always"

    def _rolling(self, u: Mapping[str, Any]) -> bool:
        if "rolling" in u:
            return bool(u["rolling"])
        actions = u.get("running_actions")
        return bool(actions) and any(a in self.hide_while_running for a in actions)

    def entity(self, u: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the seat is shown of one character or tower read off the board: None when it is not
        listed (an enemy waiting its turn to deploy); else ``trail`` (shown as an underground trail),
        ``row`` (vocabulary id / name, -1 for a trail), ``hp``, ``max_hp``, ``shield``, ``level``
        (-1 where not shown), and for a trail ``flags`` (alive|hidden|underground, the whole flags
        field) and ``target`` -1, ``ability_ticks`` -1, buffs none."""
        if not self.sees(u):
            return None
        if self.trail(u):
            alive = F_ALIVE if u.get("alive", int(u.get("hp", 1)) > 0) else 0
            return dict(trail=True, row=self._id(u["name"]) if self.trail_names_card else UNKNOWN,
                        hp=UNKNOWN, max_hp=UNKNOWN, shield=UNKNOWN, level=UNKNOWN,
                        flags=alive | F_HIDDEN | F_UNDERGROUND, target=-1, ability_ticks=-1)
        bar = self.bar_shown(u)
        return dict(trail=False, row=self._id(u["name"]),
                    hp=int(u["hp"]) if bar else UNKNOWN, max_hp=int(u["max_hp"]),
                    shield=int(u.get("shield", 0)) if bar else UNKNOWN, level=int(u.get("level", UNKNOWN)))

    def aim_hidden(self, deploy_index: int) -> bool:
        """Whether an enemy projectile of the play with this deploy index has its aim hidden: a spell
        launched from the king whose point the screen has not shown yet (LadderEnv.aimHidden)."""
        if not 0 <= deploy_index < len(self.all_plays):
            return False
        p = self.all_plays[deploy_index]
        return p.kind == PLAY_LAUNCHED and not p.point_shown

    def play_rows(self) -> list[_Seen]:
        """The plays placed, by deploy index (for diagnostics)."""
        return list(self.all_plays)


def _guarded_distance(dx: int, dy: int) -> int:
    """FixedMath.guardedDistance: the floor of the root of dx^2 + dy^2, 65535 when it saturates."""
    limit = 46340
    if not (-limit <= dx <= limit and -limit <= dy <= limit):
        return 65535
    s = dx * dx + dy * dy
    if s >= 2**31 - 1:
        return 65535
    return math.isqrt(s)
