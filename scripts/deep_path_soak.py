"""Phase E: the deep path beside a running fast path, on CRForge battles paced like the live game.

  python scripts/deep_path_soak.py OUT.json [--seeds 5000 5001] [--speed 4] [--cycles 2]

Fast path (the decision every second of game, both seats): StateTracker snapshot + the Original AI board net. With
--deep, it also copies the battle (fork_from seat -1 into one of three holder vectors, never the one the deep job
reads) and submits the snapshot: the deep path runs the ROBUST arbiter in SHADOW on that copy (its own look-ahead
vector), adaptive budget. The game is paced at --speed x real time (a decision every 1/speed s).

Measured per run: fast-path ms (p50/p95/p99, the copy+submit part apart), deep jobs (completed, superseded,
cancelled, late, used/rejected and why, job ms, budget), threads and RSS before/after each cycle of open -> battles
-> close, and the actions played: with and without the deep path they must be IDENTICAL (shadow changes nothing).
"""
import argparse
import json
import random
import sys
import threading
import time
import weakref
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.abi.runtime import ensure_crforge  # noqa: E402

if ensure_crforge():
    sys.exit(ensure_crforge())
from royale import simulation as sim  # noqa: E402
from royale.abi import deep_path as dp  # noqa: E402
from royale.abi.arbiter import PRESETS, Arbiter  # noqa: E402
from royale.abi.counterfactual import Lookahead, _search_class  # noqa: E402
from royale.abi.state import StateTracker  # noqa: E402


def q(v, p):
    v = sorted(v)
    return round(v[int(p * (len(v) - 1))], 3) if v else None


def stats(v):
    return {"n": len(v), "p50": q(v, .5), "p95": q(v, .95), "p99": q(v, .99), "max": q(v, 1.0)}


class Holders:
    """Three single-battle vectors: the fast path copies into one the deep job is not reading."""

    def __init__(self):
        self.classes = [_search_class() for _ in range(3)]
        self.vectors = [c._vector(1) for c in self.classes]
        self.busy = set()

    def copy(self, real, avoid):
        k = next(i for i in range(3) if i not in avoid)
        cls, vec = self.classes[k], self.vectors[k]
        vec.fork_from(real.v, real.i, -1, [0])
        b = cls.__new__(cls)
        b._open(vec, 0)
        cls._owner[1] = [weakref.ref(b)]
        return k, b


def run_battle(pair, seed, speed, deep, holders, seat=0):
    real = sim.CRForgeBattle(pair, seed)
    base = [sim.policy("board"), sim.policy("board")]
    rngs = [random.Random(f"{seed}/0"), random.Random(f"{seed}/1")]
    tracker = StateTracker(seat)
    fast_ms, copy_ms, actions, used, why = [], [], [], 0, {}
    period = 1.0 / speed
    while not real.done:
        t0 = time.perf_counter()
        state = tracker.from_crforge(real)
        acts = [base[s](real.view(s), rngs[s]) for s in (0, 1)]
        if deep is not None:
            c0 = time.perf_counter()
            with deep._lock:
                avoid = {getattr(x, "holder", None) for x in
                         ([deep._running[0]] if deep._running else []) + ([deep._slot] if deep._slot else [])}
            k, copy = holders.copy(real, avoid)
            job_state = _Job(state, copy, k, seat)
            deep.submit(job_state)
            value, reason = deep.result_for(job_state)
            copy_ms.append((time.perf_counter() - c0) * 1000)
            if value is not None:
                used += 1
            else:
                why[reason] = why.get(reason, 0) + 1
        fast_ms.append((time.perf_counter() - t0) * 1000)
        actions.append([None if a is None else (a.slot, a.x, a.y) for a in acts])
        real.step(acts, real.DECISION)
        rest = period - (time.perf_counter() - t0)
        if rest > 0:
            time.sleep(rest)
    return {"fast_ms": fast_ms, "copy_ms": copy_ms, "actions": actions, "used": used, "rejected": why,
            "winner": real.winner()}


class _Job:
    """The snapshot the deep path gets: the immutable state plus the battle copy it may read."""

    def __init__(self, state, copy, holder, seat):
        self.state, self.copy, self.holder, self.seat = state, copy, holder, seat
        self.battle_id, self.revision = state.battle_id, state.revision


def make_job(deck):
    lookahead = Lookahead(24, rollout_factory=lambda: sim.policy("board"))
    arb = Arbiter(sim.policy("board"), deck, PRESETS["shadow"].__class__(
        "deep-shadow", lookahead=True, cards=True, timing=True, plans=True, robust=True, shadow=True),
        lookahead, seed=1)

    def job(snapshot, token):
        token.check()
        import dataclasses
        arb.config = dataclasses.replace(arb.config, budget_ms=max(1.0, token.left() * 1000))
        arb.begin(snapshot.copy, snapshot.seat)
        arb(snapshot.copy.view(snapshot.seat), random.Random(snapshot.revision))
        token.check()
        record = arb.log[-1]
        arb.log.clear()
        return {"would": record.get("would"), "outcome": record.get("outcome"), "why": record.get("why", "")[:80]}
    return job


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", nargs="+", type=int, default=[5000, 5001])
    ap.add_argument("--matchup", default="hog:native")
    ap.add_argument("--speed", type=float, default=4.0)
    ap.add_argument("--cycles", type=int, default=2)
    a = ap.parse_args()
    decks = sim.decks()
    ours, theirs = a.matchup.split(":")
    pair = (decks[ours], decks[theirs])
    me = psutil.Process()
    report = {"seeds": a.seeds, "matchup": a.matchup, "speed": a.speed, "runs": {}}
    baseline_actions = {}
    for mode in ("fast_only", "with_deep"):
        rows, cycles = [], []
        for cycle in range(a.cycles if mode == "with_deep" else 1):
            before = {"threads": threading.active_count(), "rss_mb": round(me.memory_info().rss / 2 ** 20)}
            deep = holders = None
            if mode == "with_deep":
                holders = Holders()
                deep = dp.DeepPath(make_job(pair[0]), model="board+robust-shadow",
                                   budget=dp.Budget(start_ms=300, min_ms=80, max_ms=900), max_lag=1, max_age_s=1.0)
            for seed in a.seeds:
                r = run_battle(pair, seed, a.speed, deep, holders)
                rows.append(r)
                if mode == "fast_only":
                    baseline_actions[seed] = r["actions"]
                else:
                    r["identical_to_fast_only"] = r["actions"] == baseline_actions[seed]
            deep_report = deep.report() if deep else None
            closed = deep.close() if deep else True
            time.sleep(0.3)
            after = {"threads": threading.active_count(), "rss_mb": round(me.memory_info().rss / 2 ** 20)}
            cycles.append({"before": before, "after": after, "closed": closed, "deep": deep_report})
        fast = [x for r in rows for x in r["fast_ms"][5:]]
        report["runs"][mode] = {
            "fast_ms": stats(fast), "copy_submit_ms": stats([x for r in rows for x in r["copy_ms"][5:]]),
            "decisions": sum(len(r["fast_ms"]) for r in rows), "used": sum(r["used"] for r in rows),
            "rejected": {k: sum(r["rejected"].get(k, 0) for r in rows) for k in {k for r in rows for k in r["rejected"]}},
            "identical_actions": [r.get("identical_to_fast_only") for r in rows] if mode == "with_deep" else None,
            "winners": [r["winner"] for r in rows], "cycles": cycles,
            "fast_without_copy_ms": stats([f - c for r in rows for f, c in list(zip(r["fast_ms"], r["copy_ms"]))[5:]])
            if mode == "with_deep" else None,
            "raw": [{"fast_ms": r["fast_ms"], "copy_ms": r["copy_ms"]} for r in rows]}
        print(mode, json.dumps({k: v for k, v in report["runs"][mode].items() if k not in ("cycles", "raw")}),
              flush=True)
    f, d = report["runs"]["fast_only"]["fast_ms"], report["runs"]["with_deep"]["fast_ms"]
    report["gates"] = {
        "fast_p95_added_ms": round(d["p95"] - f["p95"], 3), "fast_p95_ratio": round(d["p95"] / f["p95"], 3),
        "fast_p99_ratio": round(d["p99"] / f["p99"], 3),
        "shadow_identical": all(report["runs"]["with_deep"]["identical_actions"]),
        "threads_back": all(c["after"]["threads"] <= c["before"]["threads"] for c in report["runs"]["with_deep"]["cycles"]),
        "closed": all(c["closed"] for c in report["runs"]["with_deep"]["cycles"])}
    Path(a.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report["gates"], indent=1))
    print(json.dumps(report["runs"]["with_deep"]["cycles"], indent=1))


if __name__ == "__main__":
    main()
