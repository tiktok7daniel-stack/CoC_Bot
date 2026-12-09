# 6.13.0-dev: capability matrix, architecture, performance and regression report

Branch `local/intelligence-6.13`, base 6.12.0 `02fc0f9`. Nothing pushed. Version string stays `6.12.0` in
`src/version.py` until DANIEL approves a release (the candidate build is labelled 6.13.0-dev by folder name only).
Status words: VERIFIED (measured here, numbers in the files named), INFERRED (follows from verified facts, not
measured), NOT RUN, INCONCLUSIVE, REJECTED (failed its own pre-registered gate).

## 1. Capability matrix

| capability | where | live in the app? | status | evidence |
|---|---|---|---|---|
| frame pipeline: one scaled copy per frame, card-face embedding cache | `perception/frame_cache.py`, `card_forms.py` (+3 readers) | YES (the only live change) | VERIFIED: rows identical 375/375 and 238/238; frame p50/p95 lower on both recordings | section 4, `tests/test_frame_cache.py` |
| immutable battle state, revisions, facts with provenance, departed units, gaps | `abi/state.py` | shadow (ABI is not wired to taps) | VERIFIED on recordings and CRForge; update p95 0.11 ms | `tests/test_battle_state.py` (13) |
| vision-side state fixes (unknown elixir, tower order, track ids) | `abi/state.py:from_vision` | shadow | VERIFIED by tests on recorded rows | same |
| opponent hand probabilities (fixed over-confidence) | `abi/opponent.py` | shadow | VERIFIED: Brier 0.124 -> 0.057, ECE 0.123 -> 0.038 (0.034 new seeds) | `docs/fidelity-calibration.md` |
| digital twin (rebuild a CRForge battle from what the seat saw) | `abi/twin.py` | no | VERIFIED exact with exact plays; REJECTED for activation under vision noise (C1-C3 fail, 47-64% refused) | `docs/digital-twin.md`, `intel-results/fidelity/` |
| calibration of look-ahead values | `abi/arbiter.py` `Config.calibration`, preset `calibrated` | no (off by default) | values VERIFIED better (bias +0.070 -> +0.011); as a decision rule REJECTED (H2) | `docs/evaluation-6.13.md` |
| deep path (async, latest-only, deadlines, stale rejection, restart, adaptive budget) | `abi/deep_path.py` | no | VERIFIED in CRForge soak: fast path p95 +0.08 ms; 10 fault tests | `docs/deep-path.md` |
| fast value estimator | `scripts/value_estimator.py` | no | REJECTED (agreement 0.631 < 0.689 keeping the model) | `docs/verified-knowledge.md` |
| verified-knowledge lifecycle | `abi/knowledge.py` | no (offline only by design) | VERIFIED by tests (needs independent evidence; contradicted lesson rejected) | `tests/test_abi.py` |
| no-leakage dataset | `scripts/abi_dataset.py` | offline | VERIFIED: seed overlap refused, sha256 manifest | `intel-results/dataset/v1` |
| robust arbiter (6.12.0) on new seeds and matchups | `abi/arbiter.py` preset `robust` | no (shadow) | VERIFIED in CRForge: +0.734 [0.520, 0.946] tower margin per game vs the model | `docs/evaluation-6.13.md` |
| live play with any ABI component | - | - | NOT RUN (needs DANIEL's approval and a Training Camp shadow session) | - |

## 2. Architecture index (what each new piece reads and who calls it)

```
screen frame -> perception (frame_cache.small shared by elixir / king_hp / card_recognition; card_forms cache)
             -> CR-Bot worker proposal -> CrBotPlayer -> touch            (LIVE path, unchanged except the caches)
                                     \-> abi.move_contract (watch only)
recorded rows / CRForge seat view -> abi.state.StateTracker -> BattleState (frozen, revision, facts)
   BattleState -> abi.opponent (elixir, hand) -> abi.candidates -> abi.counterfactual (CRForge forks) -> abi.arbiter
   BattleState -> abi.twin.DigitalTwin.build (CRForge battle from seen plays; shadow research only)
   fast path: submit(BattleState) -> abi.deep_path.DeepPath worker -> result_for(BattleState) (stale -> refused)
offline: scripts/abi_dataset.py -> intel-results/dataset -> scripts/value_estimator.py (rejected)
         decision records -> abi.knowledge (hypothesis -> validated -> evaluated -> approved by a person)
evaluation: scripts/twin_fidelity.py, fork_calibration.py, deep_path_soak.py, phase_h_report.py, perf_observatory.py
```

## 3. Dependency map

| module | imports | needs at run time |
|---|---|---|
| `perception/frame_cache.py` | numpy, cv2 | nothing new |
| `abi/state.py` | `abi.opponent`, `abi.cards`, `spatial.board`, `abi.shadow` tower table | app Python only |
| `abi/deep_path.py` | stdlib (threading, time) | nothing |
| `abi/knowledge.py` | stdlib | nothing |
| `abi/twin.py` | `royale.simulation`, CRForge (`abi.runtime.ensure_crforge`) | CRForge venv `C:/AI/crforge-venv` (Java); not in the frozen app |
| `abi/arbiter.py`, `counterfactual.py` | CRForge forks | same |
| scripts `abi_dataset`, `twin_fidelity`, `fork_calibration`, `phase_h_report` | CRForge | same |
| `scripts/value_estimator.py` | numpy | any Python |

No package was installed or upgraded in any shared environment. No new third-party dependency.

## 4. Model compatibility matrix

| model / data | version used | changed? | used by |
|---|---|---|---|
| YOLO detectors (CR-Bot worker) | as installed in 6.12.0 | no | live vision |
| CR-Bot policy | as installed | no (CC BY-NC: not copied, not modified) | live play |
| card-form embedder | as installed | no (only cached by exact face bytes) | live hand reading |
| Original AI board net (`sim.policy("board")`) | 6.12.0 | no | opponent and rollouts in CRForge |
| FirstLight (`fl:general`) | 6.12.0 | no | opponent in Phase H |
| CRForge tables | 17.456.261209 | no | all simulation |
| `assets/royale/pro.json` | 6.12.0 | no | ABI ordering hints (licence: none declared, do not redistribute) |
| `assets/royale/atlas.json` | 6.12.0 | no | defence spots (balance 16.635) |

No weight file changed; no FP16/INT8/TensorRT; no quantization.

## 5. Performance report

Frame pipeline (Phase A, `scripts/perf_observatory.py`, same worker, recordings replayed, warm frames, one run each,
`intel-results/perf/`):

| recording | frames | 6.12.0 p50 / p95 / p99 ms | 6.13.0-dev p50 / p95 / p99 ms |
|---|---|---|---|
| LDPlayer `tc1_late.mkv` | 176 | 135.2 / 149.3 / 197.0 | 124.9 / 133.8 / 175.6 |
| phone `phone_late.mkv` | 228 | 192.6 / 226.0 / 271.4 | 142.4 / 164.2 / 233.5 |

Policy inference p95 13.5 -> 9.3 ms and 12.4 -> 9.0 ms. The detector stage measured 14.3 -> 32.3 ms p50 on the
LDPlayer run and 15.9 -> 14.1 on the phone run; the detector code is unchanged, so this is INCONCLUSIVE (machine
load), and the frame totals above already include it. One run per configuration: VERIFIED for these recordings, not
a distribution over runs.

Gates: fast-path p95 +<=5 ms: frame pipeline -15.5 / -61.8 ms, deep thread +0.08 ms (VERIFIED). No p95 regression
> 10%: none. No p99 regression: frame p99 lower on both; deep thread +0.2 ms p99 (+3%, within noise), the battle COPY
of the soak harness fails it and is not allowed live (`docs/deep-path.md`). BattleState update p95 0.11 ms.

Decision latency in CRForge (Phase H, three configurations running at once): model 2.9 ms p95; robust 296 / 410 ms
p95 / p99; calibrated 301 / 409. The look-ahead is far over a live frame budget: any live use goes through the deep
path, never the fast path (INFERRED from these numbers).

## 6. Regression report

- Full suite (`Clash-Farmer-AI-dev/.venv`, offscreen, no ADB, no CUDA): see `intel-results/tests/final.log` (numbers
  in the changelog entry). The 11 tests skipped there need CRForge's Python; run from `tests/` with
  `C:/AI/crforge-venv`: `test_crforge_battle`, `test_firstlight_sim` 15/15 OK (193 s). No test was turned into a skip.
- Shadow changes nothing: deep-path soak 8/8 battles identical actions; `tests/test_unified_integration.py` shadow
  returns the base play; Phase B: seed 3001 old vs new tree same outcomes (one wall-clock budget abstain, timing).
- Close / restart: 4 open -> battles -> close cycles, one thread after every close, RSS flat after the first cycle;
  `close()` ends a 5 s job within 0.5 s; dead worker restarts twice then reports unhealthy.
- Replays: perception rows identical before and after the caches (375/375, 238/238).

## 7. Integration guide (nothing below is done; each step needs DANIEL's approval)

1. Install the candidate only beside the stable install (folder copy), never over it. Rollback = start the stable
   install; nothing is shared but `C:/AI` data folders, which the candidate does not write.
2. The only live difference is the frame caches. To run them on the first account, a Training Camp session with the
   candidate and a comparison of `perf_observatory` on its recording.
3. ABI stays SHADOW. Wiring the robust arbiter live needs: the deep path (never the fast path), a live BattleState
   from vision, a twin that passes C1-C3 under real vision noise (it does not today), and a Training Camp shadow
   session showing the same gain. Until then the 6.12.0 statement stands: CRForge evidence only.
4. Calibration, the twin and the value estimator stay off (REJECTED or failed gates).

## 8. Integration round (2026-12-08, after c3e8c4b)

Status words as above. Evidence files under `C:/CoC_Bot-ccr-d344ab20-onpy71/intel-results/v613/`.

### What changed in the code
| change | where | live? | status |
|---|---|---|---|
| BattleState in SHADOW inside the live worker, after the answer is sent; checks to `battle_state.jsonl` | `abi/live_shadow.py`, `model_worker.py` | yes, shadow (decides nothing; `CF_BATTLE_STATE_SHADOW=0` turns it off) | VERIFIED on recordings |
| detector class flicker vote per unit; detections off the arena dropped | `abi/state.py` | shadow | VERIFIED: identity switches 10 -> 6, off-board units 6 -> 0 (two recordings) |
| twin: troops read on the river rows moved to the nearest legal row | `abi/twin.py` | no | VERIFIED: refusals under tile noise 29% -> 12.5%, all noise 46% -> 39%; C1-C3 still FAIL |
| async deep path deciding (robust arbiter off the fast path) | `scripts/async_arena.py` | no (CRForge) | VERIFIED in CRForge: +0.755 dev, +0.645 [0.009, 1.255] fresh |
| value estimator second attempt (two-stage gate) | `scripts/value_estimator.py --gated` | no | REJECTED (= keeping the model, 0.689) |

### Frame pipeline, 3 interleaved runs per config (`perf/ab_report.json`; medians of runs, warm frames)
| recording | 6.12.0 p50 / p95 / p99 ms | 6.13 caches | 6.13 caches + shadow | capacity fps (1000/p50) |
|---|---|---|---|---|
| LDPlayer tc1 (176 frames) | 132.7 / 150.4 / 193.7 | 125.0 / 135.4 / 175.2 | 126.5 / 137.0 / 175.1 | 7.5 -> 7.9 |
| phone (228 frames) | 186.7 / 222.1 / 284.0 | 146.4 / 176.4 / 233.0 | 142.4 / 164.8 / 230.9 | 5.4 -> 7.0 |

Readings (outcome, decision, elixir, hand, next card, tower HP, every unit name and box) identical frame by frame in
all 18 runs. CPU p50 ~130-145%, RSS max ~3.2 GB, GPU p50 31-50%, VRAM max ~2.6 GB: no config differs beyond run
spread. Shadow cost in the real worker: 0.14-0.15 ms p50, 0.20-0.26 ms p95 a frame. The LDPlayer detector stage reads
14 -> 32 ms: cProfile shows torch cuda_synchronize 0.15 -> 2.69 s while CPU resize 6.1 -> 2.9 s and the card embedder
4.2 -> 2.4 s, so the detector now waits for GPU work the slower CPU used to hide (frame total lower). NOT measured:
real FPS and end-to-end frame age (recordings have no receive time), live Training Camp.

### Accuracy of what the shadow reads (recordings; INFERRED as accuracy, VERIFIED as consistency)
No ground truth labels exist for these recordings, so accuracy is not measured; consistency is: elixir OBSERVED on
186/186 and 232/238 frames (6 ESTIMATED after a missing read), no stale fact at snapshot time, longest a kept unit was
unseen 1.3 s (dropped at 1.5 s), towers within 0..1, no enemy information beyond the screen (the row is the input).

### Stability
Start -> battle frames -> stop file, twice: exit 0, stopped within 0.8-1.0 s, 0 leftover processes, shadow summary
written (`stop/stop_cycles.json`); 18 perf runs + 2 profile runs exited 0. Full suite 645 passed / 11 skipped; the 11
pass in CRForge's Python (15/15, 277 s). Unchanged since 6.12.0 (git diff): Qt UI, model manager, CrBotPlayer, touch,
FirstLight/Everlight, crforge_view, i.e. card selection, command execution, Start/Stop, F9 emergency stop.

### Comparison asked for (CRForge results are not game results)
| system | live? | evidence |
|---|---|---|
| 1. 6.12.0 | stable install | reference |
| 2. 6.13 performance only | candidate | frame p95 -10% / -21..26%, readings identical |
| 3. + unified BattleState | candidate, shadow | no decision change; cost 0.2 ms p95 |
| 4. + opponent belief | shadow | Brier 0.124 -> 0.057; feeds no decision |
| 5. + robust engine (blocking) | NOT live-capable | CRForge +0.73 / +1.22 / +0.87; p95 146-604 ms on the fast path |
| 6. + async deep path | off live | CRForge +0.755 / +0.645, fast path +0.6-0.8 ms p95 |
| 7. all accepted together | live = 2 + 3; CRForge = 6 | live decisions unchanged from 6.12.0 |
