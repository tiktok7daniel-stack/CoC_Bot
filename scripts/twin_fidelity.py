"""Phase D: how faithful is the digital twin, and how well calibrated are the opponent estimates? CRForge only.

  python scripts/twin_fidelity.py OUT.json [--seeds 4000 4001 4002] [--matchups hog:native hog:pekka_bridge_spam]

Each battle is played by the Original AI board net on both seats (as abi_arena's base). At each moment (--moments,
seconds) and for each seat:
  truth   an exact copy of the battle (fork_from seat -1: the battle's own random draws)
  twin    royale.abi.twin built ONLY from what that seat saw: plays (card, tile, second seen), its own first hand,
          hand and elixir now; the enemy's unseen cards are guessed (seen + common cards), never read
          noise "exact": the seen plays as they ran
          noise "vision": the screen's errors (INFERRED model, from the 6.12.0 replay rows: frames every 125-200 ms):
                 enemy play seen 0-4 ticks late, tile off by N(0, 0.35) tiles each axis, 5% of enemy plays missed;
                 our own plays: tile exact (we chose it), seen 0-2 ticks late
          hypotheses, in this fixed order: seen times as read, then 2 ticks earlier, then 4 ticks earlier; the first
          whose checks pass is used (chosen by the checks, never by the truth)
Both are then stepped with no new commands for the horizons (--horizons), and compared:
  units   matched by card and side (nearest first): position error (tiles), units only in one of them
  towers  life lost error (fraction of a tower's HP, summed over the six)
  elixir  our elixir and the enemy's

Calibration, at every decision of each seat (labels from the battle, used ONLY as labels):
  in_hand   OpponentModel.in_hand() probabilities vs the enemy's real hand: Brier, ECE (10 bins), reliability table
  elixir    OpponentModel.elixir() value +- spread vs the enemy's real elixir: coverage and mean error

PRE-REGISTERED criteria (written before the first run; see docs/fidelity-calibration.md):
  C1 twin "vision": restore position error p95 <= 1.0 tile
  C2 twin "vision": 4 s forward position error p95 <= 1.5 tiles, tower life error p95 <= 0.05
  C3 twin "vision": refused (no hypothesis passes) at most 25% of moments
  C4 in_hand: ECE <= 0.10; elixir: coverage of +-spread >= 0.80
A criterion not met keeps the component out of any decision (shadow / abstain), it is not tuned until it passes.
"""
import argparse
import json
import math
import random
import sys
import time
import weakref
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.abi.runtime import ensure_crforge  # noqa: E402

if ensure_crforge():
    sys.exit(ensure_crforge())
from royale import simulation as sim  # noqa: E402
from royale.abi import cards as cardinfo  # noqa: E402
from royale.abi import twin as tw  # noqa: E402
from royale.abi.counterfactual import _search_class  # noqa: E402
from royale.abi.opponent import OpponentModel  # noqa: E402
from royale.abi.state import elixir_rate  # noqa: E402

COMMON = ("knight", "archers", "musketeer", "valkyrie", "minions", "fireball", "zap", "skeletons", "arrows", "goblins")
SHIFTS = (0, -2, -4)
# noise parts (diagnosis): late = enemy seen 0-4 ticks late, own 0-2; tile = N(0, 0.35) tiles; miss = 5% enemy plays
NOISES = {"exact": (), "vision": ("late", "tile", "miss"), "late": ("late",), "tile": ("tile",), "miss": ("miss",),
          "late+tile": ("late", "tile")}


def pct(values, q):
    v = sorted(values)
    return round(v[min(len(v) - 1, int(q * len(v)))], 4) if v else None


def summary(values):
    return {"n": len(values), "mean": round(sum(values) / len(values), 4) if values else None,
            "p50": pct(values, .5), "p95": pct(values, .95), "max": pct(values, 1.0)}


def characters(state):
    return [e for e in state["entities"] if e["kind"] == "character"]


def compare(truth, twin):
    """-> (position errors of matched units (tiles), units in only one, tower life error, our elixir error)."""
    a, b = characters(truth), characters(twin)
    errors, left = [], list(b)
    for e in sorted(a, key=lambda e: e["id"]):
        same = [f for f in left if f["card"] == e["card"] and f["side"] == e["side"]]
        if not same:
            continue
        f = min(same, key=lambda f: math.dist((e["x"], e["y"]), (f["x"], f["y"])))
        left.remove(f)
        errors.append(math.dist((e["x"], e["y"]), (f["x"], f["y"])) / 1000)
    unmatched = (len(a) - len(errors)) + len(left)

    def life(s):
        own, enemy = s["towers"]
        return [v[0] / v[1] if v[1] else 0.0 for g in (own, enemy) for v in g.values()]
    tower = sum(abs(x - y) for x, y in zip(life(truth), life(twin)))
    return errors, unmatched, tower, abs(truth["elixir"] - twin["elixir"])


def seen_plays(doc, seat, tick, noise, rng):
    out = []
    for c in doc["cmd"]:
        c = c["c"]
        if c["t2"] > tick:
            continue
        x, y = (c["px"], c["py"]) if seat == 0 else (17999 - c["px"], 31999 - c["py"])
        x, y = x / 1000, y / 1000
        own = c["idHi"] == seat
        t2 = c["t2"]
        parts = NOISES[noise]
        if parts:
            if own:
                if "late" in parts:
                    t2 += rng.randint(0, 2)
            else:
                if "miss" in parts and rng.random() < 0.05:
                    continue
                if "late" in parts:
                    t2 += rng.randint(0, 4)
                if "tile" in parts:
                    x = min(17.99, max(0.0, x + rng.gauss(0, 0.35)))
                    y = min(31.99, max(0.0, y + rng.gauss(0, 0.35)))
        out.append(tw.SeenPlay("own" if own else "enemy", cardinfo.name_of(c["sel"]["os"]), x, y, min(t2, tick) / 20))
    return out


def names(hand):
    return [cardinfo.name_of(h["id"]) for h in hand]


def truth_copy(Search, vector, real):
    vector.fork_from(real.v, real.i, -1, [0])
    b = Search.__new__(Search)
    b._open(vector, 0)
    Search._owner[1] = [weakref.ref(b)]
    return b


def calibration_rows(real, seat, opp_plays):
    """One decision: OpponentModel from the enemy plays this seat saw -> predictions and labels."""
    s, other = real.seat_state(seat), real.seat_state(1 - seat)
    t = s["tick"] / 20
    opp = OpponentModel()
    for card, at in opp_plays:
        opp.saw(card, at)
    truth_hand = set(names(other["hand"]))
    rows = [(p, c in truth_hand) for c, p in opp.in_hand().items()]
    value, spread = opp.elixir(t, elixir_rate)
    return rows, (value, spread, other["elixir"])


def battle(pair, seed, a, twin, Search, truth_vector, out):
    real = sim.CRForgeBattle(pair, seed)
    policies, rngs = [sim.policy("board")] * 2, [random.Random(f"{seed}/0"), random.Random(f"{seed}/1")]
    first = [names(real.seat_state(s)["hand"]) for s in (0, 1)]
    moments = sorted(int(m * 20) // 20 * 20 for m in a.moments)
    noise_rng = random.Random(seed * 31)
    seen = [[], []]                                    # enemy plays each seat saw: (card, second)
    while not real.done:
        tick = real.tick
        for seat in (0, 1):
            s = real.seat_state(seat)
            for p in s["enemy_plays"]:
                key = (p["number"], p["card"])
                if key not in {(n, c) for n, c, _ in seen[seat]}:
                    seen[seat].append((p["number"], p["card"], (tick - p["ticks"]) / 20))
            if tick % real.DECISION == 0 and tick > 0:
                rows, el = calibration_rows(real, seat, [(cardinfo.name_of(c), at) for _, c, at in seen[seat]
                                                         if cardinfo.name_of(c)])
                out["in_hand"].extend(rows)
                out["elixir"].append(el)
        if tick in moments:
            doc = json.loads(real.replay_json())
            for seat in (0, 1):
                for noise in a.noises:
                    plays = seen_plays(doc, seat, tick, noise, noise_rng)
                    enemy_seen = list(dict.fromkeys(p.card for p in plays if p.side == "enemy"))
                    guess = tuple((enemy_seen + [c for c in COMMON if c not in enemy_seen])[:8])
                    hyps = [tw.Hypothesis(f"shift {k}", guess, k) for k in SHIFTS]
                    started = time.perf_counter()
                    try:
                        built = twin.build(seat, pair[seat], plays, tick / 20, hyps, own_hand=first[seat],
                                           own_hand_now=names(real.seat_state(seat)["hand"]),
                                           elixir_now=real.seat_state(seat)["elixir"])
                    except tw.TwinError as error:
                        built = []
                        out["errors"].append(str(error))
                    ms = (time.perf_counter() - started) * 1000
                    chosen = next((b for b in built if b.ok), None)
                    row = {"seed": seed, "pair": a_pair(pair), "seat": seat, "t": tick / 20, "noise": noise,
                           "ms": round(ms, 1), "chosen": chosen.hypothesis.label if chosen else None,
                           "why": [b.why for b in built], "horizons": {}}
                    out["moments"].append(row)
                    if chosen is None:
                        continue
                    tb = truth_copy(Search, truth_vector, real)
                    row["horizons"]["0"] = compare(tb.seat_state(seat), chosen.fight.seat_state(seat))
                    done = 0
                    for h in sorted(a.horizons):
                        ticks = int(h * 20) - done
                        for _ in range(ticks // tb.FRAME):
                            if tb.done or chosen.fight.done:
                                break
                            Search.step_many([tb], [[None, None]], tb.FRAME)
                            twin.Battle.step_many([chosen.fight], [[None, None]], tb.FRAME)
                        done = int(h * 20)
                        if tb.done or chosen.fight.done:
                            break
                        row["horizons"][f"{h:g}"] = compare(tb.seat_state(seat), chosen.fight.seat_state(seat))
        acts = [policies[s](real.view(s), rngs[s]) if real.tick % real.DECISION == 0 else None for s in (0, 1)]
        real.step(acts, real.DECISION)


def a_pair(pair):
    return pair[2] if len(pair) > 2 else None


def ece(rows, bins=10):
    table, total, err = [], len(rows), 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(p, y) for p, y in rows if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if not sel:
            continue
        conf = sum(p for p, _ in sel) / len(sel)
        acc = sum(y for _, y in sel) / len(sel)
        err += len(sel) / total * abs(conf - acc)
        table.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(sel), "predicted": round(conf, 3), "observed": round(acc, 3)})
    return round(err, 4), table


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", nargs="+", type=int, default=[4000, 4001, 4002])
    ap.add_argument("--matchups", nargs="+", default=["hog:native", "hog:pekka_bridge_spam"])
    ap.add_argument("--moments", nargs="+", type=float, default=[30, 70, 110])
    ap.add_argument("--horizons", nargs="+", type=float, default=[2, 4, 8])
    ap.add_argument("--noises", nargs="+", default=["exact", "vision"], choices=sorted(NOISES))
    a = ap.parse_args()
    decks = sim.decks()
    twin = tw.DigitalTwin(width=len(SHIFTS))
    Search = _search_class()
    truth_vector = Search._vector(1)
    out = {"moments": [], "in_hand": [], "elixir": [], "errors": []}
    started = time.perf_counter()
    for m in a.matchups:
        ours, theirs = m.split(":")
        for seed in a.seeds:
            pair = (decks[ours], decks[theirs], m)
            battle(pair, seed, a, twin, Search, truth_vector, out)
            print(m, seed, "moments", len(out["moments"]), round(time.perf_counter() - started, 1), "s", flush=True)
    report = {"criteria": "C1-C4, see the docstring", "seeds": a.seeds, "matchups": a.matchups, "moments": a.moments,
              "horizons": a.horizons, "wall_s": round(time.perf_counter() - started, 1), "errors": out["errors"][:20]}
    for noise in a.noises:
        rows = [r for r in out["moments"] if r["noise"] == noise]
        ok = [r for r in rows if r["chosen"]]
        part = {"moments": len(rows), "refused": len(rows) - len(ok),
                "refused_rate": round((len(rows) - len(ok)) / max(1, len(rows)), 3),
                "chosen": {k: sum(r["chosen"] == k for r in ok) for k in {r["chosen"] for r in ok}},
                "build_ms": summary([r["ms"] for r in rows])}
        for h in ["0"] + [f"{h:g}" for h in a.horizons]:
            have = [r["horizons"][h] for r in ok if h in r["horizons"]]
            part[f"h{h}"] = {"position_tiles": summary([e for x in have for e in x[0]]),
                             "unmatched_units": summary([x[1] for x in have]),
                             "tower_life_error": summary([x[2] for x in have]),
                             "own_elixir_error": summary([x[3] for x in have])}
        report[noise] = part
        why = {}
        for r in rows:
            if not r["chosen"]:
                for w in set(r["why"]):
                    why[w[:90]] = why.get(w[:90], 0) + 1
        part["refused_why"] = dict(sorted(why.items(), key=lambda kv: -kv[1]))
    rows = out["in_hand"]
    brier = round(sum((p - y) ** 2 for p, y in rows) / max(1, len(rows)), 4)
    e, table = ece(rows)
    base = sum(y for _, y in rows) / max(1, len(rows))
    report["in_hand"] = {"n": len(rows), "brier": brier, "ece": e, "base_rate": round(base, 3),
                         "brier_of_base_rate": round(sum((base - y) ** 2 for _, y in rows) / max(1, len(rows)), 4),
                         "reliability": table}
    el = [(v, s, t) for v, s, t in out["elixir"] if v is not None]
    report["opponent_elixir"] = {"n": len(el), "coverage": round(sum(abs(v - t) <= s for v, s, t in el) / max(1, len(el)), 3),
                                 "mean_abs_error": round(sum(abs(v - t) for v, s, t in el) / max(1, len(el)), 3),
                                 "mean_spread": round(sum(s for _, s, _ in el) / max(1, len(el)), 3)}
    v = report.get("vision")
    report["verdict"] = None if v is None else {
        "C1": v["h0"]["position_tiles"]["p95"] is not None and v["h0"]["position_tiles"]["p95"] <= 1.0,
        "C2": (v.get("h4", {}).get("position_tiles", {}).get("p95") or 99) <= 1.5
        and (v.get("h4", {}).get("tower_life_error", {}).get("p95") or 99) <= 0.05,
        "C3": v["refused_rate"] <= 0.25,
        "C4": report["in_hand"]["ece"] <= 0.10 and report["opponent_elixir"]["coverage"] >= 0.80}
    Path(a.out).write_text(json.dumps({"report": report, "moments": out["moments"]}, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
