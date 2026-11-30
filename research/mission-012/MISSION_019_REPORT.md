# MISSION 019 — Runner reliability, Windows handoff, native engine validation

Branch `research/mission-012`, base `174f3ab`. **Production unchanged** (`d758bd4`). No training, no downloads, no game client.
Environment: Linux, Python 3.13, CPU. Full numbers: `results/mission019_results.json`, `results/mission019_native.json`.

## Task 1 — Runner reliability (DONE)
`run_offline_eval.sh` now:
- records **PASS / FAIL / SKIPPED** per step, with seconds and detail;
- keeps going after a failure;
- exits **1 if any step failed** (2 if Python itself is missing), else 0;
- reports each missing dependency by name in the SKIPPED detail: the Yogurt directory, `~/.CoC_Bot/models/cr_detector_v8.onnx`, or the native engine build and the command that builds it;
- writes `OUT/summary.tsv` and `OUT/summary.json`.

Regression tests: `tests/test_runner.py` **3/3 OK**. They run the real runner on stub experiments and cover three cases:
- everything passes → exit 0;
- two steps fail → exit 1, and later steps still run;
- dependencies are missing → SKIPPED, with the reason.

**End-to-end on Linux, with the Yogurt directory: 12 PASS / 0 FAIL / 0 SKIPPED, exit 0.**

## Task 2 — Windows checks: BLOCKED
No user computer is attached to this session. Everything Task 2 asks for is covered by stage 1 of `run_offline_eval.ps1`, which is read-only:
- Python version;
- `nvidia-smi` (RTX 4060);
- onnxruntime version and providers;
- SHA-256 of every file in `%USERPROFILE%\.CoC_Bot\models`;
- the shipped `.pyd` builds.

## Task 3 — Offline measurements
I reused the M013 tooling rather than repeating the measurements. The detector on the Yogurt v2 test split reproduced the earlier result exactly: **mAP50 0.2858, recall@0.45 0.2207**. This is the cloud copy of v8, sha `b9c39616…`, which is not the user's model.

The user's fine-tuned model has not been measured; that is **BLOCKED** until the script runs on the Windows PC. There, `run_offline_eval.ps1 -Runtime -Yogurt <dir>` runs the same script on the same 108 images. (Correction, M020: a different hash only shows the bytes differ; it does not establish ownership or training provenance.)

## Task 4 — Native simulator (DONE on a Linux build)
I built the engine from the vendored source (`third_party/clash_royale_env/build.py`, 36 s; source-tree sha `e6cf179b…`, 76 files). The resulting `.so` is **not committed**: it is not the shipped Windows `.pyd`.

| Check | Result |
|---|---|
| `engine.selftest()` | ✓ |
| Same seed and same random actions, 400 steps, in-process | identical ✓; a different seed differs ✓ |
| Same run in 3 separate processes | 3/3 identical hashes, equal to the in-process hash ✓ |
| 20 idle matches (seeds 100–119) | 20/20 terminate, 360 steps each, ~4 ms per match, symmetric outcome [3, 3] |
| Repo suite `scripts/test_royale_engine.py` | **45 PASS, 0 FAIL, exit 0** |

**Measurement-integrity note:** my first run hashed `repr(UnitView)`, which contains memory addresses. That produced a false non-determinism result. I fixed it to hash field values (`id, card_id, team, x, y, hp, target_id, deploy_ticks`) before publishing.

## Task 5 — Windows entry point
```
powershell -ExecutionPolicy Bypass -File research\mission-012\run_offline_eval.ps1 -Out research_out            # inventory + CPU sim steps
powershell -ExecutionPolicy Bypass -File research\mission-012\run_offline_eval.ps1 -Runtime -Yogurt D:\yogurt     # + models, native .pyd, detector
```
- **Stage 1** is read-only.
- **Stage 2 (`-Runtime`)** loads the models, and creating a CUDA or TensorRT session can write provider caches. That is why it is opt-in.
- It installs, downloads and uploads nothing.
- It uses the same PASS/FAIL/SKIPPED logic and exit code as the bash runner, and writes `inventory.json` and `summary.json`.
- It has **not been executed**: there is no PowerShell or Windows machine here.

## Limitations
- The native results come from a Linux g++ build of the same source. The MSVC `.pyd` binaries are only hashed here, not run.
- The PS1 script has not been executed.
- Game fidelity of the native engine has not been measured.
