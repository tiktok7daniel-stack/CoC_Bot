"""Measure placements in CRForge: one threat dropped by the opponent, one defending card on each candidate tile.

Runs in CRForge's own Python (C:/AI/crforge-venv) with Clash Farmer's src on the path, never in the app's:

  crforge-venv/Scripts/python.exe scripts/crforge_placement_eval.py CASES.json OUT.json [--seeds 12] [--budget-s 120]

CASES.json: [{"threat": "hog_rider", "threat_tile": [3, 17], "defender": "cannon",
              "tiles": [[5, 10], [8, 9]], "delay_s": 0.5, "horizon_s": 14, "labels": {"5|10": "crbot"}}]
Tiles are Farmer tiles of OUR side (x from the left, y from our back edge). The opponent's seat sees the board from
its own side: our (x, y) is its (17 - x, 31 - y).

For every tile the same seeds are played (a seed's battle is the same until the defender is dropped), plus the
same seeds with no defender at all. Only seeds where both cards are in the starting hands are used. With the threat dropped on a fixed tile and no
other card played, CRForge plays the same battle on every seed: n counts seeds, not independent outcomes. Reported per
tile: tower life lost (sum over our three towers, 1.0 = one whole tower), mean, standard error, and how often no
damage at all was taken. CRForge is one engine (Apache-2.0); its numbers are not royale.sim's and are never merged.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.simulation import CRForgeBattle, Play  # noqa: E402

FILLER = ["knight", "archers", "valkyrie", "minions", "arrows", "zap", "giant", "musketeer", "skeletons",
          "fireball", "bomber", "goblins", "spear_goblins", "ice_spirit", "the_log", "wizard"]
READY_TICKS = 90                       # CRForge's opening: hands are playable from 4.5 s
FRAME = CRForgeBattle.FRAME


def deck(card):
    return [card] + [c for c in FILLER if c != card][:7]


def hand_slot(view, card):
    return next((c.slot for c in view.hand if c.card == card), None)


def run(jobs, decks, threat_tile, defender_tiles, delay_ticks, horizon_ticks):
    """jobs: seeds; defender_tiles: one tile (or None) per job. -> tower life lost per job (None: hand lacked a card)."""
    fights = CRForgeBattle.many([(decks, s) for s in jobs])
    alive = [f for f in fights if f is not None]
    for _ in range(READY_TICKS // FRAME):
        CRForgeBattle.step_many(alive, [[None, None]] * len(alive), FRAME)
    them = (17 - threat_tile[0], 31 - threat_tile[1])
    plays, usable = [], []
    for f, tile in zip(fights, defender_tiles):
        if f is None:
            usable.append(False)
            continue
        t_slot, d_slot = hand_slot(f.view(1), decks[1][0]), hand_slot(f.view(0), decks[0][0])
        ok = t_slot is not None and d_slot is not None
        usable.append(ok)
        plays.append([None, Play(t_slot, *them) if ok else None])
        f._defend = (Play(d_slot, *tile) if ok and tile is not None else None)
    CRForgeBattle.step_many(alive, plays, FRAME)
    for tick in range(FRAME, horizon_ticks, FRAME):
        CRForgeBattle.step_many(alive, [[f._defend if tick == delay_ticks else None, None] for f in alive], FRAME)
    out = []
    for f, ok in zip(fights, usable):
        if not ok or f.fault:
            out.append(None)
            continue
        refused = f.refused[0] > 0                    # CRForge refused the tile (on a tower's footprint...)
        out.append(None if refused else round(sum(1 - t for t in f.view(0).our_towers), 4))
    return out


def stats(values):
    v = [x for x in values if x is not None]
    if not v:
        return {"n": 0}
    mean = sum(v) / len(v)
    se = math.sqrt(sum((x - mean) ** 2 for x in v) / max(1, len(v) - 1) / len(v)) if len(v) > 1 else None
    return {"n": len(v), "tower_life_lost": round(mean, 4), "se": round(se, 4) if se is not None else None,
            "clean_share": round(sum(x == 0 for x in v) / len(v), 3)}


def evaluate(case, seeds, budget_s):
    started = time.perf_counter()
    decks = (deck(case["defender"]), deck(case["threat"]))
    probe = run(list(range(seeds * 6)), decks, case["threat_tile"], [None] * (seeds * 6), 10 ** 9, FRAME * 2)
    chosen = [s for s, r in enumerate(probe) if r is not None][:seeds]
    delay, horizon = int(case.get("delay_s", 0.5) * 20 // FRAME * FRAME), int(case.get("horizon_s", 14) * 20)
    result = {"case": case, "seeds": chosen, "engine": "crforge", "tiles": {}}
    candidates = [None] + [tuple(t) for t in case["tiles"]]
    for tile in candidates:
        if time.perf_counter() - started > budget_s:
            result["stopped"] = f"time budget {budget_s}s reached"
            break
        lost = run(chosen, decks, case["threat_tile"], [tile] * len(chosen), delay, horizon)
        key = "none" if tile is None else f"{tile[0]}|{tile[1]}"
        result["tiles"][key] = {**stats(lost), "label": case.get("labels", {}).get(key, "")}
    result["seconds"] = round(time.perf_counter() - started, 2)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cases")
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=12)
    ap.add_argument("--budget-s", type=float, default=120.0)
    a = ap.parse_args()
    cases = json.loads(Path(a.cases).read_text(encoding="utf-8"))
    results = []
    for case in cases:
        try:
            r = evaluate(case, a.seeds, a.budget_s)
        except ValueError as error:                    # a card CRForge does not have: say so, measure the rest
            print(f"{case['threat']} vs {case['defender']}: not measured: {error}", flush=True)
            results.append({"case": case, "error": str(error)})
            continue
        results.append(r)
        best = min(((k, v) for k, v in r["tiles"].items() if v.get("n")), key=lambda kv: kv[1]["tower_life_lost"],
                   default=(None, None))
        print(f"{case['threat']}@{case['threat_tile']} vs {case['defender']}: "
              + ", ".join(f"{k}{'(' + v['label'] + ')' if v.get('label') else ''}={v.get('tower_life_lost')}"
                          for k, v in r["tiles"].items()) + f"  best={best[0]}  {r['seconds']}s", flush=True)
    Path(a.out).write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
