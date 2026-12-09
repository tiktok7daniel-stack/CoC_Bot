# Clash Farmer (Royale) changelog

Newest first. Versions before 6.10.0: `git log` and the AI-Knowledge-Base handoff notes.

## 8.0.0-dev Crownlab look, setup and update (2026-12-09)
- Sidebar like a product: Crownlab logo, Play / Decks / Match history / Setup & settings, live Status, Lab group,
  light grey sidebar and light scrollbars; version and Update button in the footer.
- Setup & settings: 8 read-only checks (all LDPlayer, MuMu and BlueStacks copies, the copy chosen for play, Android,
  screen, Clash Royale installed/open, screen reading, deck, readiness) — `royale/setup_check.py`.
- Match history page (matches, sessions, activity; filters; CSV/JSON).
- Decks: cards are carried by pointer (lift, tilt, spring into the slot, drop on Cards to remove).
- Play: status bar with Start, deck slots, the original Change mode panel kept.
- In-app Update: `royale/updater.py` + `scripts/apply_update.py`.
- Tests: `tests/test_setup_check.py`, `tests/test_updater.py`, e2e drag flow.

## 8.0.0-dev Crownlab decks update (2026-12-09, `local/ultimate-7.1-ui`, local only)

- Deck page (with DANIEL's ChatGPT edits: player cards, deck workspace, Arabic/English play language): Evo / Hero /
  Evo-or-Hero slot ribbons with icons and framed slots; card grid tiles where the card art fills the tile.
- Official pictures verified by SHA-256 in `~/.CoC_Bot/official_art` are used for display (read locally, not
  bundled); Minion Giant now shows its own portrait picture.
- Best decks by game mode (`royale/best_decks.py`, `best_decks` call, `best-decks.tsx`): the 184 meta decks in
  RoyaleMind's order with title, archetype, average elixir and "Tests: X% won" READ from RoyaleMind's install on
  this PC (hash-checked, never copied); only the 1v1 mode exists in that data. Simulator results, not live results.
- Tests 720 passed, 14 skipped; real-window 23 passed, 1 skipped; Playwright 37 passed.

## 8.0.0-dev Crownlab (2026-12-08, `local/ultimate-7.1-ui`, local only)

Full report: `docs/crownlab-8.0.md`. Restore point: tag `backup/pre-crownlab-13f6c84`.
- Renamed Crownlab, no logo; frameless window with theme title bar; real startup stages and splash.
- New sections FirstLight and CRForge; old Training Lab / Simulation pages archived; decks labelled, old prebuilt
  decks archived (not deleted).
- CRForge's OWN visualizer is a child window of Crownlab inside CRForge > Visualizer and FirstLight > Battles (exact
  CRForge look and controls); the redrawn battle canvas is archived.
- Unified Game State (screen vision / seat view / Game Observer), readiness and component versions, simulator jobs.
- Tests 711 passed, 14 skipped; real-window 20 passed; Playwright 35 passed.

## 7.1.0-dev phase 1 part 2: official sources (2026-12-08, `local/ultimate-7.1-ui`)

- `scripts/update_official_assets.py` + `assets/royale/official_assets.json`: official catalog (10 Nov 2026) and
  release notes; 16 of 18 missing pictures found on api-assets.clashroyale.com, downloaded, SHA-256/size checked and
  looked at. NOT bundled: the Supercell Fan Content Policy forbids Supercell Assets with bots/automation software.
- Mirror Evo and Archer Queen Evo confirmed by official release notes; Barbarian King added (Champion, 7, id 26000108
  inferred). Archer Queen Evo and Barbarian King: no official picture link yet.
- Simulator column says "In tables" (release or table rows are not simulator support).
- Tests 700 passed, 11 skipped; Playwright 39 passed.

## 7.1.0-dev phase 1: card art and forms (2026-12-08, `local/ultimate-7.1-ui`, not installed)

Full report: `docs/phase1-card-forms.md`. Restore point: tag `backup/pre-phase1-03ce9e2`.
- One forms registry `assets/royale/card_forms.json` (`scripts/build_card_forms.py`): per (card id, variant) release,
  art, vision, simulation kept apart; release confirmed only when game files AND public art/decks agree.
- 13 confirmed forms without original art no longer show the normal picture as Evo/Hero ("No Evo/Hero art");
  Mirror and Archer Queen evolutions unverified and kept out of automatic play; Minion Giant marked as a screen capture.
- Blue Elixir badge, Champion mark; per-form support table on the Cards page.
- Tests 696 passed, 11 skipped; Playwright 39 passed (+axe); Storybook 12/12.

## 7.1.0-dev Ultimate web interface (2026-12-08, `local/ultimate-7.1-ui`, not released, not installed)

Full report: `docs/ui-7.1.md`.
- Web face (React/TS/Vite in `web/`, loaded from disk in Qt WebEngine, QWebChannel bridge); Qt face kept as the
  workbench and as the fallback (`CF_WEB=0`, or no `web/dist`, or no WebEngine).
- Card forms (Normal / Evolution / Hero) from the card data, champions without hero; deck builder with one tile per
  card and a form chooser; inferred slot limits labelled; deck library deduplicated by cards+forms (686 -> 681).
- Display pictures `assets/royale/display/` (cr-api-assets, Fan Content Policy), separate from vision pictures.
- Emulator tools started without our Qt variables (MuMuManager "no Qt platform plugin" dialog).
- Tests 686 passed, 11 skipped; Playwright 39/39 (+axe); Storybook 12/12.

## 7.0.0-dev Ultimate (2026-12-08, `local/ultimate-7.0`, not released, not installed)

Full report: `docs/ultimate-7.0.md`.
- One card table for all systems (`royale/card_intel.py`, 153 rows, 123 playable, checked 16.635.1 vs 17.456);
  fixes: Dart Goblin / Dark Prince ids+stats swapped, Goblin Hut 4, Barbarian Hut 6, Void / Rune Giant /
  Spirit Empress ids.
- 184 meta deck compositions; CRForge plays 184/184, 0 faults; compatibility levels per deck (`royale/deck_support.py`).
- Projectile landing hypotheses and opponent deck hypotheses: SHADOW only, measured in CRForge / offline.
- Replay centre (repeated problems -> test cases), evidence labels, 5 new UI pages (13 total), package builder.
- Tests 677 passed, 11 skipped.

## 6.13.0-rc (2026-12-08, `local/intelligence-6.13`, not released, version string still 6.12.0)

Integration round on 6.13.0-dev (`docs/release-6.13.0-dev.md` section 8):
- BattleState runs in SHADOW inside the live worker (after the answer; `CF_BATTLE_STATE_SHADOW=0` off); detector class
  flicker vote, off-arena detections dropped.
- Frame caches re-measured: 3 interleaved runs, readings identical in all 18; phone p95 222 -> 165-176 ms, LDPlayer
  150 -> 135-137 ms.
- Async deep path decided whole CRForge matches: +0.755 dev, +0.645 [0.009, 1.255] on fresh seeds; fast path +0.6-0.8
  ms p95. Off live (needs the twin, which still fails its gates).
- Twin river fix (refusals 46% -> 39%); value estimator second attempt rejected.
- Tests 645 passed / 11 skipped (+15/15 in CRForge's Python).

## 6.13.0-dev (2026-12-08, local branch `local/intelligence-6.13`, not released, version string still 6.12.0)

Intelligence architecture phases A-I on top of 6.12.0 `02fc0f9`. Full report: `docs/release-6.13.0-dev.md`.

- LIVE change (the only one): one scaled frame copy shared by the screen readers and a card-face embedding cache
  (`perception/frame_cache.py`). Rows identical on two recordings; frame p95 149 -> 134 ms (LDPlayer), 226 -> 164 ms
  (phone).
- Shadow / offline: immutable `BattleState` with revisions and provenance (`abi/state.py`); opponent hand
  over-confidence fixed (Brier 0.124 -> 0.057); digital twin (`abi/twin.py`, failed its fidelity gates under vision
  noise: not activated); deep path (`abi/deep_path.py`, fast path p95 +0.08 ms); verified-knowledge lifecycle
  (`abi/knowledge.py`); no-leakage dataset; value estimator REJECTED; calibration preset REJECTED as a decision rule.
- Phase H (CRForge, pre-registered): robust arbiter - model +0.734 [0.520, 0.946] tower margin per game, 28 games, new
  seeds; calibrated - robust -0.217 [-0.506, 0.068].
- Tests: 640 passed, 11 skipped (CRForge-only; 15/15 pass in CRForge's Python).

## 6.12.0 (2026-12-07): unified 6.11.0 + Advanced Battle Intelligence

Branch `local/unified-6.12.0` = `local/crbot-hog26-validation` (6.11.0, first account) merged with
`local/advanced-battle-intelligence` (second account), both from 6.10.0 `030c1e8`. No file was changed on both branches;
the merge had no textual conflict. Joins made after the merge:

- CR-Bot's live move records feed the ABI action contract (`royale/abi/move_contract.py`, called from
  `CrBotPlayer._state`): watch only, never taps or gates.
- Tests that the ABI board and the 6.11.0 geometry give the same tile for all 576 tiles (9:16 and 20:9), and that the
  engine in shadow mode plays exactly the model's plays in CRForge (`tests/test_unified_integration.py`).

### From 6.11.0 (first account, commits `907b48e`..`adb7531`)

- CR-Bot card control: tap to select, deploy on the model's next answer, switch, let go, confirm; one tap queue; every
  tap refused after Stop / F9 (`royale/crbot_play.py`, `royale/touch.py`). Staged control: unit-tested, NOT RUN in game.
- Live screen draws every move by its state (planned, doing, done, cancelled, unconfirmed) as a list of arrows
  (`qt_ui/live_moves.py`, `royale_ai_screen.py`).
- Training: both models must know both decks, a failing battle ends alone, heartbeat, run lock, resume after a crash,
  models asked at the same time (`sim_train.py`, `sim_session.py`, `league.py`, `firstlight_sim.py`, `bridge.py`).
- CRForge section: no play-yourself, Show/Hide Details, training options explained (Arabic/English), FirstLight ->
  CRForge sync tests (`crforge_lab.py`, `royale_engines_screen.py`, `training_help.py`, `i18n.py`).

### From Advanced Battle Intelligence (second account, commits `ef912e2`..`4083cd5`)

- CR-Bot on 9:16 emulator frames sees and taps the board it is played on (`perception/board_space.py`, `CrBotBoard`):
  taps landing in the chosen cell 0/180 -> 180/180 on replays. Active (it is a coordinate fix, phone path unchanged).
- Opponent-card tracker reads a 9:16 frame in the layout it measures (`cr_battle_capture.py`).
- Play diagnosis by error source (`action_diagnosis.py`), battle memory with provenance, Kalman unit belief, action
  contract (`perception/battle_memory.py`).
- Spatial knowledge, placement validation and shadow review (`royale/spatial/*`): shadow only.
- `royale/abi/*`: battle state, opponent model, card/deck knowledge, candidates, CRForge counterfactual look-ahead,
  strategy-aware evaluation, arbiter with shadow mode, robust forks, knowledge store; simulator only (see
  docs/advanced-battle-intelligence.md section 12 and docs/integration-6.12.0.md).
