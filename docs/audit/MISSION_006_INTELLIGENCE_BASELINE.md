# MISSION 006 — Intelligence baseline (executed experiments)

**Base:**
- Production `1ab6b84d205cb1bde23a4ac47dae707b5996beb3` (verified remote), run in a **separate clean worktree**.
- The main checkout and `docs/SYSTEM_AR.md` were left untouched.

**Environment:**
- Linux container, Python 3.13.18, onnxruntime 1.29.0, numpy 2.5.3.
- `available_providers = [AzureExecutionProvider, CPUExecutionProvider]`: no GPU.

**Machine-readable results** (delivered with this report, not committed):
- `mission006_results.json`: decision models + simulator;
- `mission006_perception.json`: corrected profiler output;
- `mission006_experiments.py`: the experiment script (scratchpad; uses existing modules only).

Earlier audits are not repeated (inventory: Mission 004; methodology: Mission 005B).

## 1. Experiments

| ID | Command | Inputs (identity) | Exit | Result | Status |
|---|---|---|---|---|---|
| **E1 perception latency** | `python3 -B scripts/profile_royale_offline_vision.py <clash_20261118_230915.jpg> --passes 25 --out mission006_perception.json` | frame sha `35ea99da3d6a2636…`, 1280×2275. Models: large `b9c39616c68c0908` (**cloud copy, not the user's detector**), class map `8d3f3d4d25d39903`, units `4cf422370650b1d1`, side `686bc75eae2ddc87`; fast **MISSING** | 0 | 25 samples: total p50 196.6 / p95 224.8 / p99 315.3 ms. Detector function calls: 13 successful, 0 failed, 0 incomplete; p50 148.1 / p95 362.3 ms. `sync_result_samples 0`, `async_or_skipped 25`. Configured providers: CPU only | PASS (CPU only, 1 frame) |
| E1b perception accuracy | — | no independent labelled set | — | — | **BLOCKED** |
| **E2a policy.onnx functional** | `python3 -B mission006_experiments.py <worktree> …` | `assets/royale/policy.onnx` sha `cbf341f4a1f283f2…` | 0 | output shapes play [8], card [8,125], tile [8,576]; deterministic; all finite; batch-consistent (row alone = row in batch) | PASS |
| **E2b board.onnx functional** | same | `assets/royale/board.onnx` sha `3013feb8f5c2b5ff…` | 0 | same shapes; deterministic, finite, batch-consistent | PASS |
| **E2c policy.ask runtime wrapper** | same (plausible state: t = 60 s, elixir 7 vs 6, enemy Giant at (4,20), hand Hog/Musketeer/Log/Fireball) | policy.onnx | 0 | play p = 0.725; card distribution over playable sums to 1 (Musketeer 0.734, Hog 0.144, Log 0.076, Fireball 0.045) | PASS (validity only) |
| E2d reproduce published policy/board metrics | — | needs IL_Replay | — | published (`policy.json`/`board.json`): policy card top-1 0.541, top-3 0.916, tile top-1 0.210; board tile top-1 0.200. **Moment-level split → leakage** (Mission 004/005B) | **NOT RUN** (download not authorized) |
| **E3a Python sim determinism** | same | `royale.sim.Arena`: Hog + Giant vs Cannon + Musketeer, 12 s | 0 | two runs byte-identical (9 units); towers all 1.0 | PASS |
| **E3b sim: Hog damages tower** | same | lone Hog at (3,20), 10 s | 0 | our left princess −8.9%; others 0 | PASS (plausibility) |
| **E3c sim: building pull** | same | the same Hog with/without Cannon at (4,9) | 0 | with Cannon: no tower damage; without: left tower 0.911 | PASS (plausibility) |
| E3d existing sim/brain regressions | `scripts/test_royale_spells.py`, `test_royale_minion_giant.py`, `test_royale_replay_benchmark.py`, `test_royale_vision.py` | repo | 0 each | 24 PASS; 2 OK; 3 OK; 107 PASS | PASS |
| E3e native engine (`clash_royale_env`) | `python3 -B scripts/test_royale_engine.py` | Windows `.pyd` only | 1 | "no engine module for this Python version" | **BLOCKED** here |
| | | | | Production CI `checks` ran the real-engine tests on Windows: success, run 46438103996 on `94e6504` | supported by CI evidence |

**One test-harness bug was found and fixed:** my first E3b/E3c attempt treated `Arena.towers()` as a dict. It is a list of 6 hp fractions (`sim.py:258`). That was my script's error, not the simulator's.

## 2. What the evidence does and does not show
- **Functional ≠ quality.**
  - E2 shows the decision models load, produce well-formed, deterministic, batch-consistent outputs, and the runtime wrapper yields valid probabilities.
  - It shows **nothing** about imitation accuracy, generalisation or strategic strength.
  - The only accuracy numbers are the build scripts' own (leakage-prone) test split.
- **Two simulators exist; they must not be confused.**
  - `royale.sim` (Python) is self-described as "enough to compare placements, not a copy of the game" (`sim.py` header). Bridges at x 3.5/14.5, sight 5.5, princess range 7.5, DT 0.25. It is deterministic and passes plausibility checks. **Fidelity to the real game is unmeasured.**
  - The native `clash_royale_env` (vendored ClashRoyaleAi, MIT) is functionally tested in CI.
    - Author-reported (README, not reproduced here): 132 cards + 41 evolutions; 10 ticks/s; deploy time; King activation; elixir phases; movement "calibrated against recorded real matches"; 715 Catch2 cases, one expected-fail "known collision defect".
    - Author-reported unsupported: "Crown Tower damage reduction for spells". The author states the agent "doesn't beat competent human players".
- **Perception.**
  - Latency on CPU is measured. On CPU the large detector never returns a same-frame result (`SYNC_MS 28` vs ~148 ms per call), so every look relied on the small path.
  - **Accuracy is BLOCKED** (no independent labels).
  - The user's own detector/hand classifier were not available here.

## 3. External research register (author-reported unless stated)
| Candidate | Source | Licence | Artifacts | Interface | Claims | Open questions |
|---|---|---|---|---|---|---|
| RF-DETR | github.com/roboflow/rf-detr | Apache-2.0 (N/S/M/L, seg); **PML 1.0** for Atto/Femto/Pico/XL/2XL/NAS | pip `rfdetr`, COCO checkpoints | `predict()`; COCO 80 classes; fine-tunable | COCO AP50:95 M 54.7 / L 56.5 / N 48.4, at 4.4 / 6.8 / 2.3 ms T4 TRT FP16 (author) | **no Clash Royale RF-DETR model found** (GitHub search 0) |
| SudhishNeel v8/v9/v10, DINOv2 classifier | expected on HuggingFace | unknown | unknown | unknown | unknown | GitHub user 404, search 0; HF unreachable here → **unverified**. Our trainer already downloads "SudhishNeel real-arena frames" from HF (`trainer.py` header) |
| KataCR | github.com/wty-yy/KataCR | MIT | weights on Google Drive | YOLOv8 detectors by class slices, 154 classes | — (Mission 004) | weight licence ≈ code? images from YouTube |
| FirstLight CR | github.com/Jaasssoooonnnnn/FirstLight_CR | Apache-2.0 | checkpoints (General, IL, Hog 2.6), "Everlight" branch | own engine, needs APK-built engine | 122 cards, 252,238 replays (author) | engine from APK conflicts with our client rules → owner decision |
| FirstLight Zero | github.com/Jaasssoooonnnnn/FirstLight-Zero | Apache-2.0 | v50–v1500 `.pt`, "v1450 to use", 1.17 M params | own engine 15.535.13 | — | same engine question |
| IL_Replay | huggingface.co/datasets/VanguardX101/IL_Replay | **unverified** (HF unreachable) | 252 k replays | — | used by our policy/board builds | licence; game ids for game-level split |
| "Clasher" | not found | — | — | — | — | no repo by that name; nearest: vegetableleaf/ClashAI (no licence), Pbatch/ClashRoyaleBuildABot (MIT, our upstream). The py-clash-bot "undetectable automation" project is out of scope (game-protection concern) |
| ClashRoyaleAi | github.com/itzik123/ClashRoyaleAi | MIT | source; no trained weights listed | `clash_royale_env` (pybind11) — **already vendored** | 1-ply lookahead 0.625 → 0.944 win rate vs heuristic (160 paired matches, CI +0.24…+0.40); ~10 ms per match (author) | exact version/tag; nature of the collision defect |

Nothing was downloaded or executed from these sources.

## 4. Windows-only evaluations (reuse the Mission 005B §11.3 instructions)
- **Read-only (A/B/C):** model checksums and identity of the user's detector + hand classifier; frame inventory; GPU state.
- **Activation / cache (D, may modify the GPU runtime folder and TensorRT cache; needs explicit authorization):**
  - provider verification;
  - `bench_royale_vision.py`;
  - profiler on ≥ 30 verified battle frames;
  - `nvidia-smi` memory.
- **Native engine strength:** `scripts/benchmark_royale_matches.py` (side-swapped matches: search vs board policy vs rule brain).

## 5. Answers
1. **Actually evaluated:**
   - CPU latency of the perception pipeline (cloud detector copy);
   - functional validity of policy/board ONNX and the policy wrapper;
   - Python-sim determinism and plausibility;
   - the existing brain/spell/vision regressions;
   - the native engine's functional tests (CI).
2. **Work functionally:** policy.onnx, board.onnx, `policy.ask`, the units/side models, the cloud large detector (CPU), `royale.sim`, and the native engine (CI, Windows).
3. **Unverified quality:**
   - all detector/classifier accuracies (0.918 mAP50, 99.5%);
   - policy/board imitation accuracy (leakage);
   - every strategic-strength claim;
   - Python-sim fidelity;
   - all RTX 4060 numbers;
   - all external author-reported results.
4. **Sim mechanics with evidence:**
   - Python sim: determinism; Hog lane → tower damage; building pull prevents damage; spells/brain scenarios (24 tests); Minion/Giant (2).
   - Native: CI functional tests. The rest is author-reported.
5. **Ready for independent evaluation:** none end-to-end. The tools (profiler, `YOLO.val`, replay/match benchmarks) are ready; what is missing is an independent labelled set, IL_Replay held-out games, and the user's models.
6. **Requires Windows:** §4.
7. **Smallest next experiment with new evidence:**
   - `scripts/benchmark_royale_matches.py` on Windows: board policy vs search vs rule brain, side-swapped, seeded. It produces the **first win-rate evidence** for the decision stack with no labels and no downloads.
   - In parallel, Mission 005B read-only step A, to pin the user's model identities.
8. **Retain / validate / defer:**

   | Class | Components |
   |---|---|
   | **Retain** | tracker, team colour, rule brain, `royale.sim`, native engine, evaluation tools |
   | **Validate** | user detector, hand classifier, policy/board (game-split), Python-sim fidelity vs native engine |
   | **Defer** | YOLO26 fast eyes, PPO/FirstLight, RF-DETR, any external model, retraining |

## 6. Remaining blockers
- No independent labels.
- No GPU / Windows here.
- IL_Replay, HuggingFace and Ultralytics unreachable.
- SudhishNeel assets unverified.
- External licences pending (Mission 004 §2).
