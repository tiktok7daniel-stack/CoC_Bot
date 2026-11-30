# MISSION 007 — Research evaluation

**Base:** production `1ab6b84` (unchanged), clean worktree from Mission 006. Nothing was executed from external sources and no weights or datasets were downloaded: metadata (HF API JSON, README/SPEC text), a read-only git clone of one public MIT repo, and local hashing only.

**Correction to Mission 006:**
- HuggingFace **is** reachable from this environment through the HTTPS proxy (`curl` → HTTP 200).
- The earlier "unreachable" came from the web-fetch tool, not the network.
- The SudhishNeel "not found" verdict in Mission 006 is therefore withdrawn.

## 1. Key new evidence
| # | Finding | Evidence | Class |
|---|---|---|---|
| N1 | **The container detector is SudhishNeel's v8, byte for byte.** `/root/.CoC_Bot/models/cr_detector_v8.pt` sha256 `af0046fc…91cfa` equals HF `SudhishNeel/clash-royale-detector/v8/best.pt` LFS sha256 `af0046fc…91cfa` (6,965,162 bytes) | `sha256sum` + HF API `siblings[].lfs.sha256` | VERIFIED |
| N2 | The bot's trainer downloads that exact file as its **base** (`trainer.py:35` `BASE_PT_URL = …/v8/best.pt`) and fine-tunes it. The user's PC model (0.918) is therefore a **derivative of SudhishNeel v8** | source code | VERIFIED |
| N3 | The trainer's "SudhishNeel real-arena frames" are the dataset's **`synthetic_arena`** config (`trainer.py:313`). The dataset README describes it as "real YouTube arena backdrops + real unit cut-outs" (105,000 frames): **synthetic composites** | source + dataset README | VERIFIED |
| N4 | Those frames are written as `hf_<image_id>` (`trainer.py:~352`). `_split` only forces `kcrsyn_/own_/rf_` to train (`trainer.py:292`), so **~12% of the synthetic `hf_` frames enter the "real hand-labelled only" validation set**. This contradicts the trainer's own docstring (`trainer.py:289`). The reported 0.918 / 0.581 are partly measured on synthetic composites | source code | VERIFIED (code). Actual share not measured |
| N5 | The SudhishNeel dataset **does** support an independent split: `bundles/<youtube_id>.tar` (75 videos), `track_labels/<video_id>/`, `video_labels/` (6 videos), and its SPEC says "whole matches are held out (never single frames)" | HF metadata + SPEC.md | DOCUMENTED |

## 2. Corrected external asset register
| Asset | Docs | Downloadable artifacts (seen in metadata) | Model licence | Data licence | Author-reported claims | Independent verification |
|---|---|---|---|---|---|---|
| **SudhishNeel/clash-royale-detector** (HF) | README, 4.2 kB | `v5`–`v9/best.pt` (YOLOv8n, ~7 MB), `v10/best.pt` (YOLOv8s, 22.7 MB), `crop_classifier/model.pt` (DINOv2-S, 88.5 MB) + `classes.json`, `predict.py` | **`license: other`, no terms stated** | — | "phone-frame mAP50" v8 0.839 / v9 0.825 / v10 0.792; v9/v10 187 classes; crop classifier 75.2% on held-out videos (93.5% at conf ≥ 0.7), 82.8% on later grades | only N1 (identity). Accuracy not reproduced |
| **SudhishNeel/clash-royale-detection** (HF dataset) | README 18 kB, SPEC, LABELLING | `synthetic_arena` (105 k frames), `bundles/` 75 videos (4.1 GB), `track_grades`, `track_labels`, `video_labels` (11,107 label files, 6 videos), archive | — | **`license: other`, no terms stated**; "fan-made, not affiliated with Supercell"; frames come from YouTube videos | 208 classes, 173 with real-match labels, 26,496 trusted unit tracks in 65 videos; whole-match holdout | the split design is documented, not verified |
| **Roboflow Universe** `omo-8vsfr/clash-royale-qv2ap-q6gag` | page HTTP 403 to automated fetch; API 401 (needs a key) | **BLOCKED** | unknown | unknown | unknown | needs a Roboflow key (the user adds it) or manual inspection |
| **Clasher** (`samdickson22/clash-simulator`, = "Clasher") | README; MIT; HEAD `4e36207a` (2026-10-23); 6,128 .py files; Python engine (reference) + Rust core (PyO3) | source; `checkpoints/`, `datasets/` folders present; README says some research artifacts "are not distributed in Git" | MIT (code) | unclear (recordings not distributed) | **fidelity vs 577 recordings of the "native 15.535 client":** units within ¼ tile 72.3% train / 74.5% val, HP exact 80.5% / 81.1% (RoyaleSim: 78.8%); search bot pool average 0.901 in RoyaleSim; Python↔Rust parity 574/577 | not reproduced (no execution). Recording provenance ("native client") needs review against our no-modified-client rule |
| **KataCR** | GitHub README | weights on Google Drive | MIT (sidebar) | dataset MIT (labels); frames from YouTube | — | none |
| **FirstLight CR** | GitHub README | checkpoints in repo | Apache-2.0 | IL_Replay | 122 cards; 252,238 replays | none; engine needs an APK build |
| **FirstLight Zero** | GitHub README | `firstlight-zero-v50…v1500.pt` | Apache-2.0 | — | "v1450 to use", 1.17 M params | none; same engine question |
| IL_Replay (HF) | reachable via the proxy (not re-read this mission) | 252 k replays | — | licence not yet read | — | — |

## 3. Simulators (ours)
| | Python `royale.sim` | Native `clash_royale_env` (vendored ClashRoyaleAi) |
|---|---|---|
| Role | placement comparison in the live brain | engine search + match benchmarks |
| Determinism | **VERIFIED** (Mission 006 E3a: two runs identical) | author-reported (deterministic, 10 ticks/s) |
| State transitions | plausibility only (Hog → tower −8.9%; a Cannon pull prevents damage); 24 spell/brain + 2 Minion/Giant regressions pass | CI functional tests pass on Windows (run 46438103996) |
| Mechanics | documented in its header: lanes/bridges, building targeting, 5.5 sight, splash, tower ranges | author: 132 cards + 41 evos, deploy time, King activation, elixir phases; **unsupported:** spell crown-tower damage reduction; one known collision defect |
| Fidelity to the real game | **unmeasured** (self-described as "not a copy of the game") | **unmeasured by us**. Note Clasher's measured 72–75% unit-position agreement for its own engine shows how far even calibrated sims are from exact |

No fidelity claim is made for either simulator.

## 4. Evaluation readiness
| Comparison | Executable now? | Tool |
|---|---|---|
| user detector vs SudhishNeel v8/v9/v10 vs KataCR on a **video-disjoint** set | **BLOCKED**. Needs (a) the user's model (Windows), (b) authorized download of SudhishNeel `video_labels` / trusted track labels for videos **not** used in our training, (c) the class map 174 ↔ 187/208 | `YOLO.val` + the Mission 005B fair-comparison rules |
| policy / board held-out | **BLOCKED** (IL_Replay download not authorized) | build scripts with a game-level split |
| decision stack win rates | **Windows only** | `scripts/benchmark_royale_matches.py` |
| Python sim vs native engine agreement | **Windows only** (native `.pyd`) | a scripted scenario run in both. No tool exists; a small fixture would be needed |

Nothing here changes runtime behaviour.

## 5. Licensing blockers
1. **SudhishNeel model and dataset: `license: other` with no terms.** Our production detector is fine-tuned from it (N2), and the trainer downloads it at runtime. Redistribution rights are **unknown**: an owner decision or a question to the author is needed.
2. **Ultralytics AGPL stamp** on all our YOLO weights (Mission 004).
3. Roboflow dataset licence unknown (blocked).
4. Clasher code is MIT. Its "native client" recordings raise a game-client question; do not adopt them without review.

## 6. Windows requirements
Reuse Mission 005B §11.3:
- A (model hashes): it would show whether the user's base also equals `af0046fc…`.
- B/C: read-only.
- D: activation, needs authorization.

Then:
```powershell
.\.venv\Scripts\python.exe scripts\benchmark_royale_matches.py --matchups 8
```
Prerequisites: the repo venv, the native engine `.pyd` for its Python (shipped), and the Clash Farmer app closed. It plays offline simulated matches only.

## 7. Recommended next research experiment
**Measure N4.** Rebuild the trainer's val list on the user's PC, read-only (`%USERPROFILE%\.CoC_Bot\royale_train\val_list.txt`), and count the `hf_` (synthetic) vs `kcr_` (real) entries. Then re-score the user's detector with `YOLO.val` on the **real-only** subset.
- It needs no download and no training.
- It answers directly how much of the 0.918 comes from synthetic frames.
- After that, with authorization: download SudhishNeel `video_labels` for videos absent from our training as the first independent test set.
