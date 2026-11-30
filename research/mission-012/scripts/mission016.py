"""Mission 016: final numerical validation of BASE / A / B (research only).
Usage: python -B mission016.py <repo_root> <out.json>"""
import hashlib, importlib.util, json, math, platform, subprocess, sys, time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve(); HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(HERE / "sim_experimental"))
from royale import sim as BASE
from royale.brain import cards_db
import sim_variant_a as A, sim_variant_b as B
MODS = {"BASE": BASE, "A": A, "B": B}
R = {"env": {"python": platform.python_version(), "platform": platform.platform(),
             **{f"{k}_sha256": hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest() for k, m in MODS.items()}}}
DTS = (0.4, 0.2, 0.1, 0.05, 0.025)
C = cards_db()


def unit(mod, name, team, x, y, **kw):
    u = mod.U(name, team, x, y, C[name]); u.wait = 0.0
    for k, v in kw.items(): setattr(u, k, v)
    return u


def drive(mod, units, dt, T):
    """Drive step() directly for exactly T seconds (variants share BASE.step except A)."""
    for _ in range(round(T / dt)): mod.step(units, dt)


# M3: first hit after walking into range. Analytic: t_hit = (d0 - reach) / speed, reach = rng + 0.5
m3 = {}
for label, mod in MODS.items():
    rows = {}
    for dt in DTS:
        atk = unit(mod, "knight", "us", 5.0, 5.0)
        dummy = unit(mod, "cannon", "them", 5.0, 9.0, dmg=0.0, hp=1e9, hp0=1e9)
        d0 = 4.0; reach = atk.rng + 0.5; t_exp = (d0 - reach) / atk.spd
        t, first = 0.0, None; step_dt = min(dt, 0.05) if label == "B" else dt
        while t < 10 and first is None:
            (A.step if label == "A" else BASE.step)([atk, dummy], step_dt); t += step_dt
            if dummy.hp < 1e9: first = t
        rows[str(dt)] = {"first_hit_s": round(first, 4) if first else None, "analytic_s": round(t_exp, 4),
                         "delay_s": round(first - t_exp, 4) if first else None}
    m3[label] = rows
R["M3_first_hit_delay"] = m3

# M4: mutual kill / list-order dependence — two equal Knights already in range, low HP
def duel(mod, order, dt):
    a = unit(mod, "knight", "us", 5.0, 5.0, hp=C["knight"].get("hitpoints", 1000) and 1.0)
    b = unit(mod, "knight", "them", 5.0, 6.0, hp=1.0)
    units = [a, b] if order == 0 else [b, a]
    (A.step if mod is A else BASE.step)(units, dt)
    return {"us_alive": a.hp > 0, "them_alive": b.hp > 0}
R["M4_order_dependence"] = {label: {f"order{o}": duel(mod, o, 0.4) for o in (0, 1)} for label, mod in (("BASE", BASE), ("A", A))}
R["M4_order_dependence"]["note"] = "both knights ready (cd 0), 1 HP each; a symmetric model would kill both or neither in one step"

# M5: building lifetime expiry time vs life_s
m5 = {}
for label, mod in MODS.items():
    rows = {}
    for dt in DTS:
        a = mod.Arena(); a.play("us", "cannon", 8, 8)
        life = [u for u in a.units if u.name == "cannon"][0].life
        gone, t = None, 0.0
        while t < life + 5 and gone is None:          # stride = dt (M018 fix: a 0.025 s stride capped the step)
            t = round(t + dt, 6); a.run_to(t, dt=dt)
            if not any(u.name == "cannon" for u in a.units): gone = t
        deploy = C["cannon"].get("deploy_ms", 1000) / 1000
        rows[str(dt)] = {"removed_at_s": gone, "late_by_s": round(gone - life, 4) if gone else None, "life_s": life, "deploy_s": deploy}
    m5[label] = rows
R["M5_building_expiry"] = m5

# simultaneous events: two spells landing on the same tick on the same target
sim_ev = {}
for label, mod in MODS.items():
    a = mod.Arena(); a.play("them", "knight", 9, 20); a.run_to(1.2, dt=0.4)
    a.play("us", "fireball", 9, 19); a.play("us", "arrows", 9, 19); a.run_to(3.0, dt=0.4)
    k = [u for u in a.units if u.name == "knight"]
    sim_ev[label] = {"knight_hp_after_two_spells": round(k[0].hp, 2) if k else 0.0}
fb, ar = C["fireball"].get("damage", 0), C["arrows"].get("damage", 0)
sim_ev["expected_hp"] = round(C["knight"].get("hitpoints", 0) - fb - ar, 2) if C["knight"].get("hitpoints") else None
R["simultaneous_spells"] = sim_ev

# termination: run_to with extreme/invalid parameters, each in a subprocess with a 10 s timeout
term = {}
CASES = {"dt_0": "0.0", "dt_negative": "-0.1", "dt_nan": "float('nan')", "dt_inf": "float('inf')", "dt_tiny": "1e-4",
         "dt_huge": "100.0", "t_in_past": None, "t_nan": None}
for label in MODS:
    rows = {}
    for case, dtx in CASES.items():
        call = (f"a.run_to(12.0, dt={dtx})" if dtx else
                ("a.run_to(5.0); a.run_to(1.0)" if case == "t_in_past" else "a.run_to(float('nan'))"))
        code = (f"import sys; sys.path.insert(0,{str(ROOT/'src')!r}); sys.path.insert(0,{str(HERE/'sim_experimental')!r})\n"
                f"from royale import sim as BASE\nimport sim_variant_a as A, sim_variant_b as B\nmod={label}\n"
                f"a=mod.Arena(); a.play('them','knight',9,20); a.play('us','knight',9,10)\n"
                f"try:\n {call}\n print('RETURNED t=%s' % a.t)\nexcept Exception as e:\n print('RAISED', type(e).__name__)\n")
        try:
            p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=10)
            rows[case] = p.stdout.strip() or p.stderr.strip()[-120:]
        except subprocess.TimeoutExpired:
            rows[case] = "HANG (killed after 10 s)"
    term[label] = rows
R["termination"] = term

# convergence + cost, all 6 scenarios, reference = A at dt 0.003125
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
    ref = summ(A, s, 0.003125)
    rows = {}
    for label, mod in MODS.items():
        for dt in DTS:
            t0 = time.perf_counter()
            for _ in range(5): out = summ(mod, s, dt)
            rows[f"{label}_dt{dt}"] = {"equals_reference": out == ref, "ms": round((time.perf_counter() - t0) * 200, 2)}
    rows["BASE_equals_A_at_fine_dt"] = summ(BASE, s, 0.003125) == ref
    conv[s] = rows
R["convergence"] = conv
R["convergence_summary"] = {f"{l}_dt{dt}": {"scenarios_equal_reference": sum(conv[s][f'{l}_dt{dt}']["equals_reference"] for s in SCEN),
                                            "mean_ms": round(sum(conv[s][f'{l}_dt{dt}']["ms"] for s in SCEN) / len(SCEN), 2)}
                            for l in MODS for dt in DTS}

# determinism across processes for all three variants
code = (f"import sys,json,hashlib; sys.path.insert(0,{str(ROOT/'src')!r}); sys.path.insert(0,{str(HERE/'sim_experimental')!r})\n"
        "from royale import sim as BASE\nimport sim_variant_a as A, sim_variant_b as B\nout={}\n"
        "for n,m in (('BASE',BASE),('A',A),('B',B)):\n a=m.Arena(); a.play('them','hog_rider',3,20); a.play('us','cannon',8,8); a.run_to(12.0)\n"
        " out[n]=hashlib.sha256(json.dumps(sorted((u.name,u.team,round(u.x,4),round(u.y,4),round(u.hp,3)) for u in a.units)).encode()).hexdigest()[:16]\n"
        "print(json.dumps(out,sort_keys=True))")
outs = [subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True).stdout.strip() for _ in range(3)]
R["determinism"] = {"outputs": outs, "identical": len(set(outs)) == 1}

Path(sys.argv[2]).write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
for k in ("M3_first_hit_delay", "M4_order_dependence", "M5_building_expiry", "simultaneous_spells", "termination", "convergence_summary", "determinism"):
    print("==", k); print(json.dumps(R[k], default=str)[:1500])
