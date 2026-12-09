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

## Results (2026-12-08; `intel-results/eval/phase_h_report.json`, `scripts/phase_h_report.py`)

Complete: 28 games per configuration (24 vs the board net, 4 vs FirstLight), 0 faults. The previous session ended during the run
(cause not recorded); the missing games were finished later with the same seeds and matchups (`intel-results/eval/resume.sh`), no
game played twice (the report refuses duplicates).

| paired tower margin | games | mean | 95% interval (games) | better / worse | wins |
|---|---|---|---|---|---|
| robust - base | 28 | +0.734 | [0.520, 0.946] | 25 / 3 | 20 vs 11 |
| calibrated - robust | 28 | -0.217 | [-0.506, 0.068] | 12 / 16 | 16 vs 20 |
| calibrated - base | 28 | +0.516 | [0.295, 0.746] | 21 / 5 | 16 vs 11 |

Per matchup, robust - base: giant_double_dragon +0.85 [0.64, 1.06]; mortar_cycle +0.86 [0.36, 1.35]; native +0.98
[0.41, 1.57]; native:hog (our Native deck) +0.41 [0.06, 0.75]; vs FirstLight +0.48 [0.18, 0.95]. Calibrated - robust
was below 0 in four of five groups (FirstLight -0.56 [-0.88, -0.39], 0 of 4 better).

Decision latency (CRForge, the three configurations running at once): base p95 2.9 ms; robust p95 296 / p99 410 ms;
calibrated p95 301 / p99 409 ms (within 1.10 x robust). Abstain rate 0.2%.

Verdict:
- H1 VERIFIED: the robust arbiter's gain over the model replicates on new seeds, decks (both our decks) and both
  opponents.
- H2 REJECTED: calibration stays OFF. More accurate values did not make better decisions: scaling the gain by 0.56
  acts like a higher margin (0.107) and drops interventions that were worth making. Calibration is kept for
  reporting expected values honestly, not for the decision.
- All of this is CRForge only. Live play is unchanged (model plays, ABI shadow).

## 6.13 integration round: async deep path in whole matches (PRE-REGISTERED, written before its games)

`scripts/async_arena.py`. Config robust-np (robust without two-step plans). Modes: `base` (model alone), `sync`
(arbiter on the fast path: zero-latency reference that blocks), `async` (fast path never waits; deep-path verdict used
only when fresh and computed for the same proposal; game paced at 1x real time). Seeds 3300-3302 (never used), both
seats, matchups hog:native and hog:giant_double_dragon, opponent the board net: 12 games per mode, paired by game.

- A1 (async is worth having): async - base paired tower margin, mean > 0 and 95% interval (games) lower bound > 0.
- A2 (how much survives latency): reported, not a gate: (async - base) / (sync - base).
- A3 (fast path): async fast-path p95 (snapshot + proposal + lookup; the harness battle copy reported apart) <= the
  model's own decision p95 in `base` + 5 ms, and p99 <= 1.10 x the model's p99 + 5 ms.
- A1 not met: the async deep path stays off (shadow); with 12 games a positive mean with an interval crossing 0 is
  INCONCLUSIVE, not a pass.
- Added before `async2` ran (after seeing only `async`'s override counts, no tower result): `async` played about 3
  alternatives a game where `sync` plays about 24 (Phase H robust): the verdict is computed for the proposal 0.25 s
  earlier, and the model's play moments are exactly where its proposal changes. Variant `async2`: each snapshot is
  judged for the decision tick at least 0.5 s after it, on the copy played forward to that tick with no card from
  either side (no future enemy play is used); verdicts are kept by target tick for at most 1 s and used only for the
  same proposal. Same games, same criteria A1-A3. Both variants are reported.
- Added before `async3` ran (after `async` and `async2` results, which stand as reported below): `async2` had a defect,
  not a design result. Its target rule let a snapshot taken before one of our own decisions be judged for the decision
  after it, as if ours had played nothing: 10.7 of 13.2 card verdicts a game were unaffordable when their moment came
  (the projection itself is exact: 120 of 120 checks of elixir and hand equal the real battle). `async3` judges a
  snapshot only for the NEXT decision, at least 0.5 s away. Same games, same criteria A1-A3.
- Added before `async4` ran (after `async3` results: identical to `async2` within noise, still 10.6 unaffordable card
  verdicts a game): two HARNESS defects, found by running the deep job synchronously at known ticks. (1) A snapshot
  taken AT a decision tick is copied before that tick's own play is applied, so its projection spends elixir we no
  longer have (each captured case: a card recommended at 1.3-3.3 elixir with nothing ready). (2) A battle copy is a new
  battle object whose unit-age table is empty, so every unit looks just arrived and the board net (which reads ages)
  proposes otherwise: 117 of 149 proposals matched, 149 of 149 with the ages copied. `async4` = async3 without both.
  Same games, same criteria. Noted for later, not changed here: the look-ahead's own forks have the same empty age
  table (sync and async alike); changing it would change the 6.12.0 arbiter and needs its own evaluation.
- Confirmation (written after `async4`'s result, before these games): the async variants reused seeds 3300-3302, so
  `async4` is confirmed on games no variant has seen: seeds 3400-3402, both seats, matchups hog:mortar_cycle and
  native:hog (our other deck), opponent the board net; modes base, sync, async4. C1: async4 - base interval lower
  bound > 0. C2 (fast path) as A3. If C1 fails, async4 is INCONCLUSIVE and stays off.

### Results of the integration round (2026-12-08; `intel-results/v613/async/report.json`, `.../confirm/report.json`)

| paired tower margin (12 games each) | mean | 95% interval | better / worse |
|---|---|---|---|
| sync - base (dev seeds) | +1.219 | [0.874, 1.554] | 12 / 0 |
| async - base | +0.120 | [-0.338, 0.600] | 7 / 5 |
| async2 - base (defective) | -0.041 | [-0.524, 0.497] | 5 / 7 |
| async3 - base (defective) | -0.041 | [-0.524, 0.497] | 5 / 7 |
| async4 - base | +0.755 | [0.450, 1.072] | 11 / 1 |
| CONFIRMATION, fresh seeds 3400-3402, hog:mortar_cycle + native:hog: sync - base | +0.870 | [0.289, 1.390] | 9 / 3 |
| CONFIRMATION: async4 - base | +0.645 | [0.009, 1.255] | 8 / 4 |

Verdict: async4 A1 met on dev games and C1 met on fresh games (lower bound +0.009: barely; 12 games), A2 62% / 74%,
A3 met (fast path p95 2.55-2.73 ms vs the model 1.91). async, async2, async3: A1 not met. VERIFIED in CRForge only;
async2 and async3 shared a harness defect (identical towers: their extra verdicts were never affordable). Live: OFF
(no CRForge battle live; the twin that would replace it fails C1-C3).
