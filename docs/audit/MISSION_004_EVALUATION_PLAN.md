# MISSION 004 — Evaluation plan

Principle: reuse the existing tools (`MISSION_004_MODEL_BASELINE.md` §2) and fix only their methodology. No new benchmark framework. No training.

## 1. Vision (detector, units, side)

**Independent test set (the missing piece).**
- 150–300 real emulator frames from the user's own Royale battles at 720×1280, spread over arenas, decks and phases. Hand-label them in the bot's 174-class YOLO format (the `knowledge/battle_labels/` convention already exists).
- They must not be from KataCR/SudhishNeel and never be used for training.
- Split **by battle**, never by frame.

**Metrics:**
- mAP50, mAP50-95.
- Per-class precision, recall, AP; confusion matrix; FP/FN lists per class.
- Ultralytics `YOLO.val(..., plots=True, save_json=True)` already provides these; `trainer.py:710/742` call it but discard the per-class output.

**Leakage check on the existing val:**
- List the KataCR/SudhishNeel val names and group them by source video or replay id.
- Report how many val frames have a train neighbour within N frames.
- Re-score on a video-disjoint subset.
- This needs the dataset listing on the PC (or an authorized download).

**Latency** (`profile_royale_offline_vision.py`, reused):
- ≥ 30 distinct battle frames, ≥ 5 passes, so ≥ 150 samples.
- Report p50/p95/p99 **per source** (large/fast/small), not mixed.
- Replace the unfounded 4.5 ms target with an evidence-based budget, for example the frame interval at the target look rate (~83 ms at 12 looks/s measured on the PC), or simply report without pass/fail.

**Size and memory:** file size, and peak RSS / VRAM per runtime from `bench_royale_vision.py`.

## 2. Hand classifier
- Independent set: 300+ real hand crops from the user's battles (5 slots), including grey (no elixir) and evolution looks; labelled once.
- Report per-card accuracy, the evolution-look confusion, and the "sure and steady" acceptance rate.
- Current 99.5% is self-reported on its own test pictures.

## 3. Policy and board
- **Game-level split.** Re-score the existing `policy.onnx` / `board.onnx` on IL_Replay **games** not used in training.
  - The build scripts' RNG seed (7) and moment permutation let us identify which moments were in train, but a held-out-games set is simpler.
  - The cleanest route is newer IL_Replay games, if the dataset grows, or a fresh public replay sample.
- **Metrics:** card top-1/top-3, play/no-play, tile top-1 and within-1, broken down by game phase.
- **Playing strength** (`benchmark_royale_matches.py`, Windows): side-swapped seeded matches, search vs board policy vs rule brain. Report win rate with a confidence interval and decision latency p95.

## 4. Engine and search
- `benchmark_royale_replays.py` on authorized replay files: does the brain/engine respond like strong players, and where does the engine veto rule plays (F009)?
- Correlate with win/loss once the battle result is recorded (Mission 001 F010).

## 5. What must run on the user's Windows RTX 4060

| # | Run | Command (PowerShell, repo venv) | Produces |
|---|---|---|---|
| W1 | runtime and latency table | `.venv\Scripts\python scripts\bench_royale_vision.py --frame <battle.jpg>` | `~/.CoC_Bot/vision_bench.json` |
| W2 | offline profile of the real models | `.venv\Scripts\python scripts\profile_royale_offline_vision.py <30+ battle jpgs> --passes 5 --out prof.json` | per-stage p50/p95/p99 on TRT |
| W3 | detector on the independent set | `yolo val model=%USERPROFILE%\.CoC_Bot\models\cr_detector_v8.pt data=<indep.yaml> imgsz=800 plots=True save_json=True` | per-class metrics + confusion |
| W4 | the same set on the units model | ORT predict + COCO eval of the same labels (class mapping needed) | comparable numbers |
| W5 | policy strength | `.venv\Scripts\python scripts\benchmark_royale_matches.py --matchups 8` | win rate, p95 |
| W6 | model checksums | `certutil -hashfile <model> SHA256` | identity of the evaluated weights |

All are offline. None trains or touches live games.

## 6. Smallest next experiment
**W6 + W1 + W2 on the user's PC.**
- It takes about 30 min and needs no labels.
- It pins the identity and checksum of the user's real models and gives a controlled GPU latency baseline for 6.9.48, measured per source.
- **Then** label about 150 frames for W3: the first credible accuracy number.

## 7. Evidence required before any model replacement
1. The same independent, battle-disjoint test set, scored for **both** the incumbent and the candidate with identical code.
2. Per-class metrics, so no class regresses silently (the 174-class mapping must match).
3. Latency p95 on the RTX 4060 within the current look budget.
4. A licence compatible with redistribution in the app.
5. For policies: a side-swapped simulator win rate with a confidence interval, plus replay agreement on held-out games.
