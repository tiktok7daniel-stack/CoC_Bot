# Clash Farmer Ultimate 7.0.0-dev

Branch `local/ultimate-7.0` (from 6.13.0-rc `c11847a`, backup tag `backup/pre-ultimate-c11847a`). Not pushed, not
installed over the stable version. Every number below was produced by a script in this repository; the label says
how far it reaches. No real match was played for 7.0 (emulator tests were deferred).

Labels: **VERIFIED** measured here (CRForge or offline) · **RECORDED** read from real sessions · **EXPERIMENTAL**
built and tested, not active live · **NOT RUN** · **REJECTED**.

## 1. Architecture (one path, screen only)

```
Capture (ADB / MuMu screen) -> Vision (YOLO detectors, card embedder, OCR) -> Tracking (UnitTracker)
  -> BattleState (abi/state.py, SHADOW live) -> Card knowledge (royale/card_intel.py, one table for all)
  -> Opponent (abi/opponent.py + abi/deck_guess.py) -> Projectiles (abi/projectiles.py, SHADOW)
  -> Model (CR-Bot / Native / Rule Brain / FirstLight) -> Tactical (brain, abi/candidates, arbiter)
  -> Validation (legal tiles, spatial) -> Action Contract (abi/move_contract.py) -> touch
  -> Replay / Knowledge (session_log, match_history, replay_center, evidence)
```
No game memory is read, nothing is injected, the APK is untouched. Nothing new acts on the game: the projectile
and opponent-deck parts feed the shadow and the UI only.

## 2. Component matrix: RoyaleMind (read-only reference) vs Clash Farmer

RoyaleMind folder counts, re-verified (all equal to DANIEL's): 1,119 entries / 1,018 files; 82 live_client .py; 400
PNG; 13 ONNX; classic-tables characters 514, buildings 151, spells_other 27, rarities 6; arena detector 526 classes;
official-hand-reference 262; hand_templates 138; showcase-decks 184 (172 base, 126 with evo, 95 with hero);
cards-16.635.8 145 cards; deck-ranking 20.

| RoyaleMind part | Licence | Clash Farmer counterpart | Decision |
|---|---|---|---|
| Memory readers (pc_memory, mumu_memory, combat_fields, projectiles decode, deployment-timing ELF probe) | none | screen vision only | **not adopted** (forbidden: memory reading) |
| Server inference (remote_policy, access_client), keys | none | every model runs locally | **not adopted**; no keys, no accounts |
| Arena detector (526 classes), licensed-model.json | protected | YOLO detectors (BuildABot MIT, own training) | **not adopted**; licensed-model.json is not runnable weights |
| Hand templates 138 / official hand reference 262 | none | card_embedder.onnx + embeddings (BuildABot MIT) | **not copied**; ours kept |
| crforge_mask, enemy_view (ports of CRForge) | Apache-2.0 origin | CRForge itself (`royale/simulation.py`) + our legal-tile check | used at the source (CRForge), no port copied |
| classic-tables (514 / 151 / 27 / 6) | none | CRForge tables 17.456 + RoyaleFish 16.635.1 (Apache-2.0) | **ours**: `card_intel.json` (153 rows, 123 playable) |
| cards-16.635.8 (145 cards) | none | `card_intel.json` (cost checked against 17.456) | ours is wider and version-checked |
| showcase-decks (184) | none | `assets/royale/decks/meta_decks.json` | **compositions only** (8 ids + evo/hero slots: game facts); no names, ranks or win rates copied |
| deck-ranking (20) + sweep win rates | none | `deck_support` + CRForge evidence | **not copied**; our own evidence column |
| ABCurves (mouse motion) | MIT / CC BY 4.0 | ADB taps | not needed (no mouse) |
| RapidOCR PP-OCR ONNX | Apache-2.0 | elixir digit CTC (BuildABot MIT), own HUD readers | not adopted now: no measured gain shown; candidate for a later A/B |
| UI, logo, artwork | none | Ultimate shell (field green + crown gold, own layout) | **own design**, nothing copied |

## 3. What 7.0 added, and the evidence

| Area | What | Label | Evidence |
|---|---|---|---|
| Cards | `card_intel.json` + `royale/card_intel.py`: 153 rows, 123 playable, 45 evolutions, 25 hero abilities; game 16.635.1 checked against 17.456; 5 conflicts each with the value kept and why | VERIFIED | `scripts/build_card_intel.py` |
| Cards | Fix: Dart Goblin / Dark Prince had each other's id and stats (the brain thought Dart Goblin was melee) | VERIFIED | `tests/test_ultimate_knowledge.py` |
| Cards | Fix: Goblin Hut 5->4, Barbarian Hut 7->6 (RoyaleFish 16.635 and CRForge 17.456 agree) | VERIFIED | same |
| Cards | Fix: Void / Rune Giant / Spirit Empress had id 0 (no picture, decks unsupported) | VERIFIED | same |
| Decks | 184 meta compositions; CRForge plays **184/184** exactly, one random battle each, **0 faults** (24.7 s) | VERIFIED (runs, not strength) | `scripts/eval_meta_decks.py` |
| Decks | Compatibility over 686 decks: Fully 3 · Experimental 3 · Requires Training 680 · Unsupported 0; evidence apart | VERIFIED (rules on facts) | `royale/deck_support.py` |
| Projectiles | Landing hypotheses along the flight line; 29 CRForge throws: landing error at loss mean 0.45-0.58, max 1.73 tiles; impact time error max 0.27 s; mid-flight top-1: normal 1.0, deep 0.0 (top-2 0.8), side 0.375, short 0.0 (top-2 0.5) | VERIFIED (CRForge only) | `scripts/projectile_eval.py` |
| Projectiles | Same module in the live shadow: guesses logged, nothing played | EXPERIMENTAL | `abi/live_shadow.py` |
| Opponent | Deck hypotheses from 625 known decks, leave-one-out on 172 decks x 3 orders: hidden cards named right 0.413 / 0.447 / 0.499 / 0.499 after 2/3/4/5 seen vs pro.json 0.379 / 0.380 / 0.364 / 0.349; top archetype 0.60-0.69 | VERIFIED (offline) | `scripts/opponent_eval.py` |
| Replays | Repeated problems -> JSON test cases (no self-change); 4 repeated problems found in the 20 sessions | RECORDED | `royale/replay_center.py` |
| UI | 13 pages (Dashboard, Play, Deck Library, Card Database, AI Models, Training Lab, CRForge & Simulation, Live Intelligence, Match History, Replay Analysis, Knowledge Center, Performance Monitor, Device & Settings), light/dark | VERIFIED offscreen (both themes, every page built) | UI smoke |
| Timing | `fine_clock` (perf_counter on monotonic's scale): 100 ns instead of 15.6 ms resolution | VERIFIED (resolution only) | a sharper clock makes timings exact; it does **not** make inference faster |
| Live | Real matches with 7.0 | NOT RUN | - |
| Earlier | BattleState / twin / deep path live: SHADOW; twin fails its gates; value estimator and calibration | EXPERIMENTAL / REJECTED (6.13) | `docs/release-6.13.0-dev.md` |

Tests: `QT_QPA_PLATFORM=offscreen ... pytest tests` -> 677 passed, 11 skipped, 0 failed (7.0 adds
`test_ultimate_knowledge.py`, `test_ultimate_projectiles.py`, `test_ultimate_centers.py`).

## 4. Known limits (not hidden)

- Deep Goblin Barrels cannot be told from normal ones before they pass the tower (no aim on screen): top-2 only.
- Side throws whose line passes the king tower get no "side" hypothesis until late (top-1 0.375).
- The projectile numbers are CRForge's; vision has not been measured on real projectile frames yet.
- Model compatibility "Fully Supported" exists only for the Hog 2.6 and Native decks; every other deck needs a
  trained model (Training Lab, Train button on the deck).
- The card numbers are level 1 (RoyaleFish 16.635.1); costs changed in 17.456 are kept at 17.456 with both shown.
- RapidOCR was not adopted: no A/B measurement was run.
- Training (specialist / generalist / self-play / curriculum) uses the existing Training Lab and sim_train
  checkpoints and resume; no long training was run for 7.0; no model was replaced.

## 5. Re-running the evidence

```
python scripts/build_card_intel.py
python scripts/import_deck_set.py <showcase-decks.json>
C:/AI/crforge-venv/Scripts/python.exe scripts/eval_meta_decks.py
C:/AI/crforge-venv/Scripts/python.exe scripts/projectile_eval.py OUT.json
python scripts/opponent_eval.py OUT.json
python scripts/build_ultimate_package.py "<Desktop>/Clash Farmer Ultimate" --replace
```
