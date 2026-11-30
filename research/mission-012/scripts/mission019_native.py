"""Mission 019: native engine (clash_royale_env, vendored ClashRoyaleAi, MIT) functional + numerical validation on
synthetic inputs. Uses whatever engine build exists in assets/royale/engine for the running Python (on Linux it must
first be built from the vendored source: python third_party/clash_royale_env/build.py). No training, no game client.
Usage: python -B mission019_native.py <repo_root> <out.json>"""
import glob, hashlib, json, os, platform, random, subprocess, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "src"))
from royale import engine

R = {"env": {"python": platform.python_version(), "platform": platform.platform()}}
mod = engine.module()
builds = sorted(glob.glob(str(ROOT / "assets/royale/engine/clash_royale_env*")))
R["engine_builds_present"] = [{"file": os.path.basename(b), "sha256": hashlib.sha256(open(b, "rb").read()).hexdigest()} for b in builds]
src = sorted(glob.glob(str(ROOT / "third_party/clash_royale_env/**/*.[ch]pp"), recursive=True) +
             glob.glob(str(ROOT / "third_party/clash_royale_env/**/*.h"), recursive=True))
h = hashlib.sha256()
for f in src: h.update(open(f, "rb").read())
R["engine_source_tree_sha256"] = h.hexdigest(); R["engine_source_files"] = len(src)
if mod is None:
    R["status"] = "BLOCKED: no engine build for this Python"
    Path(sys.argv[2]).write_text(json.dumps(R, indent=2)); print(R["status"]); sys.exit(0)
R["loaded_from"] = getattr(mod, "__file__", None)
R["selftest"] = bool(engine.selftest())

DECK = [15, 6, 25, 40, 24, 72, 33, 7]      # the CI smoke deck (royale_engine.yml)
FIELDS = ("id", "card_id", "team", "x", "y", "hp", "target_id", "deploy_ticks")
snap = lambda units: repr([tuple(getattr(u, f) for f in FIELDS) for u in units])   # values only (repr of UnitView has memory addresses)


def match(seed, n_steps=400, action_seed=None):
    env = mod.ClashRoyaleEnv(DECK, DECK, 3600)
    env.seed(seed)
    rng = random.Random(action_seed if action_seed is not None else seed)
    trace, done, k = hashlib.sha256(), False, 0
    for k in range(n_steps):
        a = (rng.randrange(-1, 4), rng.uniform(0, 17), rng.uniform(0, 31), rng.randrange(-1, 4), rng.uniform(0, 17), rng.uniform(0, 31))
        r = env.step_self_play_fast(a[0], a[1], a[2], a[3], a[4], a[5], 10)
        units = env.get_units()
        trace.update(snap(units).encode())
        if r.done:
            done = True; break
    return {"steps": k + 1, "done": done, "towers_alive": [env.get_towers_alive(0), env.get_towers_alive(1)],
            "trace": trace.hexdigest()[:16], "units_end": len(env.get_units())}


# determinism: same seed + same actions, in-process and across processes
runs = [match(s) for s in (1, 1, 2)]
R["determinism_in_process"] = {"same_seed_identical": runs[0] == runs[1], "different_seed_differs": runs[0]["trace"] != runs[2]["trace"],
                               "runs": runs}
outs = []
for _ in range(3):
    p = subprocess.run([sys.executable, "-B", "-c",
                        f"import sys; sys.path.insert(0,{str(ROOT / 'src')!r}); from royale import engine; m=engine.module();"
                                                f"import random,hashlib\nDECK={DECK!r}\nenv=m.ClashRoyaleEnv(DECK,DECK,3600); env.seed(1); rng=random.Random(1); h=hashlib.sha256()\n"
                        f"for k in range(400):\n a=(rng.randrange(-1,4),rng.uniform(0,17),rng.uniform(0,31),rng.randrange(-1,4),rng.uniform(0,17),rng.uniform(0,31))\n"
                        f" r=env.step_self_play_fast(*a,10); h.update(repr([tuple(getattr(u,f) for f in {FIELDS!r}) for u in env.get_units()]).encode())\n if r.done: break\nprint(h.hexdigest()[:16])"],
                       capture_output=True, text=True, timeout=120)
    outs.append(p.stdout.strip() or p.stderr.strip()[-200:])
R["determinism_cross_process"] = {"hashes": outs, "identical": len(set(outs)) == 1, "equals_in_process": outs[0] == runs[0]["trace"]}

# stability / termination: many seeds to completion, timing
res, t0 = [], time.perf_counter()
for s in range(20):
    env = mod.ClashRoyaleEnv(DECK, DECK, 3600); env.seed(100 + s)
    steps = 0
    for steps in range(1, 2001):
        if env.step_self_play_fast(-1, 0.0, 0.0, -1, 0.0, 0.0, 10).done: break
    res.append({"seed": 100 + s, "steps_to_done": steps, "done": steps < 2000,
                "towers": [env.get_towers_alive(0), env.get_towers_alive(1)], "timeout_loser": env.resolve_timeout_outcome()})
el = time.perf_counter() - t0
R["idle_matches"] = {"n": len(res), "all_terminate": all(r["done"] for r in res), "mean_steps": round(sum(r["steps_to_done"] for r in res) / len(res), 1),
                     "ms_per_match": round(el * 1000 / len(res), 2), "symmetric_idle_outcomes": sorted({str(r["towers"]) for r in res}), "rows": res[:3]}

# existing repo test suite for the engine
p = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/test_royale_engine.py")], capture_output=True, text=True, timeout=900, cwd=str(ROOT))
tail = (p.stdout + p.stderr).strip().splitlines()[-3:]
R["repo_engine_tests"] = {"exit": p.returncode, "tail": tail,
                          "pass_lines": (p.stdout).count("PASS"), "fail_lines": (p.stdout).count("FAIL")}
R["status"] = "MEASURED"
Path(sys.argv[2]).write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
print(json.dumps({k: R[k] for k in ("selftest", "determinism_cross_process", "repo_engine_tests")}, default=str))
print(json.dumps({k: v for k, v in R["idle_matches"].items() if k != "rows"}))
print("in-process:", {k: v for k, v in R["determinism_in_process"].items() if k != "runs"})
