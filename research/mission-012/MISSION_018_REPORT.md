# MISSION 018 — Research prototype validation

Branch `research/mission-012`, base `b1afcce`. **Production unchanged** (`d758bd4`). Nothing is wired into the bot.
Environment: Linux, Python 3.13.18, CPU. Module hashes are in `results/mission018_results.json`.

## A. Simulator: Variant A2 (two-phase damage)
**`sim_experimental/sim_variant_a2.py`** is Variant A plus `[A2]`.
- Attacks due within a step are collected from the state at the step start, then applied together at the end of the step.
- Kamikaze deaths are deferred the same way.
- BASE, A and B are unchanged.

| Check | BASE | A | **A2** | B |
|---|---|---|---|---|
| Mutual kill (2 ready Knights, 1 HP; both list orders) | both die, symmetric | **order decides the winner**, not symmetric | **both die in either order, symmetric** | (BASE physics) |
| Analytic hit count (10 s, expected 9) at dt 0.4/0.2/0.1/0.05/0.025 | 9/**8/8**/9/9 | 9 at every dt | **9 at every dt** | — |
| Scenarios exactly equal to their fine reference, dt 0.4 (6 scenarios) | 2/6 | 6/6 | **6/6** | 6/6 |
| same, dt 0.1 | 3/6 | 5/6 | **5/6** (S3) | 6/6 |
| Fine-step limit equals BASE's (6 scenarios) | — | yes | **yes, 6/6** | yes |
| Mean CPU per 12 s run, dt 0.4 | 0.62 ms | 0.66 ms | **0.59 ms** | 5.30 ms |
| Determinism | ✓ | ✓ | ✓ (3/3 identical) | ✓ |

**Result:**
- A2 removes A's simultaneous-event asymmetry (the open M4 issue) without losing A's step-size accuracy, at BASE-level cost.
- **Remaining:** M3 (move-then-attack, the S3 residual at dt 0.1) and M5 (expiry one step late).
- **No real-game fidelity claim.**

Measurement-integrity note: my first symmetry check compared order 0 with the *reversed* order-1 tuple and wrongly labelled A symmetric. It was corrected before publishing: symmetric now means the same outcome in both orders, with identical units treated identically.

## B. Evaluation integrity: can unseen replay groups be identified?
IL_Replay was checked from metadata only, nothing downloaded:
- 52 action parts;
- last commit `059d43a0` on 2026-09-06, earlier than the 2026-11-21 builds, so the data did not change after training;
- the dataset card has **no licence field**.

| Checkpoint | Training selection (code) | Unseen games? | Independent evaluation |
|---|---|---|---|
| **policy.onnx** | `build_royale_policy.py main(n_parts=52)` → `parts(n)` = first n sorted files → **all 52 parts** | **none** (13.7 M moments, consistent with all parts) | **BLOCKED** |
| **board.onnx** | `build_royale_board.py main(n_parts=12, per_part=2500)`, plus `anchor()` on `part-000050` | candidate unseen: parts **000012–000049, 000051** | **CONDITIONAL**: valid only if the build used the defaults. `board.json` does not record the arguments, so membership is reconstructable **under that assumption only** |

A new game-level split was **not** created, because it would not make these checkpoints independent.

## C. Reproducible entry point
`research/mission-012/run_offline_eval.sh [OUT_DIR] [YOGURT_DIR]` re-runs every published experiment (M006, M011, M013–M016, M018), both regression suites and, if given the extracted dataset, the Yogurt detector evaluation.

**Executed end to end:** all 10 steps exit 0.
- `test_sim_numerics.py` 15 OK; `test_sim_a2.py` 6 OK.
- Yogurt evaluation reproduced **mAP50 0.2858 / recall 0.2207** exactly.
- No calibration file left in `~/.CoC_Bot`.

**Missing dependencies:**
- the Yogurt archive and `~/.CoC_Bot/models/cr_detector_v8.onnx` for the detector step (it skips cleanly without them);
- the Windows native engine and the user's models are not covered.

**Fix found by running it:** `mission016.py` still contained the invalid 0.025 s M5 probe; only its JSON had been corrected. The script now uses stride = dt and reproduces "removed one step late" for every dt and variant.

## Commands
```
bash research/mission-012/run_offline_eval.sh out /path/to/yogurt     # everything
python3 -B research/mission-012/scripts/mission018.py . research/mission-012/results/mission018_results.json
python3 -B -m unittest research/mission-012/tests/test_sim_a2.py -v
```

## Limitations
- M3/M5 are unresolved, and there are 6 synthetic scenarios only.
- Board membership rests on an unrecorded assumption. Policy has no unseen data.
- IL_Replay licence: not stated.
- No Windows, GPU, native-engine or user-model evidence.
