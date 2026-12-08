"""The async deep-path evaluation (docs/evaluation-6.13.md A1-A3) from scripts/async_arena.py's files.

  python scripts/async_report.py RESULTS_DIR OUT.json

Paired by (matchup, seed, seat); one game = one sample; 95% bootstrap interval resampling games.
"""
import json
import random
import sys
from collections import Counter
from pathlib import Path


def interval(values, n=10000, seed=0):
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return [round(means[int(n * .025)], 3), round(means[int(n * .975)], 3)]


def q(v, p):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(p * len(v)))], 3) if v else None


def main(folder, out):
    games = {}
    for path in sorted(Path(folder).glob("*.json")):
        if path.name in ("smoke.json",) or path.name.startswith("report"):
            continue
        for r in json.loads(path.read_text(encoding="utf-8")):
            key = (r["mode"], r["matchup"], r["seed"], r["seat"])
            if key in games:
                raise SystemExit(f"the same game twice: {key}")
            games[key] = r
    modes = sorted({k[0] for k in games})
    res = {"games": {m: sum(k[0] == m for k in games) for m in modes}, "pairs": {}, "latency": {}, "async": {}}
    margin = {k: r["taken"] - r["lost"] for k, r in games.items()}
    for a, b in (("sync", "base"), ("async", "base"), ("async2", "base"), ("async2", "async"), ("sync", "async2"),
                 ("async3", "base"), ("sync", "async3"), ("async4", "base"), ("sync", "async4")):
        keys = [k[1:] for k in games if k[0] == a and (b,) + k[1:] in games]
        if not keys:
            continue
        d = [margin[(a,) + k] - margin[(b,) + k] for k in keys]
        res["pairs"][f"{a}-{b}"] = {"games": len(d), "mean": round(sum(d) / len(d), 3), "ci95": interval(d),
                                   "better": sum(x > 1e-9 for x in d), "worse": sum(x < -1e-9 for x in d),
                                   "wins": [sum(games[(m,) + k]["result"] == "win" for k in keys) for m in (a, b)]}
    for m in modes:
        ms = [x for k, r in games.items() if k[0] == m for x in r.get("fast_ms", r.get("decision_ms", []))]
        res["latency"][m] = {"n": len(ms), "p50": q(ms, .5), "p95": q(ms, .95), "p99": q(ms, .99), "max": q(ms, 1.0)}
        if m.startswith("async"):
            st = Counter()
            for k, r in games.items():
                if k[0] == m:
                    st.update(r["stats"])
            n = sum(k[0] == m for k in games)
            res["async"][m] = {"per_game": {k: round(v / n, 1) for k, v in st.most_common()},
                               "copy_ms_p99_max": max(r["copy_ms"]["p99"] for k, r in games.items() if k[0] == m),
                               "behind_max_s": max(r["behind_max_s"] for k, r in games.items() if k[0] == m)}
    if "sync" in modes:
        sync_outcomes = Counter()
        for k, r in games.items():
            if k[0] == "sync":
                sync_outcomes.update(r["stats"])
        n = res["games"]["sync"]
        res["sync_outcomes_per_game"] = {k: round(v / n, 1) for k, v in sync_outcomes.most_common()}
    base = res["latency"].get("base")
    verdict = {}
    for m in ("async", "async2", "async3", "async4"):
        p = res["pairs"].get(f"{m}-base")
        if not p or not base:
            continue
        lat = res["latency"][m]
        verdict[m] = {"A1": p["ci95"][0] > 0, "A1_inconclusive": p["mean"] > 0 and p["ci95"][0] <= 0,
                      "A2_share_of_sync": round(p["mean"] / res["pairs"]["sync-base"]["mean"], 2)
                      if res["pairs"].get("sync-base", {}).get("mean") else None,
                      "A3": lat["p95"] <= base["p95"] + 5 and lat["p99"] <= 1.10 * base["p99"] + 5}
    res["verdict"] = verdict
    Path(out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
