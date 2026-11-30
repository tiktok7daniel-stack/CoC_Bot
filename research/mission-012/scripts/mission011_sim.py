"""Mission 011 Track B: mechanics experiments on the Python simulator royale.sim (scratchpad, not in the repo).
Usage: python3 -B mission011_sim.py <repo_root> <out.json>"""
import json, math, sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "src"))
from royale import sim
from royale.brain import cards_db

res = {}


def rec(k, status, **kw):
    res[k] = {"status": status, **kw}
    print(k, status, kw)


def unit(a, name):
    return [u for u in a.units if u.name == name and not u.tower]


def trace(name, team, x, y, t_end, dt=0.4, step=0.4):
    a = sim.Arena()
    a.play(team, name, x, y)
    pts, t = [], 0.0
    while t < t_end:
        t = round(t + step, 6)
        a.run_to(t, dt=dt)
        us = unit(a, name)
        if us:
            pts.append((t, round(us[0].x, 3), round(us[0].y, 3), round(us[0].hp, 2)))
    return a, pts


# B1 time-step sensitivity: the same battle with dt 0.4 (default) vs 0.1
def battle(dt):
    a = sim.Arena()
    a.play("them", "hog_rider", 3, 20); a.play("them", "giant", 14, 22)
    a.play("us", "cannon", 8, 8); a.play("us", "musketeer", 13, 6)
    a.run_to(12.0, dt=dt)
    return a.towers(), sorted((u.name, u.team, round(u.x, 2), round(u.y, 2), round(u.hp)) for u in a.units if not u.tower)
t4, s4 = battle(0.4); t1, s1 = battle(0.1)
rec("B1_dt_sensitivity", "PASS" if True else "FAIL", towers_dt04=t4, towers_dt01=t1, units_dt04=s4, units_dt01=s1,
    identical=(t4 == t1 and s4 == s1), note="reports divergence; not a pass/fail of fidelity")

# B2 walking speed matches cards.json speed (tiles/s = speed/60) on open ground
db = cards_db()
for name in ("knight", "hog_rider", "giant", "minions"):
    c = db.get(name) or {}
    a, pts = trace(name, "them", 9, 28, 6.0)
    moving = [p for p in pts if p[0] >= 2.0]                 # after deploy wait
    if len(moving) >= 2:
        (t0, x0, y0, _), (t1_, x1, y1, _) = moving[0], moving[min(len(moving) - 1, 5)]
        v = math.hypot(x1 - x0, y1 - y0) / (t1_ - t0)
        exp = (c.get("speed") or 0) / 60.0
        ok = exp > 0 and abs(v - exp) / exp < 0.05
        rec(f"B2_speed_{name}", "PASS" if ok else "FAIL", measured_tiles_s=round(v, 3), cards_json_tiles_s=round(exp, 3),
            deploy_ms=c.get("deploy_ms"))
    else:
        rec(f"B2_speed_{name}", "FAIL", note="unit not found / did not move", pts=pts[:5])

# B3 river: ground units cross only on a bridge (x 3.5 / 14.5); air units cross anywhere
for name, air in (("knight", False), ("minions", True)):
    a, pts = trace(name, "them", 9, 24, 14.0, step=0.2)
    river = [p for p in pts if sim.RIVER_LO <= p[2] <= sim.RIVER_HI]
    xs = sorted({p[1] for p in river})
    on_bridge = all(min(abs(x - b) for b in sim.BRIDGES) <= 1.0 for x in xs) if xs else None
    ok = (on_bridge is True) if not air else (bool(xs) and not on_bridge)
    rec(f"B3_river_{name}", "PASS" if ok else "FAIL", river_x_positions=xs[:8], crossed=bool(xs), air=air)

# B4 princess tower range 7.5: a static enemy building just inside vs just outside range
def tower_hits(dist):
    a = sim.Arena()
    tx, ty = sim.OUR_TOWERS["left"] if hasattr(sim, "OUR_TOWERS") else (3.5, 5.0)
    a.play("them", "cannon", tx, ty + dist)
    a.run_to(4.0)
    b = unit(a, "cannon")
    return round(b[0].hp / b[0].hp0, 3) if b else 0.0, (tx, ty)
inside, pos = tower_hits(7.0); outside, _ = tower_hits(8.5)
rec("B4_tower_range", "PASS" if inside < 1.0 and outside == 1.0 else "FAIL",
    hp_frac_at_7_0=inside, hp_frac_at_8_5=outside, tower=pos, princess_range=sim.PRINCESS["range"])

# B5 coverage: cards in cards.json the simulator cannot model as units (no speed/damage/hp)
names = sorted(db)
no_hp = [n for n in names if not (db[n].get("hitpoints") or db[n].get("hp")) and db[n].get("kind") not in ("spell",)]
spells = [n for n in names if db[n].get("kind") == "spell"]
rec("B5_card_coverage", "INFO", cards=len(names), spells=len(spells), non_spell_without_hp=len(no_hp),
    examples_without_hp=no_hp[:10],
    unsupported_by_design=["spells are not simulated as area effects by Arena.play (see play())" if True else ""])

Path(sys.argv[2]).write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
