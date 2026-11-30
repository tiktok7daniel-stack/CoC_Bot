# Clash Royale offline research — handover v1

This is a self-contained snapshot of the independent research done on CoC_Bot's Clash Royale components (Missions 001–021).
- Source: `tiktok7daniel-stack/CoC_Bot`, branch `research/mission-012`, base `d818525`.
- The production bot is **not** part of this package, and nothing here plays the game.

| Folder | Contents |
|---|---|
| `models/` | Transferable models and metadata. Each file's checksum, source, licence and I/O is in `manifests/handover_models.json` |
| `runtime/` | Offline wheels (`common/` plus `cp310`–`cp313`), `install.sh` and `verify_env.py` |
| `requirements/` | Exact pinned versions: `requirements.txt` for running, `build-native.txt` for building the engine |
| `simulator/workspace/` | The minimal repo layout the research scripts expect: `src/royale` (Python sim, brain, policy, board, engine wrapper), `assets/royale` (cards.json etc.), `third_party/clash_royale_env` (C++ source, MIT), `research/mission-012` (canonical research tree) |
| `simulator/prebuilt/` | The native engine for Linux x86_64, cp311–cp313 (MIT, built here from the vendored source) |
| `scripts/`, `tests/` | Copies of the research scripts, the simulator variants (A, A2, B), `research_cli.py`, the regression tests, plus `run_smoke.sh` |
| `reports/` | Mission reports 013–021, the checklist and Windows instructions. `missions_001_012/` holds the early audit reports |
| `results/`, `manifests/` | Every published result JSON, the model inventory, dataset provenance, component decisions and acceptance criteria |

The working copies in `scripts/` and `tests/` are for reading. Run everything from `simulator/workspace/`, because the scripts resolve paths relative to that root.

## Key facts and limits (details in the reports)
- **Detector quality:** the cloud v8 detector on the Yogurt v2 test scores mAP50 0.2858 and recall 0.2207. This is preliminary, and the training overlap is unknown. The detector itself is **not** included, because its licence is unresolved.
- **policy and board:** functional and deterministic. Their published accuracies come from a leaky split.
  - policy has no unseen games.
  - board's membership is uncertain.
- **Python simulator:**
  - At dt 0.4, BASE drops hits; variants A and A2 fix that.
  - A2 is also symmetric in mutual kills.
  - B is the accurate reference.
  - M3 and M5 are still open.
- **Native engine (Linux build):** deterministic, 45/45 tests pass. It accepts NaN coordinates and an invalid slot silently.
- **Not measured:** agent strength, real-game fidelity, and the user's own detector. See `HANDOVER_STATUS.json`.
- **Rules carried over:** no game clients (official or modified), no gameplay automation, no training claims without a game-level split, no ownership inferred from a hash, and never execute a `.pt` pickle.
