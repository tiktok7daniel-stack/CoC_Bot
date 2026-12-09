"""Phase D: are the look-ahead's expected gains calibrated, and where should the arbiter abstain?

  python scripts/fork_calibration.py OUT.json RESULTS.json [RESULTS.json ...]

Input: abi_arena result files whose rows carry `calibration` pairs (expected, observed, outcome): the fork value the
arbiter expected for the move it made and the value observed in the battle afterwards (royale.abi.arbiter).

Split BY GAME, never by decision (decisions of one game are not independent): games with an even seed fit, games
with an odd seed evaluate. Fitted on the fit half only:
  shift   observed ~ expected - b                 (the 6.12.0 "forks are optimistic by 0.08")
  linear  observed ~ a * expected + b
  abstain the smallest |expected| above which the sign of the expected gain is right at least 60% of the time
Reported on the evaluation half: bias, mean absolute error, slope, a reliability table (expected deciles: mean
expected vs mean observed), sign agreement by |expected| bin, and a game-level bootstrap interval of the bias.
"""
import argparse
import json
import random
from pathlib import Path


def pairs(files):
    out = []
    for f in files:
        for row in json.loads(Path(f).read_text(encoding="utf-8")):
            game = (Path(f).stem, row.get("config"), row.get("matchup"), row.get("seed"), row.get("seat"))
            for e, o, outcome in row.get("calibration") or ():
                out.append((game, row.get("seed"), float(e), float(o), outcome))
    return out


def fit_linear(rows):
    n = len(rows)
    mx = sum(e for e, _ in rows) / n
    my = sum(o for _, o in rows) / n
    sxx = sum((e - mx) ** 2 for e, _ in rows) or 1e-9
    a = sum((e - mx) * (o - my) for e, o in rows) / sxx
    return a, my - a * mx


def describe(rows, predict):
    errs = [predict(e) - o for e, o in rows]
    n = len(rows)
    a, b = fit_linear([(predict(e), o) for e, o in rows])
    return {"n": n, "bias": round(sum(errs) / n, 4), "mae": round(sum(abs(x) for x in errs) / n, 4),
            "slope_of_observed_on_predicted": round(a, 3)}


def reliability(rows, bins=10):
    rows = sorted(rows)
    out = []
    for k in range(bins):
        part = rows[k * len(rows) // bins:(k + 1) * len(rows) // bins]
        if part:
            out.append({"expected": round(sum(e for e, _ in part) / len(part), 4),
                        "observed": round(sum(o for _, o in part) / len(part), 4), "n": len(part)})
    return out


def sign_table(rows, edges=(0.0, 0.02, 0.05, 0.1, 0.2, 1e9)):
    out = []
    for lo, hi in zip(edges, edges[1:]):
        part = [(e, o) for e, o in rows if lo <= abs(e) < hi and o != 0]
        if part:
            right = sum((e > 0) == (o > 0) for e, o in part) / len(part)
            out.append({"abs_expected": f"{lo}-{hi if hi < 1e9 else 'inf'}", "n": len(part), "sign_right": round(right, 3)})
    return out


def threshold(rows, want=0.6, edges=(0.0, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.2, 1e9)):
    """The smallest t such that EVERY |expected| band at or above t gets the sign right >= `want` (a pooled rate
    would let reliable large gains hide a coin-flip band just above t)."""
    bands = []
    for lo, hi in zip(edges, edges[1:]):
        part = [(e, o) for e, o in rows if lo <= abs(e) < hi and o != 0]
        bands.append((lo, len(part), sum((e > 0) == (o > 0) for e, o in part) / len(part) if part else None))
    for k, (lo, _, _) in enumerate(bands):
        if all(rate is None or n < 30 or rate >= want for _, n, rate in bands[k:]):
            return lo
    return None


def bootstrap_bias(groups, predict, reps=2000, seed=1):
    rng = random.Random(seed)
    keys = list(groups)
    stats = []
    for _ in range(reps):
        pick = [groups[rng.choice(keys)] for _ in keys]
        flat = [x for g in pick for x in g]
        stats.append(sum(predict(e) - o for e, o in flat) / len(flat))
    stats.sort()
    return round(stats[int(0.025 * reps)], 4), round(stats[int(0.975 * reps)], 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("results", nargs="+")
    a = ap.parse_args()
    data = pairs(a.results)
    fit = [(e, o) for _, s, e, o, _ in data if s % 2 == 0]
    test_rows = [(g, e, o) for g, s, e, o, _ in data if s % 2 == 1]
    test = [(e, o) for _, e, o in test_rows]
    groups = {}
    for g, e, o in test_rows:
        groups.setdefault(g, []).append((e, o))
    shift = sum(e - o for e, o in fit) / len(fit)
    la, lb = fit_linear(fit)
    t = threshold(fit)
    models = {"as is": lambda e: e, "shift": lambda e: e - shift, "linear": lambda e: la * e + lb}
    report = {"files": a.results, "fit_pairs": len(fit), "test_pairs": len(test), "test_games": len(groups),
              "fitted": {"shift": round(shift, 4), "linear": [round(la, 4), round(lb, 4)], "abstain_below": t},
              "test": {name: {**describe(test, f), "bias_95ci_by_game": bootstrap_bias(groups, f)}
                       for name, f in models.items()},
              "reliability_test_as_is": reliability(test), "sign_by_abs_expected_test": sign_table(test)}
    if t is not None:
        kept = [(e, o) for e, o in test if abs(e) >= t and o != 0]
        report["abstain_test"] = {"threshold": t, "kept_share": round(len(kept) / max(1, len(test)), 3),
                                  "sign_right_kept": round(sum((e > 0) == (o > 0) for e, o in kept) / max(1, len(kept)), 3)}
    Path(a.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
