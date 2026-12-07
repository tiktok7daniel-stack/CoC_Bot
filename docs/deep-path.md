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
