"""Mission 006 offline experiments (scratchpad, not part of the repo). Uses only existing modules and assets.

Usage: python3 -B mission006_experiments.py <repo_root> <out.json>
E2 policy/board: load, output shapes/validity, determinism, batch consistency, functional ask().
E3 python simulator (royale.sim.Arena): determinism of a scripted battle, basic mechanics checks.
No training, no downloads, no live services.
"""
import hashlib, json, math, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "src"))
import numpy as np
import onnxruntime as ort

res = {"env": {"python": sys.version.split()[0], "onnxruntime": ort.__version__, "numpy": np.__version__,
               "available_providers": ort.get_available_providers()}, "experiments": {}}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def record(name, status, **kw):
    res["experiments"][name] = {"status": status, **kw}
    print(name, status, {k: v for k, v in kw.items() if k not in ("detail",)})


# ---------------------------------------------------------------- E2: decision models
def onnx_model_checks(name, path, feeds_fn, heads):
    try:
        s = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        rng = np.random.default_rng(0)
        f8 = feeds_fn(rng, 8)
        o1 = s.run(None, f8)
        o2 = s.run(None, f8)
        determ = all(np.array_equal(a, b) for a, b in zip(o1, o2))
        finite = all(np.isfinite(a).all() for a in o1)
        shapes = {n: list(a.shape) for n, a in zip(heads, o1)}
        # batch consistency: row 0 alone == row 0 inside the batch
        f1 = {k: v[:1] for k, v in f8.items()}
        o_single = s.run(None, f1)
        batch_ok = all(np.allclose(a[:1], b, atol=1e-4) for a, b in zip(o1, o_single))
        card = o1[heads.index("card")]
        tile = o1[heads.index("tile")]
        ok = determ and finite and batch_ok and card.shape[-1] == 125 and tile.shape[-1] == 576
        record(f"E2_{name}_functional", "PASS" if ok else "FAIL", model=str(path.relative_to(ROOT)), sha256=sha(path),
               output_shapes=shapes, deterministic=determ, finite=finite, batch_consistent=batch_ok,
               note="random-but-valid inputs; functional only, says nothing about play quality")
    except Exception as e:
        record(f"E2_{name}_functional", "FAIL", error=repr(e))


onnx_model_checks("policy", ROOT / "assets/royale/policy.onnx",
                  lambda r, b: {"x": r.random((b, 45), dtype=np.float32),
                                "ids": r.integers(0, 120, (b, 15), dtype=np.int64)},
                  ["play", "card", "tile"])
onnx_model_checks("board", ROOT / "assets/royale/board.onnx",
                  lambda r, b: {"glob": r.random((b, 11), dtype=np.float32), "tok": r.random((b, 24, 8), dtype=np.float32),
                                "tokid": r.integers(0, 120, (b, 24), dtype=np.int64),
                                "hand": r.integers(1, 120, (b, 4), dtype=np.int64),
                                "cand": r.integers(0, 4, (b,), dtype=np.int64)},
                  ["play", "card", "tile"])

# functional path through the app's own wrapper (policy.ask) on a plausible state
try:
    from royale import policy
    hand = ["hog_rider", "musketeer", "the_log", "fireball"]
    a = policy.ask(60.0, 7.0, 6.0, [(55.0, "giant", 4, 20)], [(50.0, "knight", 4, 10)], hand, hand)
    ok = a is not None and 0.0 <= a["play"] <= 1.0 and abs(sum(a["cards"].values()) - 1.0) < 1e-4 if a and a["cards"] else False
    record("E2_policy_ask_wrapper", "PASS" if ok else "FAIL",
           play_probability=round(a["play"], 4) if a else None,
           cards={k: round(v, 4) for k, v in (a or {}).get("cards", {}).items()},
           note="valid probability output through the runtime wrapper; not a quality measure")
except Exception as e:
    record("E2_policy_ask_wrapper", "FAIL", error=repr(e))

for meta in ("policy.json", "board.json"):
    d = json.loads((ROOT / "assets/royale" / meta).read_text(encoding="utf-8"))
    record(f"E2_{meta.split('.')[0]}_published_metrics", "NOT RUN",
           published_test=d.get("test"), moments=d.get("moments"), made=d.get("made"),
           note="reproduction needs IL_Replay (download not authorized); split is moment-level (leakage, Mission 004/005B)")

# ---------------------------------------------------------------- E3: python simulator
from royale import sim


def battle():
    a = sim.Arena()
    a.play("them", "hog_rider", 3, 20)
    a.play("us", "cannon", 8, 8)
    a.play("them", "giant", 14, 22)
    a.play("us", "musketeer", 13, 6)
    a.run_to(12.0)
    return a, [(u.name, u.team, round(u.x, 3), round(u.y, 3), round(u.hp, 3)) for u in a.units]


try:
    a1, s1 = battle()
    a2, s2 = battle()
    record("E3_sim_determinism", "PASS" if s1 == s2 else "FAIL", units_after_12s=len(s1), identical=s1 == s2,
           towers=a1.towers())
except Exception as e:
    record("E3_sim_determinism", "FAIL", error=repr(e))

# mechanics: a lone Hog Rider walks to the bridge lane and damages our princess tower; towers lose hp
try:
    a = sim.Arena()
    before = a.towers()
    a.play("them", "hog_rider", 3, 20)
    a.run_to(10.0)
    after = a.towers()
    hog = [u for u in a.units if u.name == "hog_rider"]
    dmg = [round(b - c, 3) for b, c in zip(before, after)]          # towers() = 6 hp fractions
    ok = any(v > 0 for v in dmg)
    record("E3_sim_hog_damages_tower", "PASS" if ok else "FAIL", tower_damage=dmg, hog_alive=bool(hog),
           note="plausibility only; the sim header says it is 'enough to compare placements, not a copy of the game'")
except Exception as e:
    record("E3_sim_hog_damages_tower", "FAIL", error=repr(e))

try:
    a = sim.Arena()
    a.play("them", "hog_rider", 3, 20)
    a.play("us", "cannon", 4, 9)
    a.run_to(10.0)
    pulled = a.towers()
    b = sim.Arena()
    b.play("them", "hog_rider", 3, 20)
    b.run_to(10.0)
    nopull = b.towers()
    record("E3_sim_building_pull", "PASS" if sum(pulled) >= sum(nopull) else "FAIL",
           towers_with_cannon=pulled, towers_without=nopull,
           note="a defensive building should not leave towers worse off than no defence")
except Exception as e:
    record("E3_sim_building_pull", "FAIL", error=repr(e))

OUT.write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
