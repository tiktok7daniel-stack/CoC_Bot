# 6.13.0-dev evaluation plan (Phase H) — PRE-REGISTERED

Written and committed before any game of this evaluation was played. Results go in the second part of this file,
below "Results", and are never used to change this plan.

## What needs games, and what does not

| configuration (request's list) | status for this evaluation | why |
|---|---|---|
| baseline 6.12.0 | `base`: the model alone (6.12.0's live default; the ABI is shadow there) | reference |
| + reconstruction / + temporal (Phase B) | no games: CRForge decisions are identical by construction (seed 3001 old vs new: same outcomes; the only difference was a wall-clock budget abstain) | vision-side fixes (unknown elixir, tower list, track ids) act on live rows, measured in Phase B on recordings |
| + uncertainty (Phase D) | `calibrated` = robust + `Config.calibration` (0.5637, -0.0601) | the one new decision-changing component that passed its own gate |
| + digital twin (Phase C) | NOT RUN by protocol | failed pre-registered fidelity gates C1-C3 under vision noise: not activated |
| + robust | `robust` (6.12.0's best ABI preset) | 6.12.0 reference for the ABI |
| + value estimator (Phase F) | NOT RUN by protocol | REJECTED by its pre-registered gate (agreement 0.631 < keeping the model 0.689) |
| full | = `calibrated` (everything that passed) | |
| shadow | no games: identical actions to `base` (soak 8/8 battles; tests/test_unified_integration.py) | |

## Design

- Seeds 3200-3202 (never used before), both seats (swapped sides), matched: every configuration plays the same
  seed, seat and matchup.
- Matchups (our deck : theirs), opponent the Original AI board net: hog:native, hog:giant_double_dragon,
  hog:mortar_cycle, native:hog. Opponent FirstLight (`fl:general`): hog:native, seeds 3200-3201.
- One game = one sample. Primary metric: paired tower margin per game, (taken - lost) of the configuration minus
  the same game's `base`. 95% bootstrap interval resampling GAMES (decisions of one game are never samples).
- Results per matchup and pooled.

## Criteria

- H1 (replication of 6.12.0 on new seeds and matchups): robust - base pooled interval lower bound > 0.
- H2 (calibration): adopt `calibrated` as the recommended preset only if calibrated - robust has mean >= 0 and
  interval lower bound >= -0.05, AND calibrated - base interval lower bound > 0. Otherwise calibration stays off.
- Latency (same machine, the configurations run at the same time so under the same load): calibrated decision p95 <=
  1.10 x robust p95 and p99 <= 1.10 x robust p99. The live fast-path gates (+5 ms p95, no p99 regression) were
  measured in Phase E (deep path) and Phase A (frame pipeline), not here.
- Whatever the result, the live default stays: model plays, ABI shadow. A recommendation to activate anything live
  needs DANIEL's approval and a Training Camp shadow session first.
