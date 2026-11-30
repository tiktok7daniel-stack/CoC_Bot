# MISSION 017 — Research architecture decision

Base `12b4ab7`, branch `research/mission-012`. **Production unchanged** (`d758bd4`). No experiments were run in this mission. Every fact cites an earlier, published mission (M0xx). Section 3 is a **proposal**, not a measurement.

## 1. Verified evidence, consolidated
| # | Fact | Source |
|---|---|---|
| E1 | The production base detector is **SudhishNeel v8**, byte-identical (sha256 `af0046fc…`). The user's 0.918 model is a fine-tuned derivative | M007, M008 |
| E2 | The user-model validation is **contaminated**: estimated ≈72% synthetic `hf_` frames; synthetic backgrounds drawn from val frames; per-frame (not per-match) split | M008 (code + PC report) |
| E3 | v8 ONNX on the Yogurt v2 test split (108 images, 44 shared classes, 222 GT): **mAP50 0.286, recall@0.45 0.221**. Preliminary; training overlap unknown; labels incomplete | M013, M014 |
| E4 | Yogurt v2: 1,137 readable images / 4,311 annotations / 107 classes, CC BY 4.0, counts verified. qv2ap v3 is **unusable** (class names are README text, images mirrored) | M013 |
| E5 | policy.onnx / board.onnx: functional, deterministic, batch-consistent. Published accuracies come from a **moment-level split (leakage)**. Policy play probability rises monotonically with elixir (descriptive only) | M006, M014 |
| E6 | Python sim: deterministic across processes and stable for 180 s. Default dt 0.4 **drops hits** (up to +136% HP error, tower damage 6% vs 3%). Variant A fixes this in 6/6 scenarios at +5% CPU, but makes mutual kills order-dependent. BASE hangs on dt ≤ 0 | M014–M016 |
| E7 | Native engine (ClashRoyaleAi, MIT): functional tests pass in Windows CI. Strength and fidelity unmeasured by us | M006, CI |
| E8 | Licences: SudhishNeel `other` (no terms); Ultralytics weights carry an AGPL stamp; FirstLight Apache-2.0 but needs a **modified client** (excluded); KataCR code MIT, frames from YouTube | M004, M007, M014 |
| E9 | Perception latency on CPU: v8 detect ~110 ms per image; units ~73 ms; full look ~150–200 ms. The last PC field logs show ~80 ms per look on the RTX 4060 (historical) | M006, M013, M001 |
| E10 | No real-game fidelity or win-rate evidence exists for any decision component | all |

## 2. Component decisions (detail and evidence in `manifests/component_decisions.json`)
| Layer | Component | Decision | Main evidence |
|---|---|---|---|
| Perception | v8 detector (SudhishNeel lineage, user fine-tune) | **RESEARCH** | E1–E3: works, but quality is unproven and the licence is unclear |
| Perception | units model (BuildABot) | **KEEP** (fallback) | runs; AGPL stamp noted |
| Perception | hand classifier | **RESEARCH** | 99.5% self-reported on own test pictures |
| Perception | side model + HSV team colour | **KEEP** | unit tests on synthetic and real frames |
| Perception | external candidates (v9/v10, DINOv2, RF-DETR, KataCR) | **BLOCKED** | pickle-only and/or unclear licence; Omo not verifiable |
| State | UnitTracker (Kalman + Hungarian) | **KEEP** | 107 vision checks; tracker tests |
| Temporal memory | tracker history + replay memory (`memory.py`) | **RESEARCH** | functional; never evaluated against outcomes |
| Imitation | policy.onnx / board.onnx | **RESEARCH** | E5: leaky metrics; needs a game-level split |
| Simulation | Python sim BASE | **KEEP** (reference; bot dependency) | E6 |
| Simulation | Variant A | **RESEARCH** | E6: fixes the dt bias; the M4 symmetry issue is open |
| Simulation | Variant B | **KEEP** (numerical reference) | E6: correct at every dt, ~6× cost |
| Simulation | native engine | **RESEARCH** (Windows) | E7 |
| Agents | FirstLight CR / Zero | **BLOCKED** | E8: modified-client engine |
| Offline eval | profiler, Yogurt eval script, sim tests, replay/match benchmarks | **KEEP** | M005B, M013–M016 |
| Offline eval | the trainer's own val metric | **REPLACE** (as evidence) | E2: contaminated; keep the trainer, stop using its val as a quality claim |

No component is declared superior to another. **REPLACE** is used only where the evidence shows the current *measurement* is invalid.

## 3. Minimal independent research prototype (proposal)
**Goal:** an offline loop that can produce **comparable numbers** for every layer without the official client.

```
recorded frames (Yogurt test, CC BY)                → Perception eval  (mission013_yogurt_eval.py: same code for every model)
public replays, game-level held-out split          → Imitation eval   (policy/board: card top-k, tile-within-1 by game)
fixed synthetic scenarios + Variant B as reference  → Simulation eval  (mission016.py + test_sim_numerics.py)
side-swapped seeded matches (native engine, Win)    → Decision eval    (benchmark_royale_matches.py: win rate + 95% CI)
```

**Principles:**
- one script per layer;
- inputs pinned by SHA-256 in `manifests/`;
- results as JSON on this branch;
- a decision is never made from a single-image or author-reported number.

## 4. Acceptance criteria
Full detail in `manifests/research_acceptance_criteria.json`:
- **Perception:** same test set and preprocessing for both candidates; mAP50 and recall@0.45 on shared classes **and** full-coverage AP; ≥ 20 instances per reported class; overlap status recorded; ONNX/safetensors only; licence cleared before any adoption.
- **Imitation:** game-level split; card top-1/top-3 and tile-within-1 with 95% CIs; no game in both train and test.
- **Simulation:** coarse = fine reference on every regression scenario; mutual-kill symmetry; termination on every input; ≤ 2× CPU of BASE.
- **Decision:** ≥ 200 side-swapped seeded matches per comparison; win rate with a 95% CI that excludes 0.5 before claiming a difference.

## 5. Shortest remaining research path (no training, no new downloads)
1. **Simulation (here):** two-phase damage in Variant A, which fixes the M4 symmetry. Then the brain-decision impact study at dt 0.4 vs Variant B on the existing brain fixtures.
2. **Perception (Windows):** run `mission013_yogurt_eval.py` on the user's fine-tuned model, same 108 images, for a like-for-like comparison with E3.
3. **Imitation (one authorized download):** rebuild only the *evaluation* of policy/board on IL_Replay games held out by game id. No retraining.
4. **Decision (Windows):** `benchmark_royale_matches.py`, board policy vs search vs rule brain, ≥ 200 matches.
5. **Licence (owner):** send the prepared SudhishNeel permission request (M008). Until it is answered, no new SudhishNeel-derived artifact is adopted.
