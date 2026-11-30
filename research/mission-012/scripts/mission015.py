"""Mission 015: numerical time-step study of royale.sim (baseline, unchanged) vs research variants.
  BASE  src/royale/sim.py as shipped (dt as given)
  A     research copy sim_experimental/sim_variant_a.py (cooldown + deploy-wait remainders carried)
  B     baseline with internal sub-steps of at most 0.05 s
Reference = variant A at dt 0.003125 (cross-checked against BASE at the same dt).
Usage: python -B mission015.py <repo_root> <out.json>    Offline, deterministic, no training."""
import hashlib, importlib.util, json, math, platform, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale import sim as BASE
spec = importlib.util.spec_from_file_location("sim_variant_a", HERE / "sim_experimental/sim_variant_a.py")
A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)

R = {"env": {"python": platform.python_version(), "platform": platform.platform(),
             "sim_sha256": hashlib.sha256((ROOT / "src/royale/sim.py").read_bytes()).hexdigest(),
             "variant_a_sha256": hashlib.sha256((HERE / "sim_experimental/sim_variant_a.py").read_bytes()).hexdigest()}}

SCEN = {"S1": [("them", "hog_rider", 3, 20), ("them", "giant", 14, 22), ("us", "cannon", 8, 8), ("us", "musketeer", 13, 6)],
        "S2": [("them", "knight", 3, 18), ("us", "knight", 3, 12)],
        "S3": [("them", "skeleton_army", 14, 18), ("us", "valkyrie", 14, 10), ("us", "fireball", 14, 16)],
        "S4": [("them", "minions", 14, 22), ("them", "balloon", 3, 24)],
        # synthetic additions
        "S5_pekka_vs_giant": [("them", "giant", 9, 20), ("us", "pekka", 9, 13)],
        "S6_musketeer_duel": [("them", "musketeer", 4, 19), ("us", "musketeer", 4, 12)]}


def run(mod, scen, dt, sub=None, t_end=12.0):
    a = mod.Arena()
    for team, name, x, y in SCEN[scen]: a.play(team, name, x, y)
    a.run_to(t_end, dt=min(dt, sub) if sub else dt)
    return a


def summary(a):
    hp = lambda team: sum(u.hp for u in a.units if u.team == team and not u.tower)
    return {"them": round(hp("them"), 2), "us": round(hp("us"), 2), "towers": [round(t, 4) for t in a.towers()]}


def err(s, ref):
    e = abs(s["them"] - ref["them"]) + abs(s["us"] - ref["us"])
    tw = max(abs(x - y) for x, y in zip(s["towers"], ref["towers"]))
    return round(e, 2), round(tw, 4)


DTS = (0.4, 0.2, 0.1, 0.05, 0.025)
conv, cost = {}, {}
for s in SCEN:
    ref = summary(run(A, s, 0.003125))
    ref_base = summary(run(BASE, s, 0.003125))
    rows = {"reference_A_dt0.003125": ref, "BASE_dt0.003125": ref_base, "reference_agreement_hp_abs": err(ref_base, ref)[0]}
    for dt in DTS:
        for label, mod, sub in (("BASE", BASE, None), ("A", A, None), ("B", BASE, 0.05)):
            t0 = time.perf_counter()
            for _ in range(5): sm = summary(run(mod, s, dt, sub))
            ms = (time.perf_counter() - t0) * 1000 / 5
            e_hp, e_tw = err(sm, ref)
            rows[f"{label}_dt{dt}"] = {**sm, "abs_hp_err": e_hp, "tower_err": e_tw, "ms_per_12s_run": round(ms, 2)}
    conv[s] = rows
R["convergence"] = conv

# aggregate: mean absolute HP error and cost per variant per dt
agg = {}
for label in ("BASE", "A", "B"):
    for dt in DTS:
        k = f"{label}_dt{dt}"
        agg[k] = {"mean_abs_hp_err": round(sum(conv[s][k]["abs_hp_err"] for s in SCEN) / len(SCEN), 2),
                  "max_tower_err": max(conv[s][k]["tower_err"] for s in SCEN),
                  "mean_ms_per_run": round(sum(conv[s][k]["ms_per_12s_run"] for s in SCEN) / len(SCEN), 2)}
R["aggregate"] = agg

# synthetic regression: (1) hit count vs analytic, (2) deploy-wait timing, (3) determinism, (4) consistency
def hits_vs_dummy(mod, dt, T=10.0):
    c = mod.cards_db().get("knight") if hasattr(mod, "cards_db") else None
    from royale.brain import cards_db
    c = cards_db()["knight"]
    atk = mod.U("knight", "us", 5.0, 5.0, c); atk.wait = 0.0
    tgt = mod.U("knight", "them", 5.0, 6.0, c); tgt.wait = 0.0; tgt.dmg = 0.0; tgt.spd = 0.0; tgt.hp = tgt.hp0 = 1e9
    t = 0.0
    while t < T - 1e-9:
        mod.step([atk, tgt], dt); t += dt
    return round((1e9 - tgt.hp) / atk.dmg), atk.hit
reg = {"hit_count": {}, "deploy": {}}
for dt in DTS:
    nb, hit = hits_vs_dummy(BASE, dt); na, _ = hits_vs_dummy(A, dt)
    expected = math.floor((10.0 - 1e-9) / hit) + 1
    reg["hit_count"][str(dt)] = {"expected": expected, "BASE": nb, "A": na, "hit_s": hit}


def deploy_pos(mod, dt):
    a = mod.Arena(); a.play("them", "knight", 9, 28); a.run_to(3.0, dt=dt)
    u = [u for u in a.units if u.name == "knight"][0]
    return round(28.5 - u.y, 4)   # distance walked (straight down the middle lane before the river)
for dt in DTS:
    reg["deploy"][str(dt)] = {"BASE_walked": deploy_pos(BASE, dt), "A_walked": deploy_pos(A, dt)}
reg["deploy"]["expected_walked"] = "speed 1.0 t/s x (3.0 - deploy 1.0) = 2.0 tiles (before any path bend)"

det = {}
for label, mod in (("BASE", BASE), ("A", A)):
    hs = set()
    for _ in range(3):
        a = run(mod, "S1", 0.4)
        hs.add(hashlib.sha256(json.dumps(sorted((u.name, u.team, round(u.x, 4), round(u.y, 4), round(u.hp, 3)) for u in a.units)).encode()).hexdigest()[:16])
    det[label] = {"distinct_hashes": len(hs)}
reg["determinism"] = det

cons = {}
for label, mod in (("BASE", BASE), ("A", A)):
    bad = 0
    for s in SCEN:
        a = mod.Arena()
        for team, name, x, y in SCEN[s]: a.play(team, name, x, y)
        for t in range(1, 61):
            a.run_to(float(t))
            for u in a.units:
                if not all(math.isfinite(v) for v in (u.x, u.y, u.hp)) or (not u.tower and u.hp <= 0) or u.hp > u.hp0 + 1e-6: bad += 1
    cons[label] = {"violations_60s_all_scenarios": bad}
reg["consistency"] = cons
R["regression"] = reg

Path(sys.argv[2]).write_text(json.dumps(R, indent=2), encoding="utf-8")
print(json.dumps(R["aggregate"], indent=0)[:2500])
print(json.dumps(reg, indent=0)[:2000])
