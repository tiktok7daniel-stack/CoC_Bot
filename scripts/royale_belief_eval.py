"""Where will a unit be? Last-seen vs a constant-velocity Kalman belief, on the tracks of recorded replays.

  python scripts/royale_belief_eval.py LABEL=frames.jsonl [...] [--ahead 0.4 0.8]

For every tracked unit (towers left out), at every frame that has a later sighting of the same track 0.4-0.8 s on,
both beliefs predict that later position from what was known up to now; the error is in board tiles (feet of the
box, royale.perception.board_space). Moving units only (the later sighting is >= 0.3 tiles away) are counted
apart, because standing units make every predictor look good.
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.perception.battle_memory import UnitBelief  # noqa: E402
from royale.perception.board_space import Board  # noqa: E402
from royale.simulation import percentiles  # noqa: E402

TOWERS = {"king-tower", "queen-tower", "princess-tower"}


def tracks(path):
    out = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        w, h, t = row.get("width"), row.get("height"), row.get("elapsed_s")
        if not (w and h and t is not None and row.get("units")):
            continue
        board = Board(w, h)
        if not board.supported:
            continue
        for u in row["units"]:
            if u.get("name") in TOWERS or u.get("coasted") or u.get("track_id") is None:
                continue
            b = u["box"]
            out.setdefault(u["track_id"], []).append((t, board.to_board((b[0] + b[2]) / 2 / w, b[3] / h),
                                                      u["name"], bool(u.get("enemy"))))
    return out


def evaluate(path, low, high):
    errors = {"last_seen": [], "kalman": [], "last_seen_moving": [], "kalman_moving": []}
    for points in tracks(path).values():
        belief = None
        for i, (t, pos, name, enemy) in enumerate(points):
            if belief is None:
                belief = UnitBelief.start(name, enemy, t, pos)
            else:
                belief.observe(t, pos)
            later = next(((t2, p2) for t2, p2, *_ in points[i + 1:] if low <= t2 - t <= high), None)
            if later is None or i < 2:
                continue
            t2, truth = later
            guess = belief.where(t2).value
            last = math.dist(pos, truth)
            kal = math.dist(guess, truth)
            errors["last_seen"].append(last), errors["kalman"].append(kal)
            if last >= 0.3:
                errors["last_seen_moving"].append(last), errors["kalman_moving"].append(kal)
    return {k: {"n": len(v), "mean": round(sum(v) / len(v), 3) if v else None, **percentiles(v)}
            for k, v in errors.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("items", nargs="+")
    ap.add_argument("--ahead", nargs=2, type=float, default=(0.4, 0.8))
    a = ap.parse_args()
    for item in a.items:
        label, path = item.split("=", 1)
        print(label, json.dumps(evaluate(path, *a.ahead)))


if __name__ == "__main__":
    main()
