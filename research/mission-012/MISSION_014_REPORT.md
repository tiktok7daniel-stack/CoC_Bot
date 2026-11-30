# MISSION 014 — Offline intelligence and simulation validation

Branch `research/mission-012` (base `5278546`); production `ccr-d344ab20-onpy71` = `d758bd4`, unchanged.

**Environment:** Linux, Python 3.13.18, CPU only.
- `sim.py` sha256 and `cards.json` sha256 are in `results/mission014_results.json`.
- Commands, exit 0 for both:
  - `python3 -B research/mission-012/scripts/mission014.py <repo> research/mission-012/results/mission014_results.json`
  - `python3 -B research/mission-012/scripts/mission013_yogurt_eval.py <repo> <yogurt_dir> research/mission-012/results/mission013_yogurt_eval.json`

## 1. Evidence-integrity fix (Mission 013)
- `mission013_yogurt_eval.py` no longer hard-codes the model identity. It reads SHA-256 at run time from the evaluated files:
  - model `b9c39616c68c090809f3…`
  - class map `8d3f3d4d25d39903…`
  - annotations `d1bcbffdc3a1e0a9…`
- Arena calibration now goes to a **temporary directory**, so no file is written in `~/.CoC_Bot`.
- **Re-run:** all metrics are identical to Mission 013 (mAP50 0.2858, recall@0.45 0.2207, same per-class values). The result stays **preliminary** and is **not an independent benchmark**.

## 2. Python simulator (`royale.sim`): measured
Four fixed scenarios (S1 Hog + Giant vs Cannon + Musketeer; S2 Knight mirror at a bridge; S3 Skeleton Army vs Valkyrie + Fireball; S4 Minions + Balloon vs towers), 12 s each.

| Property | Result | Status |
|---|---|---|
| **Determinism / reproducibility** | 3 separate processes × 4 scenarios: identical state hashes, equal to the in-process run | PASS |
| **Numerical stability + state consistency** (180 s, default dt, checked each second: finite values, inside the arena, no dead unit kept, HP ≤ max, tower fractions in [0,1], towers never heal) | **0 issues** in all 4 scenarios | PASS |
| **Time-step convergence** (dt 0.4 → 0.0125, reference = 0.0125) | converged by **dt ≤ 0.05** in all 4 scenarios | measured |
| Error at the default dt 0.4 | S1 their HP **+16.4%**; S2 both knights **137 HP vs 58** (+136%); S3 our HP **+11.1%**; S4 their HP +9.1% and **our right tower damage 6% vs 3%** | **finding** |

**Interpretation:**
- HP moves in whole-hit steps, so coarse dt **drops attacks**: damage is under-counted.
- In S4 the error reaches **tower damage**, a quantity the brain's placement comparison relies on.
- No winner flipped in these 4 scenarios, but a flip in other cases cannot be ruled out.
- **Fidelity to the real game: not measured. No claim.**

## 3. Component comparison
| Component | Verified functional | Published metric | Independently measured | Unverified / missing |
|---|---|---|---|---|
| **policy.onnx** | loads, deterministic, finite, batch-consistent; valid probabilities (M006) | test card top-1 0.541, play 0.771 (leaky moment-level split) | **behaviour probe:** play probability rises monotonically with own elixir (1 → 0.30, 4 → 0.58, 7 → 0.72, 10 → 0.92) | leakage-free accuracy; any decision quality |
| **board.onnx** | same (M006) | tile top-1 0.200 (leaky) | latency 0.43 ms CPU (M013) | the same |
| **Python sim** | deterministic, stable, consistent; speeds = `cards.json`; bridges; range 7.5 (M011) | none (self-described "not a copy of the game") | dt convergence ≤ 0.05; **default 0.4 biased** | real-game fidelity; 4 cards missing HP |
| **Native engine** (`clash_royale_env`) | CI functional tests pass on Windows | author: 132 cards + 41 evos, deterministic, 715 Catch2 cases | **BLOCKED here** (Windows `.pyd` only) | strength; fidelity; dt behaviour |
| **v8 ONNX detector** (cloud copy) | functional (M006) | SudhishNeel "phone-frame mAP50 0.839" | **Yogurt test: mAP50 0.286 (44 shared classes), recall@0.45 0.221**, preliminary | independent generalisation (overlap unknown) |
| **FirstLight CR** | — | Hog 2.6 specialist "reached Hall of Fame" (author); 252,238 replays | **cannot be assessed** | see §4 |
| **FirstLight Zero** | — | v1460 beats a 16.8M IL model ("Everlight") 97.5% in 40 X-Bow mirror games (author) | **cannot be assessed** | see §4 |

Valid tensors and monotone probes are **not** evidence of intelligent play. No component is selected as a winner.

## 4. FirstLight CR / Zero (READMEs, sha256 `6cd3fda9…` / `4f599411…`)
- **Architecture:**
  - CR: V4 recurrent actor-critic (card features, entity relations, spatial features, recurrent memory); IL on IL_Replay, then PPO self-play with matchmaking and opponent pools.
  - Zero: 1.17 M params, PPO self-play from random weights only, X-Bow 3.0 mirror.
- **Checkpoints:** in-repo `.pt` (CR: General, IL, Hog 2.6, plus Everlight on branch `yes-delay`; Zero: v50…v1500). These are pickles and were **not executed**.
- **Licence:** Apache-2.0 (+ NOTICE).
- **Evaluation:** author-reported only. Zero: 40 games, one mirror, level 11. CR: Hall of Fame claim.
- **Reproducibility blocker (decisive):** both need a native engine built by **modifying and injecting a probe into the "Null's Royale" 15.535.13 client** in a rooted MuMu VM (`build_offline_engine.ps1`, `install_offline_engine.ps1`).
  - That is a modified client and a private-server build.
  - It is **excluded by this project's rules**. They cannot be reproduced or compared here, and their action/observation spaces differ from ours.

## 5. Decision
| Group | Components |
|---|---|
| **Continue independent research** | Python sim (now quantified); policy/board (needs a leakage-free, game-level evaluation); v8 detector (needs the user's model on the same Yogurt set) |
| **Needs validation first** | the native engine (Windows run of `benchmark_royale_matches.py`); whether the brain calls the sim at the coarse default dt and whether that changes its choices (a fixture study; production untouched) |
| **Cannot currently be assessed** | FirstLight CR / Zero (client modification); SudhishNeel v9/v10 (pickle + licence) |

**Smallest next experiment:**
1. Find the dt the brain actually passes to `royale.sim`.
2. Replay the existing brain fixtures at that dt and at dt 0.05, counting how many chosen cards or tiles differ.

This needs no Windows, data or training.
