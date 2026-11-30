# MISSION 015 — Simulator numerical correctness (research copy)

Branch `research/mission-012`, base `b79be14`. **Production unchanged** (`d758bd4`). The bot still uses `src/royale/sim.py` exactly as before.
Environment: Linux, Python 3.13.18, CPU. Hashes of `sim.py` and the variant are in `results/mission015_results.json`.

**Commands (all exit 0):**
```
python3 -B research/mission-012/scripts/mission015.py . research/mission-012/results/mission015_results.json
python3 -B -m unittest research/mission-012/tests/test_sim_numerics.py -v     # 7 tests OK
```

## 1. Mechanisms found in `step()` / `run_to()` (code reading + targeted tests)
| # | Mechanism | Effect at coarse dt | Addressed in variant A |
|---|---|---|---|
| M1 | cooldown remainder discarded (`cd = max(0, cd-dt)`, then `cd = hit`) | the attack period rounds **up** to a multiple of dt → fewer hits | ✅ remainder carried (`cd -= dt`, `cd += hit`; several hits per step allowed) |
| M2 | deploy-wait remainder discarded (`wait -= dt; continue`) | units start acting up to one dt late | ✅ the leftover part of the step is used to act/move |
| M6 | **floating-point cooldown accumulation**: after k subtractions `cd ≈ 1e-16 > 0`, so the attack slips one step | BASE lands **8 instead of 9** hits in 10 s at dt 0.2 and 0.1 (analytic test) | ✅ fixed by the carry (it no longer depends on an exact zero) |
| M3 | move-then-attack in separate steps | first hit delayed by up to one dt after reaching range | ✗ not changed (kept to measure the residual) |
| M4 | units killed earlier in a step still act in it (`alive` computed once) | order-dependent extra actions | ✗ not changed |
| M5 | building lifetime checked once per step | expiry late by up to dt | ✗ not changed |

**Variants:**
- **A** = isolated copy `sim_experimental/sim_variant_a.py`. Every change is marked `[A]`; the diff is about 20 lines.
- **B** = the unchanged baseline sub-stepped at ≤ 0.05 s.
- **Reference** = A at dt 0.003125. BASE at the same dt gives **identical** results in all 6 scenarios, so the correction changes no physics, only the step-size bias.

## 2. Error vs cost (6 scenarios: the 4 from Mission 014 + Pekka vs Giant + Musketeer duel; 12 s; mean of 5 timed runs)
| dt | BASE mean HP error / max tower error / ms | **A** | B (sub-step 0.05) |
|---|---|---|---|
| **0.4** (default) | **75.3** / 0.03 / 0.67 | **0.0 / 0 / 0.75** | 0.0 / 0 / 4.74 |
| 0.2 | 50.8 / 0.03 / 1.24 | 0.0 / 0 / 1.32 | 0.0 / 0 / 4.94 |
| 0.1 | 40.5 / 0.03 / 2.56 | 10.3 / 0 / 2.66 | 0.0 / 0 / 5.06 |
| 0.05 | 0 / 0 / 5.50 | 0 / 0 / 5.29 | 0 / 0 / 5.04 |
| 0.025 | 0 / 0 / 10.17 | 0 / 0 / 11.51 | 0 / 0 / 9.68 |

**Per scenario, BASE at dt 0.4:** S1 170, S2 158, S3 62, S4 62 (plus 3% tower damage error), S5 0, S6 0.

**Reading the table:**
- **Variant A removes the measured error at the default dt for about +12% CPU** (0.75 vs 0.67 ms).
- Sub-stepping (B) also removes it, but costs **about 7×** (4.74 ms).
- Variant A's one residual is S3 at dt 0.1 (one Valkyrie hit, 62 HP). This is consistent with the untouched M3/M4 ordering effects and is **documented, not fixed**.
- **Deploy test** (Knight from (9,28), 3 s; distance walked): BASE 1.660 at dt 0.4/0.2 and 1.752 at 0.1. A is **1.844 at every dt**, equal to the fine-step value.

## 3. Regression tests (`research/mission-012/tests/test_sim_numerics.py`, 7, all pass)
- **Variant A:**
  - hit count equals the analytic count at dt 0.4 … 0.025;
  - coarse (0.4) equals the fine reference in S1, S2, S4;
  - same limit as the baseline at fine dt;
  - deterministic;
  - no non-finite values, dead units or over-heal over 60 s.
- **Baseline (documented defects, pinned):**
  - loses one hit at dt 0.1 (M6);
  - coarse differs from fine.

  These two tests will fail when the baseline is fixed, which is intended: they flag the change.
- Determinism: 3 runs give 1 hash for both BASE and A.
- Consistency: 0 violations in 60 s for all scenarios.

## 4. Limits and claims
- **No real-game fidelity claim.** This is numerical self-consistency only: a coarse step now matches the same model's fine-step limit.
- 6 scenarios. M3, M4 and M5 remain. The variant is **not** wired into the bot.
- A production change would be a separate, reviewed decision:
  - port the `[A]` changes to `src/royale/sim.py`;
  - re-run the brain fixtures and `tests/`;
  - follow the Mission 002/003 CI gates.
- Whether it changes the brain's actual choices is not yet measured (the next experiment).
