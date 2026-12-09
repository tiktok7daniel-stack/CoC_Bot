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


LEAD_TICKS = 10                  # async2: judge the decision at least 0.5 s of game ahead of the snapshot


def target_tick(tick, decision=20, strict=False, after_play=False):
    """async2: the first decision tick at least LEAD_TICKS after `tick`.
    async3 (strict): the NEXT decision tick only, and only when it is at least LEAD_TICKS away; else None. async2's
    rule let a snapshot taken before one of our decisions be judged for the decision after it, as if that one had
    played nothing (10.7 of 13.2 card verdicts a game were then unaffordable)."""
    if after_play and tick % decision == 0:
        return None                  # async4: copied before this tick's own play is applied: never projected
    if strict:
        nxt = (tick // decision + 1) * decision
        return nxt if nxt - tick >= LEAD_TICKS else None
    return -(-(tick + LEAD_TICKS) // decision) * decision


def deep_job(deck, seed, projected=False, strict=False, after_play=False):
    lookahead = Lookahead(24, rollout_factory=lambda: sim.policy("board"))
    arb = Arbiter(sim.policy("board"), deck, CONFIG, lookahead, seed=seed)

    def job(snap, token):
        token.check()
        target = None
        if projected:                    # play the copy forward to the decision it is for, nobody playing a card
            target = target_tick(snap.copy.tick, snap.copy.DECISION, strict, after_play)
            if target is None:
                return None
            if target - snap.copy.tick > 0 and not snap.copy.done:
                snap.copy.step([None, None], target - snap.copy.tick)
            token.check()
            if snap.copy.done:
                return None
        arb.config = dataclasses.replace(CONFIG, budget_ms=max(1.0, token.left() * 1000))
        arb.begin(snap.copy, snap.seat)
        state = arb.tracker.from_crforge(snap.copy)
        view = snap.copy.view(snap.seat)
        base = arb.base(view, random.Random(0))
        record = {}
        play, outcome, why = arb._decide(state, view, base, {}, record)
        token.check()
        return {"base": _describe(state, base), "play": None if play is None else (play.slot, play.x, play.y),
                "outcome": outcome, "gain": record.get("gain"), "target": target}
    return job


class AsyncRobust:
    name = "async:robust-np"
    max_lag, max_age_s = MAX_LAG, MAX_AGE_S

    projected = False
    strict = False
    after_play = False               # async4: no snapshot at a decision tick
    ages = False                     # async4: the copy keeps the units' ages (the board net reads them)

    def __init__(self, deck, seed, budget_ms):
        self.deck, self.seed, self.budget_ms = deck, seed, budget_ms
        self.base = sim.policy("board")
        self.holders = Holders()
        self.deep = dp.DeepPath(deep_job(deck, seed, self.projected, self.strict, self.after_play), model="board+robust-np",
                                budget=dp.Budget(start_ms=budget_ms, min_ms=80, max_ms=600, fast_limit_ms=20),
                                max_lag=self.max_lag, max_age_s=self.max_age_s)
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

    def _submit(self, state):
        c0 = time.perf_counter()
        with self.deep._lock:
            avoid = {getattr(x, "holder", None) for x in
                     ([self.deep._running[0]] if self.deep._running else []) + ([self.deep._slot] if self.deep._slot else [])}
        k, copy = self.holders.copy(self.fight, avoid)
        if self.ages:                # a fresh battle object starts every unit at age 0: the board net then proposes
            copy.first = tuple(dict(f) for f in self.fight.first)       # differently (117 -> 149 of 149 matched)
        self.deep.submit(Snap(state, copy, k, self.seat))
        self.copy_ms.append((time.perf_counter() - c0) * 1000)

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


class AsyncProjected(AsyncRobust):
    """async2: each snapshot is judged for the decision it comes before (the copy played forward to that tick with
    no card from either side); the fast path keeps fresh verdicts by target tick and uses the one for NOW."""
    name = "async2:robust-np"
    projected = True
    max_lag, max_age_s = 4, 1.0

    def __call__(self, view, rng):
        t0 = time.perf_counter()
        state = self.tracker.from_crforge(self.fight)
        value, why = self.deep.result_for(state)
        if value is not None and value.get("target") is not None:
            self.verdicts[value["target"]] = (value, time.perf_counter())
        play = None
        tick = self.fight.tick
        if tick % self.fight.DECISION == 0:
            b = self.base(view, rng)
            play = b
            self.stats["decisions"] += 1
            got = self.verdicts.pop(tick, None)
            if got is None:
                self.stats["fallback_no_verdict"] += 1
            elif time.perf_counter() - got[1] > self.max_age_s:
                self.stats["fallback_expired"] += 1
            elif got[0]["base"] != _describe(state, b):
                self.stats["fallback_other_proposal"] += 1
            else:
                value = got[0]
                self.stats["matched"] += 1
                self.stats[f"verdict_{value['outcome']}"] += 1
                if value["outcome"] != "accept":
                    alt = None if value["play"] is None else sim.Play(*value["play"])
                    if self._valid(state, alt):
                        play = alt
                        self.stats["override"] += 1
                    else:
                        self.stats["override_invalid_now"] += 1
                        if len(self.invalid) < 8:
                            self.invalid.append({"tick": tick, "verdict": value, "hand": [list(h) for h in state.hand],
                                                 "elixir": round(state.elixir, 2)})
            for old in [k for k in self.verdicts if k <= tick]:
                del self.verdicts[old]
        fast = (time.perf_counter() - t0) * 1000
        self.deep.budget.fast(fast)
        target = target_tick(tick, self.fight.DECISION, self.strict, self.after_play)
        if target is not None and target not in self.verdicts:
            self._submit(state)
        self.fast_ms.append(fast)
        return play

    def begin(self, fight, seat):
        self.verdicts, self.invalid = {}, []
        return super().begin(fight, seat)


class AsyncNext(AsyncProjected):
    """async3: as async2, but a snapshot is judged only for the next decision (none of ours in between)."""
    name = "async3:robust-np"
    strict = True


class AsyncFixed(AsyncNext):
    """async4: async3 without its two harness defects: a snapshot at a decision tick (copied before that tick's own
    play) is never projected, and the copy keeps the units' ages."""
    name = "async4:robust-np"
    after_play = True
    ages = True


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
    elif mode == "async2":
        policy = AsyncProjected(ours, seed, budget_ms)
    elif mode == "async3":
        policy = AsyncNext(ours, seed, budget_ms)
    elif mode == "async4":
        policy = AsyncFixed(ours, seed, budget_ms)
    else:
        policy = AsyncRobust(ours, seed, budget_ms)
    opponent = sim.policy("board")
    pair = (policy, opponent) if seat == 0 else (opponent, policy)
    decks = (ours, theirs) if seat == 0 else (theirs, ours)
    clock = {"start": time.perf_counter(), "ticks": 0}

    def pace(fight):
        if not mode.startswith("async"):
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
    if mode.startswith("async"):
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
    ap.add_argument("--mode", choices=("base", "sync", "async", "async2", "async3", "async4"), required=True)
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
