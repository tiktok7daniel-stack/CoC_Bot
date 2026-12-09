# Fidelity and calibration (6.13.0-dev, Phase D)

All numbers: CRForge 17.456 only, Original AI board net on both seats, no game played. Results:
`C:\CoC_Bot-ccr-d344ab20-onpy71\intel-results\fidelity\`.

## Pre-registered criteria (committed in `scripts/twin_fidelity.py`, 187071c, before the first full run)

- C1 twin under vision noise: restore position error p95 <= 1.0 tile
- C2 twin under vision noise: 4 s forward position p95 <= 1.5 tiles and tower life error p95 <= 0.05
- C3 twin under vision noise: refused at most 25% of moments
- C4 opponent in-hand ECE <= 0.10 and opponent elixir +-spread coverage >= 0.80

The vision noise model is INFERRED (not measured against the game): enemy play seen 0-4 ticks late, tile off by
N(0, 0.35) per axis, 5% of enemy plays missed; our plays exact tile, 0-2 ticks late.

## Results (6 battles a run: hog vs native and vs pekka_bridge_spam, 3 moments x 2 seats x 2 noise models)

| run | twin exact: refused / pos p95 at 0, 2, 4, 8 s | twin vision: refused / pos p95 at 0 s, 4 s / tower p95 | in_hand Brier / ECE | elixir coverage | verdict |
|---|---|---|---|---|---|
| v1 seeds 4000-4002 | 3/36 / 0, 0, 0, 0.18 | 17/36 / 2.58, 2.30 / 1.21 | 0.124 / 0.123 | 0.879 | C1-C4 FAIL |
| v2 seeds 4000-4002 | 0/36 / 0, 0, 0, 0 | 17/36 / 2.58, 2.30 / 1.08 | 0.057 / 0.038 | 0.879 | C4 pass, C1-C3 FAIL |
| v2 new seeds 4100-4102 | 1/36 / 0, 0, 0, 0 | 23/36 / 2.33, 3.68 / 0.78 | 0.065 / 0.034 | 0.887 | C4 pass, C1-C3 FAIL |

Fixed between v1 and v2 (bugs, nothing fitted):
- twin check counted a play running ON the start tick as already run (it is in flight, in the real battle too);
- `OpponentModel.in_hand` gave pro.json's top unseen guesses ~1.0 (`free * p / total`); now
  `p * free / unseen places` (in-deck share times the chance of holding a free hand place). Predictions of 1.0 now
  come true 100% (were 78%). `in_hand` only feeds `threat_odds`, which no decision path calls: no decision changed.

Reading: with exact observations the twin IS the battle (0.0 error to 8 s ahead, both seats, enemy cards guessed),
so CRForge restores mid-battle faithfully. Under the screen's errors it refuses half the moments (missed plays break
the cycle rule; noisy tiles or times make CRForge drop a play) and is off by 2-4 tiles p95 when it does build.
Verdict: the twin stays OUT of decisions (shadow only) until a measured vision error model and a better play reader
pass C1-C3. Not tuned to pass.

## Fork value calibration (`scripts/fork_calibration.py`, 6.12.0 held-out games, split by game: even seeds fit)

| on 20 test games (1,269 decisions) | bias [95% CI by game] | MAE |
|---|---|---|
| raw | +0.070 [0.038, 0.097] | 0.130 |
| shift (-0.091) | -0.022 [-0.053, 0.006] | 0.125 |
| linear 0.5637 e - 0.0601 | +0.011 [-0.018, 0.042] | 0.122 |

Sign of the expected gain right: |e| < 0.02 55%, 0.02-0.05 46%, 0.05-0.1 71%, 0.1-0.2 87%, > 0.2 94%. Abstain band
fitted: |e| < 0.03 (keeps 85% of test decisions, sign right 81% vs 76%). The arbiter's margin (0.06 on the gain)
already lies above the coin-flip band. The linear map is now `Config.calibration` (preset `calibrated` = robust +
calibration, a gain scaled by 0.5637 before the margin): DEFAULT OFF, evaluated in Phase H.

## Hidden information

The twin's enemy elixir comes from the replayed plays, not from the battle: with exact plays it equals the true
elixir, because elixir follows from the clock and the plays (the "fork keeps the enemy's real elixir" note of 6.12.0
is therefore information the plays already give, up to missed plays). The twin never reads the enemy's cards: unseen
ones are guessed and the checks compare only what our seat sees.
