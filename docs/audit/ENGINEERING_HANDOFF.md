# ENGINEERING_HANDOFF — Mission 001

Commit `d5d90d2` · version 6.9.48 · supporting detail: `SYSTEM_AUDIT.md`, `EVIDENCE_AND_FINDINGS.md`, `MODEL_AND_ASSET_INVENTORY.md`, and the existing `docs/royale_vision_audit_2026-11-25.md`.

## Executive verdict
The system is broad and mostly working at unit level. Offline tests in the primary checkout: 253 successful tests/checks across six successful groups (vision 107, spells 24, minion_giant 2, replay_benchmark 3, deck_catalog 7, tests/ 110), one BLOCKED group (engine) and two NOT RUN groups (training, exit). The most serious **confirmed** problem is not performance but **verification**: CI has been red for 4+ days, and it still publishes engine binaries (F007 + F001). The historical 1.9 s look time is **not current**: 6.9.45 battle reports show 75–86 ms.

## Confirmed findings, ranked
1. **F007 (High)**: CI `checks` fails on every run since 23-11. Root cause: tests depend on gitignored `src/configs*.py` (verified); plus a stub logger missing `error` (hypothesis).
2. **F001 (High, amplifies F007)**: binaries publish when checks fail.
3. **F010 (Medium)**: the battle result is not in the perf report, so outcome can't be tied to performance or decisions.
4. **F004 / coverage (Medium)**: `replay_benchmark`, `minion_giant`, `deck_catalog` and `tests/` (110) run in no workflow.
5. **F008 (Medium)**: the last commit had no CI run.
6. **F009 (Medium, needs data)**: engine vetoes many rule plays. Its meaning is verified; whether it is good is unknown.
7. **F002, F003, F011, F012 (Low)**.

## Unverified assumptions
- The in-battle speed on 6.9.48 (last battle reports are 6.9.45).
- That ADB errors are fixed (none after 6.9.34, but no proof).
- Field accuracy of the big detector and the hand reader on the user's real battles.
- Value of `policy.onnx` / `board.onnx` (no evaluation in repo).
- Whether engine "wait" vetoes help or hurt win rate.

## Existing assets that prevent duplicate work
- The replay benchmark (`replay_benchmark.py`, `scripts/benchmark_royale_*.py`) for offline evaluation.
- The perf, health and error uploads already in the learning repo (75 perf reports).
- The vendored ClashRoyaleAi engine and `python_ai` PPO stack. Do not adopt `royale-selfplay-lab` code: it is a copy.
- The 25-11 vision audit, which already lists external projects and priorities.

## External asset compatibility requirements
See `MODEL_AND_ASSET_INVENTORY.md` §4 (output formats, names JSON, 18×32 tiles / 125 cards, Windows ORT providers, licence, real-frame evidence).

## Environment blockers (not defects)
- Linux container: no Windows engine `.pyd` (engine test BLOCKED), no GPU or TRT.
- Big detector and hand weights are LOCAL ONLY.
- Submodules are not initialized (not authorized).
- No Linux timing in this audit applies to the RTX 4060.

## Recommended first engineering task
**Restore a trustworthy CI (F007), then gate publishing on it (F001).**
- Smallest version: make `test_royale_vision.py` independent of the gitignored `configs`/`configs_build` (a stub in the test), give the stub logger an `error` method, and change `commit: needs: build` to `needs: [build, checks]`.
- Optional in the same task: add `tests/` and the 3 missing script tests to `checks`.
- Why first: it is confirmed, it is small, and every later fix depends on CI telling the truth.

## Evidence required before approving it
- Reproduce the CI failure locally by hiding `src/configs.py` (move it to a temp name, run the vision test, restore it). This confirms root cause 1 and checks cause 2.
- Confirm that nothing in CI provides `configs.py` (workflow inspection is done: none does).

## Required validation after it
- A green `checks` on the branch.
- `commit` is skipped when `checks` fails (verified once with a deliberately failing branch run, or by reading the job graph).
- No change to runtime code paths.

## Second candidate (after CI)
**F010: add the battle result to the perf report.**
- It lets every later decision (F009 engine vetoes, vision changes) be judged by win rate.
- Needs 3+ battles on the user's PC to validate.

## Answers to the 8 verdict questions
1. **State:** 6.9.48, broad and working at unit level; latest field data (6.9.45) shows ~80 ms looks on the GPU; CI is red.
2. **Confirmed problems:** F001–F005, F007, F008, F010, F011, F012 (see table).
3. **Preserve:** tracker, team colour, brain/card rules, memory, TRT/ORT runtime, health/preflight, learning uploads, vendored engine, replay benchmark, UI.
4. **Assets that avoid duplicate development:** replay benchmark, perf/health uploads, vendored engine/PPO, KataCR dataset already in the trainer, IL_Replay aggregates.
5. **Training to defer:** YOLO26 fast eyes, scratch PPO/FirstLight, retraining the big detector — until there is win-rate and per-class evidence.
6. **Unverified:** 6.9.48 battle speed, ADB stability, field accuracy, policy/board value, engine-veto quality.
7. **First task:** fix CI determinism (F007) and gate publishing (F001).
8. **Evidence needed:** a local reproduction with `configs.py` hidden, plus confirmation of the failing step names from the CI logs (already captured for run `d1b1f90`).

Mission 001 stops here. No source, workflow or model was changed. No commit and no push.
