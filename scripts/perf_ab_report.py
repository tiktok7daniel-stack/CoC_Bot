"""Repeated A/B of the frame pipeline (perf_observatory runs named <config>-<recording>-r<round>) -> one report.

  python scripts/perf_ab_report.py RUNS_DIR OUT.json [--exclude label ...]

Per config and recording: every run's warm p50 / p95 / p99 (processing, detector, policy, rest), the median over
runs, frame capacity (1000 / p50 processing: frames a second the worker could take; offline input has no receive
time, so real FPS and end-to-end age need live capture), CPU / RSS / GPU / VRAM. Readings compared frame by frame
with the first run of the baseline config: outcome, decision, elixir, hand, next card, tower HP, unit names and
boxes (the frame cache must change no reading).
"""
import argparse
import json
import statistics
from pathlib import Path

STAGES = ("processing_ms", "detector_ms", "inference_ms", "rest_ms")
READINGS = ("outcome", "decision", "elixir", "slots", "next_card", "public_tower_hp")


def rows(run):
    out = {}
    for line in (run / "worker" / "frames.jsonl").open(encoding="utf-8"):
        if '"frame"' in line:
            r = json.loads(line)
            out[r["frame"]] = r
    return out


def reading(r):
    units = sorted((u.get("name"), tuple(u.get("box") or ()), bool(u.get("enemy"))) for u in r.get("units") or ())
    return {**{k: r.get(k) for k in READINGS}, "units": units}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", type=Path)
    ap.add_argument("out")
    ap.add_argument("--baseline", default="old")
    ap.add_argument("--exclude", nargs="*", default=[])
    a = ap.parse_args()
    runs = {}
    for d in sorted(a.runs.iterdir()):
        if d.is_dir() and (d / "report.json").exists() and d.name not in a.exclude and d.name.count("-") == 2:
            config, rec, rnd = d.name.split("-")
            runs.setdefault((config, rec), []).append((rnd, d))
    report = {"excluded": a.exclude, "groups": {}, "readings": {}}
    for (config, rec), items in sorted(runs.items()):
        per = []
        for rnd, d in sorted(items):
            r = json.loads((d / "report.json").read_text(encoding="utf-8"))
            res = r["resources"]
            per.append({"round": rnd, **{s: [r["warm"][s][p] for p in ("p50", "p95", "p99")] for s in STAGES},
                        "cpu_pct_p50": res["cpu_pct"]["p50"], "rss_mb_max": res["rss_mb"]["max"],
                        "gpu_pct_p50": res["gpu_pct"]["p50"], "vram_mb_max": res["vram_mb"]["max"],
                        "threads_max": res["threads"]["max"], "processes_max": res["processes"]["max"],
                        "exit": r["exit"], "frames": r["frames"]})
        med = {s: [round(statistics.median(x[s][i] for x in per), 2) for i in range(3)] for s in STAGES}
        med["capacity_fps"] = round(1000 / med["processing_ms"][0], 2)
        for k in ("cpu_pct_p50", "rss_mb_max", "gpu_pct_p50", "vram_mb_max", "threads_max", "processes_max"):
            vals = [x[k] for x in per if x[k] is not None]
            med[k] = round(statistics.median(vals), 1) if vals else None
        report["groups"][f"{config}-{rec}"] = {"runs": per, "median": med}
    for (config, rec), items in sorted(runs.items()):
        base = sorted(runs.get((a.baseline, rec), []))
        if not base:
            continue
        ref = {k: reading(v) for k, v in rows(base[0][1]).items()}
        for rnd, d in sorted(items):
            got = {k: reading(v) for k, v in rows(d).items()}
            same = sum(got.get(k) == v for k, v in ref.items())
            diff = [k for k, v in ref.items() if got.get(k) != v][:10]
            report["readings"][d.name] = {"frames": len(ref), "identical": same, "first_different": diff}
    Path(a.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    for g, v in report["groups"].items():
        m = v["median"]
        print(g, len(v["runs"]), "runs | proc", m["processing_ms"], "det", m["detector_ms"], "inf", m["inference_ms"],
              "| fps", m["capacity_fps"], "cpu", m["cpu_pct_p50"], "rss", m["rss_mb_max"], "gpu", m["gpu_pct_p50"],
              "vram", m["vram_mb_max"])
    for k, v in report["readings"].items():
        print("readings", k, v["identical"], "/", v["frames"], v["first_different"][:3])


if __name__ == "__main__":
    main()
