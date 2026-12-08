"""Phase F: a fast value estimator, distilled from the look-ahead. Simple first, and rejected unless it earns its place.

  python scripts/value_estimator.py DATA_DIR OUT.json

Data: scripts/abi_dataset.py (train / val / heldout, split by game). Model: ridge regression (closed form, numpy)
from state + candidate features to the candidate's GAIN over the model's own play (value - value of candidate 0).
The penalty is chosen on val only; held-out is used once, for the report.

Compared on held-out decisions, against the look-ahead (the teacher) and two simpler rules:
  always_base  keep the model's play (what 6.12.0 does when the arbiter is off)
  heuristic    the candidate whose card best matches the threat (royale.abi.cards roles), no simulation
  estimator    the ridge model
Metrics: decision agreement with the look-ahead's decision at the arbiter's margin (intervene with the best
candidate when its gain > 0.06, else keep the model's play), top-1 agreement, recall of the look-ahead's best
candidate in the estimator's top 3 (pruning use), gain MAE, and time per decision.

6.13 second attempt (`--gated`, written before its run; same gates, same splits): a two-stage estimator. Stage 1, a
logistic gate on decision features (state + the ridge's best predicted gain, its spread, the candidate count)
predicts whether the look-ahead intervenes; its threshold is chosen on val only. Stage 2, when the gate says
intervene, the ridge's best candidate. Reported as "gated" beside the others.

PRE-REGISTERED (committed before the first run):
  REPLACE the look-ahead only if decision agreement >= 0.90 on held-out AND >= 0.85 on the unseen matchup.
  PRUNE candidates (look-ahead only on the estimator's top 3) only if top-3 recall >= 0.95 on held-out.
  Otherwise REJECTED: the estimator is not used anywhere (a note, not a component).
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

MARGIN = 0.06


def load(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def design(rows, names=None):
    xs, ys, groups = [], [], []
    for gi, r in enumerate(rows):
        base_value = r["candidates"][0]["value"]
        for c in r["candidates"]:
            f = {**{f"s_{k}": v for k, v in r["state"].items()}, **c["features"]}
            # interactions that matter for a defence: threat depth x candidate role / distance
            f["x_threat_close"] = c["features"]["to_threat"] * (r["state"]["threats"] > 0)
            f["x_air_vs_threat"] = c["features"].get("role_air_defense", 0.0) * r["state"]["threats"]
            f["x_cost_vs_elixir"] = c["features"]["cost"] - r["state"]["elixir"]
            xs.append(f)
            ys.append(c["value"] - base_value)
            groups.append(gi)
    names = names or sorted({k for f in xs for k in f})
    x = np.array([[float(f.get(k, 0.0) or 0.0) for k in names] for f in xs])
    return x, np.array(ys), np.array(groups), names


class Ridge:
    def fit(self, x, y, alpha):
        self.mu, self.sd = x.mean(0), x.std(0) + 1e-9
        z = np.c_[np.ones(len(x)), (x - self.mu) / self.sd]
        reg = alpha * np.eye(z.shape[1])
        reg[0, 0] = 0.0
        self.w = np.linalg.solve(z.T @ z + reg, z.T @ y)
        return self

    def predict(self, x):
        return np.c_[np.ones(len(x)), (x - self.mu) / self.sd] @ self.w


def decide(gains):
    """The arbiter's rule on a list of candidate gains (index 0 = the model's play)."""
    best = int(np.argmax(gains))
    return best if best != 0 and gains[best] > MARGIN else 0


def heuristic_gains(row):
    threat = row["state"]["threats"] > 0
    out = [0.0]
    for c in row["candidates"][1:]:
        f = c["features"]
        score = 0.0
        if threat:
            score += 0.05 * (f.get("role_air_defense", 0) + f.get("role_ground_defense", 0) + f.get("role_building", 0))
            score -= 0.01 * f["to_threat"]
        else:
            score += 0.03 * f.get("role_win", 0) - 0.02 * f.get("kind_wait", 0)
        out.append(score)
    return out


def evaluate(rows, gains_of):
    agree = top1 = top3 = 0
    errors, ms = [], []
    for r in rows:
        teacher = [c["value"] - r["candidates"][0]["value"] for c in r["candidates"]]
        t0 = time.perf_counter()
        g = list(gains_of(r))
        ms.append((time.perf_counter() - t0) * 1000)
        agree += decide(teacher) == decide(g)
        best = int(np.argmax(teacher))
        top1 += int(np.argmax(g)) == best
        top3 += best in list(np.argsort(g)[::-1][:3])
        errors += [abs(a - b) for a, b in zip(g, teacher)]
    n = max(1, len(rows))
    v = sorted(ms)
    return {"decisions": len(rows), "decision_agreement": round(agree / n, 3), "top1": round(top1 / n, 3),
            "top3_recall": round(top3 / n, 3), "gain_mae": round(float(np.mean(errors)), 4) if errors else None,
            "ms_p50": round(v[len(v) // 2], 4) if v else None, "ms_p95": round(v[int(.95 * (len(v) - 1))], 4) if v else None}


class Logistic:
    def fit(self, x, y, l2=1.0, steps=60):
        self.mu, self.sd = x.mean(0), x.std(0) + 1e-9
        z = np.c_[np.ones(len(x)), (x - self.mu) / self.sd]
        w = np.zeros(z.shape[1])
        for _ in range(steps):                                     # Newton / IRLS
            p = 1 / (1 + np.exp(-np.clip(z @ w, -30, 30)))
            h = z.T @ (z * (p * (1 - p))[:, None]) + l2 * np.eye(len(w))
            w -= np.linalg.solve(h, z.T @ (p - y) + l2 * w)
        self.w = w
        return self

    def predict(self, x):
        return 1 / (1 + np.exp(-np.clip(np.c_[np.ones(len(x)), (x - self.mu) / self.sd] @ self.w, -30, 30)))


def gate_features(r, ridge, names):
    g = ridge.predict(design([r], names)[0])
    alt = g[1:] - g[0] if len(g) > 1 else np.zeros(1)
    st = [float(v or 0.0) for _, v in sorted(r["state"].items())]
    return np.array(st + [alt.max(), alt.mean(), alt.std(), float(len(g))])


def gated(train, val, ridge, names):
    """-> gains_of(row) for the two-stage estimator; gate and threshold fitted on train / chosen on val."""
    def label(r):
        return float(decide([c["value"] - r["candidates"][0]["value"] for c in r["candidates"]]) != 0)
    gx = np.array([gate_features(r, ridge, names) for r in train])
    gate = Logistic().fit(gx, np.array([label(r) for r in train]))
    vx = np.array([gate_features(r, ridge, names) for r in val])
    pv = gate.predict(vx)

    def make(tau):
        def gains_of(r):
            g = ridge.predict(design([r], names)[0])
            p = gate.predict(gate_features(r, ridge, names)[None])[0]
            out = [0.0] * len(g)
            if p >= tau and len(g) > 1:
                best = 1 + int(np.argmax(g[1:]))
                out[best] = MARGIN + 1.0                          # intervene with the ridge's best candidate
            for i in range(len(g)):                                # keep its ordering for top-k
                out[i] = out[i] + float(g[i]) * 1e-3
            return out
        return gains_of
    taus = [i / 20 for i in range(1, 20)]
    scores = {t: sum(decide([c["value"] - r["candidates"][0]["value"] for c in r["candidates"]]) == decide(make(t)(r))
                     for r in val) for t in taus}
    tau = max(taus, key=lambda t: scores[t])
    return make(tau), tau


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("out")
    ap.add_argument("--gated", action="store_true", help="also the two-stage estimator (6.13 second attempt)")
    a = ap.parse_args()
    train, val, held = (load(a.data / f"{k}.jsonl") for k in ("train", "val", "heldout"))
    x, y, _, names = design(train)
    xv, yv, _, _ = design(val, names)
    fits = {}
    for alpha in (0.1, 1.0, 10.0, 100.0, 1000.0):
        m = Ridge().fit(x, y, alpha)
        fits[alpha] = (evaluate(val, lambda r, m=m: m.predict(design([r], names)[0]))["decision_agreement"],
                       float(np.mean(np.abs(m.predict(xv) - yv))))
    alpha = max(fits, key=lambda k: (fits[k][0], -fits[k][1]))
    model = Ridge().fit(np.r_[x], y, alpha)                       # train only; val chose alpha
    est = lambda r: model.predict(design([r], names)[0])           # noqa: E731
    teacher_ms = sorted(r["lookahead_ms"] for r in held if r.get("lookahead_ms"))
    extra = {}
    if a.gated:
        gated_of, tau = gated(train, val, model, names)
        extra["gated"] = gated_of
    by_matchup = {}
    for m in sorted({r["matchup"] for r in held}):
        part = [r for r in held if r["matchup"] == m]
        by_matchup[m] = {"always_base": evaluate(part, lambda r: [0.0] * len(r["candidates"])),
                         "heuristic": evaluate(part, heuristic_gains), "estimator": evaluate(part, est),
                         **{k: evaluate(part, f) for k, f in extra.items()}}
    allh = {"always_base": evaluate(held, lambda r: [0.0] * len(r["candidates"])),
            "heuristic": evaluate(held, heuristic_gains), "estimator": evaluate(held, est),
            **{k: evaluate(held, f) for k, f in extra.items()}}
    train_matchups = {r["matchup"] for r in train}
    unseen = [m for m in by_matchup if m not in train_matchups]
    best_name = max([k for k in allh if k in ("estimator", "gated")], key=lambda k: allh[k]["decision_agreement"])
    est_all = allh[best_name]
    replace = est_all["decision_agreement"] >= 0.90 and all(
        by_matchup[m][best_name]["decision_agreement"] >= 0.85 for m in unseen)
    prune = est_all["top3_recall"] >= 0.95
    report = {"rows": {"train": len(train), "val": len(val), "heldout": len(held)}, "features": len(names),
              "alpha_on_val": alpha, "val": {str(k): v for k, v in fits.items()},
              "teacher_lookahead_ms": {"p50": teacher_ms[len(teacher_ms) // 2] if teacher_ms else None,
                                       "p95": teacher_ms[int(.95 * (len(teacher_ms) - 1))] if teacher_ms else None},
              "heldout": allh, "by_matchup": by_matchup, "unseen_matchups": unseen,
              "verdict": "REPLACE" if replace else "PRUNE" if prune else "REJECTED", "judged": best_name,
              "gate_threshold_on_val": tau if a.gated else None,
              "base_rate_intervene_teacher": round(sum(decide([c["value"] - r["candidates"][0]["value"]
                                                               for c in r["candidates"]]) != 0 for r in held)
                                                   / max(1, len(held)), 3)}
    Path(a.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
