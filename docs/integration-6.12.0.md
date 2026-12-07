# 6.12.0 integration guide: what is joined, what is live, what is shadow

Date 2026-12-07. Branch `local/unified-6.12.0` (worktree `Clash-Farmer-Unified`). Parents: 6.11.0 `adb7531`
(`local/crbot-hog26-validation`) and ABI `4083cd5` (`local/advanced-battle-intelligence`); merge `4657386`.
Read with `docs/integration-6.11.0-with-abi.md` (the first account's analysis, still accurate) and
`docs/advanced-battle-intelligence.md`.

## 1. What runs where

| Component | Live game | Simulator (CRForge) | State |
|---|---|---|---|
| CR-Bot v0.5 decisions (`model_worker`, `cr_bot_runtime`) | yes | no (needs screen detections) | unchanged |
| CR-Bot 9:16 board (`perception/board_space.CrBotBoard`) | yes, 9:16 frames only | - | ACTIVE (coordinate fix, phone frames unchanged) |
| 6.11.0 card control (`crbot_play`, staged select/deploy) | yes | - | ACTIVE as in 6.11.0 (NOT RUN in game) |
| Action contract from CR-Bot moves (`abi/move_contract`) | yes, watch only | - | ACTIVE, changes no decision |
| Opponent tracker 9:16 layout (`cr_battle_capture`) | yes | - | ACTIVE |
| Spatial layer (`royale/spatial`) | shadow review only | evaluation scripts | SHADOW |
| ABI engine (`royale/abi`: state, opponent, candidates, look-ahead, arbiter) | not wired (see 3) | `scripts/abi_*.py` | SHADOW by default (`PRESETS["shadow"]`) |
| Knowledge store (`abi/knowledge`) | - | `abi_arena.py --knowledge` | records only; lessons need a person |
| Original AI, Native Brain | unchanged | Board policy is the ABI base model | unchanged |
| FirstLight / Everlight | unchanged | opponent for held-out tests (`--opponent fl:<key>`) | unchanged |

## 2. Evidence for the ABI engine (CRForge only, base model = Original AI board net)

Paired against the same model without the engine, same seeds and seats. Tower margin = tower life taken - lost.

| Test (held out: seeds 3000+, never used to tune) | games | base | full | robust |
|---|---|---|---|---|
| vs FirstLight general (an opponent the forks never simulate), hog:native + native:hog | 8 each | margin -2.28, 0 wins | +0.74 [0.14, 1.43], 1 win | +0.64 [0.24, 1.17], 0 wins |
| vs Board, hog:pekka_bridge_spam, golem_beatdown:hog, rg_fisherman_cycle:lavaloon | 18 each | 6 wins | +0.80 [0.35, 1.26], 11 wins | +0.82 [0.42, 1.21], 12 wins |
| 13 scripted scenarios x 3 decks x 2 situations (scenario score) | 78 each | 0.014 | +0.063 [0.031, 0.098], 36 better / 17 worse | +0.078 [0.031, 0.139], 38 / 11 |

Development sets (seeds 1-5 matches, 1000+ scenarios) were mixed: matches +0.8..1.0 vs the rollout model itself;
scenarios full -0.009 [-0.073, 0.052], spatial heuristic -0.037 [-0.058, -0.018] (harmful: off), robust +0.046
[-0.019, 0.11]. Calibration on 3,367 held-out decisions: forks expect 0.083 more than happens (mean_abs 0.138); 594
"strategy" errors (observed below expected by > 0.15), no execution failure, 0 refused plays, every action confirmed.
Latency per decision (robust): p50 1.0 ms (no look-ahead needed), p95 130 ms, p99 182 ms, max 283 ms; CPU only, RSS
~410 MB, no VRAM. Recommended configuration if enabled: `robust`.

Why it stays SHADOW anyway: every number above is the simulator. The live game cannot run it yet (section 3), and
nothing in the app plays the Board policy in CRForge for the user except training, where changing a model's own moves
would change what it learns. Enabling it is a decision for DANIEL after a live shadow log exists.

## 3. Wiring the engine live (not done)

1. A builder `BattleState -> CRForge battle` (StateTracker.from_vision exists; the CRForge side does not): place the
   seen units, towers, elixir, hand into a fresh `CRForgeBattle`. Without it the look-ahead has nothing to fork.
2. The arbiter sits BEFORE `CrBotPlayer.offer` and hands it an ordinary proposal `{card, x, y, slot}` (screen
   fraction via `Geometry.tile`); it never taps (F9 / Stop keep one gate). Base model for live = the model the user
   started (CR-Bot proposals), not the Board policy.
3. Run it in shadow (`Config.shadow=True`) and log `would` next to CR-Bot's move for whole Training Camp sessions.
4. The 120-260 ms look-ahead must run off the capture thread (a worker like `model_worker`), with the budget abstain.

## 4. Rules kept from both accounts

- One decision path: the engine returns a play or abstains to the model; it never taps.
- Every tap goes through `CrBotPlayer` gates; the contract only watches.
- No hidden information in forks (unseen enemy cards are our guess; known leak: real enemy elixir, INFERRED).
- No weights changed, no training started; lessons in the knowledge store wait for a person.

## 5. Rollback

- Installed copy: `C:\CoC_Bot-ccr-d344ab20-onpy71\backup-pre-6.12.0-merge-2026-12-07\ROLLBACK_to_6.11.0.ps1`
  restores `installed-6.11.0-src` over the Desktop install's `src`.
- Git: tags `installed/6.11.0-3d886f0`, `restore/pre-merge-crbot-adb7531`, `restore/pre-merge-abi-4083cd5`;
  `all-branches.bundle` in the same backup folder.
