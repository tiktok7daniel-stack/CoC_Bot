# MISSION 022 — Research handover package (ChatGPT)

Base `d818525`. **Production unchanged** (`d758bd4`). No training, no game client.
The only downloads were the pinned dependency wheels, from PyPI.

## Archive
- `CHATGPT_RESEARCH_HANDOVER_v1.zip`: 188,587,166 bytes, 193 MB unpacked, 372 files.
- SHA-256: `9ba5d0d16f3fc49754ce32995ba199738decf46e7bf82e24df9b6b3afe574d78`
- Delivered as a file attachment in the session. Google Drive upload access is not available in this session.
- No binaries are committed to git. This folder (`handover/`) holds the manifest, the docs, the install, verify and smoke scripts, and `SHA256SUMS.txt` for every file in the archive.

## Contents
- **Models included:** `policy.onnx`, `board.onnx`, their `.json` and `.npz` files (project-built), and `side.onnx` (MIT). Checksum, size, source, licence, I/O and runtime are in `manifests/handover_models.json`.
- **Models BLOCKED:**
  - `units_M_480x352.onnx`: MIT code vs an AGPL stamp, unresolved;
  - `cr_detector_v8`: licence "other" with no terms, and the `.pt` is a pickle;
  - the user's detector: on the Windows PC only.
- **Not included:** the Windows `.pyd` engine builds (in the public repo) and the CoC-only models.
- **Runtime:** offline wheels for onnxruntime 1.23.2, numpy 2.2.6 and pillow 11.3.0 with all their dependencies, for cp310–cp313 (manylinux x86_64). Also pybind11 3.0.1 and setuptools 80.9.0 for building the engine.
- **Simulator:**
  - the vendored C++ source (MIT);
  - prebuilt Linux `.so` for cp311, cp312 and cp313, built here (needs glibc 2.32 or later);
  - the Python sim plus the A, A2 and B variants.
- **Evidence:** reports for Missions 001–021, every result JSON, the manifests, `research_cli.py`, and the regression tests.

## Verification (executed)
| Check | Result |
|---|---|
| `unzip -t` | no errors |
| `sha256sum -c SHA256SUMS.txt` on fresh extractions | OK |
| Offline install (`--no-index`), Python 3.11 / 3.12 / 3.13 | exit 0; exact versions; models load; prebuilt engine loads and passes its selftest |
| Engine build from source, Python 3.11 / 3.12 / 3.13 | OK (this is also how the prebuilt files were produced) |
| `tests/run_smoke.sh`, all three versions | **8/8 PASS**: sim numerics, A2, runner, research-view tests, M020, M021, native M019, view |
| Secret scan (tokens, keys, private keys, e-mail) | none found. `docs/SYSTEM_AR.md` is excluded |

## Untested
- Python 3.10: the wheels are shipped, but there is no interpreter here and no prebuilt engine for it.
- aarch64, macOS, Windows, and glibc older than 2.32 (for the prebuilt engine).
