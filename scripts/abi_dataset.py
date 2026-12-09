"""Phase G: decision dataset for offline learning / distillation, split by GAME with no leakage.

  python scripts/abi_dataset.py OUT_DIR [--train 600-611] [--val 700-703] [--heldout 3100-3105]
                                        [--matchups hog:native] [--heldout-matchups hog:native hog:pekka_bridge_spam]

Each game: the robust arbiter (look-ahead, CRForge) plays seat 0 against the board net. Every decision it looked
ahead on becomes one row:
  state       what OUR seat knew (royale.abi.state.BattleState from CRForge's fair seat view): clock, elixir, the
              opponent's estimated elixir, tower lives, units and their value by lane, threats, the hand's costs
  candidates  each plan the arbiter scored: kind, card, cost, roles, tile, distance to the deepest threat, and its
              fork value (the label: what the look-ahead measured; the teacher of a distilled estimator)
  chosen      which candidate the arbiter would play (index, gain)

Splits are fixed by seed ranges that must not overlap (checked): train = fit, val = choose settings, heldout = report
once. Held-out may include a matchup train never saw. No enemy hidden state is recorded (the seat view only).
Written: OUT_DIR/{train,val,heldout}.jsonl and manifest.json (seeds, matchups, versions, row counts, sha256).
"""
import argparse
import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.abi.runtime import ensure_crforge  # noqa: E402

if ensure_crforge():
    sys.exit(ensure_crforge())
from royale import simulation as sim  # noqa: E402
from royale.abi import cards as cardinfo  # noqa: E402
from royale.abi.arbiter import PRESETS, Arbiter  # noqa: E402
from royale.abi.counterfactual import Lookahead  # noqa: E402
from royale.abi import knowledge  # noqa: E402

KINDS = ("base", "wait", "tile", "card", "timing", "plan")
ROLES = ("win", "tank", "air_defense", "ground_defense", "big_spell", "small_spell", "swarm", "building", "control")


def seeds(text):
    lo, _, hi = text.partition("-")
    return list(range(int(lo), int(hi or lo) + 1))


def state_features(s):
    threats = s.threats()
    deep = threats[0] if threats else None
    oe, spread = s.opponent_elixir()
    lp = s.lane_pressure()
    f = {"t": s.t, "double": float(s.phase != "single"), "elixir": s.elixir, "opp_elixir": oe or 0.0,
         "opp_spread": spread or 0.0, "threats": len(threats), "threat_y": deep.y if deep else 32.0,
         "threat_value": sum(u.value for u in threats), "own_units": len(s.own()), "enemy_units": len(s.enemies()),
         **{f"tower_{k}": v for k, v in s.towers.items()}, **{f"press_{k}": v for k, v in lp.items()}}
    return f, deep


def candidate_features(plan, deep):
    step = plan.steps[0] if plan.steps else None
    f = {f"kind_{k}": float(plan.kind == k) for k in KINDS}
    if step is None:
        return {**f, "cost": 0.0, "x": 9.0, "y": 0.0, "delay": 0.0, "to_threat": 0.0, "same_lane": 0.0,
                "steps": 0.0, **{f"role_{r}": 0.0 for r in ROLES}}, None
    c = cardinfo.card(step.card)
    x, y = step.tile
    dist = math.dist((x, y), (deep.x, deep.y)) if deep else 0.0
    same = float(deep is not None and (x < 9) == (deep.x < 9))
    return {**f, "cost": float(c.cost), "x": float(x), "y": float(y), "delay": float(step.delay_s),
            "to_threat": dist, "same_lane": same, "steps": float(len(plan.steps)),
            **{f"role_{r}": float(r in c.roles) for r in ROLES}}, step.card


def play_game(pair, seed, lookahead, rows, role, matchup):
    base = sim.policy("board")
    arb = Arbiter(base, pair[0], PRESETS["robust"], lookahead, seed=seed)
    seen = {}
    real_run = lookahead.run

    def run(fight, seat, plans, *args, **kw):
        seen["plans"] = plans
        return real_run(fight, seat, plans, *args, **kw)
    lookahead.run = run
    try:
        def policy(view, rng):
            seen.pop("plans", None)
            out = arb(view, rng)
            rec = arb.log[-1]
            plans = seen.get("plans")
            if plans and "candidates" in rec and len(rec["candidates"]) == len(plans):
                state = arb.tracker._last[1]
                sf, deep = state_features(state)
                cands = []
                for p, c in zip(plans, rec["candidates"]):
                    cf, card = candidate_features(p, deep)
                    cands.append({"features": cf, "card": card, "value": c["value"], "forks": c["forks"]})
                best = max(range(len(cands)), key=lambda i: cands[i]["value"])
                rows.append({"role": role, "matchup": matchup, "seed": seed, "t": rec.get("t"),
                             "state": sf, "candidates": cands, "best": best,
                             "gain": round(cands[best]["value"] - cands[0]["value"], 4),
                             "outcome": rec.get("outcome"), "lookahead_ms": rec.get("ms", {}).get("lookahead_ms")})
            return out
        policy.begin = lambda fight, seat: (arb.begin(fight, seat), policy)[1]
        fight = sim.play((policy, sim.policy("board")), pair, seed, engine="crforge")
        return fight.winner()
    finally:
        lookahead.run = real_run


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--train", default="600-611")
    ap.add_argument("--val", default="700-703")
    ap.add_argument("--heldout", default="3100-3105")
    ap.add_argument("--matchups", nargs="+", default=["hog:native"])
    ap.add_argument("--heldout-matchups", nargs="+", default=["hog:native", "hog:pekka_bridge_spam"])
    a = ap.parse_args()
    roles = {"train": seeds(a.train), "val": seeds(a.val), "heldout": seeds(a.heldout)}
    all_seeds = [s for v in roles.values() for s in v]
    if len(all_seeds) != len(set(all_seeds)):
        sys.exit("seed ranges overlap: a game would be in two splits")
    if any(knowledge.split_of(s) == "eval" for s in roles["train"] + roles["val"]):
        sys.exit(f"train/val seeds must be below {knowledge.EVAL_SEED_FROM} (the store's held-out line)")
    a.out.mkdir(parents=True, exist_ok=True)
    decks = sim.decks()
    lookahead = Lookahead(24, rollout_factory=lambda: sim.policy("board"))
    manifest = {"made": time.strftime("%Y-%m-%d %H:%M:%S"), "versions": knowledge.versions(),
                "crforge_tables": sim.data_version("crforge"), "teacher": "arbiter robust (CRForge forks)",
                "roles": {}, "note": "seat view only; labels are fork values, not game outcomes"}
    started = time.perf_counter()
    for role, role_seeds in roles.items():
        rows = []
        matchups = a.heldout_matchups if role == "heldout" else a.matchups
        for m in matchups:
            ours, theirs = m.split(":")
            for seed in role_seeds:
                play_game((decks[ours], decks[theirs]), seed, lookahead, rows, role, m)
                print(role, m, seed, "rows", len(rows), round(time.perf_counter() - started), "s", flush=True)
        path = a.out / f"{role}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        manifest["roles"][role] = {"seeds": role_seeds, "matchups": matchups, "rows": len(rows),
                                   "candidates": sum(len(r["candidates"]) for r in rows),
                                   "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (a.out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
