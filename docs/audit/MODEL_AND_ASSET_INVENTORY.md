# MODEL_AND_ASSET_INVENTORY — Mission 001

Availability: REPOSITORY AVAILABLE / LOCAL ONLY / EXTERNAL / MISSING / UNVERIFIED.
I/O below was read with onnxruntime (CPU) in this session only for repository files. Local-only models were **not** inspected.

## 1. Models

| Model | Location | Availability | Arch / format | Input → Output | Classes | Origin / licence | Evaluation evidence | Use / limits |
|---|---|---|---|---|---|---|---|---|
| Big detector | `%USERPROFILE%\.CoC_Bot\models\cr_detector_v8.onnx` (+ `.json` names, `.pt`) — `strong_eyes.py:17-18,72` | LOCAL ONLY | YOLOv8, ONNX (+ TRT engine) | 800 px per vision audit (UNVERIFIED here) | 174 | trained on PC by `trainer.py` from KataCR data + synthetic | mAP50 0.918 (0.581 before) on trainer val — DOCUMENTATION/LOGS | main eyes; user battles not in training |
| Fast detector | `cr_detector_fast.onnx` — `strong_eyes.py:26-27` | MISSING | YOLO26s | 640 | — | not trained | none | code path idle |
| Hand classifier | `cr_hand_cls.onnx` + `.json` — `hand_classifier.py:22-23` | LOCAL ONLY | YOLO11n-cls | (5,3,128,128) per code `crops()` | card names + `_ev1/_hero` looks | `hand_train.py` on PC | 99.5% — HISTORICAL LOGS | steady-reading guard in code |
| Units model | `assets/royale/models/units_M_480x352.onnx` | REPOSITORY AVAILABLE | YOLOv10m (metadata), fp16 | `images [1,3,480,352] f16` → `output0 [1,300,6]` | metadata `names` (archer…) | NOTICE: BuildABot MIT; metadata: AGPL-3.0 (F012) | none in repo | fallback |
| Side model | `assets/royale/models/side.onnx` | REPOSITORY AVAILABLE | small CNN | `input.1 [1,16,16,3] f32` → `[1,2]` | ally/enemy | BuildABot MIT | none in repo | team colour preferred when sure |
| Policy | `assets/royale/policy.onnx` + `policy_weights.npz`, `policy_anchor.npz` | REPOSITORY AVAILABLE | MLP | `x [b,45]`, `ids [b,15] i64` → `play`, `card [*,125]`, `tile [*,576]` | 125 cards, 576 tiles | `build_royale_policy.py` from IL_Replay aggregates | none found in repo | prior for brain |
| Board | `assets/royale/board.onnx` + `board_weights.npz`, `board_anchor.npz` | REPOSITORY AVAILABLE | Transformer | `glob [b,11]`, `tok [b,24,8]`, `tokid [b,24]`, `hand [b,4]`, `cand [b]` → same heads as policy | same | `build_royale_board.py` from IL_Replay | none found in repo | |
| Native engine | `assets/royale/engine/clash_royale_env.cp310-313-win_amd64.pyd`; source `third_party/clash_royale_env/` | REPOSITORY AVAILABLE (Windows only) | C++ / pybind11 | — | engine card ids | ClashRoyaleAi (itzik123), MIT | CI build jobs succeed; selftest in `engine.py:182` | BLOCKED on Linux |
| PPO checkpoints | `runs/*/candidate.pth` (scratch trainer) | LOCAL ONLY / UNVERIFIED | recurrent PPO | — | — | `train_royale_scratch.py` | none seen | |
| CoC vision | `assets/models/coc_vision.onnx` | REPOSITORY AVAILABLE | YOLO11s | `[1,3,640,640]` → `[1,20,8400]` | 16 CoC buildings | AGPL metadata | — | out of scope |

## 2. Datasets and data assets

| Asset | Where | Availability | Notes |
|---|---|---|---|
| KataCR Clash-Royale-Detection-Dataset | downloaded by `trainer.py` (17 references) on the PC | EXTERNAL (MIT, per NOTICE) | training data for big detector |
| IL_Replay (252k games, HF `VanguardX101/IL_Replay`) | used by `build_royale_pro.py`, `_wins`, `_policy`, `_board` | EXTERNAL; only aggregates shipped (`pro.json`, `pro_wins.json`) | |
| RoyaleFish / RoyaleAPI card data | `assets/royale/cards.json` | REPOSITORY AVAILABLE | Apache-2.0 / MIT via Hasty-CR |
| User battle data | `clashfarmer-learning/inbox/battles` (60 jpg), `royale_perf` (75 json), `health`, `errors` | REPOSITORY AVAILABLE (private repo) | not yet used in training (vision audit) |
| Hog 2.6 placement prior | `third_party/clash_royale_env/python_ai/advisors/data/hog26_placement_prior.npz` | REPOSITORY AVAILABLE | |

## 3. External projects — integration state

| Project | State in this repo |
|---|---|
| KataCR (code) | **not integrated**; only its dataset is used; method ideas cited in NOTICE |
| Clash-Royale-Detection-Dataset | **integrated** as training data via `trainer.py` |
| Clash-Royale-Replay-Dataset (wty-yy) | **no reference found** |
| FirstLight_CR / FirstLight-Zero | submodules declared, **not initialized**; only `check_firstlight_engine.py` + README instructions |
| ClashAI (vegetableleaf) | **no reference found** |
| ClashRoyaleAi (itzik123) | **integrated** (vendored engine + `python_ai`) |
| ClashRoyaleBuildABot | **integrated** (units/side models, card detector) |

## 4. Compatibility requirements for external assets

A replacement or additional model must satisfy, to plug into existing code without redesign:
1. **Detector**: ONNX, Ultralytics-style output `(1, 4+C, N)` (v8/YOLO26 path in `strong_eyes.py`) or `(1,300,6)` (units path); a names JSON mapping index → the bot's card/unit names (`cr_detector_v8.json` format); class names must map to `assets/royale/cards.json` ids; input from the 720×1280 emulator frame.
2. **Hand classifier**: ONNX classifier, input `(5,3,S,S)` RGB 0–1 squashed crops of `CARD_CONFIG` slots; labels `<card>[_ev1|_hero|_hero_ev1]`; `cr_hand_cls.json` with `classes`, `imgsz`.
3. **Policy/board**: same input tensors and heads (125 cards, 576 tiles = 18×32 grid).
4. **Engine/self-play**: engine card ids from `python_ai/deck.py`; decks without active ability slots for the scratch trainer.
5. **Runtime**: must run under onnxruntime with TRT/CUDA/DML/CPU on Windows, Python 3.10–3.13, RTX 4060 8 GB.
6. **Licence**: MIT/Apache preferred; AGPL weights need an explicit decision (see F012).
7. **Evidence**: per-class held-out results on real emulator frames, not only synthetic val.

## 5. Sufficiency

Existing assets are sufficient to evaluate the current system offline (replay benchmark, recorded frames, perf reports). No new training is justified by this audit.
