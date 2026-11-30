# MISSION 020 — Unified offline research prototype

Branch `research/mission-012`, base `49c9b28`. **Production unchanged** (`d758bd4`). No training, no downloads, no game client, nothing wired into the bot.

## The entry point: `research/mission-012/research_cli.py`
```
python -B research/mission-012/research_cli.py run  --out OUT [--yogurt <Yogurt v2 dir>]   # re-run every experiment, then build the view
python -B research/mission-012/research_cli.py view [--results DIR] --out OUT               # view from existing JSON (default: published results/)
python -B research/mission-012/research_cli.py show --out OUT [--section simulators]        # terminal listing
```
- Uses only the standard library.
- `run` calls the existing `run_offline_eval.sh`.
- `view` reads the experiment JSONs and writes `OUT/research_view.json` and `OUT/research_view.md`.

| Section | Source experiment |
|---|---|
| model_inventory | M013 per-model checksums and metadata, plus `manifests/model_inventory.json` |
| recorded_image_eval | M013 Yogurt evaluation |
| state_representation | **new** `scripts/mission020_state.py`: 14 input-encoding invariants for `policy.features` and `board_net.tokens` (lengths, ranges, hand-order invariance, horizon cut-off, unknown-card id, NB truncation, mirror involution) |
| policy_board | M006 E2 |
| simulators | Python M016/M018; native M019 |
| reproducibility | the runner's `summary.json` |

## Integrity rules enforced in code
- **Every item links to its evidence:**
  - the experiment script and its current SHA-256;
  - the result file and its SHA-256;
  - the model checksum: the one recorded by the run, compared with the file as it is now;
  - the environment recorded by the run, or the explicit text "NOT RECORDED by this experiment".
- **Statuses:**
  - `MEASURED`;
  - `STALE`: the model or simulator checksum changed since the run;
  - `MISSING`: could run here but has no result yet;
  - `BLOCKED`: has a reason.
- **Idle-match cost** is shown under a separate item, "IDLE match cost (no actions)", with a note that it is not active-agent performance. Active-agent win rate and latency are **BLOCKED**, with no value.
- **No ownership from a hash:** the user's detector is BLOCKED. Its reason says a different SHA-256 only shows that the bytes differ.
  - Correction: the M019 PS1 note and report implied a different hash meant the model was the user's own. Both are now corrected.
- **Author-published** policy/board accuracies are shown as such, under BLOCKED: the split leaks and there are no unseen games.

## Smoke test (Linux, Python 3.13, CPU) — executed
- `research_cli.py run --yogurt …` exits 0.
- Runner: **14 PASS, 0 FAIL, 0 SKIPPED**.
- View: **16 MEASURED, 0 STALE, 0 MISSING, 7 BLOCKED**, linkage complete.
- `tests/test_research_view.py`: **8 OK**. It runs the real `build()` and checks:
  - all sections are present;
  - every MEASURED item is linked;
  - statuses come from the fixed set;
  - idle cost is separated from agent performance;
  - no ownership wording appears;
  - published metrics are not MEASURED;
  - a changed checksum gives STALE;
  - the CLI writes its files.
- `tests/test_runner.py`: 3 OK.
- Both suites are now steps of the runner.

## BLOCKED (7)
1. User detector inventory: the model is on the Windows PC.
2. User detector evaluation on Yogurt: same reason.
3. Policy published metrics: leaky split, no unseen games.
4. Board published metrics: same reason.
5. Active-agent match performance: needs at least 200 side-swapped matches with real agents.
6. Simulator fidelity to the real game: needs a game client, which is excluded.
7. The PS1 entry point: not executed, because there is no Windows machine here.

## Limitations
- The cloud `cr_detector_v8` measurements depend on `~/.CoC_Bot/models` existing. Without it they read BLOCKED.
- The M013 Yogurt result file records no environment block, and the view says so.
- The native results come from a Linux build, not the shipped `.pyd`.
