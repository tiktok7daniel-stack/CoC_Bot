# M030 — Close frozen offline model comparisons

Scope: no new model inference, training, game client, or production modification. Recompute terminal-reward outcomes from existing M027–029 raw results; check both recorded runs, input identities, protocol equality for M028/M029 and disjoint unordered deck sets. M027 uses the corrected native-terminal-reward scoring, not the original tower proxy.

| Experiment | Comparison | Games | Wins / draws / losses | Score | Previously recorded conditional 95% interval |
|---|---|---:|---|---:|---|
| M027 | Board full vs Board token-masked | 200 | 168 / 0 / 32 | 84.00% | 79–89% |
| M028 | Board vs Policy, five decks | 200 | 127 / 0 / 73 | 63.50% | 57.5–70% |
| M029 | Board vs Policy, fifteen different decks | 240 | 128 / 0 / 112 | 53.33% | 47.5–59.17% |

Across the two direct comparison panels only: 440 games, 255 Board wins, 185 losses. Game-weighted score = 57.9545%; equal-weight average of the 20 deck scores = 55.875%. The earlier five decks account for 45.45% of games, but only 25% of deck groups. Board scores above/equal/below half on 12/4/4 groups. Group scores range from 25% to 81.25%. These are descriptive statistics for the selected groups, not a population estimate or a new confirmatory test; no pooled interval estimated. M027 is a distinct ablation and is not included in the pooled direct comparison. The 760 primary-run games across the three experiments include 120 accounting controls. Repeats are not independent samples. The saved primary/repeat signatures match for all three experiments. Same-model control score 0.5 by label swapping is not proof of side neutrality.

## Decisions and remaining gates

- KEEP AS FROZEN RESEARCH REFERENCES: Policy and Board. Do not select a universal winner; M029 does not reproduce the original advantage at the same magnitude, and its conditional interval includes 0.5. This is not equivalence. CPU timing remains descriptive: Policy P95 1.033/1.169 ms and Board P95 1.695/2.191 ms in M028/M029, including adapters, excluding vision/dispatch; no GPU claim.
- KEEP AS RESEARCH ENGINE: native C++, with authoritative terminal reward for these comparisons. No real-game fidelity established; no change to production winner calculation. A2 remains a numerical research alternative with M3/M5 unresolved.
- KEEP AS OBSERVATION ONLY: memory endpoint labels (M026). They are not independent causal labels; no use as ground-truth decision-quality evidence.
- EXPLORATORY ONLY: Yogurt. 108 retained test images; zero classes meet the preliminary 20-instance gate; incomplete labels and unknown training overlap. Existing detector quality result does not generalize to user's detector.
- BLOCKED: independent replay accuracy pending proof of training exclusion and data rights; user model identity, RTX and Windows tests deferred; excluded weights lack cleared rights. Need independently annotated, rights-cleared recorded evidence, and local Windows validation for any device claim. No new training justified by the present evidence.
- CLOSE current synthetic comparison phase. Do not tune models against these same panels or create more similar audits; preserve the protocols and results as fixed references. No production adoption.

## Verification and reproduction

All files in M027–029 SHA256SUMS manifests verified. The three historical unit suites were rerun: 18/18 pass. Six new aggregation unit tests pass. Two aggregation executions produce byte-identical JSON. This validates stored evidence accounting, not re-execution of the models or simulator. The input JSON files and source hashes are in results.json. Use `python -B aggregate.py /path/to/parent-of-mission027-029 results.json` and `python -B -m unittest -v test_aggregate` from M030. Existing M027–029 archives contain the raw inputs; archive layout may need extracting into the named directories.
