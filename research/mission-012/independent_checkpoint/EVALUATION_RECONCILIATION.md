# Evaluation evidence reconciliation

Independent read-only execution by ChatGPT on the original and cleaned Yogurt v2 ZIP archives and the historical Mission 013 result. No new model inference, training, production changes, or client interaction.

| Split | Original images | Retained | Unreadable removed | Original annotations | Retained annotations |
|---|---:|---:|---:|---:|---:|
| train | 904 | 799 | 105 | 3415 | 3010 |
| valid | 258 | 230 | 28 | 979 | 873 |
| test | 127 | 108 | 19 | 506 | 428 |

All 1137 retained image byte hashes and retained image, annotation and category records match the original restricted to retained IDs. All removed images failed ZIP reads. Original test annotation hash matches the historical result; cleaned hash differs. The evaluated image count matches the retained count, but exact historical image identities cannot be proved from aggregates alone.

## Historical metrics reconciled, not rerun
- 44 mapped classes / 95 classes with labels; 222 mapped labels / 428 labels, 206 unmapped.
- 49 matches reconstructed from rounded per-class recall, 91 detections at threshold in scored classes.
- Macro AP50 = 0.2858, mapped recall = 0.2207, both reproduce from stored per-class values.
- 23/44 scored classes have fewer than 5 instances; none has 20. The mapping coverage is 51.87% of annotations.
- Hypothetical zero-credit accounting for all unmapped classes yields macro AP50 0.13238 and recall 0.114486. This is a sensitivity illustration, NOT measured full-coverage performance; unmapped does not imply unsupported.
- The previous description of precision as a lower bound is not guaranteed when boxes or class labels may be incorrect. Treat this as preliminary agreement with supplied annotations.
- Repeated date_captured export timestamps do not prove source capture dates or training independence.

## Artifacts
Full code, tests, results and report are in conversation attachment evaluation_evidence_reconciliation.zip (not committed).
- Archive SHA-256: 646db13c06da96f7582398381ceed95be1f770fceeedfe648d6a54742f027975
- Audit script: 11313fef6d75190235487effc09350db6f4920987c8b099b3721bb1a9137ae19
- Results JSON: 2630de0df9939c7ee70acd3caaf8f447e139d606197240ddf027789cc74a6467
- Original archive: 94adaf37df246c37393b4e3131c0006a0af49ee6760524c82934acfc122c238e
- Cleaned archive: 60fdc5a79256b64f5c73060afa910f025008c7b208e63367f2fc630f73827415
- Historical result: 66b6ac9a77c4af8df5b61ab1e44546edab577f61132cc3b3f03475c8d8eeed78

Four synthetic unit tests passed. Two actual audit executions produced byte-identical JSON. Archive integrity verified.

Decision: preserve cleaned data for exploratory evaluation, do not use it to rank detectors conclusively. Stop further structural dataset audits unless new evidence becomes available. Independent source groups, valid permissions and reviewed ground truth remain the blockers. No new model-quality measurement is claimed.
