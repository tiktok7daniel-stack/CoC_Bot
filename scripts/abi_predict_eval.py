"""How well can a unit's place be predicted 1-3 s ahead? Three predictors against CRForge's own positions.

  python scripts/abi_predict_eval.py OUT.json [--battles 4]

  kalman  the constant-velocity belief (royale.perception.battle_memory), fed every 0.25 s
  path    walks the unit along its lane: to the bridge, then to the nearest standing tower of the other side, at the
          speed the belief measured (falls back to kalman for flying units and buildings)
  fork    a CRForge fork of the battle as seat 0 knows it, both sides waiting: the engine's own physics and
          targeting, without the commands nobody can know yet

Errors in tiles, split by whether the unit turned (its direction changed by more than 30 degrees) between the
prediction and the truth, because constant velocity is expected to fail exactly there.
"""
import argparse
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.abi.runtime import ensure_crforge  # noqa: E402

if ensure_crforge():
    sys.exit(ensure_crforge())
from royale import simulation as sim  # noqa: E402
from royale.abi.counterfactual import Lookahead  # noqa: E402
from royale.abi.opponent import OpponentModel  # noqa: E402
from royale.perception.battle_memory import UnitBelief  # noqa: E402
from royale.simulation import percentiles  # noqa: E402
from royale.spatial import tactics  # noqa: E402

HORIZONS = (1.0, 2.0, 3.0)


def positions(fight):
    s = fight.seat_state(0)
    tile = fight.s.tile_units
    return {e["id"]: (e["x"] / tile, e["y"] / tile, e["side"], e["building"], e["row"])
            for e in s["entities"] if e["kind"] == "character" and e["side"] in (0, 1)}


def path_guess(belief, pos, side, horizon):
    speed = math.hypot(belief.x.v, belief.y.v)
    if speed < 0.2:
        return pos
    enemy = side == 1
    lane = tactics.lane(int(pos[0]))
    bridge = tactics.BRIDGES[lane]
    goal_tower = (tactics.OWN_TOWERS if enemy else tactics.ENEMY_TOWERS)[
        ("own_" if enemy else "enemy_") + lane]
    points, at = [], pos
    goals = [bridge, goal_tower] if (enemy and pos[1] > bridge[1]) or (not enemy and pos[1] < bridge[1]) \
        else [goal_tower]
    left = speed * horizon
    for g in goals:
        d = tactics.dist(at, g)
        if d >= left:
            return at[0] + (g[0] - at[0]) * left / d, at[1] + (g[1] - at[1]) * left / d
        left -= d
        at = g
    return at


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--battles", type=int, default=4)
    a = ap.parse_args()
    decks = sim.decks()
    look = Lookahead(1, rollout_factory=lambda: sim.policy("wait"))
    errors = {f"{p}_{h}_{k}": [] for p in ("kalman", "path", "fork") for h in HORIZONS for k in ("straight", "turn")}
    pairs = [("hog", "native"), ("native", "giant_double_dragon"), ("golem_beatdown", "hog"),
             ("pekka_bridge_spam", "lavaloon")]
    for b in range(a.battles):
        ours, theirs = pairs[b % len(pairs)]
        fight = sim.CRForgeBattle((decks[ours], decks[theirs]), 500 + b)
        p0, p1, rng = sim.policy("board"), sim.policy("board"), random.Random(b)
        beliefs, history, asks = {}, [], []
        while not fight.done and fight.tick < 20 * 150:
            if fight.tick % 20 == 0:
                fight.step([p0(fight.view(0), rng), p1(fight.view(1), rng)], 5)
            else:
                fight.step([None, None], 5)
            t = fight.tick / 20
            now = positions(fight)
            history.append((t, now))
            for uid, (x, y, side, building, row) in now.items():
                if uid in beliefs and beliefs[uid][1] == row:
                    beliefs[uid][0].observe(t, (x, y))
                else:
                    beliefs[uid] = (UnitBelief.start(row, side == 1, t, (x, y)), row)
            if fight.tick % 40 == 0 and t > 10:                # a prediction every 2 s
                movers = {uid: v for uid, v in now.items() if not v[3]
                          and math.hypot(beliefs[uid][0].x.v, beliefs[uid][0].y.v) > 0.3}
                if not movers:
                    continue
                asks.append((t, {uid: (v[:2], v[2], beliefs[uid][0].x.v, beliefs[uid][0].y.v,
                                       beliefs[uid][0].x.at(0), beliefs[uid][0].y.at(0),
                                       {h: beliefs[uid][0].where(t + h).value for h in HORIZONS},
                                       {h: path_guess(beliefs[uid][0], v[:2], v[2], h) for h in HORIZONS})
                                 for uid, v in movers.items()}, _fork_positions(look, fight, b)))
        by_time = dict(history)
        for t, units, forked in asks:
            for h in HORIZONS:
                truth = by_time.get(round(t + h, 2))
                if truth is None:
                    continue
                for uid, (pos, side, vx, vy, _, _, kal, path) in units.items():
                    if uid not in truth:
                        continue
                    tx, ty = truth[uid][:2]
                    moved = (tx - pos[0], ty - pos[1])
                    turn = math.hypot(*moved) > 0.2 and math.hypot(vx, vy) > 0.2 and \
                        math.degrees(abs(math.atan2(moved[1], moved[0]) - math.atan2(vy, vx)) % 360) > 30
                    if turn and math.degrees(abs(math.atan2(moved[1], moved[0]) - math.atan2(vy, vx)) % 360) > 330:
                        turn = False
                    k = "turn" if turn else "straight"
                    errors[f"kalman_{h}_{k}"].append(math.dist(kal[h], (tx, ty)))
                    errors[f"path_{h}_{k}"].append(math.dist(path[h], (tx, ty)))
                    f = forked.get(h, {}).get(uid)
                    if f is not None:
                        errors[f"fork_{h}_{k}"].append(math.dist(f, (tx, ty)))
        print(f"battle {b}: {ours} vs {theirs}, {len(asks)} prediction moments", flush=True)
    report = {k: {"n": len(v), "mean": round(sum(v) / len(v), 3) if v else None, **percentiles(v)}
              for k, v in errors.items()}
    Path(a.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    for h in HORIZONS:
        for k in ("straight", "turn"):
            print(h, k, {p: report[f"{p}_{h}_{k}"].get("mean") for p in ("kalman", "path", "fork")},
                  "n", report[f"kalman_{h}_{k}"]["n"])


def _fork_positions(look, fight, seed):
    """-> {horizon: {unit id: (x, y)}} from one fork of the battle as seat 0 knows it, both sides waiting."""
    from royale.abi.counterfactual import FRAME
    out = {}
    try:
        dealt = look.unseen(fight, 0, OpponentModel())
        look.vector.fork_from(fight.v, fight.i, 0, [0], shuffles=[seed], seeds=[seed],
                              unseen_cards=[dealt] if dealt else None)
    except Exception:
        return out
    b = look.Search.__new__(look.Search)
    b._open(look.vector, 0)
    import weakref
    look.Search._owner[look.width] = [weakref.ref(b)]
    t = 0
    for h in HORIZONS:
        while t < int(h * 20) and not b.done:
            look.Search.step_many([b], [[None, None]], FRAME)
            t += FRAME
        out[h] = {uid: v[:2] for uid, v in positions(b).items()}
    return out


if __name__ == "__main__":
    main()
