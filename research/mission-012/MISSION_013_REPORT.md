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
