"""One interface to every battle simulator, and headless policy evaluation on it.

A policy gets a SeatView and a random generator and answers with a Play or None (wait). A SeatView holds only what
the player of that seat sees on a real screen: never the opponent's hand and never their real elixir. Their elixir is
estimated from the plays that were visible, as on a phone. Both seats see the arena from their own side: tile x 0..17
from the left, y 0..31 from our back edge.

    python -m royale.simulation status
    python -m royale.simulation bench --battles 20
    python -m royale.simulation evaluate --policy board --opponent random --seeds 10

Simulators are not interchangeable: every report names its backend, and results of two backends are never merged.
"""
import argparse
import json
import math
import os
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "seat-view/1"
WIDTH, HEIGHT = 18, 32
DECISION_TICKS = 10                                   # one decision a second on the C++ engine (10 ticks a second)
ELIXIR_PER_TICK = 0.035                               # the C++ engine's own rate at x1
HAND_DELAY_TICKS = 20                                 # a card that just came into the hand cannot be played yet
CRFORGE = Path(os.environ.get("CLASH_FARMER_CRFORGE", "C:/AI/External-Survey/voonhous_crforge"))
CRFORGE_PYTHON = Path(os.environ.get("CLASH_FARMER_CRFORGE_PYTHON", "C:/AI/crforge-venv/Scripts/python.exe"))
CRFORGE_TABLES = os.environ.get("CLASH_FARMER_CRFORGE_TABLES", "")


@dataclass(frozen=True)
class Play:
    slot: int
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


class CppBattle:
    """A whole battle on the C++ engine (third_party/clash_royale_env, MIT)."""

    backend = "cpp"

    def __init__(self, decks, seed):
        from royale import engine
        self.E, self.m = engine, engine.module()
        if self.m is None:
            raise RuntimeError(engine._S["why"])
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
        return SeatView(tick / 10.0, elixir, self.estimates[other].value, tuple(hand), tuple(units),
                        tuple(self._life(seat, s) for s in (left, right, 0)),
                        tuple(self._life(other, s) for s in (left, right, 0)), legal)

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


def play(policies, decks, seed, *, stop=None, decision_ms=None, battle=CppBattle):
    """One whole battle -> the finished battle, or None when `stop` was set."""
    fight = battle(decks, seed)
    rngs = [random.Random(f"{seed}/{seat}") for seat in (0, 1)]
    while not fight.done:
        if stop is not None and stop():
            return None
        acts = []
        for seat in (0, 1):
            t = time.perf_counter()
            acts.append(policies[seat](fight.view(seat), rngs[seat]))
            if decision_ms is not None:
                decision_ms[seat].append((time.perf_counter() - t) * 1000)
        fight.step(acts)
    return fight


def evaluate(candidate, opponent, decks, seeds, *, stop=None):
    """Every (deck, opponent deck) pair on every seed, from both seats."""
    result = {"schema": "simulation-result/1", "backend": CppBattle.backend, "view": SCHEMA,
              "candidate": candidate.name, "opponent": opponent.name, "games": 0, "wins": 0, "losses": 0,
              "draws": 0, "plays": 0, "refused_plays": 0, "stopped": False, "by_deck": {}}
    ms = []
    for name, ours, theirs in decks:
        row = result["by_deck"].setdefault(name, {"wins": 0, "losses": 0, "draws": 0})
        for seed in seeds:
            for seat in (0, 1):
                pair, cards = (candidate, opponent), (ours, theirs)
                timing = [[], []]
                fight = play(pair if seat == 0 else pair[::-1], cards if seat == 0 else cards[::-1], seed,
                             stop=stop, decision_ms=timing)
                if fight is None:
                    result["stopped"] = True
                    break
                won = fight.winner()
                key = "draws" if won is None else "wins" if won == seat else "losses"
                result[key] += 1
                row[key] += 1
                result["games"] += 1
                result["plays"] += fight.plays[seat]
                result["refused_plays"] += fight.refused[seat]
                ms += timing[seat]
            if result["stopped"]:
                break
        if result["stopped"]:
            break
    result["win_rate"] = round(result["wins"] / result["games"], 3) if result["games"] else None
    result["win_rate_95"] = wilson(result["wins"], result["games"])
    result["decision_ms"] = percentiles(ms)
    return result


def bench(battles, deck):
    """Full battles with both sides playing; the policies' own time is inside the measure."""
    ticks, seconds, started = 0, [], time.perf_counter()
    for seed in range(battles):
        t = time.perf_counter()
        ticks += play((RandomLegal(), RandomLegal()), (deck, deck), seed).tick
        seconds.append((time.perf_counter() - t) * 1000)
    total = time.perf_counter() - started
    return {"backend": CppBattle.backend, "what": "full battles, random play on both sides, one process",
            "battles": battles, "ticks": ticks, "ticks_per_s": round(ticks / total),
            "battles_per_s": round(battles / total, 2), "battle_ms": percentiles(seconds)}


# ------------------------------------------------------------------ which simulators this PC has
def status():
    """Every backend with what it can do here, and why not when it cannot."""
    from royale import engine
    cpp = engine.selftest()
    built = any((CRFORGE / "env/build/install/env/lib").glob("*.jar")) and CRFORGE_PYTHON.is_file()
    tables = bool(CRFORGE_TABLES) and Path(CRFORGE_TABLES).is_dir()
    return [
        {"key": "cpp", "name": "ClashRoyaleEnv (C++)", "licence": "MIT", "battles": bool(cpp),
         "status": "ready" if cpp else "unavailable", "why": "" if cpp else engine._S["why"]},
        # Battles stay False until a CRForge battle adapter is verified: its bridge alone plays none.
        {"key": "crforge", "name": "CRForge", "licence": "Apache-2.0", "battles": False,
         "status": "unavailable" if not built else "tables_found" if tables else "bridge_only",
         "why": "CRForge is not built on this PC" if not built else
                "its battle adapter is not verified yet" if tables else
                "its game tables are not on this PC, so it plays no battles"},
    ]


def deck_pairs(names):
    from royale.model_manager import HOG, NATIVE, training_deck
    known = {"hog": HOG, "native": NATIVE}
    decks = {n: training_deck(known[n]) for n in names}
    if None in decks.values():
        raise ValueError("The C++ engine cannot play one of these decks exactly")
    return [(f"{a} vs {b}", decks[a], decks[b]) for a in decks for b in decks]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="royale.simulation")
    sub = parser.add_subparsers(dest="job", required=True)
    sub.add_parser("status")
    b = sub.add_parser("bench")
    b.add_argument("--battles", type=int, default=20)
    e = sub.add_parser("evaluate")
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
        out = bench(args.battles, deck_pairs(["hog"])[0][1])
    else:
        out = evaluate(policy(args.policy, args.policy_checkpoint), policy(args.opponent, args.opponent_checkpoint),
                       deck_pairs(args.decks), range(args.seeds),
                       stop=args.stop_file.exists if args.stop_file else None)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
