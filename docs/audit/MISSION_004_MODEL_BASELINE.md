# MISSION 004 — Model and asset baseline

Repository state: branch `ccr-d344ab20-onpy71`, HEAD = remote = `5a50963f8e750889477f4f0b9831c77b4dc31f2e`, version 6.9.48. Working tree: only untracked `docs/SYSTEM_AR.md` (not used as evidence).
Environment: Linux container, Python 3.13.18, onnxruntime 1.29.0 (CPU/Azure providers only), no GPU, no Windows engine.

This report extends `MODEL_AND_ASSET_INVENTORY.md` (Mission 001) and does not repeat it. New facts here come from files read and commands run in this mission.

## 1. Models

| Model | Location / availability | SHA-256 (first 16) | I/O (read with ORT) | Classes | Training origin | Evaluation evidence | Quality status |
|---|---|---|---|---|---|---|---|
| **Big detector, user's** | `%USERPROFILE%\.CoC_Bot\models\cr_detector_v8.onnx` — **LOCAL ONLY (user PC)** | not accessible | per code: 800 px input (`strong_eyes.py`) | 174 | `trainer.py` on the PC | mAP50 0.918 (0.581 before) on the trainer's own real-image val — SUPPORTED BY HISTORICAL LOGS | **UNVERIFIED independently** |
| **Big detector, container copy** | `/root/.CoC_Bot/models/cr_detector_v8.onnx` (13.8 MB) + `.pt` (7.0 MB) + `.json` (174 names), dated 2026-11-22, metadata "trained on /tmp/work/v8/data.yaml", Ultralytics 8.4.215 — **built in an earlier cloud session, NOT the user's PC model** | `b9c39616c68c0908` | `images [1,3,800,800] f32` → `output0 [1,178,13125]` (4 box + 174 classes) | 174 | earlier cloud training; its val score is not recorded here | none | unverified; **must not be confused with the user's model** |
| Fast detector (YOLO26s) | `cr_detector_fast.onnx` | MISSING | — | — | never trained | none | DEFER |
| Hand classifier | `cr_hand_cls.onnx/.json` | LOCAL ONLY (user PC) | `(5,3,128,128)` per `hand_classifier.crops` | card + `_ev1/_hero` looks | `hand_train.py` | 99.5% on real pictures — HISTORICAL LOGS (health report) | UNVERIFIED independently |
| Units model | `assets/royale/models/units_M_480x352.onnx` | REPOSITORY | `[1,3,480,352] f16` → `[1,300,6]` | metadata `names` | ClashRoyaleBuildABot; metadata "Ultralytics YOLOv10m, 8.2.84, AGPL-3.0" | none | unevaluated |
| Side model | `assets/royale/models/side.onnx` | REPOSITORY | `[1,16,16,3]` → `[1,2]` | ally/enemy | BuildABot | none (the team-colour logic has synthetic tests) | unevaluated |
| Policy | `assets/royale/policy.onnx` + `policy.json` | REPOSITORY | `x[b,45]`, `ids[b,15]` → play, card 125, tile 576 | 125 cards / 18×32 tiles | `build_royale_policy.py` on IL_Replay (13.7 M moments) | `policy.json` test: play 0.771, card top-1 0.541, top-3 0.916, tile top-1 0.210, within-1 0.418 | **leakage-prone** (§3) |
| Board Transformer | `assets/royale/board.onnx` + `board.json` | REPOSITORY | glob/tok/tokid/hand/cand → same heads | same | `build_royale_board.py`, IL_Replay replayed in `royale.sim.Arena` (5.4 M moments) | `board.json` test: play 0.784, card-in-hand 0.523, tile top-1 0.200, within-1 0.399 | **leakage-prone** (§3) |
| Native engine | `assets/royale/engine/*.pyd` (cp310–313, Windows); source `third_party/clash_royale_env` | REPOSITORY (Windows only) | — | engine ids | ClashRoyaleAi (MIT) | CI selftest + engine tests PASS (runs 46395190841, 46417045383) | functionally tested; strength unmeasured |
| PPO checkpoints | `runs/*` from `train_royale_scratch.py` | **MISSING** here (none in repo or container) | — | — | — | none | DEFER |
| FirstLight | submodule refs `firstlight-cr@4c82496`, `firstlight-zero@4fc9ebe` | EXTERNAL, not initialized | — | — | — | none | DEFER |
| DINOv2 small int8 | `/root/.CoC_Bot/models/dinov2_small_int8.onnx` (container) | container only | — | — | screen embeddings (CoC screen brain) | — | out of Royale scope |

## 2. Evaluation tools: what they really measure

| Tool | Measures | Methodology assessment | Reuse |
|---|---|---|---|
| `scripts/profile_royale_offline_vision.py` | per-stage latency p50/p95/p99 of `Eyes.look()` on saved frames; source mix | **Valid scope** (image → observation, excludes capture and decision). **Issues:** (1) the `4.5 ms` p95 target (`:68`) was added in `1a637c8` (2026-11-26) with no justification in code, commit message or docs (F003 stands). It is ~18× below the 82 ms measured on the RTX 4060 by the health check, and no stage of the pipeline is designed for it. Treat it as **unfounded**. (2) Percentiles over `passes × frames` samples: with 1 frame × 10 passes, p95 = p99 = max. (3) The big detector runs on a cadence, so `big_ms` p95 mixes runs and skips. | REUSE, with ≥ 30 frames, ≥ 100 samples, and per-source percentiles |
| `scripts/bench_royale_vision.py` | per-model ms per runtime (CPU/DML/CUDA/TRT) in separate processes, one-look time, hand accuracy on its test pictures | right tool for the RTX 4060. Hand accuracy uses the trainer's own test pictures (not independent) | REUSE on Windows |
| `src/royale/health_check.py` | one-look timing + model presence at app start | a smoke metric, not a benchmark | KEEP |
| `trainer.py` validation (`YOLO.val`) | mAP50 / mAP50-95 on the real-image val split | see §3 | REUSE for mAP; needs per-class output saved |
| `build_royale_policy.py` / `build_royale_board.py` | imitation accuracy on a held-out slice | split leakage (§3) | ADAPT (game-level split) |
| `scripts/benchmark_royale_replays.py` + `replay_benchmark.py` | replays a decision policy against recorded card deployments; agreement and engine comparison per position | read-only and sound for "would the policy respond like the recorded player". It needs replay files: `--public-sample` **downloads** from IL_Replay | REUSE (with authorized data) |
| `scripts/benchmark_royale_matches.py` | side-swapped seeded simulator matches between two policies; win rate, decision p95 | the right tool for policy strength; Windows engine needed | REUSE on Windows |

## 3. Dataset quality findings

| Dataset | Provenance | Findings | Class |
|---|---|---|---|
| KataCR Clash-Royale-Detection-Dataset | downloaded by `trainer.py` on the PC (`take_katacr`: first 8,000 real by sorted name + 8,000 generated) | val = **real hand-labelled only**, a stable `crc32(name) % 100 < 12` split, generated/own/Roboflow forced to train (`trainer.py:288-294`) | VERIFIED BY SOURCE CODE |
| ″ | ″ | **Temporal leakage risk.** The split is per frame. KataCR real images are frames from replay videos, so neighbouring near-identical frames can fall on both sides and inflate mAP. | HYPOTHESIS (needs a dataset listing) |
| ″ | ″ | Generated backgrounds come from `jpgs[n_real:]`; if that is empty they fall back to **all** jpgs, including val frames (`trainer.py` around l.511) | VERIFIED BY SOURCE CODE (conditional) |
| SudhishNeel real-arena frames (HF parquet) | `trainer.py` header | same per-frame split → same temporal risk | HYPOTHESIS |
| User's own battles | `inbox/battles` (60 jpg) are **CoC** bases; Royale frames in the learning repo: **17** (`inbox/stuck` 11, `inbox/errors` 6), mostly menus; **0 labels** (`knowledge/battle_labels/` empty) | no independent Royale test set exists | VERIFIED |
| IL_Replay (252,197 games, 16.98 M plays per `pro.json`) | `build_royale_pro/_wins/_policy/_board.py` | policy/board test split = random **moments** (`build_royale_policy.py:179-181`, `build_royale_board.py:121-122`), so moments of the same game sit in train and test → **game-level leakage**; reported accuracies are optimistic | VERIFIED BY SOURCE CODE |
| Synthetic training data | generated on the PC, not shipped | excluded from val (good) | VERIFIED |

## 4. Offline evaluations executed

| # | Command | Model | Data | Exit | Result | Status |
|---|---|---|---|---|---|---|
| E1 | `python3 -B scripts/profile_royale_offline_vision.py <clash_20261118_230915.jpg> --small-only --passes 10 --out …` | units + side (repo) | 1 real frame 1280×2275 | 0 | total p50 146.4 / p95 172.9 ms (CPU); models 137.8 / 164.4 ms; track 2.7 ms; hand classifier absent → picture matcher | PASS (runs). **Not a GPU number.** |
| E2 | same without `--small-only` | + container big detector (CPU) | same | 0 | total p50 149.8 / p95 185.4 ms; big detector ran in 1 of 10 samples (131 ms) | PASS (runs). Container model, not the user's. |
| E3 | accuracy (mAP, per-class P/R, confusion) | any detector | no labelled set available | — | — | **BLOCKED**: no labelled data in this environment |
| E4 | policy/board held-out accuracy | policy.onnx, board.onnx | needs IL_Replay | — | — | **NOT RUN**: needs a large download (not authorized) |
| E5 | `benchmark_royale_matches.py` | search vs board policy | engine sim | — | — | **BLOCKED**: Windows engine only |
| E6 | `benchmark_royale_replays.py --public-sample` | — | IL_Replay download | — | — | **NOT RUN**: download not authorized |

## 5. Answers on evidence
- **Credible independent evaluation:** none of the learned models.
  - The engine is functionally tested in CI; its strength is unmeasured.
  - Detector and hand reader scores are from their own training pipelines.
  - Policy/board scores have game-level leakage.
- **Unverified:** the user's big detector, the hand classifier, units, side, policy, board, and every model's latency on the RTX 4060 after 6.9.45. The 6.9.45 battle perf reports (75–86 ms look) are historical logs, not a controlled benchmark.
