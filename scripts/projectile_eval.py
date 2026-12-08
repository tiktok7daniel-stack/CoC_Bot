"""Measures royale.abi.projectiles in CRForge: the opponent throws, our tracker sees only positions (never the aim).

  C:/AI/crforge-venv/Scripts/python.exe scripts/projectile_eval.py OUT.json

Cases: Goblin Barrel thrown normal (on a tower), deep (past it), side (off every tower) and short (a decoy at the
bridge), and Fireball / Rocket / Arrows / Snowball at their usual targets. Per throw, at the middle of its flight:
is the true kind the first hypothesis (top-1) or among the first two (top-2), how far the nearest hypothesis is from
the true landing (tiles), and how far off the landing time of the true-kind hypothesis was (seconds); when the
projectile vanished: how far the final landing was from the target. CRForge throws exactly where it is told, so the
target tile's centre is the truth. One engine, deterministic: n counts throws, not independent games.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.abi.projectiles import ProjectileIntel, classify  # noqa: E402
from royale.simulation import CRForgeBattle, Play  # noqa: E402

FILL = ["knight", "archers", "valkyrie", "minions", "zap", "giant", "musketeer", "skeletons", "bomber", "goblins"]
F = CRForgeBattle.FRAME
CASES = {
    "goblin_barrel": {"normal": [(3, 6), (14, 6), (3, 7), (14, 7), (4, 6)],
                      "deep": [(3, 3), (14, 3), (3, 2), (14, 2), (4, 3)],
                      "side": [(0, 7), (17, 7), (7, 9), (10, 9), (0, 10)],
                      "short": [(3, 13), (14, 13), (8, 13), (5, 14), (12, 14)]},
    "fireball": {"normal": [(3, 6), (14, 6)], "side": [(8, 9)]},
    "rocket": {"normal": [(3, 6), (14, 6)]},
    "arrows": {"side": [(4, 10)], "short": [(3, 13)]},
    "giant_snowball": {"side": [(8, 10)], "normal": [(14, 7)]},
}


def throw(card, tile):
    decks = (FILL[:8], [card] + [c for c in FILL if c != card][:7])
    for seed in range(40):
        f = CRForgeBattle.many([(decks, seed)])[0]
        for _ in range(90 // F):
            CRForgeBattle.step_many([f], [[None, None]], F)
        slot = next((c.slot for c in f.view(1).hand if c.card == card), None)
        if slot is not None:
            break
    CRForgeBattle.step_many([f], [[None, Play(slot, 17 - tile[0], 31 - tile[1])]], F)
    intel, frames = ProjectileIntel(), []
    for _ in range(0, 140, F):
        preds = intel.from_crforge(f, 0)
        t = f.tick / 20.0
        frames.append((t, [p for p in preds if p.name == card]))
        CRForgeBattle.step_many([f], [[None, None]], F)
        if intel.events and frames[-1][1] == []:
            break
    return intel, frames, f.refused[1]


def main(out):
    rows = []
    for card, kinds in CASES.items():
        for truth, tiles in kinds.items():
            for tile in tiles:
                target = (tile[0] + 0.5, tile[1] + 0.5)
                intel, frames, refused = throw(card, tile)
                seen = [(t, p[0]) for t, p in frames if p]
                landed = [e for e in intel.events if e[3] == card]
                row = {"card": card, "truth": truth, "tile": tile, "refused": refused, "frames": len(seen)}
                if not seen or not landed:
                    row["error"] = "no track or no landing"
                    rows.append(row)
                    continue
                t_land = landed[0][0] - 0.35 + 0.125           # vanished one frame after it landed
                mid_t, mid = seen[len(seen) // 2]
                kinds_ = [h.kind for h in mid.hypotheses]
                near = min((math.hypot(h.x - target[0], h.y - target[1]) for h in mid.hypotheses), default=None)
                same = next((h for h in mid.hypotheses if h.kind == classify(target)), None)
                row.update(classified=classify(target), mid_hypotheses=kinds_,
                           top1=bool(kinds_) and kinds_[0] == classify(target),
                           top2=classify(target) in kinds_[:2],
                           nearest_tiles=round(near, 2) if near is not None else None,
                           eta_error_s=round(same.eta_s - (t_land - mid_t), 3) if same and same.eta_s is not None
                           else None,
                           landing_error_tiles=round(math.hypot(landed[0][4][0] - target[0],
                                                                landed[0][4][1] - target[1]), 2),
                           speed=mid.speed, confidence=mid.confidence)
                rows.append(row)
                print(json.dumps(row), flush=True)
    ok = [r for r in rows if "error" not in r]

    def rate(key, sel):
        v = [r[key] for r in ok if sel(r)]
        return round(sum(v) / len(v), 3) if v else None

    def mean_abs(key, sel):
        v = [abs(r[key]) for r in ok if sel(r) and r.get(key) is not None]
        return (round(sum(v) / len(v), 3), round(max(v), 3), len(v)) if v else None
    summary = {"throws": len(rows), "tracked": len(ok),
               "classified_matches_case": rate("top1", lambda r: True) is not None and
               sum(r["classified"] == r["truth"] for r in ok) / len(ok)}
    for kind in ("normal", "deep", "side", "short"):
        sel = lambda r, k=kind: r["classified"] == k
        summary[kind] = {"n": sum(sel(r) for r in ok), "top1": rate("top1", sel), "top2": rate("top2", sel),
                         "nearest_tiles(mean,max,n)": mean_abs("nearest_tiles", sel),
                         "eta_error_s(mean,max,n)": mean_abs("eta_error_s", sel),
                         "landing_error_tiles(mean,max,n)": mean_abs("landing_error_tiles", sel)}
    Path(out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
