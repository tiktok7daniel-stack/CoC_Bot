# Advanced Battle Intelligence: findings and merge notes

Branch `local/advanced-battle-intelligence`, worktree `C:\CoC_Bot-ccr-d344ab20-onpy71\Clash-Farmer-ABI`, from 6.10.0
`030c1e8`. Not merged, not pushed, not installed. Labels: VERIFIED (measured here), INFERRED, NOT RUN.

## 1. Root cause of wrong drop positions on emulators (VERIFIED)

CR-Bot (clash-ai `clashai/neural.py`) places every detected unit on its board, and turns every chosen cell into a tap,
through `clashai.tiles.PHONE`: the grid measured on the user's 20:9 REDMAGIC phone. Clash Farmer passes it 9:16
LDPlayer/MuMu frames unchanged, so the grid is applied to a screen of another shape.

| Measure (2431 recorded 720x1280 frames with all six towers, 8 sessions) | 9:16 profile | CR-Bot PHONE |
|---|---|---|
| tower column error (left / right / king) | within 0.2 | 0.55-0.76 / 0.03 at king |
| princess-to-princess distance (game: 19 rows) | 19.1 | 23.75 |

Visual check on a Training Camp frame (recording tc1, frame 2700): the 9:16 grid meets the fences and towers; PHONE
meets only the river.

Effect on recorded play (`scripts/diagnose_royale_plays.py`, CR-Bot sessions only):
- 147 / 147 plays sent were tapped in another cell than the one chosen: shifts 1 row toward the river with 1 column
  left or right (121), one column (12), one row (12), others (2).
- The same distortion feeds the policy wrong unit positions (inverse of the above), so its choices were made on a
  misdrawn board.
- 69 plays were never confirmed by the game; 54 of them are touches the game ignored (hand and elixir unchanged) in
  two 6.9.97-era sessions. 6.9.98+ sessions confirm 65 of 80. That is the execution layer (first account), not
  perception.

## 2. What changed

- `src/royale/perception/board_space.py`: the spaces named once (frame pixels, frame fraction, board col/row from the
  top, farmer tile); `Board` (from `royale.screen_geometry`'s measured profile); `CrBotBoard` maps a 9:16 frame's
  units into PHONE's layout for the policy and its chosen cells back onto the frame's own board. Identity on 20:9 and
  unknown screens (the phone behaviour is untouched).
- `src/royale/cr_battle_capture.py`: four call sites use it: `arena_units`, `_on_grid`, `observe_contract` (units
  into the observation) and `board_decision` (after `FarmerNeural.analyze`; the old PHONE point is kept in
  `row["farmer_board"]` for audit; `execution_preview.target` follows).
- `src/royale/action_diagnosis.py` + `scripts/diagnose_royale_plays.py`: per sent play, intended cell, cell tapped,
  legality of both (CR-Bot's own deploy masks, called from the installed runtime), confirmation by the game, and
  touches the game ignored. It never infers whether the choice itself was good.
- Tests: `tests/test_board_space.py` (recorded tower fixture, all 576 cells round trip, policy cell = board cell via
  the installed runtime), `tests/test_action_diagnosis.py`. Full suite: 517 passed, 11 skipped before the diagnosis
  tests; the new files add 16 passing tests.

## 3. A/B replay (VERIFIED)

Recording `C:/AI/clash-ai/runs/ld-live-20261206/tc1.mkv` (LDPlayer Training Camp, 625 looks), same worker command
as the first account's `ab97.sh`, base 6.10.0 vs this branch:

| | base | new |
|---|---|---|
| looks / proposals / rejections | 625 / 180 / 6 | 625 / 180 / 6 |
| proposals whose tap lies in the chosen cell | 0 | 180 |
| proposals choosing another cell (better unit positions) | - | 11 of 180 (lane changes) |
| inference ms p50 / p95 | 9.2 / 12.9 | 9.5 / 15.3 (one run each, GPU shared: not a measured slowdown) |

A replay sends no input, so the hand never changes and CR-Bot repeats Ice Spirit: the counts are not play quality.

## 4. Opponent-deployment tracker (commit `a414936`)

`clashai.neural_telemetry` stretches each frame to 1080x2400 and finds the arena with PHONE (`_tracker_arena`), for
the boxes it records opponent plays from and for frame pixels it crops (impact and projectile checks).
`board_space.PhoneLayout` redraws the stretched frame so the board lies where PHONE expects it and moves troop, bar and
clock boxes by the same per-axis map; `phone_layout_tracker` installs it on the tracker's `update` only. Timer,
elixir, tower and health readers keep the frame they had. VERIFIED on a recorded Training Camp frame (river inside
grid rows 15-16, towers on their footprints) and by tests (cell centres, pixels follow boxes, real-frame river).
Replay results: section 5.

## 5. Tracker A/B replay (VERIFIED)

Same recording `tc1.mkv`, base `eed34c6` (policy fix only) vs `a414936` (tracker in the measured layout); opponent
history from each run's `frames.jsonl`:

| opponent play (time left) | base | new |
|---|---|---|
| Giant (2:45) | recorded, no cell | recorded, cell (8, 0) |
| Night Witch (2:35) | recorded, no cell | recorded, cell (8, 0) |
| Balloon (2:25) | **missed** | recorded, cell (1, 14) |
| Dark Prince (2:12) | cell (5, 21) | cell (4, 20) |
| mean opponent elixir estimate | 7.97 | 6.59 |

The Balloon is real: frame 3000 shows it in the left lane at 2:25 with its deploy clock at the left bridge, matching
(1, 14). CR-Bot's 180 proposals were unchanged on this recording. Cell (8, 0) for the Giant and Night Witch is the
tracker's own answer; whether it is the true drop cell is NOT checked (INFERRED: a placeholder when the play is
confirmed away from its clock). The Dark Prince's cell is where the tracker first saw it, not checked either.

## 6. Not changed, still open

- Native Brain's cells are in its own 20:9 picture (`native_layout.restore`); diagnose models one at a time.
- 20:9 PHONE itself is not re-verified here (no phone recording with tower boxes in the logs).
- Real-game confirmation that taps now land where chosen: NOT RUN (no live play in this task).

## 7. Merging with the first account's work

The change touches only `cr_battle_capture.py` (CR-Bot's adapter) and adds new files. It does not touch
`crbot_play.py`, `touch.py`, Live drawing or training. `crbot_play.CrBotPlayer.check` keeps its arena check and taps
`decision["x"], ["y"]`, which are now board points. Steps:
1. `git -C <first worktree> merge local/advanced-battle-intelligence` (or cherry-pick `ef912e2`, `054420a`,
   `a987bd0`, `a414936`, plus this note) after its own work is committed.
2. Run `tests/test_board_space.py tests/test_cr_battle_capture.py tests/test_crbot_contract.py` and the full suite.
3. In Training Camp: one match with CR-Bot, then `python scripts/diagnose_royale_plays.py` on the new session:
   `coordinate_transform` must be 0.
