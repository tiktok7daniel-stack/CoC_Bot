"""Phase H of 6.13.0-dev: the pre-registered comparison of docs/evaluation-6.13.md, from the saved games.

  python scripts/phase_h_report.py RESULTS_DIR OUT.json

One game is one sample. Paired by (opponent, matchup, seed, seat); intervals resample games.
"""
import json
import random
import sys
from pathlib import Path


def load(folder):
    games = {}
    for path in sorted(Path(folder).glob("*.json")):
        if path.name.split("_")[0] not in ("board", "board2", "fl"):
            continue
        for r in json.loads(path.read_text(encoding="utf-8")):
            key = (r["opponent"], r["matchup"], r["seed"], r["seat"])
            if (r["config"],) + key in games:
                raise SystemExit(f"the same game twice: {r['config']} {key}")
            games[(r["config"],) + key] = r
    return games


def interval(values, n=10000, seed=0):
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return [round(means[int(n * .025)], 3), round(means[int(n * .975)], 3)]


def q(values, p):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(p * len(values)))], 2) if values else None


def paired(games, a, b, keep=lambda k: True):
    keys = [k[1:] for k in games if k[0] == a and (b,) + k[1:] in games and keep(k[1:])]
    d = [(games[(a,) + k]["taken"] - games[(a,) + k]["lost"]) - (games[(b,) + k]["taken"] - games[(b,) + k]["lost"])
         for k in keys]
    if not d:
        return None
    return {"games": len(d), "mean": round(sum(d) / len(d), 3), "ci95": interval(d), "better": sum(x > 1e-9 for x in d),
            "worse": sum(x < -1e-9 for x in d),
            "wins": [sum(games[(c,) + k]["result"] == "win" for k in keys) for c in (a, b)]}


def main(folder, out):
    games = load(folder)
    faults = [k for k, r in games.items() if r["result"] == "fault"]
    games = {k: r for k, r in games.items() if r["result"] != "fault"}
    configs = ("base", "robust", "calibrated")
    count = {c: sum(k[0] == c for k in games) for c in configs}
    pairs = (("robust", "base"), ("calibrated", "robust"), ("calibrated", "base"))
    groups = sorted({k[1:3] for k in games})
    res = {"games": count, "faults": [list(k) for k in faults], "pooled": {}, "by_group": {}, "latency": {}}
    for a, b in pairs:
        name = f"{a}-{b}"
        res["pooled"][name] = paired(games, a, b)
        res["by_group"][name] = {" ".join(g): paired(games, a, b, lambda k, g=g: k[:2] == g) for g in groups}
    for c in configs:
        ms = [x for k, r in games.items() if k[0] == c for x in r["decision_ms"]]
        res["latency"][c] = {"n": len(ms), **{f"p{int(p * 100)}": q(ms, p) for p in (.5, .95, .99)}}
        acts = [r["outcomes"] for k, r in games.items() if k[0] == c]
        total = sum(sum(o.values()) for o in acts)
        if total:
            res["latency"][c]["abstain_rate"] = round(sum(o.get("abstain", 0) for o in acts) / total, 4)
    p, l = res["pooled"], res["latency"]
    ok = not faults and set(count.values()) == {28}
    h1 = p["robust-base"]["ci95"][0] > 0
    h2q = (p["calibrated-robust"]["mean"] >= 0 and p["calibrated-robust"]["ci95"][0] >= -.05
           and p["calibrated-base"]["ci95"][0] > 0)
    lat = all(l["calibrated"][x] <= 1.1 * l["robust"][x] for x in ("p95", "p99"))
    res["verdict"] = {"complete": ok, "H1_robust": h1, "H2_calibration": h2q, "latency_calibrated": lat,
                      "adopt_calibrated": ok and h2q and lat}
    Path(out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
