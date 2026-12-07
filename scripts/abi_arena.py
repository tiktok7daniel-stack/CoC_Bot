"""Whole CRForge matches: the base model alone and with each ABI configuration, same seeds, both seats.

  python scripts/abi_arena.py OUT.json --configs base validated spatial predictive planning full
         --seeds 100 101 ... --matchups hog:native hog:giant_double_dragon ... [--audit 0.2]

Runs in the app's Python (onnxruntime); CRForge's packages are appended by royale.abi.runtime. The opponent is the
base model itself (Clash Farmer's Original AI board network) on the other deck. Per match: result, crowns, tower
life lost and taken, elixir spent, plays refused, every decision's outcome and stage timings. Nothing touches a
device, the game or a model's weights.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.abi.runtime import ensure_crforge  # noqa: E402

problem = ensure_crforge()
if problem:
    sys.exit(problem)

from royale import simulation as sim  # noqa: E402
from royale.abi import cards as cardinfo  # noqa: E402
from royale.abi.arbiter import PRESETS, Arbiter  # noqa: E402
from royale.abi.counterfactual import Lookahead  # noqa: E402


def match(config, ours, theirs, seed, seat, lookahead, audit, store=None, label="", opponent=None):
    base = sim.policy("board")
    log = []
    policy = base if config is None else Arbiter(base, ours, config, lookahead, seed=seed, audit=audit, log=log)
    opponent = opponent or sim.policy("board")
    pair = (policy, opponent) if seat == 0 else (opponent, policy)
    decks = (ours, theirs) if seat == 0 else (theirs, ours)
    ms = [[], []]
    spent = []

    def on_play(fight, s, act, card, confidence):
        if s == seat:
            spent.append(cardinfo.card(card).cost)
    t = time.perf_counter()
    fight = sim.play(pair, decks, seed, engine="crforge", decision_ms=ms, on_play=on_play)
    view = fight.view(seat)
    won = fight.winner()
    actions = getattr(policy, "actions", [])
    if store is not None and config is not None:
        from royale.abi import knowledge
        store.add(knowledge.from_arbiter(log, actions, f"{label}:{seed}:{seat}", seed, knowledge.versions()))
    pairs = [(r["expected"], r["observed"], r["outcome"]) for r in log if "observed" in r and "expected" in r]
    return {"seed": seed, "seat": seat, "result": "draw" if won is None else "win" if won == seat else "loss",
            "crowns": list(fight.seat_state(seat)["crowns"]), "own_towers": [round(x, 4) for x in view.our_towers],
            "enemy_towers": [round(x, 4) for x in view.their_towers],
            "taken": round(sum(1 - x for x in view.their_towers), 4),
            "lost": round(sum(1 - x for x in view.our_towers), 4), "elixir_spent": sum(spent),
            "plays": fight.plays[seat], "refused": fight.refused[seat], "seconds": round(time.perf_counter() - t, 1),
            "decision_ms": ms[seat], "outcomes": dict(Counter(r["outcome"] for r in log)),
            "abstain_why": dict(Counter(r["why"][:90] for r in log if r["outcome"] == "abstain")),
            "contract": dict(Counter(a.state for a in actions)),
            "failed_layers": dict(Counter(a.layer for a in actions if a.layer)),
            "audits": [r["audit"]["gain"] for r in log if "audit" in r and "gain" in r["audit"]],
            "gains": [r["gain"] for r in log if r.get("outcome") in ("tile", "card", "timing", "wait", "plan")
                      and "gain" in r],
            "calibration": pairs,
            "stage_ms": {k: [r["ms"][k] for r in log if k in r["ms"]] for k in
                         ("state_ms", "model_ms", "candidates_ms", "lookahead_ms", "evaluate_ms", "total_ms")}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--configs", nargs="+", default=list(PRESETS))
    ap.add_argument("--seeds", nargs="+", type=int, required=True)
    ap.add_argument("--matchups", nargs="+", default=["hog:native"])
    ap.add_argument("--audit", type=float, default=0.0)
    ap.add_argument("--width", type=int, default=24)
    ap.add_argument("--opponent", default="board",
                    help="board (the same model the look-ahead's rollouts use) or fl:<key> (a FirstLight/Everlight "
                         "release, a model the look-ahead never simulates)")
    ap.add_argument("--knowledge", help="folder of a royale.abi.knowledge store to append decision records to")
    a = ap.parse_args()
    decks = sim.decks()
    lookahead = Lookahead(a.width, rollout_factory=lambda: sim.policy("board"))
    opponent = None
    if a.opponent.startswith("fl:"):
        from royale import firstlight_sim
        opponent = firstlight_sim.policy(a.opponent[3:])
    rows = []
    out = Path(a.out)
    store = None
    if a.knowledge:
        from royale.abi.knowledge import KnowledgeStore
        store = KnowledgeStore(a.knowledge)
    for name in a.configs:
        config = PRESETS[name]
        for pair in a.matchups:
            ours, theirs = pair.split(":")
            for seed in a.seeds:
                for seat in (0, 1):
                    try:
                        row = match(config, decks[ours], decks[theirs], seed, seat, lookahead, a.audit, store,
                                    f"{name}:{pair}", opponent)
                    except sim.SimulationFault as fault:
                        row = {"seed": seed, "seat": seat, "result": "fault", "why": str(fault)}
                    row.update(config=name, matchup=pair, opponent=a.opponent)
                    rows.append(row)
                    print(name, pair, seed, seat, row["result"], row.get("crowns"), row.get("outcomes"),
                          row.get("seconds"), flush=True)
                    out.write_text(json.dumps(rows), encoding="utf-8")
    try:
        import psutil
        p = psutil.Process(os.getpid())
        print(json.dumps({"rss_mb": round(p.memory_info().rss / 2 ** 20), "cpu_s": round(sum(p.cpu_times()[:2]), 1)}))
    except ImportError:
        pass


if __name__ == "__main__":
    main()
