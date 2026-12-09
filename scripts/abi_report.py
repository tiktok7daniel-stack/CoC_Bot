"""Summaries of abi_arena.py and abi_scenarios.py results, every configuration paired with "base" on the same
matchup, seed and seat (or scenario, deck and seed).

  python scripts/abi_report.py arena  RESULTS.json [MORE.json ...]
  python scripts/abi_report.py scenes RESULTS.json [MORE.json ...]

arena: wins with a Wilson 95% interval, mean tower margin (taken - lost, tower life), the paired margin difference
against base with a bootstrap 95% interval, elixir spent per tower life taken, refused plays, interventions per
match, audit gains (the chosen plan re-checked on new forks), expected-vs-observed gap, and latency per stage.
scenes: the scenario score (royale.abi.evaluate.score) per configuration and the paired difference against base.
"""
import json
import math
import random
import sys
from collections import defaultdict

sys.path.insert(0, __file__.rsplit("scripts", 1)[0] + "src")


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(c - h, 3), round(c + h, 3)


def boot(diffs, rounds=4000, seed=0):
    if not diffs:
        return None
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(rounds))
    return round(means[int(0.025 * rounds)], 3), round(means[int(0.975 * rounds)], 3)


def pct(values, q):
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(q * len(v)))], 1)


def arena(rows):
    rows = [r for r in rows if r.get("result") != "fault"]
    by = defaultdict(dict)
    for r in rows:
        by[r["config"]][(r["matchup"], r["seed"], r["seat"])] = r
    base = by.get("base", {})
    out = {}
    for config, games in by.items():
        g = list(games.values())
        wins = sum(r["result"] == "win" for r in g)
        margin = [r["taken"] - r["lost"] for r in g]
        paired = [games[k]["taken"] - games[k]["lost"] - (base[k]["taken"] - base[k]["lost"])
                  for k in games if k in base]
        flips = sum((games[k]["result"] == "win") - (base[k]["result"] == "win") for k in games if k in base)
        inter = [sum(v for o, v in r.get("outcomes", {}).items() if o in ("tile", "card", "timing", "wait", "plan"))
                 for r in g]
        audits = [a for r in g for a in r.get("audits", [])]
        cal = [c for r in g for c in r.get("calibration", [])]
        inter_cal = [o - e for e, o, kind in cal if kind in ("tile", "card", "timing", "wait", "plan")]
        total = [x for r in g for x in r.get("stage_ms", {}).get("total_ms", [])]
        look = [x for r in g for x in r.get("stage_ms", {}).get("lookahead_ms", [])]
        taken = sum(r["taken"] for r in g)
        contract = defaultdict(int)
        for r in g:
            for k, v in r.get("contract", {}).items():
                contract[k] += v
        out[config] = {
            "games": len(g), "wins": wins, "win_rate": round(wins / len(g), 3), "win_ci": wilson(wins, len(g)),
            "margin": round(sum(margin) / len(g), 3),
            "paired_vs_base": round(sum(paired) / len(paired), 3) if paired else None,
            "paired_ci": boot(paired) if config != "base" else None, "net_wins_vs_base": flips,
            "elixir_per_tower": round(sum(r["elixir_spent"] for r in g) / taken, 1) if taken else None,
            "refused": sum(r["refused"] for r in g), "interventions_per_game": round(sum(inter) / len(g), 1),
            "audit_n": len(audits), "audit_positive": round(sum(a > 0 for a in audits) / len(audits), 3)
            if audits else None, "audit_mean": round(sum(audits) / len(audits), 3) if audits else None,
            "intervention_gap": round(sum(inter_cal) / len(inter_cal), 3) if inter_cal else None,
            "contract": dict(contract),
            "total_ms": {"p50": pct(total, .5), "p95": pct(total, .95), "p99": pct(total, .99),
                         "max": pct(total, 1.0)},
            "lookahead_ms_p95": pct(look, .95)}
    return out


def scenes(rows):
    rows = [r for r in rows if not r.get("script_missed")]
    by = defaultdict(dict)
    for r in rows:
        by[r["config"]][(r["deck"], r["scenario"], r["seed"])] = r
    base = by.get("base", {})
    out = {}
    for config, cases in by.items():
        paired = [cases[k]["value"] - base[k]["value"] for k in cases if k in base]
        per = defaultdict(list)
        for k in cases:
            if k in base:
                per[k[1]].append(cases[k]["value"] - base[k]["value"])
        out[config] = {"cases": len(cases), "mean": round(sum(r["value"] for r in cases.values()) / len(cases), 3),
                       "paired_vs_base": round(sum(paired) / len(paired), 3) if paired else None,
                       "paired_ci": boot(paired) if config != "base" else None,
                       "better/worse/same": [sum(d > 0.02 for d in paired), sum(d < -0.02 for d in paired),
                                             sum(abs(d) <= 0.02 for d in paired)],
                       "by_scenario": {s: round(sum(v) / len(v), 3) for s, v in sorted(per.items())}}
    return out


def main():
    kind, files = sys.argv[1], sys.argv[2:]
    rows = [r for f in files for r in json.load(open(f, encoding="utf-8"))]
    print(json.dumps((arena if kind == "arena" else scenes)(rows), indent=1))


if __name__ == "__main__":
    main()
