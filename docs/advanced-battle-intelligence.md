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
- 20:9 grid: measured in section 9 (neither PHONE nor the 20:9 profile fits; nothing changed on the phone path).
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

## 8. Spatial intelligence: placement validation, knowledge and shadow review (commits `91d9c17`, `380095e`)

Everything works in Farmer tiles (x from the left, y from our back edge), the convention `royale.brain`,
`assets/royale/pro.json`, `assets/royale/atlas.json` and `royale.simulation` already share; CR-Bot cells are converted by
`board_space.farmer_tile`. No new coordinate system, no new placement data built: the existing sources are read.

- `royale/spatial/tactics.py`: tower coverage, enemy reach (air/ground), the threat's path down its lane and whether a
  building pulls it (geometric approximation; the simulators measure the outcome).
- `royale/spatial/validation.py`: per placement, which of four layers failed: vision (card not in the hand seen,
  state older than 1 s), coordinate (cell/tile/tap disagree, off the board), strategy (deploy zone: CR-Bot's own masks
  or Farmer's zones, tested equal to `Brain.legal` on all 576 tiles; the pocket after a tower falls), execution (from
  `action_diagnosis`: the game did not take it). A spell that reaches nothing seen is a warning, not a failure.
  Passing says the game can take the play where the model meant it, not that it is good.
- `royale/spatial/knowledge.py`: four sources, never merged into one number: frequency (pro.json, 252k games: how
  often, not how well), simulated (atlas.json, royale.sim), observed (own sessions: landed tile and whether the game
  took it; that is execution success, the sessions do not record what a play achieved, so no win rate is derived),
  opponent tracker tiles (section 10). Versioned (content hash), split by session (crc32 % 4 == 0 is test).
- `royale/spatial/shadow.py`: reviews every proposal (validation, situation: the deepest enemy troop at or past the
  bridge, alternatives from each source, verdict) and never changes the decision. Verdicts: invalid (layer named),
  insufficient_info (fallback: the model's choice stands), agrees, differs_from_simulated, differs_from_common,
  placement_irrelevant (the atlas loses as much with this card on its best tiles as with no card: the card choice is
  the question, not the tile).
- `scripts/royale_spatial.py` (shadow / knowledge / cases / matrix), `scripts/crforge_placement_eval.py` (CRForge,
  its own Python, time budget per case), `scripts/crforge_placement_compare.py`.

### Shadow review on four recordings (VERIFIED, replays of the original 6.10.0 `030c1e8` and of this branch)

| recording | proposals | original: validation | fixed: validation | fixed: verdicts |
|---|---|---|---|---|
| tc1 (LDPlayer TC) | 180 | 180 coordinate faults | 180 pass | 97 differs_from_common, 82 placement_irrelevant, 1 differs_from_simulated |
| tc1_late (LDPlayer TC) | 181 | 181 coordinate faults | 181 pass | 99 / 72 / 10 |
| phone_late (20:9) | 137 | 137 pass (warnings) | same (phone path untouched) | 21 agrees, 21 differs_sim, 21 irrelevant, 58 differs_common, 16 insufficient |
| hog26 (20:9) | 488 | 488 pass (warnings) | same | 90 agrees, 91 differs_sim, 73 irrelevant, 209 differs_common, 25 insufficient |

Review time p50 0.06 ms, p95 0.09-0.21 ms, p99 0.12-0.47 ms (data loaded once at start; the first review was 66 ms
before that). A replay never changes the hand, so CR-Bot repeats one card (Ice Spirit on the TC recordings): the
verdict counts describe these replays, not play quality.

### Is a different tile better? Measured in CRForge (VERIFIED in simulation only)

Sanity check, Hog Rider dropped at our left bridge: no defence costs 0.52 of a tower; a Cannon at (5,10), (8,9) or
(3,11) costs 0 (it pulls the Hog); a Cannon in the back corner (1,3) costs 0.31 (no pull), as in the real game.

Matrix: 12 threats (10 measured: Mini P.E.K.K.A is not in CRForge) dropped at our left bridge x the Hog 2.6 deck's 5
defending troops/buildings; tiles: CR-Bot's habitual tile for that card (its most used landed tile in the recorded
sessions), the atlas's 2 best, the players' commonest answer. 55 cases, 11 where no tile changes the outcome.

| tile source vs CR-Bot's habitual tile | better | equal | worse |
|---|---|---|---|
| atlas (royale.sim's best) | 18 | 31 | 35 (+5 tiles CRForge refused) |
| players' commonest (pro.json) | 10 | 22 | 6 |

| rule (mean tower life lost per defence, 55 cases) | |
|---|---|
| no defence | 0.432 |
| CR-Bot's habitual tile | 0.214 |
| always the atlas tile | 0.249 (worse) |
| always the players' commonest | 0.202 |
| best of the three, measured in CRForge for the situation | **0.170 (-21%)** |

Reading: the atlas's tiles do not transfer to a second engine (royale.sim vs CRForge disagree); the most common tile
is a safer default than the "best simulated" one; a measured choice among a few candidates is what helps. A case
takes 0.06-0.13 s (4 seeds, 4-6 tiles). With the threat on a fixed tile CRForge plays the same battle for every seed,
so each tile is one outcome. None of this is measured in the real game.

## 9. The 20:9 grid (VERIFIED on two phone recordings, 238 and 626 frames, 1216x2688)

Tower detection box centres in board rows, against the LDPlayer reference (whose grid fits the game, section 1):

| | princess to princess (game: 19.1 on the reference) | mean row error |
|---|---|---|
| CR-Bot PHONE | 20.96 rows (10% stretched) | 1.28 |
| screen_geometry 20:9 profile (KataCR's phone constants) | 18.85 rows | 1.09 (a near-uniform ~1 row shift) |

The scale finding uses phone data only. The shift (profile rows ~1 lower than the reference: a fit
row = 1.014 * profile_row + 0.88) is INFERRED: it assumes box centres sit on the same rows on both screen shapes.
Nothing on the phone path is changed (it is the user's device and the first account's area). The validator treats a
tap mismatch on 20:9 as a warning until a grid is verified there. Proposed: a phone Training Camp frame with tower
footprints checked by eye, then a measured 20:9 profile.

## 10. Battle memory, belief, action contract, opponent tiles (commit `781af32` + knowledge)

- `royale/perception/battle_memory.py`: `Fact` (value, source, time, confidence, observed/estimated, usable age; a
  stale fact is reported, never silently used), `UnitBelief` (constant-velocity Kalman per axis), `Action`
  (Proposed -> Valid -> Executed -> Confirmed, or Failed / Cancelled; any other move raises).
- Belief vs last seen, predicting each unit 0.4-0.8 s ahead on recorded tracks (`scripts/royale_belief_eval.py`),
  error in tiles, moving units:

| recording | sightings | last seen mean / p95 | Kalman mean / p95 |
|---|---|---|---|
| tc1 | 226 | 0.589 / 0.874 | 0.247 / 0.630 |
| tc1_late | 256 | 0.603 / 0.949 | 0.306 / 0.897 (p99 1.40 vs 1.25: worse tail) |
| phone_late | 263 | 0.720 / 1.150 | 0.319 / 0.800 |

  A GRU/RSSM belief is not started: the simple one halves the error and the remaining tail is detection jitter.
- Opponent tiles from the tracker (4 replays, 23 plays): 5 are troops on our half, which cannot be drop tiles while our
  towers stand (first sighting after walking: Dark Prince x2, Mega Knight, Skeleton Army, Firecracker); the other 18
  are `drop_or_first_seen` (the tracker uses the deploy clock when it saw one and does not export which).
- Own sessions in the knowledge: 9 CR-Bot sessions, 147 plays sent, 8 cards (7 train / 2 test sessions). Too few for
  per-card heatmaps with useful confidence: the knowledge keeps counts and confirmation per tile and says so.

## 11. Open

- Real-game confirmation of any of this: NOT RUN (no live play in this task).
- Live use of the spatial layer: NOT wired into the decision path; shadow only (logs from replays).
- A CRForge check at decision time (0.06-0.13 s per situation offline) needs a running JVM next to the app: proposed,
  not built.
- RoyaleAPI placement heatmaps: no public placement API is used; pro.json (IL_Replay, 252k games) is the frequency
  source already in the repository.

## 12. Battle intelligence engine `royale.abi` (commits `2dfd6fc`, `a3fa41c`, `10d045e`)

One decision path around a base model (today: Clash Farmer's Original AI board net, `simulation.policy("board")`):

```
view -> StateTracker (state.py) -> base model -> Arbiter._decide:
          reject_invalid -> pending plan step? -> candidates.generate -> Lookahead.run (CRForge forks)
          -> evaluate.score per fork -> accept unless an alternative beats the model by `margin` in every fork
       -> contract.Action (validated -> executed -> confirmed | failed[layer]) -> knowledge record
any exception / fork refused / over budget  ->  "abstain": the model's own play goes out
```

| module | what it holds |
|---|---|
| `state.py` | `BattleState` (time, phase, elixir now and rate, hand with readiness, units with velocity, life, target, confidence, observed/estimated flag, towers, crowns, opponent model, provenance). `StateTracker.from_crforge` (what a seat is shown) and `from_vision` (dedupes double detections < 0.6 tile, carries unseen units 1.5 s as *estimated*, never as seen). |
| `opponent.py` | Seen cards, elixir estimate **with uncertainty** (clock minus plays), cycle rule (last 4 played not in hand), unseen-card guess from pro.json, threat odds, style. Every number is a probability or a range. |
| `cards.py` | Roles, reach (air/ground), answers to a threat, deck profile (siege / beatdown / cycle / bridge_spam / control) with its own elixir reserve and attack threshold: decks are not all played like Hog 2.6. |
| `candidates.py` | The model's play, waiting, the same play 1 s later, other tiles (atlas, pull, in front, spell lead), other cards that can hit the threat, two-step plans (answer + support, defend + counter). Pruned to `limit` (8). |
| `counterfactual.py` | CRForge forks of the battle **as our seat knows it**: unseen enemy cards re-dealt from OUR guess, own random seed, common random numbers across candidates, base-model rollouts after the plan window; budget-limited, raises `ForkError` to abstain. |
| `evaluate.py` | Tower life both ways (king x1.5), crowns and result (+-5), elixir (0.03 per elixir), units left on the board by value, lane; 8 strategy modes reweighting them (urgent_defense ... build); worst-fork risk term. |
| `arbiter.py` | Configurations to switch components on one at a time; shadow mode; plans with cancel conditions (opponent played, step impossible, threat gone); audits on new forks; expected-vs-observed per decision. |
| `knowledge.py` | Append-only decision records with versions, build/eval split by seed, lessons only from confirmed build records, accept/revert with history; the engine never reads them back. |

### Search choice

Policy rollout with paired candidates (one step of policy improvement, Bertsekas) instead of MCTS/beam search: at 8 s
horizon a fork costs ~6 ms per candidate, so 8 candidates x 2 forks fit in ~150 ms (p50); MCTS would need hundreds
of forks per decision for the same depth. The candidate list is the pruning; the margin + all-forks-agree rule is the
confidence gate.

### Hidden information

Forks deal the opponent's unseen cards from our guess (never their real cards) and drop their unseen commands
(crforge_env `fork_from`, seat = ours). Known leak, INFERRED: the fork keeps the enemy's real elixir (CRForge's docs
are silent). The opponent model's elixir estimate is not yet written into the fork.
