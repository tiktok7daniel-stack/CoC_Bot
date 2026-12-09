# Clash Royale Bot (ccr-d344ab20-onpy71) — Project Rules

## Project Map
- **Entry point**: `src/royale/game.py:RoyaleBot.run()` → `start_game()` → `battle()` loop
- **Vision pipeline**: `src/royale/eyes.py:Eyes.look()` → `strong_eyes` (YOLOv8 big) + `units` (small) → `UnitTracker`
- **Brain**: `src/royale/brain.py:Brain.decide()` — rule brain + learned policy (`policy.py`) + arena Transformer (`board.py`)
- **Engine**: `src/royale/engine.py` — C++ `clash_royale_env` simulator, 8s rollouts, 80ms budget
- **Recovery**: `game.py:_recover()` — ADB/emulator reconnection with exponential backoff
- **Pre-flight**: `preflight.py:run_preflight()` — assets, ADB, RAM/disk sanity
- **Tests**: `tests/test_phase1_stability.py`, `tests/test_phase2_stability.py`
- **CR-Bot live path (6.11.0+)**: `model_worker` proposal -> `royale_model_manager._answer` -> `crbot_play.CrBotPlayer`
  (gates, staged select/deploy, let go) -> `touch` taps. `abi/move_contract.MoveContract` watches every move state.
- **Board coordinates**: `perception/board_space.py` (CR-Bot on 9:16 frames) built on `screen_geometry.Geometry`
  (one tile per point; `tests/test_unified_integration.py`).
- **Battle intelligence (6.12.0, CRForge only, SHADOW by default)**: `royale/abi/*` (state, opponent, cards,
  candidates, counterfactual look-ahead, evaluate, arbiter, knowledge); spatial layer `royale/spatial/*` (shadow).
  Evidence, what is active and how to wire it live: `docs/integration-6.12.0.md`; changes: `docs/changelog.md`.
- **6.13.0-dev additions (branch `local/intelligence-6.13`)**: live frame caches `perception/frame_cache.py`;
  shadow `abi/state.py` (BattleState), `abi/twin.py`, `abi/deep_path.py`, `abi/knowledge.py` lifecycle. Capability
  matrix, performance and regression report: `docs/release-6.13.0-dev.md`; evaluation: `docs/evaluation-6.13.md`.
  Live worker runs BattleState in SHADOW (`abi/live_shadow.py`, hooked in `model_worker.py` after the answer is sent).
  Async deep path in matches: `scripts/async_arena.py` (mode async4; CRForge only, off live).
- **7.0.0-dev Ultimate (branch `local/ultimate-7.0`)**: one card table `royale/card_intel.py` (+`assets/royale/card_intel.json`,
  `scripts/build_card_intel.py`); meta decks `assets/royale/decks/meta_decks.json` + `royale/deck_support.py`
  (compatibility levels); shadow `abi/projectiles.py`, `abi/deck_guess.py`; `royale/replay_center.py`, `royale/evidence.py`;
  UI pages `qt_ui/ultimate/pages2.py`; package `scripts/build_ultimate_package.py`. Report: `docs/ultimate-7.0.md`.
- **7.1.0-dev web face (branch `local/ultimate-7.1-ui`)**: React app `web/` (built `web/dist`, committed) in
  `qt_ui/web/window.py:WebWindow`; bridge `qt_ui/web/bridge.py`, data `qt_ui/web/api.py`; display pictures
  `royale/display_assets.py` + `assets/royale/display/`; test server `scripts/web_bridge_server.py`. Report: `docs/ui-7.1.md`.
- **Card forms (phase 1)**: `assets/royale/card_forms.json` (built by `scripts/build_card_forms.py`) is the one answer
  per (card id, variant): release / art / vision / simulation; read through `card_intel.forms()`. A form without
  original art is never drawn as the normal picture. Report: `docs/phase1-card-forms.md`. Official links/hashes:
  `assets/royale/official_assets.json` (`scripts/update_official_assets.py`); Supercell pictures are NOT bundled
  (Fan Content Policy: no use with bots) until DANIEL decides.

- **8.0.0-dev Crownlab**: report `docs/crownlab-8.0.md`. CRForge's own window is a child window of Crownlab
  (`qt_ui/web/crforge_embed.py` + `web/src/components/cf/crforge-window.tsx`): never redraw CRForge's battle view.
  Unified Game State `royale/game_state.py`, jobs `royale/jobs.py`, readiness `royale/readiness.py`, startup stages
  `startup_status.py`. Real-app check: `scripts/shoot_crownlab.py OUT [--only] [--crforge] [--window] [--battle]`.

## UI rules (web face)
- One design system: tokens only in `web/src/index.css` (light + dark); shadcn/ui components in
  `web/src/components/ui`, product components in `web/src/components/cf/kit.tsx`. No second component library.
- Icons: Lucide only (SVG, no emoji). Type: Inter (bundled). Motion (`motion/react`): fast (≤0.16 s or stiff springs),
  only where it shows what changed (card drag, slot layout, nav pill, setup steps); `reducedMotion="user"`.
- Nav: Play, Decks, Match history, Setup & settings, then Status and the Lab group. Don't redesign parts DANIEL
  already approved (e.g. the Change mode panel on Play) when asked to polish something else.
- Setup checks `royale/setup_check.py` only read (adb getprop/wm/pm/pidof/screencap): never tap or change settings.
- In-app update: `royale/updater.py` + `scripts/apply_update.py` (committed work of PACKAGE.json's source branch,
  old app kept as `app.previous`, log `~/.CoC_Bot/crownlab_update.log`); a requirements change needs a full rebuild.
- No made-up data: every number comes from `qt_ui/web/api.py` or the pushed state; unmeasured values show "–".
  Actions that need the app say so on the test server, never a fake success.
- Every data view has loading, empty and error states. Display pictures never replace vision/training assets.
- Before committing UI work: `npm run build`, `npx playwright test` (pages x2 themes + axe + flows + sizes, needs
  `scripts/web_bridge_server.py`), `tests/test_web_face.py`. Screenshots go to `../intel-results/v710/screens`.
- Never press Start / Watch / pick_device in automated tests: they open the real emulator chooser.

## Run Commands
```bash
# Run bot (requires LDPlayer + ADB)
python -m src.royale.game

# Run all tests
python -m unittest discover -s tests -v

# Syntax check all modified files
python -m py_compile src/royale/game.py src/royale/engine.py src/royale/eyes.py \
  src/royale/brain.py src/royale/vision/detectors/onnx_detector.py \
  src/royale/preflight.py tests/test_phase1_stability.py tests/test_phase2_stability.py
```

## Non-Negotiable Engineering Rules
1. **Grep before reading** — `grep -rn "symbol" src/` before opening any file
2. **Never repeat a failing command** — diagnose, then change approach
3. **Test real functions** — mock only external boundaries (ADB, ONNX, filesystem, Qt); never bypass the function under test
4. **No bare `except:`** — use specific exceptions, log with context
5. **Fail loud, clear** — missing assets → actionable error with exact path; never silent `{}`/`None`
6. **Zero C++ binary edits** — `clash_royale_env` is compiled; only Python wrappers change
7. **Unit tests must run real code** — `unittest.mock` only for external deps, not the function under test
8. **Token efficiency** — concise output, grep before read, one shot per command

## Branch Discipline
- Work ONLY on `ccr-d344ab20-onpy71` branch
- Version in `src/version.py` (read actual value before working)
- Commit: `royale X.Y.Z: what and why`
- Push directly to branch (no PRs, no force-push)

## Shared project memory (required)
- Repository: https://github.com/tiktok7daniel-stack/AI-Knowledge-Base (main). Local Windows mirror: C:/AI/AI-Knowledge-Base; Obsidian receives updates from that repository.
- At the beginning of each task read Home.md, Clash Farmer Workspace/START HERE.md, Current Status.md and the task-specific research/evidence. Check the actual project branch and version; historical notes may be stale. Never use memory as proof of current test results.
- Work one requested task at a time. Hardware testing is deferred until the user requests it. Preserve local changes and existing weights. Use screen-only methods and authorized isolated testing.
- On completion, record a dated handoff in the knowledge repository with exact commit, version, changed areas, actual test results, limitations and next task. Separate VERIFIED, REPORTED, NOT RUN and PROPOSED. Do not upload secrets, raw logs or personal data. Do not claim a memory update succeeded unless confirmed.
- When explicitly requested, use FreeLLMAPI for sanitized routine summaries/review only after a successful healthcheck and real request; retain difficult engineering and final verification in the primary assistant. Report failures honestly.
- Automated metadata collection is separate from semantic handoffs; never overwrite human research with generated metadata.
