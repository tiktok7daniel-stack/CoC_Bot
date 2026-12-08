"""Performance baseline of the live decision path, measured on a recording with the app's own worker command.

  python scripts/perf_observatory.py OUT_DIR --source VIDEO [--tree SRC_ROOT] [--label NAME]

Runs `src/royale/model_worker.py --engine cr-bot` (the command royale.model_manager builds: CR-Bot policy on CUDA,
KataCR HUD, opening OCR) on the recording, samples the worker's process tree (CPU, RSS, threads, processes) and the GPU
(nvidia-smi: utilisation, memory) every 0.5 s, then reads the worker's own per-frame rows (`frames.jsonl`):

  processing_ms   one frame end to end inside the analyzer (capture decode excluded)
  detector_ms     YOLO detection + tracking            farmer_hud_ms / katacr_hud_ms   HUD readers (elixir, clock, OCR)
  inference_ms    CR-Bot policy only                   rest_ms = processing - the above (state build, rules, logging)

Cold = the first 10 analysed frames, warm = the rest. Frame age needs live capture (offline frames have no receive
time): NOT measured here. Output: OUT_DIR/<label>/{frames.jsonl, worker.log, samples.json, report.json}.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

YOLO_PY = "C:/AI/clash-ai/.venv-yolo/Scripts/python.exe"
ROOT = "C:/AI/clash-ai"
HUD = ["C:/AI/FirstLight-CR-Next/runtime/vision/.venv/Scripts/python.exe", "C:/AI/FirstLight-CR-Next/upstream/katacr",
       "C:/AI/FirstLight-CR-Next/runtime/katacr-deps"]
OCR = "C:/Program Files/Tesseract-OCR/tesseract.exe"


def pct(values, q):
    v = sorted(x for x in values if x is not None)
    return round(v[min(len(v) - 1, int(q * len(v)))], 2) if v else None


def stats(values):
    v = [x for x in values if x is not None]
    return {"n": len(v), "p50": pct(v, .5), "p95": pct(v, .95), "p99": pct(v, .99), "max": pct(v, 1.0),
            "mean": round(sum(v) / len(v), 2) if v else None}


def gpu():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().split(",")
        return int(out[0]), int(out[1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None, None


def sample(proc, out, stop):
    p, known = psutil.Process(proc.pid), {}
    while not stop.is_set():
        try:
            tree = [known.setdefault(x.pid, x) for x in [p] + p.children(recursive=True)]   # same objects: cpu_percent
            cpu = sum(x.cpu_percent(None) for x in tree)                                       # measures since last call
            rss = sum(x.memory_info().rss for x in tree) / 2 ** 20
            threads = sum(x.num_threads() for x in tree)
        except psutil.Error:
            break
        util, mem = gpu()
        out.append({"t": round(time.perf_counter(), 2), "cpu_pct": cpu, "rss_mb": round(rss), "threads": threads,
                    "processes": len(tree), "gpu_pct": util, "vram_mb": mem})
        stop.wait(0.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--source", required=True)
    ap.add_argument("--tree", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--label", default="baseline")
    ap.add_argument("--profile", action="store_true", help="run the worker under cProfile (slower; for where, not how long)")
    a = ap.parse_args()
    out = a.out.resolve() / a.label             # absolute: the worker runs in the tree's src/royale
    out.mkdir(parents=True, exist_ok=True)
    work = out / "worker"
    idle = gpu()
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env.update(ADB_SERVER_SOCKET="tcp:127.0.0.1:1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    cmd = [YOLO_PY, *(["-m", "cProfile", "-o", str(out / "worker.prof")] if a.profile else []), "model_worker.py", ROOT, "--engine", "cr-bot", "--policy-device", "cuda", "--source", a.source,
           "--katacr-hud", *HUD, "--opening-ocr", OCR, "--out", str(work)]
    samples, stop = [], threading.Event()
    started = time.perf_counter()
    with open(out / "worker.log", "w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, cwd=Path(a.tree) / "src" / "royale", stdout=log, stderr=subprocess.STDOUT, env=env)
        t = threading.Thread(target=sample, args=(proc, samples, stop), daemon=True)
        t.start()
        code = proc.wait()
        stop.set()
        t.join()
    wall = time.perf_counter() - started
    rows = [json.loads(line) for line in (work / "frames.jsonl").open(encoding="utf-8") if '"frame"' in line]
    timed = [r for r in rows if r.get("detector_ms") is not None]

    def rest(r):
        parts = [r.get(k) or 0 for k in ("detector_ms", "farmer_hud_ms", "katacr_hud_ms", "inference_ms")]
        return r["processing_ms"] - sum(parts)
    stages = {k: stats([r.get(k) for r in timed[10:]]) for k in
              ("processing_ms", "detector_ms", "farmer_hud_ms", "katacr_hud_ms", "inference_ms")}
    stages["rest_ms"] = stats([rest(r) for r in timed[10:]])
    report = {
        "source": a.source, "tree": a.tree, "exit": code, "wall_s": round(wall, 1), "frames": len(rows),
        "battle_frames": len(timed), "outcomes": {o: sum(r.get("outcome") == o for r in rows)
                                                  for o in {r.get("outcome") for r in rows}},
        "warm": stages,
        "cold_processing_ms": [round(r["processing_ms"], 1) for r in timed[:10]],
        "all_frames_processing_ms": stats([r.get("processing_ms") for r in rows]),
        "resources": {"cpu_pct": stats([s["cpu_pct"] for s in samples]), "rss_mb": stats([s["rss_mb"] for s in samples]),
                      "threads": stats([s["threads"] for s in samples]),
                      "processes": stats([s["processes"] for s in samples]),
                      "gpu_pct": stats([s["gpu_pct"] for s in samples]),
                      "vram_mb": stats([s["vram_mb"] for s in samples]), "vram_idle_mb": idle[1]},
        "not_measured": ["frame capture latency and frame age (recording: no receive time)",
                         "dropped frames (offline frames are read at the policy interval)"],
    }
    (out / "samples.json").write_text(json.dumps(samples), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("exit", "wall_s", "frames", "battle_frames", "warm", "resources")},
                     indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
