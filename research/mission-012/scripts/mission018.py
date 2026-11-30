"""Mission 018: Variant A2 (two-phase damage) validation vs BASE / A / B + replay-membership audit for policy/board.
Usage: python -B mission018.py <repo_root> <out.json>   Offline, deterministic, no training, no downloads."""
import hashlib, json, math, platform, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve(); HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(HERE / "sim_experimental"))
from royale import sim as BASE
from royale.brain import cards_db
import sim_variant_a as A, sim_variant_a2 as A2, sim_variant_b as B
MODS = {"BASE": BASE, "A": A, "A2": A2, "B": B}
C = cards_db()
R = {"env": {"python": platform.python_version(), "platform": platform.platform(),
             **{f"{k}_sha256": hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest() for k, m in MODS.items()}}}
DTS = (0.4, 0.2, 0.1, 0.05, 0.025)
step_of = lambda m: (m.step if m in (A, A2) else BASE.step)

# 1. mutual kill symmetry (both orders), one step
def mutual(mod, order):
    a = mod.U("knight", "us", 5.0, 5.0, C["knight"]); a.wait = 0.0; a.hp = 1.0
    b = mod.U("knight", "them", 5.0, 6.0, C["knight"]); b.wait = 0.0; b.hp = 1.0
    step_of(mod)([a, b] if order == 0 else [b, a], 0.4)
    return (a.hp > 0, b.hp > 0)
# symmetric = the outcome does not depend on list order AND two identical units are treated identically
R["mutual_kill"] = {k: {"order0": mutual(m, 0), "order1": mutual(m, 1),
                        "symmetric": mutual(m, 0) == mutual(m, 1) and mutual(m, 0)[0] == mutual(m, 0)[1]}
                    for k, m in MODS.items() if k != "B"}

# 2. analytic hit count (10 s, Knight hit 1.2 s => 9)
def hits(mod, dt):
    atk = mod.U("knight", "us", 5.0, 5.0, C["knight"]); atk.wait = 0.0
    tgt = mod.U("knight", "them", 5.0, 6.0, C["knight"]); tgt.wait = 0.0; tgt.dmg = 0.0; tgt.spd = 0.0; tgt.hp = tgt.hp0 = 1e9
    for _ in range(round(10.0 / dt)): step_of(mod)([atk, tgt], dt)
    return round((1e9 - tgt.hp) / atk.dmg)
R["hit_count"] = {k: {str(dt): hits(m, dt) for dt in DTS} for k, m in MODS.items() if k != "B"}
R["hit_count"]["expected"] = math.floor((10.0 - 1e-9) / 1.2) + 1

# 3. convergence + cost (6 scenarios) — reference per variant family: A2 fine, and BASE fine for comparison
SCEN = {"S1": [("them", "hog_rider", 3, 20), ("them", "giant", 14, 22), ("us", "cannon", 8, 8), ("us", "musketeer", 13, 6)],
        "S2": [("them", "knight", 3, 18), ("us", "knight", 3, 12)],
        "S3": [("them", "skeleton_army", 14, 18), ("us", "valkyrie", 14, 10), ("us", "fireball", 14, 16)],
        "S4": [("them", "minions", 14, 22), ("them", "balloon", 3, 24)],
        "S5": [("them", "giant", 9, 20), ("us", "pekka", 9, 13)],
        "S6": [("them", "musketeer", 4, 19), ("us", "musketeer", 4, 12)]}


def summ(mod, s, dt):
    a = mod.Arena()
    for x in SCEN[s]: a.play(*x)
    a.run_to(12.0, dt=dt)
    return sorted((u.name, u.team, round(u.hp, 2)) for u in a.units), [round(t, 4) for t in a.towers()]


conv = {}
for s in SCEN:
    ref_a2 = summ(A2, s, 0.003125); ref_base = summ(BASE, s, 0.003125)
    rows = {"A2_fine_equals_BASE_fine": ref_a2 == ref_base}
    for label, mod in MODS.items():
        ref = ref_a2 if label == "A2" else ref_base
        for dt in DTS:
            t0 = time.perf_counter()
            for _ in range(5): out = summ(mod, s, dt)
            rows[f"{label}_dt{dt}"] = {"equals_own_fine_reference": out == ref, "ms": round((time.perf_counter() - t0) * 200, 2)}
    conv[s] = rows
R["convergence"] = conv
R["convergence_summary"] = {f"{l}_dt{dt}": {"scenarios_exact": sum(conv[s][f"{l}_dt{dt}"]["equals_own_fine_reference"] for s in SCEN),
                                            "mean_ms": round(sum(conv[s][f"{l}_dt{dt}"]["ms"] for s in SCEN) / len(SCEN), 2)}
                            for l in MODS for dt in DTS}
R["A2_vs_BASE_fine_limit_equal"] = {s: conv[s]["A2_fine_equals_BASE_fine"] for s in SCEN}

# 4. determinism (3 runs in-process; cross-process covered by M016 for BASE/A/B)
hs = {hashlib.sha256(json.dumps(summ(A2, "S1", 0.4)).encode()).hexdigest()[:16] for _ in range(3)}
R["A2_determinism_distinct_hashes"] = len(hs)

# 5. replay-membership audit (code + dataset metadata already fetched in this mission; no download)
R["replay_membership"] = {
    "dataset": "VanguardX101/IL_Replay, 52 action parts (actions/part-000000..000051), last commit 059d43a0 on 2026-09-06 (before the 2026-11-21 builds); dataset card has no licence field",
    "policy.onnx": {"build": "scripts/build_royale_policy.py main(n_parts=52): parts() = first n sorted parquet files", "default_uses_all_52_parts": True,
                    "moments": 13724044, "unseen_games_available": False, "independent_evaluation": "BLOCKED (every game is in the training pool under the default; actual CLI args not recorded)"},
    "board.onnx": {"build": "scripts/build_royale_board.py main(n_parts=12, per_part=2500) + anchor(part-000050)", "seen_parts_if_defaults": "000000-000011 (first 2500 games each) + 000050",
                   "candidate_unseen_parts": "000012-000049, 000051", "moments": 5384173,
                   "independent_evaluation": "CONDITIONAL: valid only if the build used the defaults (args not recorded in board.json); needs one authorized download of an unseen part"},
}
Path(sys.argv[2]).write_text(json.dumps(R, indent=2), encoding="utf-8")
for k in ("mutual_kill", "hit_count", "convergence_summary", "A2_vs_BASE_fine_limit_equal", "A2_determinism_distinct_hashes"):
    print("==", k); print(json.dumps(R[k])[:1600])
