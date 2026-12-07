# Clash Farmer (Royale) changelog

Newest first. Versions before 6.10.0: `git log` and the AI-Knowledge-Base handoff notes.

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
