# EVIDENCE_AND_FINDINGS — Mission 001

Commit `d5d90d2`, version 6.9.48. Environment of executed tests: Linux container, Python 3.13.18, onnxruntime 1.29.0 (CPU/Azure providers only), no GPU, no NVIDIA driver, PySide6 available (offscreen), torch present, Windows-only engine `.pyd` cannot load.

## 1. Historical findings

| ID | Status | Evidence (current commit) |
|---|---|---|
| F001 | **CONFIRMED** | `.github/workflows/royale_engine.yml:116-117` job `commit` has `needs: build` only. `checks` (`:63`) and `training-smoke` (`:92`) are not prerequisites. Run on `d1b1f90` (2026-11-27 22:21Z): `checks` = failure, `commit` = success → engine binaries were committed while checks failed. |
| F002 | **CONFIRMED** | `scripts/check_firstlight_engine.py:19` `hashlib.file_digest(...)` (Python ≥ 3.11). The bot also ships a cp310 engine build, so 3.10 users would hit AttributeError in this script. |
| F003 | **CONFIRMED** | `scripts/profile_royale_offline_vision.py:68` `"vision_target_p95_ms": 4.5`, no source/justification in the script. |
| F004 | **CONFIRMED** | `grep -c replay_benchmark .github/workflows/royale_engine.yml` → 0; no other workflow runs it (inspected all 4). It passes locally (below). |
| F005 | **CONFIRMED** | `.gitmodules` lists both FirstLight repos; not initialized. |
| F006 | **CONFIRMED** | perf reports in learning repo: 6.9.37 look 1757–2029 ms; 6.9.45 look 75–86 ms; health 27-11 (different procedure, not a battle) 82 ms. Versions and procedures differ. |

## 2. New findings

| ID | Severity | Location | Evidence | Root cause | Impact | Next action | Confidence |
|---|---|---|---|---|---|---|---|
| F007 | **High** | `royale_engine.yml` `checks` step "The 6.6 eyes…"; `scripts/test_royale_vision.py` (`test_adb_and_stream_fixes` ≈ l.562, `test_training_stays_off_by_default`) | CI logs run on `d1b1f90`: `AttributeError: 'types.SimpleNamespace' object has no attribute 'error'` and `ModuleNotFoundError: No module named 'configs_build'`. Every branch run listed (10 most recent, 27-11) = failure; last success `14eb9a2` (23-11). Same file PASSES locally (107 PASS). | VERIFIED: tests import gitignored `src/configs.py` / `configs_build.py` (`.gitignore:11-12`), present locally, absent in CI. HYPOTHESIS: the missing module drives an error path that calls `log.error`, absent from the stub logger. | CI is red for 4+ days, so regressions are invisible; with F001, binaries still publish. | Make tests independent of gitignored config (stub module) and add `error` to the stub logger. | High (cause 1), medium (cause 2) |
| F008 | Medium | latest commit `d5d90d2` | no workflow run for it (path filter in `royale_engine.yml:6-33` doesn't match its files) | VERIFIED BY SOURCE CODE | 6.9.46–6.9.48 changes to `game.py`/`eyes.py`/`brain.py` were last checked by the failing run on `d1b1f90` | rely on F007 fix + manual run | High |
| F009 | Medium | `engine_dropped` in perf (6.9.45: 56, 5, 23 per battle; `engine_why.thought` 69/19/54) | `game.py:1328-1331` counts engine "wait" vetoes of rule-brain plays | VERIFIED BY SOURCE CODE (meaning); quality UNVERIFIED | Engine vetoes 20–80% of rule plays it examines; may be correct caution or over-waiting | needs win/loss correlation before any change | Medium |
| F010 | Medium | `game.py:500-523` vs `547-548` | perf report is sent before the result is read; no `result` in report | VERIFIED BY SOURCE CODE | performance and outcome can't be joined; no evidence of whether changes win more | add result to report (small) — candidate task | High |
| F011 | Low | `docs/`/`CLAUDE.md:28` | version 6.9.45 vs 6.9.48 | VERIFIED | misleads agents | update text | High |
| F012 | Low (legal) | `assets/royale/models/units_M_480x352.onnx` metadata | `license: AGPL-3.0`, "YOLOv10m … Ultralytics 8.2.84" vs NOTICE "BuildABot MIT" | VERIFIED (metadata) | licence ambiguity for redistribution | clarify, no code change | Medium |
| F013 | Low | `assets/models/coc_vision.onnx` metadata `description` | contains a build-machine temp path | VERIFIED | cosmetic; CoC model, out of Royale scope | none now | High |
| F014 | Info | perf 6.9.45 `worst_loop_ms` 2437 / 781 / 187 | one battle had a 2.4 s stall | SUPPORTED BY HISTORICAL LOGS; cause UNVERIFIED | occasional freeze | collect more 6.9.48 reports | Low |
| F015 | Info | `inbox/errors` | ADB connect / screenshot timeout errors, newest from 6.9.34 (25-11); none listed after | SUPPORTED BY HISTORICAL LOGS | may be fixed by 6.9.46 recovery work — UNVERIFIED | watch new reports | Low |

## 3. Tests executed in this mission

Commands from repo root, `-B` (no bytecode writes). Summary: 253 successful tests/checks across six successful groups, one BLOCKED group (engine), two NOT RUN groups (training, exit). These ran in the primary checkout, which has a local gitignored `src/configs.py`; see MISSION_002_REPORT.md for clean-checkout results.

| Test | Inspected side effects | Command | Exit | Result |
|---|---|---|---|---|
| vision | fakes cv2/ADB, reads one learning-repo jpg | `python3 -B scripts/test_royale_vision.py` | 0 | **PASS** (107 checks) |
| spells | pure brain | `python3 -B scripts/test_royale_spells.py` | 0 | **PASS** (24) |
| engine | needs native engine | `python3 -B scripts/test_royale_engine.py` | 1 | **BLOCKED** — "no engine module for this Python version" (Windows `.pyd` only). Environment limit, not a defect. |
| minion_giant | local sim + card images | `python3 -B scripts/test_royale_minion_giant.py` | 0 | **PASS** (2) |
| replay_benchmark | mocks | `python3 -B scripts/test_royale_replay_benchmark.py` | 0 | **PASS** (3) |
| deck_catalog | imports Flask app object, temp dirs | `python3 -B scripts/test_royale_deck_catalog.py` | 0 | **PASS** (7) |
| tests/ (stability + UI) | mocks ADB/ONNX/Qt | `QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests` | 0 | **PASS** (110, 0 skipped) |
| training | calls engine_ai → trains | — | — | **NOT RUN** (training) |
| exit | `X.train(... epochs=1)` | — | — | **NOT RUN** (training) |

## 4. CI coverage (definitions vs executions)

| Test | In CI definition | Last executions |
|---|---|---|
| engine, spells | `checks` | runs, but job fails at the vision step |
| vision | `checks` | **FAIL** in all 10 recent runs (F007) |
| training, exit | `training-smoke` | success |
| replay_benchmark, minion_giant, deck_catalog | **not in any workflow** | never in CI |
| `tests/` (110) | **not in any workflow** | never in CI |

## 5. Unsupported or weak claims

- mAP50 0.918: from the trainer's own validation split (vision audit 25-11 notes the user's battles were not in training). Not a field accuracy.
- Hand reader 99.5%: health report value; evaluation set not inspectable here.
- `profile_royale_offline_vision.py` 4.5 ms target: no basis (F003).
- Research-document figures (20.7 ms hybrid latency, +31.9% win from lookahead, Supercell announcement) — UNVERIFIED, not used.
