# MISSION 004 — External asset handoff

For the independent reviewer's external research and Build vs Reuse decisions. Baseline: `MISSION_004_MODEL_BASELINE.md`; methodology: `MISSION_004_EVALUATION_PLAN.md`; formats: `MODEL_AND_ASSET_INVENTORY.md` §4 (not repeated).

## 1. Upstream facts verified this mission
Read from the projects' GitHub pages. "MIT"/"Apache-2.0" come from the GitHub licence sidebar; the LICENSE texts were not read. HuggingFace and ultralytics.com were unreachable from this network.

| Project | Licence (GitHub) | Contents relevant to us | Pretrained weights |
|---|---|---|---|
| Pbatch/ClashRoyaleBuildABot | MIT (sidebar; LICENSE.md returned HTTP 503) | source of `units_M_480x352.onnx`, `side.onnx`, card detector code | README states no training framework and no separate weights licence |
| wty-yy/Clash-Royale-Detection-Dataset | MIT (sidebar) | 154 classes; manually labelled match frames (`part2/<match>/<round>/frame.jpg/.json/.txt`) + 4,654 segments for generation + card/elixir classification sets | — |
| ″ | — | README: the images come from **YouTube or self-recorded videos** | the game imagery itself is not MIT; see §3 |
| wty-yy/Clash-Royale-Replay-Dataset | **no licence shown** | `fast_hog_2.6`, `golem_ai`: replays for offline RL | — |
| wty-yy/KataCR | MIT (sidebar) | detector, generation, offline RL | yes, on Google Drive |
| Jaasssoooonnnnn/FirstLight_CR | Apache-2.0 (+ NOTICE) | native engine, IL/PPO/evaluation, 122 cards, IL data from IL_Replay (252,238 replays / 17.8 M actions) | **yes**: `checkpoints/General`, `checkpoints/IL`, Hog 2.6; "Everlight" on a branch. Needs a game-version-matched offline engine built from the APK |
| Jaasssoooonnnnn/FirstLight-Zero | Apache-2.0 (+ NOTICE) | self-play trainer on a trimmed FirstLight engine | **yes**: `firstlight-zero-v50…v1500.pt`, "v1450 is the one to use", 1.17 M params; engine 15.535.13 not included |
| vegetableleaf/ClashAI | **no licence shown** | IL + PPO for X-Bow "icebow"; RoyaleSim | **not included** |
| VanguardX101/IL_Replay (HF) | not verified (host unreachable) | 252 k replays | — |

## 2. Licensing: the units-model discrepancy (F012)
- **Source code:** BuildABot code is MIT (sidebar). Our NOTICE is correct for the code in `src/royale/vision/`.
- **Weights:**
  - `units_M_480x352.onnx` metadata says "Ultralytics YOLOv10m … AGPL-3.0". That is the Ultralytics exporter's default stamp, so the model was trained/exported with Ultralytics.
  - Ultralytics states that models made with its software fall under AGPL-3.0 unless covered by an Enterprise licence. **That is UNVERIFIED here**, because the page was unreachable.
  - BuildABot states no weights licence. So the weights' licence is **unresolved**: possibly AGPL-encumbered, not established as MIT.
- **Our own detectors** (`cr_detector_v8`, `coc_vision`, hand classifier) are trained and exported with Ultralytics too, and carry the same AGPL stamp.
- **Training data:**
  - KataCR labels and segments are MIT.
  - The underlying frames are Supercell game imagery from YouTube/self-recorded video. Redistributing the images is a separate question from the label licence.
  - We ship no images, only weights and aggregates.
- **Consequence:**
  - Shipping Ultralytics-trained weights inside a distributed app may carry AGPL obligations (source availability for the whole work), unless a licence is obtained.
  - This affects existing and any future Ultralytics models alike. It needs an owner decision or legal review, not an engineering fix.
  - No new assets were redistributed in this mission.

## 3. Compatibility requirements for external assets
1. **Detectors:**
   - ONNX with an Ultralytics `(1, 4+C, N)` or `(1, 300, 6)` head;
   - a names JSON mapped onto the bot's 174 names / `cards.json` ids (KataCR has 154 classes, so a class map with explicit gaps is required);
   - input from a 720×1280 frame, 800 px for the large path;
   - runs on ORT TRT/CUDA/DML/CPU, Windows, Python 3.10–3.13.
2. **Hand classifier:** `(5,3,S,S)` crops of `CARD_CONFIG`, labels `<card>[_ev1|_hero|_hero_ev1]`.
3. **Policies:**
   - our heads are 125 cards × 576 tiles (18×32);
   - FirstLight/Zero use their own observation/action spaces **and their own engine**, so they cannot be dropped into `brain.py` / `engine.py`;
   - comparison is possible only by running both in a shared evaluator (side-swapped matches) or by replay agreement on common replays.
   - FirstLight needs a game-version-matched engine built from an APK. Our rules forbid modified clients, so building from an original APK for offline research needs an explicit owner decision.
4. **Replays:** a converter to `replay_evidence.validated_plays` rows (`kind`, `side`, `card_key`, tick, tile).
5. **Licence:** MIT/Apache preferred. AGPL weights and licence-less repos (Replay-Dataset, ClashAI) cannot be redistributed without clarification.
6. **Evidence:** the same independent battle-disjoint test set as the incumbent (Evaluation plan §7).

## 4. Provisional Build vs Reuse
| Component | Class | Evidence / reason |
|---|---|---|
| User's big detector | **VALIDATE** | self-reported mAP50 0.918, possible temporal leakage; needs W3 |
| Container detector copy | **DEFER** (do not use as evidence) | not the user's model, unknown val |
| Fast detector (YOLO26) | DEFER | weights missing; no need shown while the look time is ~80 ms (6.9.45 logs) |
| Hand classifier | VALIDATE | self-reported 99.5% |
| Units / side models | KEEP as fallback; VALIDATE licence | no metrics, licence unresolved |
| Policy / board ONNX | **ADAPT evaluation** (game-level split), keep weights | leakage-prone scores |
| Native engine | KEEP | CI functional tests pass |
| Tracker / team colour / rule brain | KEEP | tested (Mission 001) |
| Eval tools | REUSE (profiler and bench with methodology fixes; replay/match benchmarks) | §2 of the baseline |
| FirstLight CR / Zero | **DEFER → research candidate** | Apache-2.0, published checkpoints; incompatible action space and engine; APK-built engine raises a rules question |
| KataCR weights | research candidate for detector comparison | MIT, Google Drive, 154 classes, needs class mapping |
| ClashAI, Replay-Dataset | DEFER | no licence; no weights (ClashAI) |
| Retraining of any model | **DEFER** | no comparable evaluation exists yet |

## 5. Final engineering verdict
1. **Credible independent evaluation:** none of the learned models. The engine is only functionally tested.
2. **Unverified:**
   - user big detector (0.918 self-reported);
   - hand classifier (99.5% self-reported);
   - units, side;
   - policy/board (leakage-prone accuracies);
   - every RTX 4060 latency for 6.9.48.
3. **Tools to reuse:**
   - `profile_royale_offline_vision.py` (drop the 4.5 ms target, more frames, per-source percentiles);
   - `bench_royale_vision.py`;
   - `YOLO.val` with per-class output kept;
   - `benchmark_royale_matches.py`;
   - `benchmark_royale_replays.py` / `replay_benchmark.py`.
4. **Missing metrics:**
   - per-class P/R/AP and confusion on an independent set;
   - mAP50-95 recorded;
   - leakage-free policy accuracy;
   - simulator win rates with confidence intervals;
   - GPU p95/p99 per source;
   - VRAM.
5. **Datasets for independent evaluation:**
   - none exists yet; the user's own labelled battle frames (to be created, battle-disjoint) would be the reference;
   - KataCR real frames only after a video-disjoint re-split;
   - IL_Replay held-out **games** for policies.
6. **Do not retrain now:** big detector, hand classifier, policy, board, YOLO26, PPO. No evidence of a deficit, and no comparable evaluation yet.
7. **Prioritize externally:**
   - (a) KataCR detector weights + dataset video ids, for detector comparison and the leakage check;
   - (b) FirstLight-Zero v1450 / FirstLight General, as policy-strength references, given the engine/APK question;
   - (c) the IL_Replay licence and its game ids.
8. **Smallest next experiment:** on the user's PC,
   - W6 (checksums) + W1 (`bench_royale_vision`) + W2 (profiler on ≥ 30 battle frames);
   - about 30 min, no labels, no training.
9. **Needs the Windows RTX 4060:** W1–W3, W5, W6, the user's model files, TensorRT/DirectML timing, and the native engine.
10. **Before any replacement:**
    - the same battle-disjoint independent test set for incumbent and candidate;
    - per-class parity;
    - RTX 4060 p95 within budget;
    - a cleared licence;
    - for policies, side-swapped simulator win rate with a CI plus held-out-game replay agreement.
