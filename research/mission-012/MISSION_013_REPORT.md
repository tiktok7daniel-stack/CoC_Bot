# MISSION 013 — Execution report

Branch `research/mission-012`, base `7e7bc64`. **Production `ccr-d344ab20-onpy71` = `d758bd4`, unchanged.**

**Environment:**
- Linux cloud container, Python 3.13.18, onnxruntime 1.29.0;
- providers `[AzureExecutionProvider, CPUExecutionProvider]`; no GPU.

**Command:** `python3 -B research/mission-012/scripts/mission013.py <repo> research/mission-012/results/mission013_results.json` → exit 0.

## 1. Tasks
| # | Task | Status | Detail |
|---|---|---|---|
| T1 | Download Yogurt v2 (Drive id `1_01HDf0bYaTzQ5Lk4lJ6jbajvyhYlIev`) | **BLOCKED** | public download endpoint returned the HTML page **"Google Drive: Sign-in"** (920,866 B), not a file. The file is not shared "Anyone with the link". Not bypassed |
| T2 | Download the secondary dataset (`164k-2ZuNemOV_UyRdqZ8-BzF9KvyZLjS`) | **BLOCKED** | same sign-in page |
| T3 | Verify ChatGPT's Yogurt numbers (1,289 / 1,137 / 152 / 799 / 230 / 108 / 4,311 annotations / 107 classes / CC BY 4.0) | **NOT RUN** | depends on T1. They remain *ChatGPT-reported* in `manifests/dataset_provenance.json` |
| T4 | Model inventory: identity, interface, providers, CPU latency, memory | **PASS** (functional) | §2 |
| T5 | Simulator: time-step sweep and cross-process reproducibility | **PASS** (measured) | §3 |
| T6 | Accuracy (mAP / P / R) of any detector | **NOT RUN** | no evaluation data available (T1). No accuracy is claimed |

## 2. Models (CPU, random-but-valid input, 30 timed runs after 1 warm-up)
| Model | SHA-256 (first 16) | Bytes | Licence / provenance | Configured provider | Load ms | Latency p50 / p95 / p99 ms | Status |
|---|---|---|---|---|---|---|---|
| `units_M_480x352.onnx` | `4cf422370650b1d1` | 30,896,276 | BuildABot code MIT; ONNX metadata **AGPL-3.0** (Ultralytics YOLOv10m) | CPU | 313.9 | 73.0 / 92.3 / 98.5 | FUNCTIONAL |
| `side.onnx` | `686bc75eae2ddc87` | 68,762 | BuildABot (MIT) | CPU | 8.7 | 0.03 / 0.07 / 0.15 | FUNCTIONAL |
| `policy.onnx` | `cbf341f4a1f283f2` | 4,113,511 | project; IL_Replay-derived | CPU | 15.9 | 0.07 / 0.11 / 0.15 | FUNCTIONAL |
| `board.onnx` | `3013feb8f5c2b5ff` | 1,269,561 | project; IL_Replay-derived | CPU | 29.0 | 0.43 / 0.53 / 0.56 | FUNCTIONAL |
| `cr_detector_v8.onnx` — **cloud copy of SudhishNeel v8, not the user's fine-tuned detector** | `b9c39616c68c0908` | 13,765,903 | SudhishNeel `license: other`, AGPL stamp | CPU | 44.4 | 71.7 / 87.0 / 92.9 | FUNCTIONAL |

The identities match `manifests/model_inventory.json` exactly (no change).

**Limits:**
- "FUNCTIONAL" means the model loads and outputs finite tensors of the documented shape. **It says nothing about accuracy or decision quality.**
- Memory: `ru_maxrss` is a process high-water mark. The 228.7 MB growth is attributable to the first model (units). Later models show 0 only because the peak was already higher, so per-model memory is **not** isolated.
- Latency is detector-only on random input, CPU. It is not the full vision pipeline (see the Mission 006 profiler) and not a GPU number.

## 3. Python simulator (`royale.sim`)
Fixed scenario: their Hog Rider (3,20) and Giant (14,22) vs our Cannon (8,8) and Musketeer (13,6), run to 12 s.

| dt | Giant HP | Diff vs dt 0.025 | Giant x, y | State hash |
|---|---|---|---|---|
| **0.4 (default of `run_to`)** | 1210 | **+16.4%** | 13.435, 15.219 | `e9ca0801…` |
| 0.2 | 1125 | +8.2% | 13.519, 15.098 | `57ca854e…` |
| 0.1 | 1125 | +8.2% | 13.495, 15.018 | `ab303152…` |
| 0.05 | 1040 | 0 | 13.481, 14.973 | `6c7fa493…` |
| 0.025 | 1040 | — | 13.499, 14.963 | `2b95e269…` |

- **Reproducibility:** three separate processes at the default dt gave the identical state hash `e9ca080148978166`, equal to the in-process run. The simulator is deterministic across processes.
- **Time-step dependence (finding):**
  - HP changes in whole 85-point steps, i.e. **attacks are lost at coarse steps**.
  - The default `dt=0.4` under-counts damage in this scenario by one to two hits.
  - It converges at dt ≤ 0.05 here.
  - Towers were untouched at every dt (no tower-level outcome changed).
- **Limits:**
  - one scenario only;
  - convergence is shown for this case, not in general;
  - fidelity to the real game is still **not measured**.

## 4. Remaining blockers
1. **Dataset access:** both Drive files need sign-in. Any one of these unblocks it:
   - set sharing to "Anyone with the link → Viewer";
   - upload the zips to this session;
   - attach them to a GitHub release of a private repo, after confirming the CC BY 4.0 licence and its attribution.
2. **Overlap:** Yogurt v2's overlap with our training data and with SudhishNeel's is **unknown**. The name is absent from our PC training sources (Mission 008), and that alone does not prove independence.
3. **Hardware:** the user's fine-tuned detector and GPU measurements need the Windows PC.

## 5. Recommended next engineering decision
1. **Unblock T1** (sharing setting), then run the planned evaluation on the Yogurt **test split**:
   - archive checksums;
   - image and annotation counts vs the ChatGPT numbers;
   - class mapping to the 174 names (unsupported and unmapped classes listed, absent classes = NOT EVALUATED);
   - mAP50 / mAP50-95 / per-class P/R for the v8 ONNX and the units model, using identical preprocessing.
2. **Simulator:** before trusting `royale.sim` placement scores, evaluate in a separate research change whether the brain's simulator calls use the coarse default dt. Measure the decision changes on fixed fixtures; do not change production yet.

---
## 6. Update: datasets unblocked (sharing fixed) — measured results
**Archives (downloaded through the public Drive endpoint after sharing was enabled):**

| Archive | SHA-256 | Bytes | CRC check | Licence (from the archive README) |
|---|---|---|---|---|
| Yogurt v2 = `yogurt-yulfi/clash-royale-troop-detection-gafzy` v2 | `94adaf37…c238e` | 250,823,973 | 152 corrupt entries | CC BY 4.0 |
| qv2ap v3 = `clash-royale-shhjz/clash-royale-qv2ap` v3 | `6c09607f…5653a` | 236,950,621 | 374 corrupt entries | CC BY 4.0 |

**Yogurt: ChatGPT's numbers independently verified, all exact:**
- 1,289 listed images; 1,137 readable (train 799 / valid 230 / test 108); 152 corrupt.
- 4,311 annotations on readable images (3,010 / 873 / 428); 108 categories, i.e. 107 + the Roboflow super-category.
- Images are 2560×1440 / 1920×1080 landscape, with the portrait game inside black bars.
- 0 degenerate boxes; 7 images without boxes.
- **Quality:** the author writes "Annotations are not very accurate". Inspection shows **incomplete labels**: towers and many units are unlabelled. Plural classes (`barbarians`, `skeletons`, `minions`…) are **group boxes**.

**qv2ap v3: unusable.** Its 13 categories are the Roboflow README's text lines, not card names. Images are resized to 640×640, and the sample is horizontally mirrored. No train split.

**Evaluation (`scripts/mission013_yogurt_eval.py`, exit 0):**
- Model: v8 ONNX `b9c39616…` (cloud copy of SudhishNeel v8, **not** the user's model), through the app's own `strong_eyes.detect`.
- Data: Yogurt **test** split, 108 images, CPU.

| Metric | Value |
|---|---|
| shared classes (exact normalised name match) with ground truth | **44** |
| GT instances scored / not mappable | **222 / 206** (unmapped: abbreviations such as `mwitch`, `marcher`, group classes such as `barbarians`, `skeletons`, misspellings such as `muskeeter`) |
| **mAP50, shared classes (macro)** | **0.286** |
| recall at the app threshold 0.45 (micro) | **0.221** |
| best classes | rage AP 0.84, pekka 0.63, princess 0.57, baby-dragon 0.47 |
| classes at AP 0 | hunter, fisherman, lumberjack, among others |
| CPU latency per image | p50 109 ms / p95 152 ms |

Full per-class results: `results/mission013_yogurt_eval.json`.

**What this does and does not show:**
- **It is a measured accuracy on real third-party gameplay frames**, the first one in this project.
- It is **not** an independent generalisation estimate:
  - training overlap with SudhishNeel's YouTube-derived data is **UNKNOWN**;
  - labels are incomplete, so precision is a lower bound, and missing labels also make recall uncertain;
  - 206 of 428 GT boxes could not be scored (class naming / group boxes);
  - most classes have fewer than 10 instances, so per-class APs are very noisy.
- **Preprocessing:** after the black bars were removed, the app's own `detect()` **calibrated an arena box from the towers** of the first suitable image and reused it for same-size crops (its normal behaviour). It wrote `~/.CoC_Bot/models/cr_arena_box.json` in the container; I **removed** it afterwards (it did not exist before).
- It is not comparable to SudhishNeel's "phone-frame mAP50 0.839" (different data, classes and protocol), nor to the user's 0.918 (contaminated val, different model).

**Revised recommendation:**
1. Treat 0.286 / 0.221 as a **weak lower-bound baseline** for v8 on third-party frames.
2. The next useful evidence is the same script on the **user's fine-tuned model** (Windows), on the same 108 images, for a like-for-like comparison.
3. An alias table (reviewed by a person) for the 206 unmapped boxes would raise coverage. Group-box classes need box-merging rules or must stay excluded.
