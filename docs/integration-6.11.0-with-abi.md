# 6.11.0 ↔ Advanced Battle Intelligence: integration points

Date 2026-12-07. This side: branch `local/crbot-hog26-validation`, head `3d886f0` (6.11.0), installed, not pushed.
Other side: `Clash-Farmer-ABI`, branch `local/advanced-battle-intelligence`, head `2dfd6fc` plus uncommitted work
(arbiter, knowledge, abi_arena, scenarios, predict_eval). Both start from `030c1e8` (6.10.0).

## 1. Overlap

- Files changed on both branches since `030c1e8`: **none** (VERIFIED, `comm -12` of the two file lists).
- ABI does not import any 6.11.0 module. It only *names* two of my behaviours in docstrings:
  `action_diagnosis.py` ("confirmed ... as royale.crbot_play.observe") and `spatial/validation.py`
  ("execution: the first account's layer").
- So a merge is textual-conflict-free. The risks are semantic, listed in section 5.

## 2. Files changed in 6.11.0 (since 6.10.0)

| Area | Files |
|---|---|
| Decision → card control | `src/royale/crbot_play.py`, `src/royale/touch.py` |
| Arrows | `src/qt_ui/live_moves.py`, `src/qt_ui/screens/royale_ai_screen.py` |
| Training / FirstLight | `src/royale/firstlight_sim.py`, `league.py`, `sim_train.py`, `sim_session.py`, `bridge.py`, `crforge_view.py` |
| UI | `src/qt_ui/components/crforge_lab.py`, `screens/royale_engines_screen.py`, `training_help.py` (new), `i18n.py`, `src/version.py` |
| Tests | new `test_card_control.py`, `test_match_compat.py`; changed `test_bridge.py`, `test_simulation_screen.py`, `test_royale_model_manager_layout.py` |

Not changed in 6.11.0: `observation_contract.py` (`proposal_target`), `screen_geometry.py` (`Geometry`),
`model_worker.py`, `cr_battle_capture.py`, all of `perception/` and `spatial/`.

## 3. Decision path (live game)

```
model_worker  -> event {outcome: "proposal", decision: {card, x, y, slot}}
royale_model_manager._answer
  -> CrBotPlayer.observe(event)         confirms moves in doing/unconfirmed (slot shows another card)
  -> CrBotPlayer.offer(event, frame)
       check(): gates, in order: emergency stop, playing off, no proposal, unknown/already played/stale frame,
                 portrait screen, measured layout (9:16 or 20:9), target in arena (proposal_target + Geometry),
                 hand visible, card in hand and ready, elixir >= cost, too soon after last play,
                 tap queue busy ("the last play is still being sent", new in 6.11.0)
       _staged(): tap card  -> state "doing", selected
                  wait SELECT_SECONDS (1.2 s) -> tap tile -> wait CONFIRM_SECONDS (2.5 s)
                  confirmed -> "done"; not -> "unconfirmed"
       let-go: stop / F9 / timeout / 2 waits / invalidation -> re-tap card (only if input still allowed),
               state "cancelled" with why
  -> dispatch.tap  (touch.FastTaps.tap over scrcpy, else AdbTaps.tap); every tap refused when halted or disabled
```

Plain two-point dispatch (no `tap`) still uses the old pair path, now with the same states.
Multi-action: the player keeps a queue only when the model really returns more than one action
(General: 200/200 single; Everlight: 2/104 doubles). Staged control: unit-tested only, **NOT RUN** in game.

## 4. Move record (my "contract") vs ABI's Action Contract

My move dict (in `CrBotPlayer.moves`, deque of 6; also written to the bot's `.move.json`):
`{t, card, card_at, target, tile, slot, dry, confirmed, state, why, changed, sent}`
with `state` ∈ `planned, doing, done, cancelled, unconfirmed, dry`.

ABI `perception/battle_memory.Action`: states `proposed → validated → planned → executed → confirmed | failed | cancelled`,
with `fail(at, layer, why)` where layer ∈ perception / coordinate / strategy / execution.

Mapping (one-way, my state → ABI state), proposed for the merge:

| 6.11.0 | ABI |
|---|---|
| (passed `check()`) | validated |
| planned | planned |
| doing (taps sent) | executed |
| done | confirmed |
| unconfirmed | failed, layer `execution` (ABI's `action_diagnosis` then splits "touch not taken" vs wrong play) |
| cancelled | cancelled (why kept) |
| dry | no ABI state: keep out of the contract |
| refused by `check()` | failed: layer `coordinate` (target outside arena), `perception` (hand / frame), `execution` (stop, busy) or `strategy` (elixir, card not ready) |

Recommended join: one adapter that builds an ABI `Action` from each move record when its state changes
(in `CrBotPlayer._state`). No change to ABI's state machine and no change to my gates.

## 5. Merge risks and order

1. `royale_ai_screen`: 6.11.0 renamed `pane.move` → `pane.moves` (list) and added `_moves()`; anything new
   that reads `pane.move` must use the list.
2. `live_moves.paint_all(p, moves, ...)` draws by state. If ABI wants to draw its own plans/actions, feed
   move-shaped dicts with the states above (or map ABI states back), don't add a second painter.
3. ABI arbiter: today it runs in the simulator (`abi_arena`). Live, it must sit **before**
   `CrBotPlayer.offer` and hand it a normal proposal `{card, x, y, slot}`; it must not tap by itself,
   so F9 / Stop / halted keep their single gate.
4. Coordinates: ABI's `board_space.Board` / `farmer_tile` vs my `proposal_target` + `Geometry`.
   Both must give the same tile for the same point before ABI coordinates replace mine; add a test on
   `fixtures/royale_board/ldplayer_towers.json` comparing them.
5. `cr_battle_capture.py` changes only on ABI (33+/5-): take it as is.
6. Order: merge ABI into a new branch from `3d886f0`, run the full suite (538 + ABI tests), then the adapter
   (point 4 of section 4), then a Training Camp test only with DANIEL's OK.

Rollback for 6.11.0: tag `installed/6.11.0-3d886f0`, bundle `clash-farmer-6.11.0.bundle`,
backup `backup-installed-6.9.74-2026-12-06/before-6.11.0`.
