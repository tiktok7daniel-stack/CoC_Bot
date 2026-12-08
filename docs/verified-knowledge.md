# Verified knowledge, dataset and value estimator (6.13.0-dev, Phases F and G)

## Verified knowledge lifecycle (`royale/abi/knowledge.py`)

observation (decision records) -> hypothesis (`propose`, build records only) -> validated (`validate`: 95% interval
of the build records, resampled by MATCH, excludes 0) -> independently evaluated (`evaluate`: eval records, seeds the
lesson never saw, same sign and interval excluding 0, at least 5 decisions) -> approved (`approve(lesson, by, why)`,
a person, refused before independent evaluation) -> monitoring (`monitor`: newer eval records; vanished or flipped ->
"regressed"). Any failed step -> "rejected" with its numbers. Every lesson keeps source, versions, context, sample
(decisions, matches), confidence (interval), scope, date and reason; every step is in its history. Nothing reads
lessons at play time (a lesson is evidence for the next tuning round, never a live switch). `accept` keeps its 6.12.0
meaning (a note) and approves nothing. Tests: `tests/test_abi.py` (lifecycle needs independent evidence; a lesson
the held-out games contradict is rejected and cannot be approved).

## Licence review (checked 2026-12-08 at the sources)

| data | source | licence | how it is used | risk / scope |
|---|---|---|---|---|
| `assets/royale/pro.json` (answers, places, follow-ups, deck shares) | VanguardX101/IL_Replay (Hugging Face), 252,197 games | NONE DECLARED on the dataset card, provenance of the replays not stated | aggregated counts only are shipped; ABI uses them as ordering hints and unseen-card guesses, never to override a decision | terms unknown: do not redistribute publicly before the owner states a licence; game version not stated |
| `pro.json` "place" vod plays | hastylmao/Hasty-CR data/vod | MIT | aggregated | keep the MIT notice (NOTICE.md) |
| `assets/royale/atlas.json` | made on this PC by `scripts/build_royale_atlas.py` with the project's own simulator (royale.sim), 7.4 M simulated defences | the project's own output | defence spot suggestions | its card numbers are cards.json 16.635 (RoyaleFish Apache-2.0 + RoyaleAPI data via Hasty-CR MIT), older than CRForge's 17.456: valid for that balance version only |
| CRForge | voonhous/crforge | Apache-2.0 | simulator, twin, look-ahead | tables 17.456.261209 |
| CR-Bot | third party | CC BY-NC | not copied, not modified | unchanged |

## Dataset (`scripts/abi_dataset.py`, `intel-results/dataset/v1`)

Robust arbiter vs the board net, seat view only, labels = fork values (the teacher), split by game with seed ranges
checked for overlap: train seeds 600-611 hog:native (861 decisions, 3,851 candidates); val 700-703 (349 / 1,644);
held-out 3100-3105 hog:native + hog:pekka_bridge_spam (unseen matchup) (938 / 4,257). Manifest with sha256 per file.

## Fast value estimator (`scripts/value_estimator.py`): REJECTED

Ridge regression (45 features, penalty chosen on val = 1000) predicting each candidate's gain over the model's play.
Pre-registered: replace the look-ahead only at decision agreement >= 0.90 (>= 0.85 on the unseen matchup); prune
candidates only at top-3 recall >= 0.95.

| held-out (938 decisions) | decision agreement | top-1 | top-3 recall | gain MAE | ms / decision |
|---|---|---|---|---|---|
| keep the model's play | 0.689 | 0.335 | 0.631 | 0.065 | 0.0002 |
| card-role heuristic | 0.595 | 0.275 | 0.698 | 0.072 | 0.0014 |
| ridge estimator | 0.631 | 0.279 | 0.664 | 0.082 | 0.036 |
| look-ahead (teacher) | 1 | 1 | 1 | 0 | 84 p50 / 155 p95 |

Unseen matchup: 0.610. Verdict REJECTED: the estimator agrees with the look-ahead less often than simply keeping the
model's play; it is not used anywhere. The data was adequate for the experiment (thousands of candidates), so the
negative result is about the method (static features cannot stand in for the forks' tactics), not about the data.
No weights were changed and no long training was run.

### 6.13 second attempt: two-stage estimator (`--gated`): REJECTED

Written before its run (commit "value estimator second attempt"): a logistic gate predicts whether the look-ahead
intervenes (state + the ridge's best predicted gain, spread, candidate count), threshold chosen on val, then the
ridge's best candidate. Result (`intel-results/v613/estimator/value_estimator_v2.json`): val chose threshold 0.75, at
which the gate never intervenes, so held-out agreement is exactly keeping the model's play (0.689; 0.691 / 0.687 by
matchup), top-3 recall 0.664. The decision features do not tell when the look-ahead would step in (the teacher
intervenes in 31% of decisions); a cheaper stand-in for the forks is not available from them. Stays unused.
