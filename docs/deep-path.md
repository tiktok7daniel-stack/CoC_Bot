# Deep path beside the fast path (6.13.0-dev, Phase E)

`src/royale/abi/deep_path.py`: slow analysis that never holds up the decision of the frame.

- One long-lived worker thread (never one a frame). The fast path's `submit(state)` / `result_for(state)` are O(1)
  under one short lock (worst 199-call loop < 5 ms in the tests; never waits for the worker).
- Latest snapshot only: a newer snapshot replaces the waiting one (counted `superseded`): the queue is one slot.
- Each job: a `Cancel` token (new battle, model change, close, deadline) checked between steps, a deadline on
  `time.perf_counter()` (monotonic; `time.monotonic` ticks every ~15 ms on Windows, which hid job times).
- Results are used only for the same battle, at most `max_lag` revisions behind (per-battle revisions), the same
  model version, not older than `max_age_s`; otherwise the reason (stale_battle / stale_revision / stale_model /
  expired / failed / none). Late and cancelled work is never used.
- A failing job is recorded and the path goes on; a dead worker restarts (`restarts` times), then the path reports
  itself unhealthy and answers "none" to everything (the fast path plays on).
- Adaptive budget: shrinks by a quarter when a job runs late or the fast path's p95 is over its limit, grows by a
  tenth when jobs finish in half their budget, within [min, max]. Early stop: a job returns as soon as it is sure
  (the arbiter answers "accept" without a look-ahead when there is nothing to answer: job p50 ~2.5 ms).

## Fault injection and reliability tests (`tests/test_deep_path.py`, 10 tests, 15 repeated runs: 0 failures)

fast path never waits; newest-only and bounded under 100 submits; stale battle / revision (behind and ahead) / model
/ expired refused; a new battle cancels the job in hand; the deadline stops a job, a job that ignores the clock is
`late` and unused; a raising job (simulator fault) is `failed` and the next works; a worker killed by a
BaseException restarts twice then the path is unhealthy and refuses; `close()` cancels a 5 s job and ends the thread
within 0.5 s; budget gives way to a slow fast path and grows back; 2 x 1,499 submits from two threads with no crash.

## Soak on CRForge (`scripts/deep_path_soak.py`, `intel-results/deep/soak_thread_v2.json`)

hog vs native, seeds 5000-5001, paced at 4x real time; deep job = the robust arbiter in SHADOW on a copy of the
battle (fork_from seat -1 into one of three holder vectors, never the one being read). 4 open -> battles -> close
cycles.

| | fast only | with deep path |
|---|---|---|
| fast path p50 / p95 / p99 ms | 2.35 / 5.28 / 6.84 | 3.96 / 8.45 / 32.9 |
| ... without the battle copy (harness only) | | 2.12 / 5.36 / 7.04 |
| copy + submit p50 / p95 / p99 ms | | 1.68 / 3.73 / 31.3 |
| deep results used | | 1,562 / 1,572 (rejected: battle boundaries) |
| actions identical to fast only | | 8 / 8 battles |
| threads after close | 1 | 1 every cycle |
| RSS MB per cycle (after) | | 413, 418, 404, 410 (first cycle loads the vectors; then flat) |
| deep job ms p50 / p95 / p99 | | 2.5 / 116-130 / 141-187 |

Reading (VERIFIED in the simulator): the deep thread adds +0.08 ms to the fast path's p95 and +0.2 ms (+3%, within
noise for n = 383 / 1,532) to its p99; the p99 spike of the with-deep run is the CRForge battle COPY, which only this
harness needs (live, the deep path gets the immutable BattleState and builds a twin in the worker). Copying a
CRForge battle on the fast path therefore fails the "no p99 regression" gate and must not be done live.

NOT RUN: the deep path inside the live app (no ABI path is wired live); process isolation (the thread shares the
GIL; the measurement shows it is not the bottleneck here, the copy is).

## 6.13 integration round: the deep path deciding in whole matches (`scripts/async_arena.py`, CRForge only)

The robust arbiter (without two-step plans) runs ONLY on the deep path; the fast path never waits. Every picture
(0.25 s of game) the fast path submits a snapshot; the worker plays a copy of it forward to the NEXT decision (at least
0.5 s ahead, no card from either side, so no future enemy play is used) and judges the board net's proposal there.
At the decision the fast path uses that verdict only if it is for this tick, at most 1 s old, and for the same
proposal (card and tile); the alternative is re-checked against hand, elixir and placement now. Otherwise the model's
play goes out. Paced at real time, 12 games a mode, paired by game, pre-registered (docs/evaluation-6.13.md):

| tower margin vs the model alone | dev games (seeds 3300-3302) | fresh games (seeds 3400-3402, other matchups) |
|---|---|---|
| sync robust (blocking: p95 146-602 ms) | +1.219 [0.874, 1.554] 12/12 | +0.870 [0.289, 1.390] 9/12 |
| async v1 (verdict for the previous picture) | +0.120 [-0.338, 0.600] | - |
| async2 / async3 (defective harness, see below) | -0.041 [-0.524, 0.497] | - |
| **async4** | **+0.755 [0.450, 1.072] 11/12** | **+0.645 [0.009, 1.255] 8/12** |

async4 keeps 62% / 74% of the blocking arbiter's gain with ~16-17 alternatives a game (sync: ~17-20). Fast path:
p95 2.55-2.73 ms, p99 4.2-4.3 ms vs the model's own 1.91 / 2.40-2.72 ms (A3 met); one 181 ms maximum in 10,454
fast-path calls. Battle copy (harness only) p99 up to 48 ms, reported apart: live has no CRForge battle to copy.

Harness defects found on the way (each by running the job synchronously at known ticks, not by tuning to results):
a snapshot taken AT a decision tick is copied before that tick's own play is applied (its verdicts recommended cards
the elixir no longer paid for); a battle copy starts with an empty unit-age table, so the board net proposes
differently on it (117 -> 149 of 149 proposals matched once ages are copied). The look-ahead's own forks have the
same empty age table, in sync and async alike; not changed here (it would change the 6.12.0 arbiter).

What this does NOT show: live play. Live there is no CRForge battle, so the deep path would have to build the
digital twin from the screen, which fails its fidelity gates (docs/digital-twin.md). The async design is VERIFIED in
the simulator and stays OFF live.
