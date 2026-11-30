# MISSION 003 — Deterministic testing and complete CI coverage

Nothing from Mission 003 is committed or pushed. Environment: Linux container, Python 3.13.18, numpy 2.5.3, opencv 5.0.0, PySide6 6.12.0 (offscreen), Flask 3.1.3, onnxruntime 1.29.0 CPU, no GPU, no Windows engine.

## 0. Mission 002 closure (Step 0)
- Commit `2d72b9c` "docs: record verified production CI and engine publication evidence" contains only `docs/audit/MISSION_002_REPORT.md` (+34 lines). It was scanned for secrets and private paths: none found.
- Normal push `a48848b..2d72b9c`. The remote was still `a48848b` before the push. `docs/SYSTEM_AR.md` was not included.
- The file is not under the workflow's `paths`, so no engine run was triggered.

## 1. Verified repository state
- Branch `ccr-d344ab20-onpy71`: local = remote = `2d72b9cdd2190595d961cf9599ed6425c91e3ca5`.
- Working tree: the Mission 003 changes below, plus the untracked `docs/SYSTEM_AR.md` (left alone).
- `ci-validate/mission-002` is kept.

## 2. Before-fix reproduction
Clean worktree (`git worktree add --detach … HEAD`, only `src/configs.template.py` present):

| Test | Exit | Traceback chain |
|---|---|---|
| `python3 -B scripts/test_royale_deck_catalog.py` | 1 | module import → `gui_server/gui_server.py:16` `import configs` → `:18` `configs_build` → `ModuleNotFoundError` |
| `tests/test_phase2_stability.py::TestPreflightChecks::test_preflight_adb_check` | 1 (ERROR) | `patch('utils.emulator_adb')` → `pkgutil.resolve_name` imports `utils` → `utils.py:7/10` → `ModuleNotFoundError: configs_build` |
| `tests/test_ui_phase2.py::TestUiPhase2Preflight::test_preflight_adb_check` | 1 (ERROR) | `preflight._check_adb` (`preflight.py:49` `from utils import emulator_adb`) → `utils.py:7/10` → `ModuleNotFoundError` |

## 3. Root cause
- All three need the gitignored `configs` / `configs_build` (`.gitignore:11-12`), but through **three different import chains**:
  1. module-level `gui_server` import;
  2. the `mock.patch` target resolution;
  3. the runtime lazy import inside `_check_adb`.
- Nothing in `src/` is defective. These modules require a config by design.

**Second defect found during the fix:**
- The first version of the shared fixture copied Mission 002's broad cleanup: it dropped every module first imported under it.
- In the full `tests/` run this unloaded `numpy`/`cv2` (first imported via `utils` → `load_misc_assets`). The next re-import failed with `ImportError: cannot load module more than once per process` (`test_ui_phase2` after `test_phase2`).
- **Fix:** the cleanup is narrowed to `configs` + modules whose file is under `src/`. Third-party packages stay loaded.

## 4. Minimal implementation
- **New `tests/tracked_configs.py`** (shared helper; not collected, since the name doesn't match `test*.py`). Context manager:
  - when no private config is importable, the tracked `src/configs.template.py` stands in as `configs`;
  - on exit only `configs` and project modules imported inside it are removed;
  - with a real config it does nothing.
- **`scripts/test_royale_deck_catalog.py`:** the module-level `gui_server` import runs inside the helper (an `ExitStack` closed in `tearDownModule`). This is needed because `app` is used by the tests themselves.
- **`tests/test_phase2_stability.py`:** the existing `with patch(...)` also enters `tracked_configs()`.
- **`tests/test_ui_phase2.py`:** the `_check_adb()` call runs inside `tracked_configs()`.
- **What did not change:**
  - no assertion was changed or removed, and no test was skipped;
  - no runtime file in `src/` was changed;
  - the Mission 002 fixture in `test_royale_vision.py` was not touched (see §11).

## 5. Changed files
| File | Change |
|---|---|
| `tests/tracked_configs.py` | new, 40 lines |
| `scripts/test_royale_deck_catalog.py` | +10 |
| `tests/test_phase2_stability.py` | +3 / −1 |
| `tests/test_ui_phase2.py` | +4 / −1 |
| `.github/workflows/royale_engine.yml` | +30 / −1 (`unit-tests` job, trigger paths, gate) |
| `docs/audit/MISSION_003_REPORT.md` | this report |

## 6. Before / after results
| Test | Clean before | Clean after | Configured after |
|---|---|---|---|
| `test_royale_deck_catalog.py` | FAIL (exit 1) | **PASS** (7) | **PASS** (7) |
| 2× `test_preflight_adb_check` (one process) | FAIL (2 errors) | **PASS** | **PASS** |
| `unittest discover -s tests` | FAIL (110, 2 errors) | **PASS** (110) | **PASS** (110) |
| `test_royale_vision.py` | PASS | **PASS** | **PASS** |
| `test_royale_spells.py` | PASS | **PASS** | **PASS** |
| `test_royale_minion_giant.py` | PASS | **PASS** | **PASS** |
| `test_royale_replay_benchmark.py` | PASS | **PASS** | **PASS** |
| `test_royale_engine.py` | BLOCKED (no Windows engine here; runs in CI `checks`) | — | — |
| `test_royale_training.py`, `test_royale_exit.py` | NOT RUN (training; runs in CI `training-smoke`) | — | — |

`actionlint v1.7.7` → exit 0 on all workflows.

## 7. CI coverage
| Test | Before | After |
|---|---|---|
| engine, spells, vision | `checks` (Windows) | unchanged |
| training, exit | `training-smoke` | unchanged |
| replay_benchmark, minion_giant, deck_catalog | none | **`unit-tests`** (windows-latest, Py 3.12) |
| `tests/` (110: stability + Qt UI offscreen) | none | **`unit-tests`** |

- `unit-tests` installs `numpy scipy pillow opencv-python-headless onnxruntime flask PySide6`. It needs no engine artifact or GPU, so it runs in parallel with `build`.
- Windows was chosen to match the users' OS and `checks`, and to avoid Linux Qt system-library setup.
- **Gate:** `commit.needs` = `[build, checks, training-smoke, unit-tests]`. The `if` is unchanged (production branch only), and there is still no `always()` or `continue-on-error`. Mission 002 protections are kept and made stricter.
- **New trigger paths:** `tests/**`, the 3 scripts, `src/royale/preflight.py`.

## 8. Test environment limitations
| Test | Needs |
|---|---|
| `test_royale_engine.py` | Windows `.pyd` (CI only) |
| training / exit | torch + engine; they train (CI smoke only) |
| `checks` TensorRT / DirectML steps | Windows + pip downloads |
| UI tests | PySide6; they skip themselves when it is absent. In CI they run offscreen |
| `test_royale_vision.py::test_team` | uses one image from `~/clashfarmer-learning` when present, and skips that sub-check otherwise |

Untested here: the new `unit-tests` job on Windows. The dependency list is inferred from imports, so a missing transitive package is possible.

## 9. GitHub Actions maintenance (Node 20)
Read from the official release pages of each action. `github.blog/changelog` is unreachable from this network, so the exact Node 20 removal dates are **unverified**.

| Action (used now) | First node24 major (evidence) | Runner minimum | Other breaking changes to check |
|---|---|---|---|
| `actions/checkout@v4` | not stated on the page read; later majors exist (v5–v7) | — | v7: blocks fork-PR checkout for `pull_request_target`/`workflow_run` (not used here) |
| `actions/setup-python@v5` | **v6.0.0** ("Upgrade to node 24") | 2.327.1 | v7 removed the `pip-install` input (not used here) |
| `actions/upload-artifact@v4` | **v6.0.0** (`runs.using: node24`) | 2.327.1 | v7: optional `archive: false` mode (not used) |
| `actions/download-artifact@v4` | **v7.0.0** (`runs.using: node24`) | 2.327.1 | **v5:** download-by-ID path change (we download by name: unaffected). **v8:** digest mismatch is now an error; non-zip files are not unzipped. Must verify the `built/*/*.pyd` layout still holds |

GitHub-hosted runners are always current, so the runner minimum matters only for self-hosted runners (none here).

**Recommendation:** a separate change moving to checkout and setup-python node24 majors plus upload-artifact v6 and download-artifact v7 (before v8's stricter behaviour). Validate it on an isolated branch, checking that `commit` still finds `built/engine-3.x/*.pyd`. This was not done in this mission.

## 10. Diff summary
```
 .github/workflows/royale_engine.yml | 31 +++++++++++++++++++++++++++-
 scripts/test_royale_deck_catalog.py | 10 ++++++++++
 tests/test_phase2_stability.py      |  4 +++-
 tests/test_ui_phase2.py             |  5 ++++-
 tests/tracked_configs.py            | 40 +++++++++++++++++++++++++++++++++++++
 5 files changed, 87 insertions(+), 3 deletions(-)
```

## 11. Risks and rollback
- **Latent issue in the Mission 002 vision fixture.** `_tracked_configs` in `test_royale_vision.py` still uses the broad cleanup. It passes today because numpy and cv2 are already imported before it runs. If the test order changes, it could hit the same "load module more than once" error. Recommended follow-up: switch it to `tests/tracked_configs.py`. Not done here, to keep the validated file untouched.
- **Publication can now also be blocked by `unit-tests`.** This is intentional, and the job adds about 3–5 min of Windows time per run.
- **Unpinned dependency versions in `unit-tests`** could start failing on an upstream release. Pinning, or adding a `requirements-test.txt`, is a possible follow-up.
- **Rollback:**
  ```
  git checkout -- .github/workflows/royale_engine.yml scripts/test_royale_deck_catalog.py tests/test_phase2_stability.py tests/test_ui_phase2.py
  rm tests/tracked_configs.py
  ```
  After a commit: `git revert <sha>`.

## 12. Proposed isolated remote validation
- **Branch:** `ci-validate/mission-003` from `2d72b9c`. It would carry one commit with exactly the 5 code/workflow files above. The report goes in a separate docs commit later.
- **Proof it cannot publish:**
  - `commit.if` requires `github.ref == 'refs/heads/ccr-d344ab20-onpy71'`, so on any other branch it is false for push and for a manual run, even with `publish=true`;
  - `build_launcher` only triggers on pushes to the production branch, `build_release` on `v*` tags, and `deploy_webapp` on `main` or a manual run.
- **Expected outcome:** build ×4, checks, training-smoke and unit-tests succeed, and `commit` is skipped. Production stays at `2d72b9c`.
- **Not created or pushed:** awaiting authorization.

---
## 13. Review round: fixture migration, pinned dependencies, remote validation

### 13.1 Final fixture
- `scripts/test_royale_vision.py` no longer has its own `_tracked_configs` (−22 lines). It imports the shared helper as `_tracked_configs`, so the call site and every assertion are unchanged. The preflight stub from Mission 002 is untouched.
- `tests/tracked_configs.py`:
  - cleanup is restricted to `configs` + modules whose file is under `src/` (guarded for modules without `__file__`);
  - it is a no-op when `configs` is already in `sys.modules` (an outer stand-in) or a private config exists.
- **Regression tests** (`tests/test_tracked_configs.py`, 5 tests):
  - the stand-in is used and then removed;
  - numpy/stdlib modules stay loaded and re-import works;
  - repeated use gives fresh project modules (no stale objects);
  - nesting is harmless;
  - a real config is left alone.
- **Evidence:**
  - with the old broad cleanup substituted in a scratch copy, `test_third_party_native_modules_stay_loaded` **FAILS**;
  - with the fix, 5/5 PASS;
  - the nesting test also exposed that the first fix lacked the `"configs" in sys.modules` guard, which is now fixed.

### 13.2 Dependency specification
- The existing manifests (`src/requirements.txt`, `app/requirements.txt`) are unpinned app/runtime lists and were left unchanged.
- New `tests/requirements-test.txt` is used only by the `unit-tests` job.
- **Direct pins:** versions that `pip download --only-binary=:all: --platform win_amd64 --python-version 3.12` resolved on PyPI.
- **CI-confirmed installs (run 46410098136, `pip freeze`):** Flask 3.1.3, numpy 2.5.5, onnxruntime 1.32.0, pillow 13.0.0, PySide6 6.12.0, scipy 1.18.1, shiboken6 6.12.0, opencv-python-headless 5.1.0.95.

### 13.3 Local results (validation commit content)
| | clean checkout | configured checkout |
|---|---|---|
| vision | exit 0, 107 PASS / 0 FAIL | exit 0, 107 / 0 |
| spells | exit 0, 24 / 0 | exit 0, 24 / 0 |
| minion_giant / replay_benchmark / deck_catalog | 2 / 3 / 7 OK | 2 / 3 / 7 OK |
| `tests/` | 115 OK, 0 skipped | 115 OK, 0 skipped |

`actionlint` → 0.

### 13.4 Remote validation
- **Branch:** https://github.com/tiktok7daniel-stack/CoC_Bot/tree/ci-validate/mission-003, commit `0319d48bd888b9ba1bd167f5a0d1d541d082439d` (base `2d72b9c`, 8 files, +179/−25).
- **Run:** https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46410098136 — **failure**

| Job | Result |
|---|---|
| build 3.10 / 3.11 / 3.12 / 3.13 | success |
| checks (incl. the migrated vision test) | success |
| training-smoke | success |
| unit-tests | **failure**: replay_benchmark 3 OK, minion_giant 2 OK, deck_catalog 7 OK; `tests/` 115 run, **2 errors** |
| commit | **skipped** (production unchanged at `2d72b9c`, no binaries published) |

**Root cause:**
- Both `test_preflight_adb_check` tests import `utils`, which imports `log` (`src/log.py:4`), which imports `loguru`. The error is `ModuleNotFoundError: No module named 'loguru'`.
- The test dependency list was inferred from the tests' own imports and missed project-module transitive imports. This was the risk named in §8.
- My local environment had `loguru` installed globally, which masked it. This is environment-dependent, not a code defect.

**Reproduction and complete fix, done locally only:**
- An isolated venv with only the pinned file reproduces the CI error exactly.
- Iteratively installing what the suite needed, one missing module at a time, gives exactly: `loguru`, `APScheduler`, `portalocker`, `uiautomator2`, `pyminitouch`. They are imported at module level by `utils` / `gui_server` / `stats`.
- With these, the venv runs all 3 scripts and `tests/` at **115 OK**.
- Pinned in `tests/requirements-test.txt` to the versions installed: loguru 0.8.0, APScheduler 3.11.3, portalocker 4.4.2, uiautomator2 3.7.1, pyminitouch 0.3.3.
- Windows/3.12 wheels were verified for the first four. pyminitouch exists only as a pure-Python sdist, so it builds from source on Windows.
- **This fix is not pushed.** A second push to the validation branch needs authorization.

### 13.5 Remaining risks
- The pyminitouch sdist build on Windows is unverified until the next run.
- Windows-only transitive imports may exist that the Linux venv cannot reveal.
- Node 20 → node24 action migration is backlog (not done, per instructions).
- `docs/SYSTEM_AR.md` is still untracked and untouched.

## 14. Dependency correction and second isolated validation
**Final `tests/requirements-test.txt`** (12 direct pins):
- numpy 2.5.5, scipy 1.18.1, pillow 13.0.0, opencv-python-headless 5.1.0.95, onnxruntime 1.32.0, flask 3.1.3, PySide6 6.12.0
- loguru 0.8.0, APScheduler 3.11.3, portalocker 4.4.2, uiautomator2 3.7.1, pyminitouch 0.3.3

**Why each added package is needed.** All are imported by existing project code that the tests load:
- `log.py:4` loguru;
- `utils.py:1347` apscheduler;
- `utils.py:1394` portalocker;
- `utils.py:2317/2371/2373/2406` pyminitouch, uiautomator2.

`utils` runs code at import time that reaches the function-level imports. That is why a static top-level scan found only loguru.

**Origin** (PyPI metadata):
- loguru: github.com/Delgan/loguru
- uiautomator2: github.com/openatx/uiautomator2
- pyminitouch: github.com/williamfzc/pyminitouch
- APScheduler, portalocker: PyPI project pages
- All five are already runtime dependencies in `src/requirements.txt`, so nothing new is introduced to the project.

**Isolated environment** (fresh venv, no system site-packages, `--no-cache-dir`, Linux Python 3.13.18):
- `pip install -r tests/requirements-test.txt` → exit 0; 37 packages.
- `pip check` → "No broken requirements found".
- replay_benchmark 3 OK, minion_giant 2 OK, deck_catalog 7 OK, `unittest discover -s tests` **115 OK, 0 skipped**.

**Remote:**
- Commit `74cfd8198774b4638963aeea795a5200ceb3111f` on `ci-validate/mission-003` touches `tests/requirements-test.txt` only (+8).
- Run https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46414789116 (head_sha matches), conclusion **success**.

| Job | Result |
|---|---|
| build 3.10 / 3.11 / 3.12 / 3.13 | success |
| checks | success |
| training-smoke | success |
| unit-tests | **success**: replay_benchmark 3 OK, minion_giant 2 OK, deck_catalog 7 OK, `tests/` **Ran 115, OK, 0 skipped** |
| commit | **skipped** |

**Windows dependency compatibility, actual CI evidence:**
- pyminitouch 0.3.3 sdist built on Windows/Python 3.12.10: "Building wheel for pyminitouch (pyproject.toml): finished with status 'done'" → `pyminitouch-0.3.3-py3-none-any.whl`.
- All 12 pins installed. Transitive packages resolved on Windows include adbutils 2.12.0, lxml 6.2.1, requests 2.34.2, retry2 0.9.5, win32-setctime 1.2.1, tzlocal 5.4.5, and others (the full list is in the job log).

**Production and publication:**
- `ccr-d344ab20-onpy71` is still `2d72b9cdd2190595d961cf9599ed6425c91e3ca5`.
- `commit` was skipped, so no binaries were published.

**Remaining risks:**
- Transitive packages are not pinned. The direct pins limit drift, and the job prints `pip freeze`.
- Node 20 action migration is still backlog.
- The ResourceWarning "4 uncollectable objects" at interpreter shutdown is pre-existing and harmless.

## 15. Production integration
**Commits pushed** — a normal fast-forward `2d72b9c..5134c62`; the remote was still `2d72b9c` before the push:

| SHA | Content |
|---|---|
| `0319d48bd888b9ba1bd167f5a0d1d541d082439d` | exact validated implementation commit (same SHA) |
| `74cfd8198774b4638963aeea795a5200ceb3111f` | exact validated dependency correction (same SHA) |
| `5134c6212318581dd6390b2b1eed746e13558d73` | this report only |

Before integration, the 8 implementation files were byte-identical to `74cfd81`.

**Production CI:** https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46417045383 (push on `5134c62`, conclusion success)

| Job | Result |
|---|---|
| build 3.10 / 3.11 / 3.12 / 3.13 | success |
| checks (engine, spells, vision, TensorRT, DirectML) | success |
| training-smoke | success |
| unit-tests | success — pinned install incl. "Successfully built pyminitouch"; replay_benchmark Ran 3, minion_giant Ran 2, deck_catalog Ran 7, `tests/` **Ran 115 OK, 0 skipped** |
| commit (publication) | **success — published** |

**Publication check:**
- The bot commit `db05c58` has parent `5134c62` (the validated revision).
- It changes only `assets/royale/engine/clash_royale_env.cp310–cp313-win_amd64.pyd`.
- Log: `5134c62..db05c58 HEAD -> ccr-d344ab20-onpy71`, a plain fast-forward: no force, no rebase, and the same-revision check passed.
- All four mandatory jobs succeeded first (`needs: [build, checks, training-smoke, unit-tests]`).

**Final production HEAD:** `db05c58` → `5134c62` → `74cfd81` → `0319d48` → `2d72b9c`.

**Backlog (not done):**
- Migrate GitHub Actions from Node 20 to node24 majors.
- Lock transitive test dependencies.
- Further fixture improvements, only if future evidence requires them.

**Remaining risks:**
- Unpinned transitive test packages.
- Node 20 deprecation.
- `unit-tests` adds Windows CI time and can now block engine publication (intended).

**Rollback:** `git revert db05c58 5134c62 74cfd81 0319d48` (normal reverts, no history rewrite).
