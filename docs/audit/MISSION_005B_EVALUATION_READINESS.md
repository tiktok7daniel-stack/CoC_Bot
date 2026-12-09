# MISSION 005B — Evaluation readiness

**Step 0:**
- Commit `898691c` (normal push `5a50963..898691c`) contains only the 3 Mission 004 reports. They were scanned for secrets and private info: none found.
- `docs/SYSTEM_AR.md` was excluded.
- That commit touches only `docs/`, so it triggers no workflow.

**State:**
- Branch `ccr-d344ab20-onpy71`, HEAD = remote = `898691c`, version 6.9.48.
- Mission 005B changes are local and not committed.

**Environment:** Linux, Python 3.13.18, onnxruntime 1.29.0 CPU only, no GPU.

## 1. Profiler methodology corrections (`scripts/profile_royale_offline_vision.py`)
Only the report changed. The measurement loop and the `Eyes` pipeline are unchanged, and no runtime code was touched.

| Requirement | Change |
|---|---|
| unsupported 4.5 ms target | **removed**; optional `--budget-ms` (no pass/fail unless given) |
| sample counts | `samples`, plus `n` in every percentile block |
| detector runs vs cadence skips | `detector_runs` / `detector_skips`; `big_ms_detector_runs_only` |
| percentiles by real source | `stages_ms_by_source` (small / large / fast / combined) |
| runtime identification | `runtimes.large` / `runtimes.units` = session `kind` + the provider list onnxruntime reports (CPU / CUDA / TensorRT / DirectML) |
| checksums | `models.{large,fast,units}.sha256` |
| input resolution | `input_resolutions` |
| warm-up | the first look per frame is now kept in `warmup` (it was discarded before), separate from the measurements |
| insufficient samples | `warnings`: p95 needs ≥ 20 samples, p99 needs ≥ 100, overall and per source |

New pure helpers `percentiles()` and `summarize()` (nearest rank, unchanged maths), plus `sha256()` and `session_info()`.

## 2. Before / after evidence (same frame, CPU, 10 passes)
- **Before (Mission 004, E2):**
  - `stages_ms.total_ms` p50 149.8 / p95 185.4 / p99 185.4;
  - `vision_target_met: false` against 4.5;
  - `big_ms` p95 131 mixed with skips;
  - no counts, no warnings.
- **After:** `python3 -B scripts/profile_royale_offline_vision.py <clash_20261118_230915.jpg> --passes 10 --out …` → exit 0. Report:
  - `input_resolutions {"1280x2275": 1}`;
  - runtimes large/units = `cpu` / `["CPUExecutionProvider"]`;
  - `samples 10`, `detector_runs 0`, `detector_skips 10`. **Corrected in §10:** the detector *did* execute (5 background runs); none was synchronous on a measured frame;
  - total p50 153.3 / p95 189.6 / p99 189.6;
  - 4 warnings (p95/p99 not meaningful at n = 10);
  - checksums large `b9c39616…` (the container copy, not the user's model), units `4cf42237…`, fast none;
  - no target field.
- **These are CPU numbers. They say nothing about the RTX 4060.**

Regression tests: new `tests/test_profile_summary.py`, 7 tests (no 4.5, counts, runs/skips, per-source, warnings, budget, percentiles, checksum) → OK.

| Suite (command, exit) | Result |
|---|---|
| `QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests` (0) | **Ran 122, OK** (115 + 7) |
| `scripts/test_royale_vision.py` (0) | 107 PASS / 0 FAIL |
| `scripts/test_royale_spells.py` (0) | 24 / 0 |
| minion_giant / replay_benchmark / deck_catalog (0 each) | 2 / 3 / 7 OK |
| engine; training / exit | BLOCKED (Windows engine); NOT RUN (training) |

## 3. Data leakage: findings and uncertainty
| # | Finding | Evidence | Status |
|---|---|---|---|
| L1 | Policy test split = random **moments** across all games (`rng(7).permutation(n)`, first `min(200k, n/20)` = test) | `build_royale_policy.py:179-181` | **CONFIRMED (code)**: the same games are in train and test |
| L2 | Board test split = random moments (`perm[:min(100k, n/20)]`) | `build_royale_board.py:121-122` | **CONFIRMED (code)** |
| L3 | Vision val = `crc32(name) % 100 < 12` (`trainer.py:294`), and KataCR real frames are saved as `kcr_{n}` (sequential index, `trainer.py:503`), **so the match folder `part2/<match>/…` plays no part in the split** | code | **CONFIRMED (code)**: frames of one match land in both train and val. How similar they are is **unmeasured**: temporal leakage is a strong hypothesis |
| L4 | Generated pictures draw backgrounds from `jpgs[n_real:] or jpgs` (`trainer.py:~511`), with `n_real = 8000` | code | **CONDITIONAL, likely active.** The function's own docstring says KataCR has "~7.4k real" images. If there are fewer than 8,000, the fallback uses all real frames, val included, as backgrounds for training pictures. Not verified against the actual archive |
| L5 | Generated / own / Roboflow images are forced to train | `trainer.py:292` | CONFIRMED good practice |
| L6 | SudhishNeel frames use the same name-hash split | `trainer.py` header + `_split` | HYPOTHESIS (stems not inspected) |

**No leakage percentage is claimed.** Measuring it needs the datasets: the list of KataCR `part2/<match>` paths, and IL_Replay game ids.

## 4. Proposed independent split specification
- **Vision.**
  - Group key = `source:match`: for KataCR the `part2/<match>` folder, for SudhishNeel the parquet part plus its row's replay/video id if present, for the user's frames the battle id (`<account>_<battle start time>`).
  - `split = val if sha256(group_key) mod 100 < 12 else train`. It is stable and decided **before** any image is written.
  - Synthetic backgrounds only from train groups, never from the fallback.
  - The test set for decisions is the **independent** set (§6), never part of any training.
- **Policies.** Group key = IL_Replay game id. Hold out ≥ 5% of games, a seeded game-id hash, before building moments. Report metrics per game phase.
- **Overlap audit** (to quantify L3/L4 before any retraining):
  - count val frames whose match also has train frames;
  - count val frames used as synthetic backgrounds;
  - perceptual-hash near duplicates between val and train (dHash distance ≤ 6).

## 5. Windows offline benchmark (user's RTX 4060)
Close Clash Farmer first, so no session is held. Run from the repo root in the app's venv (PowerShell).

```powershell
# W0 identity: hashes of the models actually on this PC (they are NOT the cloud copy)
Get-FileHash -Algorithm SHA256 "$env:USERPROFILE\.CoC_Bot\models\*.onnx", "assets\royale\models\*.onnx", "assets\royale\*.onnx"
# W1 providers really available to the app's onnxruntime
.venv\Scripts\python -c "import sys; sys.path.insert(0,'src'); import trt_engine; print('accelerated', trt_engine.activate()); import onnxruntime as o; print(o.__version__, o.get_available_providers())"
# W2 frame inventory (battle screenshots available for profiling)
Get-ChildItem "$env:USERPROFILE\.CoC_Bot" -Recurse -Include *.jpg,*.png | Measure-Object | Select Count
# W3 per-runtime model speed + one look (writes ~/.CoC_Bot/vision_bench.json)
.venv\Scripts\python scripts\bench_royale_vision.py --frame <a_battle_screenshot.jpg>
# W4 offline profile on >= 30 battle frames, >= 5 passes (>= 150 samples)
.venv\Scripts\python scripts\profile_royale_offline_vision.py <30+ battle jpgs> --passes 5 --out prof_rtx4060.json
# W5 GPU memory during W4 (in a second window)
nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total,utilization.gpu --format=csv -l 1
```

**Side effects** (inspected):
- `trt_engine.activate()` may swap in a staged GPU runtime folder, or clean a broken TensorRT copy (`trt_engine.py:94-112`).
- The first TensorRT use builds an engine cache under `~/.CoC_Bot`.
- `bench_royale_vision.py` writes `~/.CoC_Bot/vision_bench.json` and runs `scripts/test_royale_vision.py`.
- **No training, no downloads.** pip is not called by these scripts.

## 6. Annotation and class-mapping formats (for external or independent labels)
- **Labels:** YOLO txt per image, `class cx cy w h` normalised 0–1. This is what `trainer._write` produces and what the learning repo's `knowledge/battle_labels/<file>.txt` convention uses.
- **Class map:** index → name from the detector's names JSON (`cr_detector_v8.json`: 174 entries, e.g. `0 archer`, `1 archer-evolution`, `3 arrows`). External sets are mapped **by normalised name**, the same way `take_katacr` does it (`ids = {norm(v): k}`, `trainer.py`), and unmatched classes are dropped with a logged count. KataCR: 154 classes, labels in YOLO txt + Labelme json.
- **Consumers already present:**
  - Ultralytics `YOLO.val(data=<yaml>)` (used by `trainer.py:710/742`);
  - for ONNX-only models, ORT predict + COCO-style evaluation.

**Evaluation manifest** (`eval_manifest.jsonl`, one line per image):

```json
{"image": "indep/b001_0007.jpg", "image_sha256": "...", "label": "indep/b001_0007.txt", "label_sha256": "...",
 "origin": "user-battle|katacr|sudhishneel|other", "group": "user:clash_20261202_1830", "frame_index": 7,
 "class_map": "cr_detector_v8.json@sha256:...", "train_overlap": "none|same-group|near-duplicate|unknown",
 "license": "own|MIT(labels)+game-imagery|...", "split": "test"}
```

The manifest carries no new labels yet. Labelling waits for the external research.

## 7. Remaining blockers
- No labelled independent set, so no accuracy numbers (BLOCKED).
- The user's models exist only on the PC, so W0–W5 are needed.
- IL_Replay and KataCR archives are not available here (download not authorized), so L3/L4 can't be quantified.
- The Windows engine is needed for match benchmarks.
- `huggingface.co` and `ultralytics.com` are unreachable from this network.

## 8. Changed files and diff
| File | Change |
|---|---|
| `scripts/profile_royale_offline_vision.py` | +85 / −11 (report only) |
| `tests/test_profile_summary.py` | new, 7 tests |
| `docs/audit/MISSION_005B_EVALUATION_READINESS.md` | this report |

Full diff: `git diff scripts/profile_royale_offline_vision.py` + the new test file, both shown in the review handoff.

## 9. Readiness for external asset comparison
**Ready:**
- latency methodology (profiler) and Windows commands;
- class-mapping path (by name to the 174 names);
- annotation format and manifest;
- leakage-free split spec.

**Not ready:**
- an independent labelled test set;
- leakage quantification;
- policy held-out games;
- licence decisions (Mission 004 handoff §2).

An external detector can be compared fairly only after the independent set exists, and both models must be scored with the same `YOLO.val` / COCO code.


---
## 10. Final review round
### 10.1 Profiler correctness (changes on top of §1)
| Review point | Implementation | Evidence |
|---|---|---|
| zero executions → NOT MEASURED | `detector_status()`: `status` `MEASURED` / `NOT MEASURED`, latency `null` when 0 | test `test_detector_not_measured_without_executions` |
| executions from real evidence | the profiler wraps `strong_eyes.detect` (the only function that runs the large/fast model, called by both the sync path and the background thread `cr-strong-eyes-run`) and times each call. Profiler-local; the call and result are unchanged; restored afterwards | run below |
| async vs cadence skip vs unavailable | per-sample `detector_mode`: `sync` (`strong_eyes.same_moment()`: the result is for this frame), `async-or-skipped` (detector ready, result not for this frame: running in background or between cadence probes; the two cannot be told apart from outside without runtime changes), `unavailable` (no detector) | `detector_modes` counts; test |
| available vs session providers | `available_providers` (what onnxruntime offers) vs `runtimes.*.providers` (what each session was created with, `status SESSION / NO SESSION`); execution evidence = `detector.executions` | run below |
| per-source warnings | warnings per vision source and for detector executions | tests |
| model identities | sha256 + `PRESENT/MISSING` for large, **large_classes (names JSON)**, fast, fast_classes, units, side | run below |

**Run** (same frame, CPU, 10 passes; `python3 -B scripts/profile_royale_offline_vision.py <clash_20261118_230915.jpg> --passes 10 --out …`, exit 0):
- `available_providers ["AzureExecutionProvider","CPUExecutionProvider"]`; sessions large/units = `cpu`, `["CPUExecutionProvider"]`.
- **`detector`: MEASURED, executions 5**, latency p50 137.6 / p95 165.8 ms, with warnings for n < 20 / < 100.
- `detector_modes {"async-or-skipped": 10}` → `detector_runs 0`. On CPU the detector is slower than the sync budget (`SYNC_MS = 28`, `strong_eyes.py:220`), so it runs in the background and its results never belong to the measured frame.
- Identities: large `b9c39616c68c` (container copy), large_classes `8d3f3d4d25d3`, units `4cf422370650`, side `686bc75eae2d`; fast and fast_classes MISSING.
- **CPU only: no GPU claim.**

### 10.2 Fair external model comparison (extends §6)
Every comparison reports, on the **same images, labels and preprocessing** (the same input size and letterbox per model's own spec, the same conf/IoU thresholds, the same evaluator):
1. **Required classes** = the bot's 174 (`cr_detector_v8.json`); the version is pinned by `class_map` sha256.
2. **Shared-class accuracy:** mAP50, mAP50-95 and per-class P/R/AP over classes both models output.
3. **Full required-class coverage:** mAP over **all** required classes, where a class a model cannot output scores **AP = 0** (not removed).
4. **Unsupported classes:** the list per model (required but not output), with its count and share of labelled instances.
5. **Unmapped labels:** external-dataset labels with no bot class, counted and listed and **never silently dropped**; they are reported, then excluded from both models equally.
6. **Limitations:** test-set size per class, classes with < 20 instances flagged, and overlap status (§10.3).

Headline = full-coverage metric. Shared-class metric is secondary. A candidate cannot "win" by supporting fewer classes.

### 10.3 Dataset independence
- A new game-/video-disjoint split (§4) fixes **future** evaluations. It does **not** make the **existing** weights independently evaluated: they were trained, tuned (early stopping, `patience 12`) and selected (best checkpoint, model soup) on the current val split. That split is therefore part of model selection.
- An independent set must contain data **not used to train, tune or select** the evaluated model. For the current detector, that means frames from sources it never saw (the user's own new battles) or external sets proven absent from its training data.
- `train_overlap` in the manifest: `none` **only with proof**; otherwise `unknown`. For KataCR/SudhishNeel-derived images and our detector it is `same-source` (they were in training). For external candidates trained on KataCR, it is `unknown` until their training lists are checked.

### 10.4 Windows commands (executable, grouped by effect)
Run in PowerShell from the repo folder (`cd <CoC_Bot folder>`), with Clash Farmer closed. **Not executed by me; run only with explicit authorization.**

**A. Read-only: model inventory**
```powershell
Get-FileHash -Algorithm SHA256 -Path "$env:USERPROFILE\.CoC_Bot\models\*.onnx","$env:USERPROFILE\.CoC_Bot\models\*.json",".\assets\royale\models\*.onnx",".\assets\royale\*.onnx" | Format-Table -AutoSize
Get-ChildItem "$env:USERPROFILE\.CoC_Bot\models" | Select-Object Name, Length, LastWriteTime
```
**B. Read-only: frame inventory**
```powershell
$frames = Get-ChildItem "$env:USERPROFILE\.CoC_Bot" -Recurse -Include *.jpg,*.png -ErrorAction SilentlyContinue | Where-Object { $_.Length -gt 50KB }
$frames | Group-Object DirectoryName | Select-Object Count, Name | Sort-Object Count -Descending
$frames.Count
```
**C. Read-only: GPU state**
```powershell
nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total --format=csv
```
**D. Runtime activation / cache-building (may modify the GPU runtime folder and TensorRT cache under `%USERPROFILE%\.CoC_Bot`)**
- `trt_engine.activate()` can swap in a staged runtime or delete a broken TensorRT copy.
- The first TensorRT session builds an engine cache.
- `bench_royale_vision.py` writes `vision_bench.json`.
- No training, no downloads, no pip in these scripts.
```powershell
.\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'src'); import trt_engine; print('accelerated', trt_engine.activate()); import onnxruntime as o; print(o.__version__, o.get_available_providers())"
$one = ($frames | Select-Object -First 1).FullName
.\.venv\Scripts\python.exe scripts\bench_royale_vision.py --frame "$one"
$list = ($frames | Select-Object -First 30).FullName
Start-Job { nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv -l 1 > "$env:TEMP\gpu_mem.csv" } | Out-Null
.\.venv\Scripts\python.exe scripts\profile_royale_offline_vision.py @list --passes 5 --out "$env:TEMP\prof_rtx4060.json"
Get-Job | Stop-Job; Get-Content "$env:TEMP\prof_rtx4060.json" -TotalCount 60
```
If `$frames` holds non-battle screenshots, filter by folder first (from output B). Battle frames are required for meaningful detector numbers.

### 10.5 Final validation
| Command | Exit | Result |
|---|---|---|
| `QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests` | 0 | **Ran 125, OK** (115 + 10 profiler tests) |
| `scripts/test_royale_vision.py` | 0 | 107 PASS / 0 FAIL |
| `scripts/test_royale_spells.py` | 0 | 24 / 0 |
| minion_giant / replay_benchmark / deck_catalog | 0 | 2 / 3 / 7 OK |
| engine; training / exit | — | BLOCKED (Windows engine); NOT RUN (training) |

CI protections: the workflow is untouched (`git diff --stat` shows no `.github` change). Mission 002/003 gates are unchanged.

**Changed files:**
- `scripts/profile_royale_offline_vision.py` (profiler report and observation only);
- `tests/test_profile_summary.py` (new, 10 tests);
- this report.

**Isolated validation procedure (proposed; not done):**
- push the 2 code files to `ci-validate/mission-005b` from `898691c`;
- the existing `unit-tests` job runs `tests/` (incl. the new tests); `commit` is skipped (not the production branch);
- the profiler itself needs frames and models, so it is not run in CI; it is validated locally and by the user's run D.

**Remaining limitations:**
- `async-or-skipped` cannot separate a running background job from a cadence pause without runtime instrumentation (not allowed);
- the per-execution latency of background runs includes contention with the main loop;
- no labelled independent set; no GPU numbers.

---
## 11. Final corrections (supersede §10.1 and §10.4 where they differ)

### 11.1 Measurement boundaries and execution evidence
- **`DetectorProbe`** is profiler-local and wraps `strong_eyes.detect` inside `try/finally` (restored even on error). It is thread-safe (`threading.Condition`).
  - The phase (`warmup` / `measure`) is captured at **call start**, so a warm-up call that finishes during measurement stays warm-up.
  - **Statuses:**
    - `successful_calls`: returned normally; only these give latency;
    - `failed_calls`: raised; the exception still propagates unchanged;
    - `incomplete_calls`: still running when reported.
  - **Completion:**
    - a bounded, observable wait `wait_idle(--drain-s, default 10 s)` replaces the fixed 0.5 s sleep;
    - calls still running afterwards are reported as incomplete, with a warning, never dropped.
  - Limitation: a detector that internally swallows an error and returns `[]` looks like a success (runtime code not changed).
- **Metric names:**
  - `detector_calls.{warmup_calls, measured_calls, successful_calls, failed_calls, incomplete_calls, incomplete_warmup_calls, latency_ms_successful, status}`. `status` = `NOT MEASURED` when there are no successful measured calls.
  - Per-look: `sync_result_samples` (the result belongs to that frame: **not** an execution count), `async_or_skipped_samples`, `unavailable_detector_samples`, `big_ms_sync_result_samples`.
- **Providers:**
  - `configured_providers` = what each session was created with (onnxruntime may still place single operators on a fallback provider);
  - `available_providers` = what the onnxruntime build offers;
  - execution evidence = `detector_calls` only (large/fast detector).
- **Budget:** `budget_verdict` = `INSUFFICIENT SAMPLES` (and `budget_met: null`) when `total_ms` has fewer than 20 samples. Otherwise `PASS` / `FAIL`.

**Run** (same frame, CPU, 10 passes, `--budget-ms 200`, exit 0):
- `detector_calls`: MEASURED; warm-up 1, measured 5, successful 5, failed 0, incomplete 0; latency p50 157.2 / p95 173.2 ms, with n < 20/100 warnings.
- `sync_result_samples 0`, `async_or_skipped_samples 10`, `unavailable 0`.
- `budget_verdict: INSUFFICIENT SAMPLES`.
- CPU only.

### 11.2 Fair evaluation: classes absent from ground truth
Adds to §10.2: a required class with **no instances** in the evaluation set cannot get a measured AP.
- Report it as **NOT EVALUATED**: neither 0 nor 1, and excluded from both models' averages.
- Coverage (does the model output the class?) stays a separate column from accuracy.
- Per-class instance counts are always shown, and classes with < 20 instances are flagged.
- Unsupported classes (present in ground truth, not output by the model) score AP = 0 in the full-coverage metric.

### 11.3 Windows instructions (replace §10.4 part D)
Frame selection must be manual and verified. List candidates with B, open them, and copy **only real in-battle frames** (arena visible, both sides' towers, timer) into a new folder. Menus, loading screens and CoC screenshots are excluded.

```powershell
# create the folder for the frames you checked by eye (nothing is copied automatically)
New-Item -ItemType Directory -Force "$env:USERPROFILE\cr_eval_frames" | Out-Null
# after copying your verified battle frames there:
$list = (Get-ChildItem "$env:USERPROFILE\cr_eval_frames" -Include *.jpg,*.png -Recurse).FullName
"$($list.Count) verified battle frames"   # need >= 30 for meaningful p95 with 5 passes
```

**D: runtime activation and cache building.**
- `trt_engine.activate()` may swap in a staged GPU runtime folder or delete a broken TensorRT copy under `%USERPROFILE%\.CoC_Bot`.
- The first TensorRT session writes an engine cache there.
- `bench_royale_vision.py` writes `vision_bench.json`.
- No training, downloads or pip.

```powershell
.\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'src'); import trt_engine; print('accelerated', trt_engine.activate()); import onnxruntime as o; print(o.__version__, o.get_available_providers())"
.\.venv\Scripts\python.exe scripts\bench_royale_vision.py --frame "$($list[0])"
$gpuJob = Start-Job -ScriptBlock { nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv -l 1 > "$env:TEMP\gpu_mem.csv" }
.\.venv\Scripts\python.exe scripts\profile_royale_offline_vision.py @list --passes 5 --out "$env:TEMP\prof_rtx4060.json"
Stop-Job -Job $gpuJob; Remove-Job -Job $gpuJob      # only the monitoring job started above
Get-Content "$env:TEMP\prof_rtx4060.json" -TotalCount 80
```

None of this is executed on the user's PC without explicit authorization.

### 11.4 Regression results (local, Linux Python 3.13, CPU)
| Command | Exit | Result |
|---|---|---|
| `python3 -B -m unittest tests.test_profile_summary -v` | 0 | 14 OK |
| `QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests` | 0 | **Ran 129, OK, 0 skipped** |
| `scripts/test_royale_vision.py` / `test_royale_spells.py` | 0 / 0 | 107/0, 24/0 |
| minion_giant / replay_benchmark / deck_catalog | 0 | 2 / 3 / 7 OK |

New tests:
- a warm-up call finishing after measurement starts;
- failed calls;
- zero measured calls → NOT MEASURED;
- an incomplete background call (reported, then counted once it finishes);
- a budget with too few samples → INSUFFICIENT SAMPLES;
- sync samples ≠ executions.

Existing assertions kept; one test was renamed for the field rename only.

### 11.5 Isolated remote validation
- **Production verified before push:** `ccr-d344ab20-onpy71` = `898691cd85cdae25fa28dc0f42c4865959164b36`.
- **Branch:** https://github.com/tiktok7daniel-stack/CoC_Bot/tree/ci-validate/mission-005b
- **Commit:** `472435b5620e8421c03454adf51c9a060fbaff43`. It contains only `scripts/profile_royale_offline_vision.py` and `tests/test_profile_summary.py` (+364 / −31).
- **Publication safety:**
  - the workflows are unchanged;
  - `commit.if` requires `refs/heads/ccr-d344ab20-onpy71`;
  - `build_launcher` triggers on production pushes only, `build_release` on `v*` tags, `deploy_webapp` on `main` / manual runs.
- **Run:** https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46426807517, conclusion success.

| Job | Result |
|---|---|
| build 3.10 / 3.11 / 3.12 / 3.13 | success |
| checks | success |
| training-smoke | success |
| unit-tests | success: replay 3, minion 2, deck_catalog 7, `tests/` **Ran 129, OK, 0 skipped** (14 profiler tests included) |
| commit | **skipped** |

- **After the run:** production is still `898691c`, and no binaries were published.

### 11.6 Final diff
Changed files (local and validation branch):
- `scripts/profile_royale_offline_vision.py`
- `tests/test_profile_summary.py`

The full diff is in the review handoff (`git diff 898691c 472435b`).

### 11.7 Remaining limitations
- "async-or-skipped" cannot be split further without runtime instrumentation.
- Swallowed detector errors are indistinguishable from empty results.
- Background latency includes contention with the main loop.
- No labelled independent set and no GPU numbers.
- Licences are pending (Mission 004).

### 11.8 What `detector_calls` measures
- `detector_calls` times calls of the Python function `strong_eyes.detect` (wall-clock, including pre/post-processing and any thread contention).
- It is **not** verified GPU inference execution. Whether a call ran on TensorRT/CUDA/DirectML is only indicated by the session's `configured_providers`. Operator-level placement is not observed.
- All numbers in this report are CPU-only measurements from a Linux container.

---
## 12. Production integration and recovery

**Original integration failure:**
- The first attempt ran stash → fast-forward → docs commit → push in one shell line. Some steps were joined with `;` instead of `&&`.
- `git stash push` did not cover `tests/test_profile_summary.py`, an intent-to-add entry. The fast-forward to `472435b` then failed with `Entry 'tests/test_profile_summary.py' not uptodate. Cannot merge`.
- The following documentation commit and push still ran. Production moved `898691c → c749fe6` with **only** this report, no code.
- That push touched only `docs/`, so no workflow ran. It was a normal non-force push; nothing was published or overwritten.
- **Root cause:** an unconditional command chain plus a stash that did not include intent-to-add files.
- I stopped and reported. Option A (a normal merge) was approved.

**Recovery:**
- Done in a separate clean worktree at the verified remote HEAD, one verified step at a time, with no stash, reset or clean.
- Verified before merging: production `c749fe661734d5c0c8e1e2f23c2b85dc48afff34` (report only); validated `472435b5620e8421c03454adf51c9a060fbaff43` (the 2 code files only); common ancestor `898691cd85cdae25fa28dc0f42c4865959164b36`.
- Merge commit **`94e6504b65f36334ff1899e2f7e916370b60e367`**:
  - parents `c749fe6` + `472435b`, so the exact validated SHA is in history;
  - both code files byte-identical to `472435b`;
  - `docs/` identical to `c749fe6`;
  - changed vs production: only the 2 code files;
  - `docs/SYSTEM_AR.md` not present.
- Remote rechecked right before the push (`c749fe6`). Normal push `c749fe6..94e6504`.

**Production CI:** https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46438103996 (push on `94e6504`, conclusion success)

| Job | Result |
|---|---|
| build 3.10 / 3.11 / 3.12 / 3.13 | success |
| checks | success |
| training-smoke | success |
| unit-tests | success: replay 3, minion 2, deck_catalog 7, `tests/` **Ran 129, OK, 0 skipped**, 14 profiler tests included |
| commit (publication) | **success: published** |

**Publication:**
- Bot commit `fdf0c7b`, parent `94e6504` (the validated merge revision).
- It changes only `assets/royale/engine/clash_royale_env.cp310–cp313-win_amd64.pyd`.
- Log `94e6504..fdf0c7b HEAD -> ccr-d344ab20-onpy71`: a fast-forward, no force, no rebase.

**Final production HEAD** (before this closure commit): `fdf0c7b` → `94e6504` → (`c749fe6`, `472435b`) → `898691c`.

**Frozen limitations (evaluation infrastructure):**
- async vs cadence-skip are not separable;
- internally swallowed detector errors look like success;
- background latency includes contention;
- configured providers ≠ verified operator execution;
- limited sample counts.

**Rollback:** `git revert fdf0c7b` and `git revert -m 1 94e6504` (normal reverts, no history rewrite).
