"""Mission 013: evaluate the v8 ONNX detector (existing strong_eyes.detect) on the Yogurt v2 test split.
Offline, CPU, ONNX only. Usage: python -B mission013_yogurt_eval.py <repo_root> <yogurt_dir> <out.json>

Method: black side bars removed (content box), the portrait frame goes through the app's own detect() (arena crop,
568x896, letterbox 800). Detections at conf >= 0.05 for AP; app threshold 0.45 for P/R. IoU 0.5, per class,
VOC all-point AP. Only classes whose Yogurt name equals a v8 name after normalisation are scored ("shared classes").
Yogurt classes that do not map are listed, never silently counted. Labels are known to be incomplete
(the dataset author: "Annotations are not very accurate"), so precision is a LOWER bound and FP counts are inflated."""
import hashlib, json, re, sys, tempfile, time, collections
from pathlib import Path
import numpy as np
from PIL import Image

ROOT, YD, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(ROOT / "src"))
from royale import strong_eyes as se

se.ensure()
# Mission 014: identity derived from the evaluated artifacts (was hard-coded); calibration isolated in a temp dir
MODEL_SHA = hashlib.sha256(Path(se.ONNX).read_bytes()).hexdigest()
NAMES_SHA = hashlib.sha256(Path(se.NAMES).read_bytes()).hexdigest()
DATA_SHA = hashlib.sha256((YD / "test/_annotations.coco.json").read_bytes()).hexdigest()
_calib_dir = tempfile.TemporaryDirectory(prefix="m013-calib-")
se.CALIB = Path(_calib_dir.name) / "arena.json"
names = set(json.loads(Path(se.NAMES).read_text()).values())
norm = lambda s: re.sub(r"[\s_]+", "-", s.strip().lower())
j = json.loads((YD / "test/_annotations.coco.json").read_text())
cats = {c["id"]: c["name"] for c in j["categories"]}
mapped = {cid: norm(n) for cid, n in cats.items() if norm(n) in names}
unmapped = sorted({n for cid, n in cats.items() if cid not in mapped})


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


gts, dets, times, n_img = collections.defaultdict(list), collections.defaultdict(list), [], 0
unmapped_gt = collections.Counter()
for im in j["images"]:
    p = YD / "test" / im["file_name"]
    if not p.exists(): continue
    arr = np.array(Image.open(p).convert("RGB"))
    cols = np.where(arr.max(axis=(0, 2)) > 20)[0]; rows = np.where(arr.max(axis=(1, 2)) > 20)[0]
    x0, x1, y0, y1 = cols[0], cols[-1] + 1, rows[0], rows[-1] + 1
    crop = np.ascontiguousarray(arr[y0:y1, x0:x1])
    t = time.perf_counter(); d = se.detect(crop, conf=0.05); times.append((time.perf_counter() - t) * 1000)
    n_img += 1
    for a in j["annotations"]:
        if a["image_id"] != im["id"]: continue
        if a["category_id"] not in mapped: unmapped_gt[cats[a["category_id"]]] += 1; continue
        x, y, w, h = a["bbox"]
        gts[mapped[a["category_id"]]].append((im["id"], [x, y, x + w, y + h]))
    for name, conf, a, b, c, e in d:
        dets[name].append((im["id"], conf, [a + x0, b + y0, c + x0, e + y0]))

per = {}
for cls, g in gts.items():
    ds = sorted(dets.get(cls, []), key=lambda r: -r[1])
    used, tp, fp = set(), [], []
    for img, conf, box in ds:
        best, bi = 0, None
        for k, (gi, gb) in enumerate(g):
            if gi == img and k not in used:
                v = iou(box, gb)
                if v > best: best, bi = v, k
        if best >= 0.5: used.add(bi); tp.append(1); fp.append(0)
        else: tp.append(0); fp.append(1)
    tpc, fpc = np.cumsum(tp), np.cumsum(fp)
    rec = tpc / max(1, len(g)) if len(ds) else np.array([0.0]); prec = tpc / np.maximum(1, tpc + fpc) if len(ds) else np.array([0.0])
    mrec = np.concatenate([[0], rec, [1]]); mpre = np.concatenate([[0], prec, [0]])
    for i in range(len(mpre) - 2, -1, -1): mpre[i] = max(mpre[i], mpre[i + 1])
    ap = float(np.sum((mrec[1:] - mrec[:-1]) * mpre[1:]))
    hi = [k for k, r in enumerate(ds) if r[1] >= 0.45]
    tp45 = int(sum(tp[k] for k in hi)); fp45 = len(hi) - tp45
    per[cls] = {"gt": len(g), "ap50": round(ap, 4), "recall@0.45": round(tp45 / len(g), 4),
                "precision@0.45_lower_bound": None if not hi else round(tp45 / len(hi), 4), "dets@0.45": len(hi)}

scored = {k: v for k, v in per.items()}
tot_gt = sum(v["gt"] for v in scored.values())
res = {"model": {"path": str(se.ONNX), "sha256": MODEL_SHA, "class_map": str(se.NAMES), "class_map_sha256": NAMES_SHA,
                 "note": "identity read from the evaluated file at run time"},
       "annotations_sha256": DATA_SHA,
       "dataset": "Yogurt v2 test split (yogurt-yulfi/clash-royale-troop-detection-gafzy, CC BY 4.0)",
       "images_evaluated": n_img, "shared_classes_with_gt": len(scored), "gt_instances_scored": tot_gt,
       "gt_instances_unmapped": sum(unmapped_gt.values()), "unmapped_gt_by_class": dict(unmapped_gt.most_common()),
       "mAP50_shared_classes_macro": round(float(np.mean([v["ap50"] for v in scored.values()])), 4) if scored else None,
       "recall@0.45_micro": round(sum(v["recall@0.45"] * v["gt"] for v in scored.values()) / max(1, tot_gt), 4),
       "per_class": dict(sorted(scored.items(), key=lambda kv: -kv[1]["gt"])),
       "latency_ms_cpu_per_image": {"p50": round(float(np.percentile(times, 50)), 1), "p95": round(float(np.percentile(times, 95)), 1), "n": len(times)},
       "yogurt_classes_unmapped": unmapped,
       "limitations": ["labels incomplete (author): precision is a lower bound", "group-box classes (plural names) not scored",
                       "training overlap with SudhishNeel/YouTube data UNKNOWN: not an independent generalisation result",
                       "landscape screenshots with black bars; content box crop + app's tile-grid arena fallback",
                       "only 108 images; many classes have < 5 instances", "CPU only"]}
OUT.write_text(json.dumps(res, indent=2), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k not in ("per_class", "unmapped_gt_by_class", "yogurt_classes_unmapped")}, indent=1))
