# MISSION 009 — Pretrained candidate selection (cloud container)

**Environment:** Linux, Python 3.13.18, onnxruntime 1.29 CPU, no GPU. Production `1ab6b84` is unchanged; I worked in a clean worktree.
**Safety rule applied:** no pickled artifact (`.pt`) was loaded. ONNX was the only executed model format. No training. Downloads were limited to metadata and README text.

## 1. Candidate register (verified this mission)
| Candidate | Artifact (verified) | Size / checksum | Licence | Documented interface | Author-reported result (own data, own method) | Safe local evaluation |
|---|---|---|---|---|---|---|
| **SudhishNeel v8** | HF `SudhishNeel/clash-royale-detector/v8/best.pt` | 6,965,162 B, sha256 `af0046fc…91cfa` (HF LFS) = our base | `other`, **no terms** | YOLOv8n, arena crop 568×896, imgsz 800, `classes.txt` order | "phone-frame mAP50" 0.839 | **RUN** via our existing ONNX export (sha `b9c39616…`): §2 |
| SudhishNeel v9 | `v9/best.pt` | 6,972,266 B, sha256 `279dc72f…8d49138` | `other` | YOLOv8n, 187 classes | 0.825 | **BLOCKED**: pickle only; licence unknown |
| SudhishNeel v10 | `v10/best.pt` | 22,661,610 B, sha256 `d0e19e80…b3ae2` | `other` | YOLOv8s, 187 classes | 0.792; at conf 0.25: 92% recall; errors 43% missed / 48% FP / 9% wrong class | **BLOCKED**: same |
| SudhishNeel DINOv2 crop classifier | `crop_classifier/model.pt` + `classes.json` + `predict.py` | 88,542,374 B, sha256 `0a3b5189…3ade` | `other` | DINOv2 ViT-S/14, 112×112 crop → 170 cards + `drop` | 75.2% on held-out whole videos (93.5% at conf ≥ 0.7), first version | **BLOCKED**: pickle + licence |
| **RF-DETR Nano "Omo"** (`omo-8vsfr/clash-royale-qv2ap-q6gag`) | **not verifiable**: Universe search does not index it, web page 403, API 401 (key needed) | — | unknown | — | — | **BLOCKED** |
| ↳ parent dataset `clash-royale-shhjz/clash-royale-qv2ap` | Universe metadata | 3,624 images, 134 classes | **CC BY 4.0** | — | no trained model | dataset only |
| Other Universe RF-DETR/YOLO models (found) | `inkgamesarrow/clash-royale-ddiwe` RF-DETR-M (314 classes): v25 mAP 0.822, v31 0.714 · `clash-royale-data-collection/clash-royale-bhjq1` YOLOv11n (124 classes) 0.923 · `angelfire/clash-royale-cylln` YOLOv8s (148 classes) 0.842 | hosted on Roboflow; weights need an account/key | datasets **CC BY 4.0** (weights: Roboflow terms) | Roboflow inference API | Roboflow-reported mAP on each project's own split | **NOT RUN**: hosted inference would send frames off-machine (needs approval) |
| KataCR | Google Drive (README) | not fetched | MIT (code) | YOLOv8 class-sliced, 154 classes | — | **BLOCKED**: Drive + pickled JAX/PyTorch |
| FirstLight CR / Zero | in-repo `.pt` checkpoints | not fetched | Apache-2.0 | own engine, needs an APK-built runtime | Zero "v1450 to use", 1.17 M params | **BLOCKED**: pickles; engine/APK conflicts with the no-client-modification rule |

**Published results are not comparable to each other.** Each uses its own dataset, class set, split and metric (mAP50 vs mAP50-95, "phone-frame" vs Roboflow test split).

## 2. Safe offline evaluation executed
| Exp | Command | Input | Exit | Result | Status |
|---|---|---|---|---|---|
| X1 | existing `strong_eyes.detect` (ONNX `b9c39616…`, conf 0.45, CPU), 5 runs | real frame `clash_20261118_230915.jpg` (sha `35ea99da…`, 1280×2275) | 0 | **4 detections: 3 `queen-tower`, 1 `king-tower` (0.95–0.98); 0 units.** Latency 395 ms (first) then 106–129 ms | PASS (functional) |
| X2 | existing `Eyes.look` small path (units model `4cf42237…`) | same frame | 0 | enemies: goblin (7,24), goblin (5,24), archer (5,26); allies: none | PASS (functional) |
| X3 | accuracy (mAP, P/R) for any candidate | — | — | no independent labelled set here | **BLOCKED** |

**Observation (one frame, no ground truth: qualitative only):**
- The repo's own vision test treats this frame as showing 4 unhurt enemy units (`test_royale_vision.py:347-349`). The units model reports 3; v8 at the app threshold reports none.
- **Hypothesis, not tested:** a preprocessing mismatch. SudhishNeel trains on the **568×896 arena crop**, and this frame is 1280×2275. Whether `strong_eyes` reproduces that crop needs checking before any conclusion.
- It is not evidence that v8 is worse.

## 3. Blockers
1. **Licence:** every SudhishNeel artifact is `license: other` without terms. This also covers our production base (Mission 008 §6).
2. **Serialization:**
   - SudhishNeel, KataCR and FirstLight publish only pickled `.pt`. Loading them executes code. That is not allowed here without a sandbox decision, and converting them to ONNX requires the same unpickling.
   - A safe path: ask the author for ONNX/safetensors, or load with `torch.load(weights_only=True)`, which fails for full Ultralytics checkpoints.
3. **Roboflow:** the Omo model is not indexed and the API needs a key. Hosted inference sends data off-machine.
4. **Labels:** no independent labelled frames. SudhishNeel `video_labels` exist upstream (labels only) but need a download and licence clearance.
5. **Hardware:** none for these CPU experiments. The RTX 4060 is needed only for GPU latency.

## 4. Recommended research candidate
**Primary: SudhishNeel v9 (YOLOv8n, 187 classes).**
- It is the direct successor of our current base: same lineage, label scheme and input crop.
- It has the highest author-reported score among the newer releases (0.825; v8 0.839 is the base we already use).
- The crop classifier is a strong second-stage option, with a held-out-video result reported by the author.
- **Gate before any evaluation:** (a) licence permission (draft request in Mission 008 §6), and (b) an ONNX/safetensors export from the author, or an approved sandbox for unpickling.

**Secondary: Roboflow-hosted `inkgamesarrow/clash-royale-ddiwe` RF-DETR-M** (314 classes, CC BY 4.0 data).
- It needs the user's Roboflow key and approval to send research frames to hosted inference.

**Not recommended now:** v10 (author-reported lower than v8/v9), FirstLight (engine/APK issue), KataCR (Drive pickles, older class set).

**Smallest next experiment that needs no new permissions:** check whether `strong_eyes` feeds the model the 568×896 arena crop the author trained on. This is a code read plus one ONNX run on a correctly cropped frame. A wrong crop would explain X1 and would bias every v8/v9 comparison.
