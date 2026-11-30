# SYSTEM_AUDIT — Clash Farmer (Clash Royale side)

Mission 001 · investigation only · 2026-11-30

## 1. Repository state

| Item | Value | Evidence class |
|---|---|---|
| Repository | `tiktok7daniel-stack/CoC_Bot` | VERIFIED BY SOURCE CODE |
| Branch | `ccr-d344ab20-onpy71` | VERIFIED (`git ls-remote`) |
| Commit (local = remote) | `d5d90d2a58bc43bace41add5e38d1a86cc1168c3` (2026-11-27) | VERIFIED |
| App version | `6.9.48` (`src/version.py:1`) | VERIFIED BY SOURCE CODE |
| Working tree | only untracked `docs/SYSTEM_AR.md` (written in this session earlier) and this `docs/audit/` | VERIFIED |
| `main` branch | old CoC bot, last commit 2026-11-15, no `src/royale/` | VERIFIED |
| Submodules | `third_party/firstlight-cr` @4c82496, `third_party/firstlight-zero` @4fc9ebe — declared, **not initialized** | VERIFIED (`git submodule status`, `-` prefix) |
| `CLAUDE.md` | says "current: 6.9.45" | VERIFIED; stale vs 6.9.48 |
| Existing docs | `docs/royale_vision_audit_2026-11-25.md` (reused, not duplicated), `docs/SYSTEM_AR.md`, `README.md`, `assets/royale/NOTICE.md` | VERIFIED |
| CI workflows | `royale_engine.yml` (engine + checks), `build_release.yml`, `build_launcher.yml`, `deploy_webapp.yml` | VERIFIED |
| Gitignored runtime files | `src/configs.py`, `src/configs_build.py` (`.gitignore:11-12`); a local `src/configs.py` exists in this container but not in CI | VERIFIED |

## 2. Architecture as implemented

```
capture (stream_capture.py / ADB in utils.py)
  -> Eyes.look() (royale/eyes.py)
       big detector  (strong_eyes.py, cr_detector_v8.onnx, LOCAL ONLY)
       units model   (vision/, units_M_480x352.onnx, in repo, fallback)
       hand reader   (hand_classifier.py, cr_hand_cls.onnx, LOCAL ONLY) + picture matcher (vision/detectors/card_detector.py)
       side model    (side.onnx) + team_color.py
  -> UnitTracker (unit_tracker.py)
  -> Brain.decide() (brain.py, card_use.py, memory.py, policy.py/board.py ONNX)
  -> engine.think() (engine.py -> native clash_royale_env, Windows .pyd only)
  -> taps (game.py)
runtime: trt_engine.py (TRT -> CUDA -> DML -> CPU), ort_gpu.py
around: preflight.py, health_check.py, trainer.py, hand_train.py, exit_train.py, engine_ai.py, learn_sync -> clashfarmer-learning
```

## 3. Component inventory

Status classes are provisional. "Tests" = existing tests that touch the component.

| Component | Location | Responsibility | Status / evidence | Tests | Class |
|---|---|---|---|---|---|
| Capture / stream | `src/stream_capture.py`, `utils.py` ADB | frames from LDPlayer | works on PC (health 27-11: 29 fps of 120 asked) — SUPPORTED BY HISTORICAL LOGS | `test_royale_vision.py::test_adb_and_stream_fixes` (PASS local, FAIL in CI, see F007) | VALIDATE |
| Big detector | `src/royale/strong_eyes.py:17` (`cr_detector_v8.onnx`) | 174-class arena detector | weights LOCAL ONLY; mAP50 0.918 per trainer status — SUPPORTED BY DOCUMENTATION (vision audit 25-11) | indirect, fakes only | KEEP / VALIDATE |
| Fast detector | `strong_eyes.py:26` (`cr_detector_fast.onnx`) | YOLO26 path | code only; weights MISSING (vision audit 25-11 + health "not trained yet") | — | DEFER |
| Units model | `assets/royale/models/units_M_480x352.onnx` | fallback detector | REPOSITORY AVAILABLE; YOLOv10m, fp16 | sessions test PASS (CPU) | KEEP |
| Hand reader | `src/royale/hand_classifier.py` | 5 card slots | weights LOCAL ONLY; 99.5% per health report — HISTORICAL LOGS | `test_hand` PASS (fake session) | KEEP |
| Side / team | `side.onnx`, `src/royale/team_color.py` | ally vs enemy | code VERIFIED BY EXECUTED TEST (synthetic + 1 real frame) | `test_team` PASS | KEEP |
| Tracker | `src/royale/unit_tracker.py` | ids, velocity, prediction | VERIFIED BY EXECUTED TEST (synthetic) | tracker/occlusion/path tests PASS | KEEP |
| Rule brain | `src/royale/brain.py`, `card_use.py` | decisions | VERIFIED BY EXECUTED TEST (scenario level) | vision + spells tests PASS | KEEP |
| Learned policy / board | `src/royale/policy.py`, `board.py`, `assets/royale/policy.onnx`, `board.onnx` | learned move priors | in repo; I/O inspected; no evaluation found in repo | none executed here | VALIDATE |
| Native engine | `src/royale/engine.py`, `third_party/clash_royale_env/`, `assets/royale/engine/*.pyd` | lookahead search | Windows only; CI build jobs succeed; **BLOCKED** here (Linux) | `test_royale_engine.py` BLOCKED | KEEP |
| Engine AI / self-play | `engine_ai.py`, `selfplay.py`, `exit_train.py`, `scripts/train_royale_scratch.py` | policy training & duels | training code; not run (constraint) | `test_royale_training.py`, `test_royale_exit.py` NOT RUN | DEFER |
| Replay evidence / benchmark | `replay_evidence.py`, `replay_benchmark.py`, `scripts/benchmark_royale_*.py` | offline evaluation | VERIFIED BY EXECUTED TEST (unit level) | `test_royale_replay_benchmark.py` PASS (not in CI, F004) | KEEP |
| Replay memory | `src/royale/memory.py` | heat of good/bad tiles | VERIFIED BY EXECUTED TEST | `test_replay_heat` PASS | KEEP |
| Vision trainer | `src/royale/trainer.py`, `hand_train.py` | train on PC | not run (constraint); history in learning repo | — | DEFER |
| TRT / ORT | `src/trt_engine.py`, `src/ort_gpu.py` | provider selection | here: CPU only (no GPU); PC health 27-11 shows TRT in use — HISTORICAL LOGS | `test_sessions` PASS (CPU) | KEEP |
| Preflight / health | `src/royale/preflight.py`, `health_check.py` | self checks | health reports arrive (27-11) | `tests/test_phase*` PASS | KEEP |
| Error/learning upload | `learn_sync` (`game.py:520-523`) | sends perf/errors/health | VERIFIED: 75 perf reports, health, errors present in learning repo | — | KEEP |
| Qt UI | `src/qt_ui/` | app UI | `tests/test_ui_phase*` PASS (offscreen) | 110 unittest tests | KEEP |
| FirstLight | `.gitmodules`, `scripts/check_firstlight_engine.py` | optional external trainer | submodules uninitialized; script needs Py ≥ 3.11 (F002) | none | DEFER |

## 4. Duplication

- `tiktok7daniel-stack/royale-selfplay-lab` is a copy of `third_party/clash_royale_env` (diff: 0 files), `.gitmodules` and `check_firstlight_engine.py` (identical), plus a lightly modified `train_royale_scratch.py` and `evaluation.py` (copy of `engine_ai._duel/_load`). VERIFIED BY SOURCE CODE (diff run in this session). Risk: two copies drift.
- Two hand readers coexist on purpose (classifier + picture matcher fallback). Not a defect.

## 5. Discrepancies vs earlier statements (including my own)

| Earlier statement | Current evidence | Class |
|---|---|---|
| "In-battle look ≈ 1.9 s, top problem" | 6.9.37 (26-11): 1.8–2.0 s. **6.9.45 (27-11): 75–86 ms**, big model 17–29 ms, `eyes_gpu: true` | SUPPORTED BY HISTORICAL LOGS — the 1.9 s problem is not current |
| "`result` empty in perf reports" | the perf report never had a `result` field; result is counted later at `game.py:547-548` (`self.wins/losses`) and not added to the report | VERIFIED BY SOURCE CODE — earlier claim was wrong |
| "engine dropped = decided without engine" | `engine_dropped` counts times the engine said **wait** and undid the rule play (`game.py:1328-1331`); `engine_why.thought` counts engine runs (`engine.py:601`) | VERIFIED BY SOURCE CODE — earlier reading was wrong |
| CLAUDE.md version 6.9.45 | 6.9.48 | VERIFIED |
| NOTICE says units model is from BuildABot (MIT) | ONNX metadata says "Ultralytics YOLOv10m … AGPL-3.0" | VERIFIED (metadata) — licence needs clarification |
