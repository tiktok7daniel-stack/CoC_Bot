"""Before/after benchmark of the Live YOLO overlay on a seeded synthetic match with known ground truth.

It reproduces the Live pane's real timing: video frames at FPS, inference on the newest frame every INFER_S with
LATENCY_S of compute, and the pane showing each frame DISPLAY_DELAY_S late (live_tracker local_ms + 45 ms). The
detector misses units, its confidence wanders around the threshold, boxes jitter, overlap duplicates and false
positives appear, units cross, are occluded, die and leave the arena.

  before: the pane drew the raw boxes (conf >= 0.35) stored for the exact frame inferred, nothing on other frames
  after : royale.box_tracker.BoxTracker, drawn for each frame's own capture time

Usage: python scripts/bench_live_tracking.py [--seeds 5] [--json out.json]
This is a controlled simulation, not recorded gameplay: it measures the overlay logic, not the detector's accuracy.
"""
import argparse, json, math, random, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.box_tracker import BoxTracker, iou

FPS, INFER_S, LATENCY_S, DISPLAY_DELAY_S, DURATION = 30.0, 0.10, 0.07, 0.115, 40.0
W_PX = 1080


def scenario(seed):
    rng = random.Random(seed)
    units = []
    for k in range(22):
        start = rng.uniform(0, DURATION - 6)
        life = rng.uniform(3, 14)
        x, y = rng.uniform(0.1, 0.9), rng.uniform(0.15, 0.85)
        speed = rng.choice([0.0, 0.04, 0.06, 0.09, 0.2])       # buildings, slow, medium, fast (hog)
        ang = rng.uniform(0, 2 * math.pi)
        size = rng.choice([(0.05, 0.04), (0.07, 0.06), (0.1, 0.09)])
        units.append({"id": k, "n": rng.choice(["knight", "musketeer", "hog_rider", "giant", "minions"]),
                      "m": rng.random() < 0.5, "t0": start, "t1": min(DURATION, start + life), "x": x, "y": y,
                      "vx": speed * math.cos(ang), "vy": speed * math.sin(ang), "size": size,
                      "base_conf": rng.uniform(0.3, 0.85), "occl": (start + rng.uniform(1, 3), rng.uniform(0.15, 0.4))})
    return units


def gt_at(units, t):
    out = []
    for u in units:
        if not (u["t0"] <= t < u["t1"]):
            continue
        dt = t - u["t0"]
        x, y = u["x"] + u["vx"] * dt, u["y"] + u["vy"] * dt
        if not (0 < x < 1 and 0 < y < 1):
            continue                                            # left the arena
        w, h = u["size"]
        out.append((u, [x - w / 2, y - h / 2, x + w / 2, y + h / 2]))
    return out


def detect(units, t, rng):
    dets = []
    for u, b in gt_at(units, t):
        o0, od = u["occl"]
        if o0 <= t < o0 + od:                                   # occluded / spell effect: not seen at all
            continue
        if rng.random() < 0.18:                                 # plain miss
            continue
        conf = max(0.05, min(0.99, u["base_conf"] + rng.gauss(0, 0.12)))
        j = 0.006
        bb = [b[0] + rng.gauss(0, j), b[1] + rng.gauss(0, j), b[2] + rng.gauss(0, j), b[3] + rng.gauss(0, j)]
        name = u["n"] if rng.random() > 0.07 else "skeleton"     # name flicker
        dets.append({"n": name, "m": u["m"] if rng.random() > 0.05 else None, "c": conf, "b": bb})
        if rng.random() < 0.06:                                 # duplicate box of the same unit
            dets.append({"n": name, "m": u["m"], "c": conf * 0.8, "b": [v + rng.gauss(0, 0.004) for v in bb]})
    for _ in range(rng.choice([0, 0, 0, 1])):                   # false positive (effects, UI)
        x, y = rng.uniform(0.05, 0.95), rng.uniform(0.05, 0.95)
        dets.append({"n": "minions", "m": None, "c": rng.uniform(0.25, 0.5), "b": [x - 0.03, y - 0.03, x + 0.03, y + 0.03]})
    return dets


def run(seed, mode):
    units = scenario(seed)
    rng = random.Random(seed * 7 + 1)
    tracker = BoxTracker()
    frames = [i / FPS for i in range(int(DURATION * FPS))]
    inferred = {}                                               # capture time -> (ready time, dets)
    busy_until, next_infer = 0.0, 0.0
    for t in frames:                                            # detector takes the newest frame when it is free
        if t >= busy_until and t >= next_infer:
            inferred[t] = (t + LATENCY_S, detect(units, t, rng))
            busy_until, next_infer = t + LATENCY_S, t + INFER_S
    fed = sorted(inferred.items())
    fi = 0
    shown = []
    for t in frames:
        now = t + DISPLAY_DELAY_S
        if mode == "before":
            res = inferred.get(t)
            boxes = [dict(d, id=None, pred=False) for d in res[1] if d["c"] >= 0.35] if res and res[0] <= now else []
        else:
            while fi < len(fed) and fed[fi][1][0] <= now:
                tracker.update(fed[fi][1][1], fed[fi][0]); fi += 1
            boxes = tracker.boxes_at(t)
        shown.append((t, boxes))
    return units, shown


def score(units, shown):
    per = {}
    fp = after_death = boxes_total = pred_boxes = 0
    for t, boxes in shown:
        gts = gt_at(units, t)
        boxes_total += len(boxes)
        pred_boxes += sum(1 for b in boxes if b.get("pred"))
        used = set()
        for u, gb in gts:
            best, bi = 0.3, None
            for i, b in enumerate(boxes):
                if i in used: continue
                v = iou(gb, b["b"])
                if v > best: best, bi = v, i
            rec = per.setdefault(u["id"], {"vis": [], "ids": [], "cent": []})
            if bi is None:
                rec["vis"].append(False); rec["cent"].append(None)
            else:
                used.add(bi)
                b = boxes[bi]["b"]
                rec["vis"].append(True); rec["ids"].append(boxes[bi].get("id"))
                rec["cent"].append(((b[0] + b[2]) / 2 - (gb[0] + gb[2]) / 2, (b[1] + b[3]) / 2 - (gb[1] + gb[3]) / 2))
        for i, b in enumerate(boxes):
            if i in used: continue
            fp += 1
            if any(iou(b["b"], [u["x"] - .05, u["y"] - .05, u["x"] + .05, u["y"] + .05]) > 0 and t >= u["t1"] for u in units):
                after_death += 1
    flick = switches = frags = 0
    jit, cov = [], []
    secs = 0.0
    for rec in per.values():
        v = rec["vis"]
        secs += len(v) / FPS
        cov.append(sum(v) / max(1, len(v)))
        flick += sum(1 for a, b in zip(v, v[1:]) if a and not b)           # a box disappearing while the unit lives
        ids = [i for i in rec["ids"] if i is not None]
        switches += sum(1 for a, b in zip(ids, ids[1:]) if a != b)
        frags += len(set(ids))
        c = rec["cent"]
        for a, b, d in zip(c, c[1:], c[2:]):                               # jitter = 2nd difference of the error
            if a and b and d:
                jit.append(math.hypot(d[0] - 2 * b[0] + a[0], d[1] - 2 * b[1] + a[1]) * W_PX)
    n = len(per)
    return {"objects": n, "flicker_per_object_s": round(flick / max(1e-9, secs), 3), "disappearances": flick,
            "coverage": round(sum(cov) / max(1, n), 3),
            "id_switches": switches if any(rec["ids"] and rec["ids"][0] is not None for rec in per.values()) else None,
            "ids_per_object": round(frags / max(1, n), 2) if switches is not None else None,
            "false_boxes_per_frame": round(fp / len(shown), 3), "boxes_after_death": after_death,
            "jitter_px": round(sum(jit) / max(1, len(jit)), 2), "predicted_box_share": round(pred_boxes / max(1, boxes_total), 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--json")
    a = ap.parse_args()
    out = {}
    for mode in ("before", "after"):
        rows = [score(*run(s, mode)) for s in range(a.seeds)]
        out[mode] = {k: (round(sum(r[k] for r in rows) / len(rows), 3) if rows[0][k] is not None else None) for k in rows[0]}
    out["setup"] = {"video_fps": FPS, "inference_every_s": INFER_S, "inference_latency_s": LATENCY_S,
                    "display_delay_s": DISPLAY_DELAY_S, "seconds_per_seed": DURATION, "seeds": a.seeds,
                    "note": "seeded synthetic match with ground truth; overlay logic only, not detector accuracy"}
    print(json.dumps(out, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
