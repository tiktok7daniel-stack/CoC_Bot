# MISSION 016 — Simulator final numerical validation

Branch `research/mission-012`, base `278ddfe`. **Production unchanged** (`d758bd4`). Nothing is wired into the bot.

**Environment:** Linux, Python 3.13.18, CPU. Module hashes are in `results/mission016_results.json`.

**Commands (exit 0):**
```
python3 -B research/mission-012/scripts/mission016.py . research/mission-012/results/mission016_results.json
python3 -B -m unittest research/mission-012/tests/test_sim_numerics.py -v     # 15 tests OK (7 old + 8 new)
```

## 1. Implementations, kept separate
| Variant | File | Change |
|---|---|---|
| **BASE** | `src/royale/sim.py` (untouched) | as shipped |
| **A** | `sim_experimental/sim_variant_a.py` | `[A]` cooldown/deploy remainders (M015), plus new **`[A16]` input guard**: `run_to` raises `ValueError` for non-finite or ≤ 0 `dt` and for non-finite `t` |
| **B** | `sim_experimental/sim_variant_b.py` (new, 20 lines) | BASE physics, sub-stepped at ≤ 0.05 s, same input guard |

## 2. Event-ordering limitations (measured against analytic values)
| Item | Result | Status |
|---|---|---|
| **M3** first hit after walking into range (Knight, 4 tiles, analytic 2.30 s) | BASE and A: delay = **one step late** (+0.50 s at dt 0.4, +0.30 at 0.2, +0.20 at 0.1, +0.10 at 0.05, +0.025 at 0.025). B: +0.10 s at dt ≥ 0.05 | **unresolved in A** (by design); B bounds it to ≤ 0.1 s |
| **M4** mutual kill (two ready Knights, 1 HP each, one step) | BASE: **both die** in either list order (dead units still act, which happens to be symmetric). **A: the first unit in the list wins**; the order decides | **A regression in symmetry.** It comes from A's `u.hp > 0` check on attacking. Documented and pinned by a test, not hidden |
| **M5** building expiry (Cannon, life 30 s; stride = dt) | every variant removes it **exactly one step late** (`late_by = dt`), because of the strict `> life` check after the step | unresolved; error ≤ the caller's step |
| Simultaneous spells (Fireball + Arrows on one Knight) | **277 HP in all variants = analytic** 690 − 269 − 144 | PASS |

**Measurement corrections (my own probe errors, fixed before reporting):**
- the first M5 probe polled every 0.025 s and made all dt look identical. It was re-measured with stride = dt; the old method is recorded as invalid in the JSON;
- the spell test first used a wrong card key for the expected value.

## 3. Termination and boundary conditions (each case in a subprocess, 10 s timeout)
| Case | BASE | A | B |
|---|---|---|---|
| `dt = 0` | **HANG** | ValueError | ValueError |
| `dt < 0` | **HANG** | ValueError | ValueError |
| `dt = nan` | silently returns (t = 12) | ValueError | ValueError |
| `dt = inf` | silently returns: **one single 12 s step** | ValueError | ValueError |
| `t = nan` | silently returns (t = 0, nothing simulated) | ValueError | ValueError |
| `dt = 1e-4`, `dt = 100`, t in the past | return normally | same | same |

BASE has **two infinite-loop inputs** (`dt ≤ 0`). Its callers in the bot pass fixed positive constants, so this is a robustness defect, not an observed failure. Pinned by `test_baseline_hangs_on_zero_dt`.

## 4. Convergence and CPU cost (6 scenarios, reference = A at dt 0.003125)
| dt | BASE: scenarios equal to the reference / mean ms | **A** | B |
|---|---|---|---|
| 0.4 | 2/6, 0.73 | **6/6, 0.77** | 6/6, 4.38 |
| 0.2 | 3/6, 1.28 | **6/6, 1.32** | 6/6, 4.34 |
| 0.1 | 3/6, 2.62 | 5/6 (S3), 2.55 | 6/6, 4.15 |
| 0.05 | 6/6, 5.03 | 6/6, 5.11 | 6/6, 4.09 |
| 0.025 | 6/6, 10.22 | 6/6, 10.11 | 6/6, 8.34 |

- All three variants reach the **same fine-step limit** in all 6 scenarios (test).
- **Determinism:** 3 separate processes give the identical hash for each variant.

## 5. Conclusion
- **Suitable for continued numerical research: yes.** The simulator is deterministic, stable and consistent, and all variants converge to one limit. Variant A removes the default-dt bias in 6/6 scenarios at dt 0.4 for about +5% CPU, and both variants reject the inputs that hang BASE.
- **Unresolved limitations:**
  1. M3: first-hit delay of one step in BASE/A.
  2. **M4: A makes mutual kills list-order dependent.** A two-phase damage update would be needed before A could be trusted for close duels.
  3. M5: expiry one step late.
  4. A's single residual (S3 at dt 0.1).
  5. **No real-game fidelity evidence of any kind.**
  6. 6 synthetic scenarios only.
- **Not recommended for production yet.** The M4 symmetry change must be resolved, and the brain-decision impact study (still pending) must be run first.
