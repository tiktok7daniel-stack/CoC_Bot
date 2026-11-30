"""Mission 014: Python simulator (royale.sim) numerical validation + decision-model behaviour probes.
Offline, deterministic, no training. Usage: python -B mission014.py <repo_root> <out.json>"""
import hashlib, json, math, platform, subprocess, sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "src"))
from royale import sim, policy

R = {"env": {"python": platform.python_version(), "platform": platform.platform(),
             "sim_sha256": hashlib.sha256((ROOT / "src/royale/sim.py").read_bytes()).hexdigest(),
             "cards_json_sha256": hashlib.sha256((ROOT / "assets/royale/cards.json").read_bytes()).hexdigest()}}

SCEN = {
    "S1_hog_giant_vs_cannon_musk": [("them", "hog_rider", 3, 20), ("them", "giant", 14, 22), ("us", "cannon", 8, 8), ("us", "musketeer", 13, 6)],
    "S2_knight_mirror_bridge": [("them", "knight", 3, 18), ("us", "knight", 3, 12)],
    "S3_swarm_vs_splash": [("them", "skeleton_army", 14, 18), ("us", "valkyrie", 14, 10), ("us", "fireball", 14, 16)],
    "S4_air_vs_tower": [("them", "minions", 14, 22), ("them", "balloon", 3, 24)],
}


def run(scen, dt, t_end=12.0):
    a = sim.Arena()
    for team, name, x, y in SCEN[scen]:
        a.play(team, name, x, y)
    a.run_to(t_end, dt=dt)
    return a


def state(a):
    return sorted((u.name, u.team, round(u.x, 4), round(u.y, 4), round(u.hp, 3)) for u in a.units)


def digest(st):
    return hashlib.sha256(json.dumps(st).encode()).hexdigest()[:16]


def hp(a, team):
    return sum(u.hp for u in a.units if u.team == team and not u.tower)


# 1. time-step convergence (4 scenarios x 6 dt), reference = finest dt
DTS = (0.4, 0.2, 0.1, 0.05, 0.025, 0.0125)
conv = {}
for s in SCEN:
    rows = {}
    for dt in DTS:
        a = run(s, dt)
        rows[str(dt)] = {"their_unit_hp": round(hp(a, "them"), 2), "our_unit_hp": round(hp(a, "us"), 2),
                         "towers": [round(t, 4) for t in a.towers()], "units": len(a.units), "digest": digest(state(a))}
    ref = rows[str(DTS[-1])]
    for k, v in rows.items():
        v["their_hp_rel_err"] = None if not ref["their_unit_hp"] else round((v["their_unit_hp"] - ref["their_unit_hp"]) / ref["their_unit_hp"], 4)
        v["our_hp_rel_err"] = None if not ref["our_unit_hp"] else round((v["our_unit_hp"] - ref["our_unit_hp"]) / ref["our_unit_hp"], 4)
        v["tower_max_abs_err"] = round(max(abs(x - y) for x, y in zip(v["towers"], ref["towers"])), 4)
    conv[s] = rows
R["convergence"] = conv

# 2. numerical stability + state consistency over a long run (180 s, default dt), sampled every second
stab = {}
for s in SCEN:
    a = sim.Arena()
    for team, name, x, y in SCEN[s]:
        a.play(team, name, x, y)
    issues, prev_tw = [], a.towers()
    for t in range(1, 181):
        a.run_to(float(t))
        for u in a.units:
            vals = (u.x, u.y, u.hp)
            if not all(math.isfinite(v) for v in vals): issues.append(f"t{t}:{u.name}:non-finite")
            if not (-1 <= u.x <= 19 and -1 <= u.y <= 33): issues.append(f"t{t}:{u.name}:out-of-arena({u.x:.1f},{u.y:.1f})")
            if not u.tower and u.hp <= 0: issues.append(f"t{t}:{u.name}:dead-unit-kept")
            if u.hp > u.hp0 + 1e-6: issues.append(f"t{t}:{u.name}:hp>max")
        tw = a.towers()
        if any(not (0 <= x <= 1) for x in tw): issues.append(f"t{t}:tower-fraction-out-of-range")
        if any(n > p + 1e-9 for n, p in zip(tw, prev_tw)): issues.append(f"t{t}:tower-healed")
        prev_tw = tw
    stab[s] = {"seconds": 180, "issues": issues[:10], "issue_count": len(issues), "final_towers": [round(x, 4) for x in a.towers()],
               "final_units": len([u for u in a.units if not u.tower])}
R["stability_consistency"] = stab

# 3. cross-process reproducibility (3 processes x 4 scenarios)
code = ("import sys,json,hashlib;sys.path.insert(0,%r);from royale import sim;S=json.loads(sys.argv[1]);out={}\n"
        "for k,v in S.items():\n a=sim.Arena()\n for t,n,x,y in v: a.play(t,n,x,y)\n a.run_to(12.0)\n"
        " out[k]=hashlib.sha256(json.dumps(sorted((u.name,u.team,round(u.x,4),round(u.y,4),round(u.hp,3)) for u in a.units)).encode()).hexdigest()[:16]\n"
        "print(json.dumps(out,sort_keys=True))") % str(ROOT / "src")
outs = [subprocess.run([sys.executable, "-B", "-c", code, json.dumps(SCEN)], capture_output=True, text=True).stdout.strip() for _ in range(3)]
inproc = {s: conv[s]["0.4"]["digest"] for s in SCEN}
R["reproducibility"] = {"process_outputs": outs, "identical_across_processes": len(set(outs)) == 1,
                        "matches_in_process": bool(outs and json.loads(outs[0]) == inproc)}

# 4. policy behaviour probes (descriptive only: NOT evidence of good play)
hand = ["hog_rider", "musketeer", "the_log", "fireball"]
probe = {}
for el in (1, 4, 7, 10):
    a = policy.ask(60.0, float(el), 6.0, [(55.0, "giant", 4, 20)], [], hand, hand)
    probe[f"my_elixir_{el}"] = None if a is None else {"play_p": round(a["play"], 4),
                                                        "top_card": max(a["cards"], key=a["cards"].get) if a["cards"] else None}
R["policy_probe_elixir"] = {"rows": probe, "note": "how the imitation policy's play probability responds to own elixir; descriptive, not a quality metric"}

Path(sys.argv[2]).write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
for s in SCEN:
    print(s, {k: (v["their_hp_rel_err"], v["our_hp_rel_err"], v["tower_max_abs_err"]) for k, v in conv[s].items()})
    print("  stability issues:", stab[s]["issue_count"], stab[s]["issues"][:3])
print("repro:", R["reproducibility"]["identical_across_processes"], R["reproducibility"]["matches_in_process"])
print("policy:", probe)
