# Independent research checkpoint — 2026-11-30

Base: 64eeacc5109f54ca01cce2c1f22c75da4d920eac. Scope: isolated offline research only. This index preserves the evidence from the conversation attachments, not the archives themselves. No binaries, datasets, or private configurations are committed.

## Decisions
- M023 model perturbation tests establish sensitivity, not decision quality.
- M024 native workload tests establish synthetic load behavior, not agent strength or fidelity.
- M025 encoding collisions establish information limits, not their real-world prevalence.
- M026 endpoint observations do not establish causal attribution.
- Yogurt is exploratory: no test class meets the preliminary 20-instance gate, and source-group metadata is absent.
- Existing models stay frozen for research. Windows checks deferred at owner's request. No new training, blocked weights, client interaction, or production changes.

## Newly screened candidate references (metadata only)
| Source | Evidence | Gate |
|---|---|---|
| [A1A2CV3/IL_Replay_1115](https://huggingface.co/datasets/A1A2CV3/IL_Replay_1115) | Search-indexed card describes replay_tag grouping and a November 15, 2026 freeze; full page fetch failed | Verify original-contribution license, upstream rights, dataset revision and actual training overlap before any use |
| [Cochon123/clash-royale-replays](https://huggingface.co/datasets/Cochon123/clash-royale-replays) | Card inspected: MIT label with explicit upstream terms caveat; discrete events, no continuous unit state | No download; review rights, privacy, source dates and overlap |
| [chrisrca/clash-royale-tv-replays](https://huggingface.co/datasets/chrisrca/clash-royale-tv-replays) | Inspected duplicate card lists replay/frame identifiers; full corpus large | Original provenance and content rights need verification; no complete reviewed detection ground truth established |
| [KataCR dataset](https://github.com/wty-yy/Clash-Royale-Detection-Dataset) | Video/episode/frame hierarchy documented | Already a project data lineage; not automatically independent |

None is approved as a held-out benchmark. No external files were downloaded. Before evaluation, require documented permission, frozen revision, independent source groups, verified training membership or post-training capture dates with duplication screening, and reviewed labels. Missing evidence is a blocker, not a passing metric.

See artifact_index.json for SHA-256 identities. The conversation attachments remain the location of experiment source and full JSON. No rerun or new model-quality measurement is claimed for this checkpoint.
