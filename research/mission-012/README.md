# Research workspace — Mission 012 (offline evaluation)

A shared, read-only research branch. **Production (`ccr-d344ab20-onpy71`) is not changed.**
Base commit: `d758bd4972b539c82dbb3691942631887c4fa881`.

**Not in Git:**
- model weights;
- datasets;
- API keys;
- anything with an unclear licence.

Weights and datasets are identified by SHA-256 only.

## Contents
| Path | What |
|---|---|
| `manifests/model_inventory.json` | every model: path, availability, size, SHA-256, origin, licence status |
| `manifests/dataset_provenance.json` | candidate evaluation datasets: licence, size, training-overlap status, download status |
| `manifests/class_map_cr_detector_v8.json` | index → class-name list (174 names) of the v8 detector (sha256 `8d3f3d4d25d39903…`). Card names only; the model itself is not published |
| `scripts/mission006_experiments.py` | decision-model functional checks (policy / board ONNX) + Python-simulator determinism/plausibility |
| `scripts/mission011_sim.py` | Python-simulator mechanics: dt sensitivity, walking speed vs `cards.json`, river/bridge, tower range, card coverage |
| `results/mission006_results.json` | output of the first script (Mission 006) |
| `results/mission006_perception.json` | `scripts/profile_royale_offline_vision.py` output, CPU only (Mission 006) |
| `results/mission011_sim.json` | output of the second script (Mission 011) |

Reports: `docs/audit/MISSION_00*.md` on this branch (same as production).

## Reproduce (Linux or Windows, CPU; no network, no training)
```sh
git clone -b research/mission-012 https://github.com/tiktok7daniel-stack/CoC_Bot && cd CoC_Bot
python -m pip install -r tests/requirements-test.txt          # pinned test deps
python -B research/mission-012/scripts/mission006_experiments.py . out_m006.json
python -B research/mission-012/scripts/mission011_sim.py . out_m011.json
python -B scripts/profile_royale_offline_vision.py <battle_frame.jpg ...> --passes 25 --out prof.json
```
The perception run needs `~/.CoC_Bot/models/cr_detector_v8.onnx` + `.json`. The app makes them by exporting SudhishNeel v8 (licence `other`, see below). Without them, run the profiler with `--small-only` (repo units model).

## Status of the evidence
**Functional, verified:**
- policy/board ONNX: valid, deterministic, batch-consistent;
- Python sim: deterministic; walking speeds equal `cards.json`; ground units use the bridges; princess range 7.5.

**Finding:** the Python sim is **time-step dependent** (dt 0.4 vs 0.1: Giant HP 1210 vs 1125).

**Correction to `results/mission011_sim.json` B5:** the note "spells are not simulated" is **wrong**. `Arena.play` schedules spells (`src/royale/sim.py:203-205`).

**Not measured:**
- any detector accuracy (no independent labelled set yet);
- policy/board imitation accuracy without leakage;
- simulator fidelity to the real game;
- any GPU number.

**Blocked:**
- qv2ap download: no Roboflow API key in the environment;
- the user's own models: on the user's Windows PC only;
- SudhishNeel v9/v10: pickle only + licence `other`.

## Licences
- **SudhishNeel model/dataset:** `license: other`, no terms. Not redistributed here; only hashes and class names are recorded.
- **Ultralytics-exported weights** carry an AGPL-3.0 stamp.
- **qv2ap / ddiwe:** CC BY 4.0. Attribution is required if used.
