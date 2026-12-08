"""Async deep path in whole CRForge matches: the robust arbiter OFF the fast path, paced like the live game.

  python scripts/async_arena.py OUT.json --mode base|sync|async [--seeds ...] [--matchups ...] [--speed 1]

Our seat, every picture (FRAME = 5 ticks = 0.25 s of game):
  fast path  BattleState snapshot (StateTracker.from_crforge) -> submit to the deep path (latest only, O(1)).
             At a decision tick (every 20 ticks) the board net proposes `b` NOW. If the deep path holds a result that
             is fresh (same battle and model, <= MAX_LAG revisions = 0.5 s of game behind, <= MAX_AGE_S old) AND
             was computed for the same proposal (same card and tile: the board net is deterministic on what it sees),
             that result's verdict is played (accept -> b; card / tile / timing / wait -> the alternative, re-checked
             against the hand, elixir and placement NOW). Otherwise `b` is played. The fast path never waits.
  deep path  one worker thread: on a copy of the battle (fork_from into a holder vector the job is not reading) it
             runs the arbiter's own decision (`Arbiter._decide`: candidates, robust CRForge look-ahead, margin,
             agreement) for the board net's proposal at that snapshot, within the adaptive budget.
Config `robust-np` = the 6.12.0 robust preset without two-step plans (a plan spans decisions, which a verdict that
may be dropped cannot carry); mode `sync` runs it ON the fast path (zero-latency reference, blocking), `base` is the
model alone. The game is paced at --speed x real time in async mode so deep-path latency costs game time.

Per game: result, towers, fast-path ms (snapshot + proposal + lookup; the battle COPY is a harness cost, reported
apart), deep results used / rejected (why), proposals matched, verdicts applied, overrides.
"""
import argparse
import dataclasses
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from royale.abi.runtime import ensure_crforge  # noqa: E402

if ensure_crforge():
    sys.exit(ensure_crforge())
from royale import simulation as sim  # noqa: E402
from royale.abi import deep_path as dp  # noqa: E402
from royale.abi.arbiter import PRESETS, Arbiter, _describe  # noqa: E402
from royale.abi.counterfactual import Lookahead  # noqa: E402
from royale.abi.state import StateTracker  # noqa: E402
from deep_path_soak import Holders  # noqa: E402

CONFIG = dataclasses.replace(PRESETS["robust"], name="robust-np", plans=False)
MAX_LAG, MAX_AGE_S = 2, 0.5


class Snap:
    """What the deep path is handed: the immutable state and the battle copy it alone reads."""

    def __init__(self, state, copy, holder, seat):
        self.state, self.copy, self.holder, self.seat = state, copy, holder, seat
        self.battle_id, self.revision = state.battle_id, state.revision


def deep_job(deck, seed):
    lookahead = Lookahead(24, rollout_factory=lambda: sim.policy("board"))
    arb = Arbiter(sim.policy("board"), deck, CONFIG, lookahead, seed=seed)

    def job(snap, token):
        token.check()
        arb.config = dataclasses.replace(CONFIG, budget_ms=max(1.0, token.left() * 1000))
        arb.begin(snap.copy, snap.seat)
        state = arb.tracker.from_crforge(snap.copy)
        view = snap.copy.view(snap.seat)
        base = arb.base(view, random.Random(0))
        record = {}
        play, outcome, why = arb._decide(state, view, base, {}, record)
        token.check()
        return {"base": _describe(state, base), "play": None if play is None else (play.slot, play.x, play.y),
                "outcome": outcome, "gain": record.get("gain")}
    return job


class AsyncRobust:
    name = "async:robust-np"

    def __init__(self, deck, seed, budget_ms):
        self.deck, self.seed, self.budget_ms = deck, seed, budget_ms
        self.base = sim.policy("board")
        self.holders = Holders()
        self.deep = dp.DeepPath(deep_job(deck, seed), model="board+robust-np",
                                budget=dp.Budget(start_ms=budget_ms, min_ms=80, max_ms=600, fast_limit_ms=20),
                                max_lag=MAX_LAG, max_age_s=MAX_AGE_S)
        self.stats = Counter()
        self.fast_ms, self.copy_ms = [], []
        self.period = None

    def begin(self, fight, seat):
        self.fight, self.seat = fight, seat
        self.period = fight.FRAME
        self.tracker = StateTracker(seat)
        return self

    def __call__(self, view, rng):
        t0 = time.perf_counter()
        state = self.tracker.from_crforge(self.fight)
        play = None
        if self.fight.tick % self.fight.DECISION == 0:
            b = self.base(view, rng)
            play = b
            value, why = self.deep.result_for(state)
            self.stats["decisions"] += 1
            if value is None:
                self.stats[f"fallback_{why}"] += 1
            elif value["base"] != _describe(state, b):
                self.stats["fallback_other_proposal"] += 1
            else:
                self.stats["matched"] += 1
                self.stats[f"verdict_{value['outcome']}"] += 1
                if value["outcome"] != "accept":
                    alt = None if value["play"] is None else sim.Play(*value["play"])
                    if self._valid(state, alt):
                        play = alt
                        self.stats["override"] += 1
                    else:
                        self.stats["override_invalid_now"] += 1
        fast = (time.perf_counter() - t0) * 1000
        self.deep.budget.fast(fast)
        c0 = time.perf_counter()
        with self.deep._lock:
            avoid = {getattr(x, "holder", None) for x in
                     ([self.deep._running[0]] if self.deep._running else []) + ([self.deep._slot] if self.deep._slot else [])}
        k, copy = self.holders.copy(self.fight, avoid)
        self.deep.submit(Snap(state, copy, k, self.seat))
        self.copy_ms.append((time.perf_counter() - c0) * 1000)
        self.fast_ms.append(fast)
        return play

    @staticmethod
    def _valid(state, play):
        if play is None:
            return True                                   # the verdict was to wait
        hand = {s: (n, c, r) for s, n, c, r in state.hand}
        if play.slot not in hand:
            return False
        _, cost, ready = hand[play.slot]
        if not ready or cost > state.elixir + 1e-6:
            return False
        return state.legal is None or state.legal(play.slot, play.x, play.y)


class Timed:
    """The model alone, its decision timed like the async fast path's (snapshot excluded: the base has none)."""

    def __init__(self, base):
        self.base, self.fast_ms, self.name = base, [], base.name

    def __call__(self, view, rng):
        t0 = time.perf_counter()
        play = self.base(view, rng)
        self.fast_ms.append((time.perf_counter() - t0) * 1000)
        return play


def q(v, p):
    v = sorted(v)
    return round(v[int(p * (len(v) - 1))], 3) if v else None


def match(mode, ours, theirs, seed, seat, speed, budget_ms):
    lookahead = None
    if mode == "base":
        policy = Timed(sim.policy("board"))
    elif mode == "sync":
        lookahead = Lookahead(24, rollout_factory=lambda: sim.policy("board"))
        policy = Arbiter(sim.policy("board"), ours, CONFIG, lookahead, seed=seed)
    else:
        policy = AsyncRobust(ours, seed, budget_ms)
    opponent = sim.policy("board")
    pair = (policy, opponent) if seat == 0 else (opponent, policy)
    decks = (ours, theirs) if seat == 0 else (theirs, ours)
    clock = {"start": time.perf_counter(), "ticks": 0}

    def pace(fight):
        if mode != "async":
            return
        due = clock["start"] + fight.tick / 20 / speed
        rest = due - time.perf_counter()
        if rest > 0:
            time.sleep(rest)
        else:
            clock["behind_max_s"] = max(clock.get("behind_max_s", 0.0), -rest)
    started = time.perf_counter()
    fight = sim.play(pair, decks, seed, engine="crforge", on_frame=pace)
    view = fight.view(seat)
    lost = sum(1 - v for v in view.our_towers)              # as scripts/abi_arena.py counts them
    taken = sum(1 - v for v in view.their_towers)
    winner = fight.winner()
    out = {"seed": seed, "seat": seat, "result": "draw" if winner is None else "win" if winner == seat else "loss",
           "taken": round(taken, 4), "lost": round(lost, 4), "seconds": round(time.perf_counter() - started, 1),
           "behind_max_s": round(clock.get("behind_max_s", 0.0), 3)}
    if mode == "async":
        out.update(stats=dict(policy.stats), fast_ms=[round(x, 3) for x in policy.fast_ms],
                   copy_ms={"p50": q(policy.copy_ms, .5), "p95": q(policy.copy_ms, .95), "p99": q(policy.copy_ms, .99)},
                   deep=policy.deep.report())
        policy.deep.close()
    if mode == "base":
        out.update(fast_ms=[round(x, 3) for x in policy.fast_ms])
    if mode == "sync":
        outcomes = Counter(r.get("outcome") for r in policy.log)
        out.update(stats=dict(outcomes), decision_ms=[round(r["ms"]["total_ms"], 2) for r in policy.log])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--mode", choices=("base", "sync", "async"), required=True)
    ap.add_argument("--seeds", nargs="+", type=int, default=[3300, 3301, 3302])
    ap.add_argument("--matchups", nargs="+", default=["hog:native", "hog:giant_double_dragon"])
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--budget-ms", type=float, default=200.0)
    a = ap.parse_args()
    decks = sim.decks()
    path = Path(a.out)
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []      # resumable
    done = {(r["matchup"], r["seed"], r["seat"]) for r in rows}
    for m in a.matchups:
        ours, theirs = m.split(":")
        for seed in a.seeds:
            for seat in (0, 1):
                if (m, seed, seat) in done:
                    continue
                r = match(a.mode, decks[ours], decks[theirs], seed, seat, a.speed, a.budget_ms)
                r.update(matchup=m, mode=a.mode)
                rows.append(r)
                path.write_text(json.dumps(rows), encoding="utf-8")
                print(a.mode, m, seed, seat, r["result"], r["taken"], r["lost"], r.get("stats"), flush=True)


if __name__ == "__main__":
    main()
