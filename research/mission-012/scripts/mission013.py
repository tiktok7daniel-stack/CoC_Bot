"""Mission 013: model inventory verification (identity, interface, providers, CPU latency, memory) and
Python-simulator time-step / reproducibility study. Offline; no training; ONNX only (no pickles).
Usage: python -B mission013.py <repo_root> <out.json>"""
import hashlib, json, math, os, platform, resource, subprocess, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "src"))
import numpy as np
import onnxruntime as ort

R = {"env": {"python": platform.python_version(), "platform": platform.platform(), "onnxruntime": ort.__version__,
             "numpy": np.__version__, "available_providers": ort.get_available_providers(),
             "cpu_count": os.cpu_count()}, "models": {}, "simulator": {}}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pct(v):
    v = sorted(v)
    return {q: round(v[max(0, math.ceil(int(q[1:]) / 100 * len(v)) - 1)], 3) for q in ("p50", "p95", "p99")} | {"n": len(v)}


def feed(inp, rng):
    shp = [d if isinstance(d, int) and d > 0 else 1 for d in inp.shape]
    if "int64" in inp.type:
        return rng.integers(0, 4 if inp.name == "cand" else 120, shp, dtype=np.int64)
    dt = np.float16 if "float16" in inp.type else np.float32
    return rng.random(shp, dtype=np.float32).astype(dt)


MODELS = {"units_M_480x352.onnx": ROOT / "assets/royale/models/units_M_480x352.onnx",
          "side.onnx": ROOT / "assets/royale/models/side.onnx",
          "policy.onnx": ROOT / "assets/royale/policy.onnx",
          "board.onnx": ROOT / "assets/royale/board.onnx",
          "cr_detector_v8.onnx (cloud copy of SudhishNeel v8)": Path.home() / ".CoC_Bot/models/cr_detector_v8.onnx"}
for name, p in MODELS.items():
    if not p.is_file():
        R["models"][name] = {"status": "MISSING", "path": str(p)}
        continue
    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t0 = time.perf_counter()
    s = ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
    load_ms = (time.perf_counter() - t0) * 1000
    rng = np.random.default_rng(0)
    f = {i.name: feed(i, rng) for i in s.get_inputs()}
    outs = s.run(None, f)
    lat = []
    for _ in range(30):
        t0 = time.perf_counter(); s.run(None, f); lat.append((time.perf_counter() - t0) * 1000)
    rss1 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    meta = s.get_modelmeta().custom_metadata_map
    R["models"][name] = {
        "status": "FUNCTIONAL" if all(np.isfinite(o.astype(np.float32)).all() for o in outs) else "NON-FINITE OUTPUT",
        "sha256": sha(p), "bytes": p.stat().st_size,
        "inputs": [(i.name, i.shape, i.type) for i in s.get_inputs()],
        "outputs": [(o.name, list(x.shape)) for o, x in zip(s.get_outputs(), outs)],
        "configured_providers": s.get_providers(),
        "metadata": {k: v[:100] for k, v in meta.items() if k in ("description", "license", "version", "imgsz", "task", "date")},
        "load_ms": round(load_ms, 1), "latency_ms_cpu_random_input": pct(lat),
        "peak_rss_growth_mb": round((rss1 - rss0) / 1024, 1),
        "note": "random-but-valid input; latency only, no accuracy"}
    print(name, R["models"][name]["status"], R["models"][name]["latency_ms_cpu_random_input"])

# ---- simulator: time-step sweep and cross-process reproducibility
from royale import sim


def battle(dt):
    a = sim.Arena()
    a.play("them", "hog_rider", 3, 20); a.play("them", "giant", 14, 22)
    a.play("us", "cannon", 8, 8); a.play("us", "musketeer", 13, 6)
    a.run_to(12.0, dt=dt)
    st = sorted((u.name, u.team, round(u.x, 4), round(u.y, 4), round(u.hp, 3)) for u in a.units)
    return st, a.towers()


sweep = {}
for dt in (0.4, 0.2, 0.1, 0.05, 0.025):
    st, tw = battle(dt)
    g = [u for u in st if u[0] == "giant"]
    sweep[str(dt)] = {"giant_hp": g[0][4] if g else None, "giant_xy": g[0][2:4] if g else None,
                      "units": len(st), "towers": [round(t, 4) for t in tw],
                      "state_sha256": hashlib.sha256(json.dumps(st).encode()).hexdigest()[:16]}
ref = sweep["0.025"]["giant_hp"]
for k, v in sweep.items():
    v["giant_hp_rel_diff_vs_dt0.025"] = None if not (ref and v["giant_hp"]) else round((v["giant_hp"] - ref) / ref, 4)
R["simulator"]["dt_sweep"] = sweep
R["simulator"]["default_dt"] = "Arena.run_to(dt=0.4) default; sim.DT = %s" % sim.DT

code = ("import sys,json,hashlib;sys.path.insert(0,%r);from royale import sim;a=sim.Arena();"
        "a.play('them','hog_rider',3,20);a.play('them','giant',14,22);a.play('us','cannon',8,8);"
        "a.play('us','musketeer',13,6);a.run_to(12.0);"
        "print(hashlib.sha256(json.dumps(sorted((u.name,u.team,round(u.x,4),round(u.y,4),round(u.hp,3)) for u in a.units)).encode()).hexdigest()[:16])"
        % str(ROOT / "src"))
hs = [subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True).stdout.strip() for _ in range(3)]
R["simulator"]["cross_process_reproducible"] = {"hashes": hs, "identical": len(set(hs)) == 1,
                                                "same_as_in_process_dt0.4": hs[0] == sweep["0.4"]["state_sha256"]}
print("sim", json.dumps(R["simulator"]["cross_process_reproducible"]))
OUT.write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
