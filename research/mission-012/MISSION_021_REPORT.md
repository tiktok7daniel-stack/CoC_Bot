# MISSION 021 — Research validation and closure

Branch `research/mission-012`, base `9f09de9`. **Production unchanged** (`d758bd4`). No training, no downloads, no client. Earlier experiments were not re-run; only the new diagnostics script and the view were executed.

## 1. Provenance corrections (`research_cli.py`)
- **Script hash, two values:**
  - `script_sha256_current`;
  - `script_sha256_recorded_at_execution`. Experiments before M021 did not record it, so they show **"NOT RECORDED"**, with `script_unchanged_since_execution: "UNKNOWN"`.
- **"Inputs verified unchanged" removed.** `MEASURED` now means two things only: the named experiment produced the number, and its recorded model checksum matches the file now. Each item lists `provenance.verified` and `provenance.unverified`; the unverified list always includes the data and dependency versions.
- **Training membership** is a BLOCKED item for each model:
  - policy.onnx: inferred from code defaults; not observed;
  - board.onnx: **UNCERTAIN**, because the unseen parts are unseen only if the build used its defaults.

## 2–4. Component diagnostics (`scripts/mission021_diag.py`, synthetic inputs)
**15/15 verdict checks pass, plus 5 recorded observations.** The class is `functional`; **model quality is not established**.

| Area | Result |
|---|---|
| policy wrapper | valid probabilities; hand-order invariant; playable-mask renormalisation exact; unknown cards dropped; deterministic; tile in our half. Play probability by elixir 0/3/6/10 = 0.37/0.63/0.71/0.90 (descriptive only) |
| ONNX numerics | policy and board: batch vs single max abs deviation < 1e-4; all outputs finite; reruns bitwise identical |
| Failure handling | NaN time or infinite elixir → **non-finite output** (no input guard). Out-of-vocabulary id → InvalidArgument |
| Native engine | a bad deck → clean ValueError; no hang or crash; but **NaN coordinates and an invalid slot are accepted silently** |

The observations are recorded. Nothing was changed in the engine or in production.

- **Separating functional from quality:** every view item has an `evidence_class`. The view holds 15 functional items, 1 quality-measured item (the v8 detector on Yogurt, preliminary), 2 author-reported items (policy and board accuracy), and 8 with no evidence. The smoke tests require that exactly one item is quality-measured.

## 5–6. What remains, and where
- **Windows PC:** `WINDOWS_RUN.md`, two PowerShell commands.
  - Inventory and GPU.
  - The shipped `.pyd` engine.
  - The user's detector on the same Yogurt images.
  - The PS1 script now also runs M020/M021 and builds the unified view.
- **Needs permissions:**
  - **Board training membership:** the original build arguments, plus one authorized IL_Replay download.
  - **Agent strength:** at least 200 side-swapped matches.
- **Needs independent ground truth:** real-game fidelity, and policy/board accuracy on games proven unseen.

## Verification
- `tests/test_research_view.py`: 11 OK. New tests cover explicit provenance, functional ≠ quality, and the membership uncertainty.
- `tests/test_runner.py`: 3 OK.
- `research_cli.py view` on the published results: **16 MEASURED, 0 STALE, 1 MISSING, 9 BLOCKED**, linkage complete. The MISSING item is the runner summary, which only exists after a `run`.

## Final checklist
`VALIDATION_CHECKLIST.md`.
