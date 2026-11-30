# MISSION 002 — CI reliability and safe publication gates

Base: branch `ccr-d344ab20-onpy71`, HEAD = remote = `d5d90d2a58bc43bace41add5e38d1a86cc1168c3` (verified 2026-11-30). Nothing committed or pushed.
Environment: Linux container, Python 3.13.18, onnxruntime 1.29.0 (CPU), no GPU, no Windows engine `.pyd` loadable, PySide6 available (offscreen).

## 1. Verified root cause (F007)
- `src/settings.py:12-15` does `import configs` and falls back to `import configs_build`. Both files are gitignored (`.gitignore:11-12`), so they are absent in CI and in any clean checkout.
- **Failure A**: `test_training_stays_off_by_default` imports `settings`, which raises `ModuleNotFoundError: configs_build`.
- **Failure B**: `test_adb_and_stream_fixes` calls `RoyaleBot.run()` (`game.py:629`), then `preflight.log_preflight` (`preflight.py:134`). In this chain:
  - `run_preflight()` fails to import `configs_build` and records the error `"Pre-flight check failed: No module named 'configs_build'"`.
  - `log_preflight` then calls `log.error`.
  - The test's stub logger (`SimpleNamespace(info, warning, debug)`) has no `error`, so the call raises `AttributeError`.
- **The logger failure depends on the configuration failure.** With a config present, preflight returns ok, and `log.error` is never called (verified below). The stub logger is therefore not defective on its own. Adding `error` to it would only move the failure: `run()` would abort on the failed preflight and the test's real assertion would fail.

## 2. Before-fix reproduction (clean worktree, no configs)
```
git worktree add --detach <scratch>/wt HEAD        # clean checkout: only src/configs.template.py exists
cd <scratch>/wt && python3 -B scripts/test_royale_vision.py   -> exit 1, "2 failed"
  FAIL test_adb_and_stream_fixes — AttributeError: 'types.SimpleNamespace' object has no attribute 'error'
       (test_royale_vision.py:591 -> game.py:629 run -> preflight.py:134 log_preflight)
  FAIL test_training_stays_off_by_default — ModuleNotFoundError: No module named 'configs_build'
       (test_royale_vision.py:872 -> settings.py:15)
```
This is identical to the CI log of run `d1b1f90` (job `checks`).

Isolation check, in the scratch worktree only:
- `cp src/configs.template.py src/configs.py` → vision test exit 0, "all passed"; file removed afterwards.
- `run_preflight()` with no config → `ok=False`, with errors `["Pre-flight check failed: No module named 'configs_build'"]`.
- `run_preflight()` in the primary checkout (has configs) → `ok=True`.

The user's primary checkout and its `src/configs.py` were not touched.

## 3. Minimal implementation
**`scripts/test_royale_vision.py`** (test-only):
- New fixture `_tracked_configs()`:
  - **only when** neither `configs` nor `configs_build` can be found, it loads the tracked `src/configs.template.py` as module `configs`;
  - after the `with` block it removes every module first imported inside it, so `sys.modules` is restored;
  - when a real config exists it does nothing, so the user's own values are used.
- `test_training_stays_off_by_default`: imports and `default_settings()` run inside `_tracked_configs()`. The assertions are unchanged.
- `test_adb_and_stream_fixes`:
  - `preflight.log_preflight` is replaced by a passing result during the `start_game → _recover` part, and restored in `finally`;
  - preflight reads the machine's configs, ADB and disk, and is not what this test checks (`start_game` failure → `_recover`);
  - the assertions are unchanged, and the stub logger is unchanged, because the evidence shows `error` is only reached through the config failure.

**`.github/workflows/royale_engine.yml`** (publication gate):
- `commit.needs: build` became `[build, checks, training-smoke]`.
  - GitHub's implicit `success()` skips `commit` if any of them fails or is skipped.
  - There is no `always()` and no `continue-on-error` anywhere in the file (verified by grep).
- `commit.if: github.event_name == 'push' || inputs.publish`, plus a new `workflow_dispatch` input `publish` (default **false**). A manual test run builds and tests but publishes nothing unless asked.
- Same-revision guarantee:
  - checkout pins `ref: ${{ github.sha }}`;
  - before committing, the job fetches the branch and **publishes only if the tip still equals `github.sha`**;
  - the old `git pull --rebase` is removed. It could put binaries built and tested on commit X on top of a newer, unvalidated commit Y.
  - if the branch moved, it exits 0 without publishing, and the newer commit's own run builds its engines.

No runtime source code (`src/`) was changed.

## 4. Changed files
| File | Change |
|---|---|
| `scripts/test_royale_vision.py` | +33 / −3 (fixture, preflight stub, `with` block) |
| `.github/workflows/royale_engine.yml` | +19 / −2 (needs, if, dispatch input, revision check) |
| `docs/audit/*.md` (untracked) | 4 Mission 001 reports (test summary corrected to "253 … six successful groups, one blocked, two not executed") + this report |
| `docs/SYSTEM_AR.md` (untracked) | unchanged, not part of this change |

## 5. Before / after evidence
| Run | Checkout | Command | Exit | Result |
|---|---|---|---|---|
| before | clean worktree (no configs) | `python3 -B scripts/test_royale_vision.py` | 1 | 2 failed (A, B) |
| after | clean worktree (no configs) | same | **0** | 107 PASS, all passed |
| after | primary (with user configs) | same | **0** | 107 PASS, all passed |
| after | clean | `test_royale_spells.py` | 0 | PASS |
| after | clean | `test_royale_minion_giant.py` | 0 | PASS |
| after | clean | `test_royale_replay_benchmark.py` | 0 | PASS |
| after | clean | `test_royale_deck_catalog.py` | 1 | FAIL — same `configs` import (via `gui_server`), **pre-existing** (exit 1 before the fix too), not in CI |
| after | primary | `QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests` | 0 | 110 OK |
| after | clean | same | 1 | 2 errors (`test_preflight_adb_check` in phase2 and ui_phase2): same `configs` import, pre-existing, not in CI |
| — | — | `test_royale_engine.py` | — | BLOCKED (Windows `.pyd` only) |
| — | — | `test_royale_training.py`, `test_royale_exit.py` | — | NOT RUN (they train) |

Workflow graph, checked with `yaml.safe_load`:
`build: -`, `checks: build`, `training-smoke: build`, `commit: [build, checks, training-smoke] if push || inputs.publish`.

## 6. Publication dependency graph
```
build (3.10, 3.11, 3.12, 3.13)
 ├─> checks          (engine, spells, vision tests; TRT/ORT install)
 ├─> training-smoke  (training + exit tests)
 └─────────────┬───────────────┘
               v
commit  (all three succeeded) AND (push OR publish=true) AND (branch tip == github.sha)  -> push .pyd
```

## 7. Remaining environment blockers
- Windows GitHub Actions has not run this change. A local pass is not a CI pass.
- `checks` also installs `onnxruntime-gpu` + TensorRT libs and runs `ort_gpu._install()`. Those steps were not reproducible here.
- **Remote validation needs a push.** Any push to this branch touching these paths triggers the workflow. With the new gate, publication still happens on a green push (intended). For a test without publication: push, then use the manual run, where `publish` defaults to false.

## 8. Risk and regression analysis
- **Test fixture.** It acts only when no config exists. Modules imported under it are dropped afterwards, so later tests import them fresh. Risk: low.
- **Preflight stub.** It is scoped with `try/finally` to one block, and `preflight` itself remains covered by `tests/test_phase*_stability.py`. Risk: low.
- **Gate is stricter.**
  - `training-smoke` failures (e.g. a slow torch download) now block publication. That is intended, but it can delay engines.
  - A push followed quickly by another push publishes only for the newest commit. Correct, but older runs end "success" without publishing.
- **Out of scope, still present:** the `configs` dependency in `test_royale_deck_catalog.py` and in 2 tests in `tests/`. These run in no CI, so they don't affect CI. Recommended as a separate reviewed change together with adding them to CI (F004).

## 9. Rollback
```
git checkout -- scripts/test_royale_vision.py .github/workflows/royale_engine.yml
```
After a commit: `git revert <commit>`. Nothing is published by this mission.

## 10. Diff summary
```
 .github/workflows/royale_engine.yml | 21 +++++++++++++++++++--
 scripts/test_royale_vision.py       | 36 +++++++++++++++++++++++++++++++++---
 2 files changed, 52 insertions(+), 5 deletions(-)
```
Full diff: `git diff` in the primary checkout (102 lines).

## 11. Final review addendum
- **Publication restricted to the production branch.**
  - `commit.if` is now `(push && github.ref == 'refs/heads/ccr-d344ab20-onpy71') || (workflow_dispatch && inputs.publish)`, with `needs: [build, checks, training-smoke]` and GitHub's implicit `success()`.
  - Failed, cancelled or skipped needs → `commit` is skipped. There is no `always()` and no `continue-on-error`.
- **No overwrite or rebase.**
  - Checkout is pinned to `github.sha`, and publication happens only if the branch tip == `github.sha`.
  - The push is a plain fast-forward `git push origin HEAD:<branch>`: no `--force`, no rebase. If the branch moves between the check and the push, the push is rejected.
- **Validation strategy.**
  - Push Commit B to a separate branch `ci-validate/mission-002`. The push triggers the workflow (paths match).
  - On that branch `github.ref` ≠ production, so `commit` evaluates to false and is **skipped**: no binaries are published anywhere.
  - Production policy is unchanged, except that it is now stricter.
- **Syntax.**
  - `actionlint v1.7.7` (installed in the session's Go toolchain, outside the repo) returns exit 0 on the new file and on the baseline.
- **Pre-existing clean-checkout failures, deferred to a CI-coverage task:**

  | Test | Failure | In CI before this change? |
  |---|---|---|
  | `scripts/test_royale_deck_catalog.py` | exit 1, `ModuleNotFoundError: configs` / `configs_build` via `gui_server` | no |
  | `tests/test_phase2_stability.py::TestPreflightChecks::test_preflight_adb_check` | same import | no |
  | `tests/test_ui_phase2.py::TestUiPhase2Preflight::test_preflight_adb_check` | same import | no |
- **Final local re-run (primary checkout):** `python3 -B scripts/test_royale_vision.py` → exit 0, all passed. Windows CI has **not** run.

## 12. Remote validation evidence (isolated branch)
- **Gate before the push:**
  - `commit.if` = `github.ref == 'refs/heads/ccr-d344ab20-onpy71' && (push || (workflow_dispatch && inputs.publish))`. A manual run on any other branch cannot publish even with `publish=true`.
  - `actionlint` v1.7.7 → exit 0 on all workflows.
  - Other workflows cannot fire for this branch: `build_launcher` runs only on push to production, `build_release` only on `v*` tags, `deploy_webapp` only on push to `main` or a manual run.
- **Branch:** https://github.com/tiktok7daniel-stack/CoC_Bot/tree/ci-validate/mission-002
- **Commit:** `286107b67d26cc80b302d02a0966c810f70af86e` on base `d5d90d2`. It contains only `scripts/test_royale_vision.py` and `.github/workflows/royale_engine.yml` (+53 / −5).
- **Run:** https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46395190841 (event `push`, conclusion **success**)

| Job | Result | Steps |
|---|---|---|
| build (3.10) | success | Build, Check it loads |
| build (3.11) | success | same |
| build (3.12) | success | same |
| build (3.13) | success | same |
| checks | success | engine + spell tests with the real engine; vision tests ("The 6.6 eyes…"); TensorRT install/load; DirectML onnxruntime install/load |
| training-smoke | success | existing CI training smoke + Expert Iteration (the workflow's own job, not started by me) |
| commit | **skipped** | gate held: not the production branch |

- **After the run:** `ccr-d344ab20-onpy71` is still `d5d90d2` (no production change, no `.pyd` published). The validation branch is still `286107b` (no bot commit was added).
- **Remaining:**
  - The production gate path (push to production → publish) has not been exercised. It will be on the first authorized production push.
  - The 3 pre-existing clean-checkout failures (§11) are still deferred.
  - The validation branch is kept for review.

## 13. Production integration
**Commits pushed** (a normal fast-forward `d5d90d2..5d97c78`; remote was still `d5d90d2` before the push, no divergence):

| SHA | Content |
|---|---|
| `286107b67d26cc80b302d02a0966c810f70af86e` | the **exact validated commit**, fast-forwarded (same SHA as the validation branch): `scripts/test_royale_vision.py`, `.github/workflows/royale_engine.yml` |
| `5d97c78eebcf9c5d2358c27e827e7cfe6ce1e989` | `docs/audit/` × 5 (reports only; `docs/SYSTEM_AR.md` excluded) |

**Production CI:** https://github.com/tiktok7daniel-stack/CoC_Bot/actions/runs/46398253500 (push on `5d97c78`, conclusion success)

| Job | Result |
|---|---|
| build 3.10 / 3.11 / 3.12 / 3.13 | success (Build, Check it loads) |
| checks | success: real-engine checks (engine + spells), vision tests, TensorRT install/load, DirectML ORT |
| training-smoke | success (existing job) |
| commit (publication) | **success: published** |

**Publication check:**
- Bot commit `a48848b65cbf84660a010eaef0a5797f5253e112`, author `github-actions[bot]`, parent `5d97c78` (the validated revision).
- It changes **only** `assets/royale/engine/clash_royale_env.cp310–cp313-win_amd64.pyd` (same sizes, rebuilt bytes).
- Log: `5d97c78..a48848b HEAD -> ccr-d344ab20-onpy71`, a fast-forward with no force and no rebase. The same-revision check passed (the branch tip was `5d97c78` at publish time).

**Final production HEAD:** `a48848b` (engines) → `5d97c78` (docs) → `286107b` (fix) → `d5d90d2`.

**Remaining risks:**
- The GitHub warning that Node 20 actions (`checkout@v4`, `download-artifact@v4`) are forced onto Node 24. Nothing failed, but a version bump should be planned.
- A failing `training-smoke` now blocks engine publication. This is intentional.

**Deferred:** the clean-checkout failures in `test_royale_deck_catalog.py`, `tests/test_phase2_stability.py::test_preflight_adb_check` and `tests/test_ui_phase2.py::test_preflight_adb_check` (same `configs` import; not in CI).

**Rollback:** `git revert a48848b 5d97c78 286107b` (normal revert commits, no history rewrite). Reverting only `286107b` restores the old gate and the old failing tests.

The validation branch `ci-validate/mission-002` is kept, as instructed.
