"""Mission 021: component diagnostics on synthetic research inputs - numerical consistency, encoding sensitivity,
determinism and failure handling for policy.onnx / board.onnx (via their runtime wrappers / sessions) and the native
engine. FUNCTIONAL evidence only: none of these numbers establishes model quality.
Usage: python -B mission021_diag.py <repo_root> <out.json>"""
import hashlib, json, math, platform, subprocess, sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve(); sys.path.insert(0, str(ROOT / "src"))
import numpy as np, onnxruntime as ort
from royale import policy

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
R = {"env": {"python": platform.python_version(), "platform": platform.platform(), "onnxruntime": ort.__version__, "numpy": np.__version__,
             "policy_onnx_sha256": sha(ROOT / "assets/royale/policy.onnx"), "board_onnx_sha256": sha(ROOT / "assets/royale/board.onnx"),
             "policy_py_sha256": sha(ROOT / "src/royale/policy.py"), "script_sha256": sha(__file__)},
     "evidence_class": "functional (synthetic inputs); model quality NOT established", "checks": {}}
C = R["checks"]
def chk(name, ok, **kw): C[name] = {"pass": bool(ok), **kw}

hand = ["hog_rider", "musketeer", "the_log", "fireball"]
en, own = [(55.0, "giant", 4, 20)], [(50.0, "knight", 4, 10)]
a = policy.ask(60.0, 7.0, 6.0, en, own, hand, hand)

# --- policy wrapper: consistency ----------------------------------------------------------------------------------
chk("policy_probabilities_valid", 0 <= a["play"] <= 1 and abs(sum(a["cards"].values()) - 1) < 1e-5)
b = policy.ask(60.0, 7.0, 6.0, en, own, hand[::-1], hand[::-1])
chk("policy_hand_order_invariant", abs(a["play"] - b["play"]) < 1e-6 and all(abs(a["cards"][k] - b["cards"][k]) < 1e-6 for k in hand))
sub = policy.ask(60.0, 7.0, 6.0, en, own, hand, hand[:2])
ren = {k: a["cards"][k] / (a["cards"][hand[0]] + a["cards"][hand[1]]) for k in hand[:2]}
chk("policy_playable_mask_is_renormalised_subset", set(sub["cards"]) == set(hand[:2]) and all(abs(sub["cards"][k] - ren[k]) < 1e-5 for k in ren))
chk("policy_unknown_playable_dropped", "zzz_unknown" not in policy.ask(60.0, 7.0, 6.0, en, own, hand, hand + ["zzz_unknown"])["cards"])
chk("policy_repeat_deterministic", all(policy.ask(60.0, 7.0, 6.0, en, own, hand, hand)["play"] == a["play"] for _ in range(5)))
t = policy.tile(a, "musketeer")
chk("policy_tile_in_own_half", t is not None and 0 <= t[0][0] < 18 and 0 <= t[0][1] < 15, tile=t and list(t[0]))
chk("policy_tile_unknown_card_none", policy.tile(a, "zzz_unknown") is None)
# sensitivity (descriptive, no expected direction claimed except that the input matters)
grid = {el: round(policy.ask(60.0, el, 6.0, en, own, hand, hand)["play"], 4) for el in (0.0, 3.0, 6.0, 10.0)}
chk("policy_responds_to_elixir_input", len(set(grid.values())) > 1, play_by_my_elixir=grid,
    note="the input changes the output; direction/size are descriptive, not a quality claim")

# --- failure handling: non-finite / out-of-range inputs -----------------------------------------------------------
fh = {}
for label, args in {"nan_time": (float("nan"), 7.0, 6.0), "inf_elixir": (60.0, float("inf"), 6.0), "neg_elixir": (60.0, -5.0, 6.0),
                    "huge_time": (1e9, 7.0, 6.0)}.items():
    try:
        o = policy.ask(*args, en, own, hand, hand)
        fin = o is not None and math.isfinite(o["play"]) and all(math.isfinite(v) for v in o["cards"].values())
        fh[label] = "finite output" if fin else "NON-FINITE output (no input guard)"
    except Exception as e:
        fh[label] = f"raised {type(e).__name__}"
C["policy_failure_handling"] = {"pass": None, "observed": fh,
                                "note": "observation, not a verdict: the wrapper has no explicit input validation; the bot's caller supplies clamped values"}

# --- ONNX sessions: numerical consistency, batch vs single, determinism ------------------------------------------
def sess(p): return ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
rng = np.random.default_rng(21)
for name, feeds in (("policy", lambda b: {"x": rng.random((b, 45), dtype=np.float32), "ids": rng.integers(0, 120, (b, 15), dtype=np.int64)}),
                    ("board", lambda b: {"glob": rng.random((b, 11), dtype=np.float32), "tok": rng.random((b, 24, 8), dtype=np.float32),
                                         "tokid": rng.integers(0, 120, (b, 24), dtype=np.int64), "hand": rng.integers(1, 120, (b, 4), dtype=np.int64),
                                         "cand": rng.integers(0, 4, (b,), dtype=np.int64)})):
    s = sess(ROOT / f"assets/royale/{name}.onnx"); f = feeds(16)
    f = {k: v for k, v in f.items() if k in {i.name for i in s.get_inputs()}}
    full = s.run(None, f)
    single = [s.run(None, {k: v[i:i + 1] for k, v in f.items()}) for i in range(16)]
    dev = max(float(np.max(np.abs(full[o][i] - single[i][o][0]))) for o in range(len(full)) for i in range(16))
    chk(f"{name}_batch_vs_single_max_abs_dev", dev < 1e-4, max_abs_dev=dev)
    chk(f"{name}_all_outputs_finite", all(np.isfinite(o).all() for o in full))
    chk(f"{name}_rerun_bitwise_identical", all(np.array_equal(x, y) for x, y in zip(full, s.run(None, f))))
    bad = {k: (np.full_like(v, np.nan) if v.dtype == np.float32 else v) for k, v in f.items()}
    C[f"{name}_nan_input_propagation"] = {"pass": None, "outputs_nonfinite": any(not np.isfinite(o).all() for o in s.run(None, bad)),
                                          "note": "observation: NaN inputs are the caller's responsibility"}
    try:
        oob = {k: (np.full_like(v, 10 ** 6) if v.dtype == np.int64 else v) for k, v in f.items()}
        s.run(None, oob); C[f"{name}_out_of_vocab_id"] = {"pass": None, "observed": "accepted (no error)"}
    except Exception as e:
        C[f"{name}_out_of_vocab_id"] = {"pass": None, "observed": f"raised {type(e).__name__}"}

# --- native engine: failure handling in subprocesses --------------------------------------------------------------
code = ("import sys; sys.path.insert(0,%r); from royale import engine; m=engine.module()\n"
        "if m is None: print('NO_ENGINE'); raise SystemExit\nD=[15,6,25,40,24,72,33,7]\n" % str(ROOT / "src"))
cases = {"deck_too_short": "e=m.ClashRoyaleEnv(D[:3],D,3600); print('constructed')",
         "card_id_out_of_range": "e=m.ClashRoyaleEnv([9999]*8,D,3600); print('constructed')",
         "action_off_board": "e=m.ClashRoyaleEnv(D,D,3600); e.seed(1); r=e.step_self_play_fast(0,-50.0,500.0,0,1e9,-1e9,10); print('stepped done=%s units=%d'%(r.done,len(e.get_units())))",
         "nan_coordinates": "e=m.ClashRoyaleEnv(D,D,3600); e.seed(1); r=e.step_self_play_fast(0,float('nan'),float('nan'),-1,0.0,0.0,10); print('stepped units=%d'%len(e.get_units()))",
         "zero_ticks": "e=m.ClashRoyaleEnv(D,D,3600); e.seed(1); r=e.step_self_play_fast(-1,0.0,0.0,-1,0.0,0.0,0); print('stepped done=%s'%r.done)",
         "bad_slot": "e=m.ClashRoyaleEnv(D,D,3600); e.seed(1); r=e.step_self_play_fast(7,8.0,8.0,-1,0.0,0.0,10); print('stepped units=%d'%len(e.get_units()))"}
ne = {}
for k, c in cases.items():
    try:
        p = subprocess.run([sys.executable, "-B", "-c", code + c], capture_output=True, text=True, timeout=20)
        out = (p.stdout.strip().splitlines() or [""])[-1]
        ne[k] = out if p.returncode == 0 else f"exit {p.returncode}: " + ((p.stderr.strip().splitlines() or [""])[-1])[:120]
    except subprocess.TimeoutExpired:
        ne[k] = "HANG (killed after 20 s)"
C["native_failure_handling"] = {"pass": not any(v.startswith("HANG") or v.startswith("exit -") for v in ne.values()), "observed": ne,
                                "note": "pass = no hang and no crash signal; a clean Python exception counts as handled"}

det = [k for k, v in C.items() if v["pass"] is not None]
R["summary"] = {"verdict_checks": len(det), "passed": sum(C[k]["pass"] for k in det), "observations": len(C) - len(det)}
Path(sys.argv[2]).write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
print(json.dumps(R["summary"])); print(json.dumps({k: v for k, v in C.items() if not v["pass"]}, default=str)[:2500])
sys.exit(0 if R["summary"]["passed"] == R["summary"]["verdict_checks"] else 1)
