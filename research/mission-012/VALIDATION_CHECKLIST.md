# Final research validation checklist (state at Mission 021)

Legend:
- ✅ verified here, with the evidence named in `results/`
- ⚠️ verified, with a recorded observation
- 🟦 needs the Windows PC (see `WINDOWS_RUN.md`)
- ⛔ needs permissions or independent ground truth

## Provenance
- ✅ Every view item links to its script (with the current SHA-256 and the SHA-256 recorded at execution), its result file (with SHA-256), its model checksum (recorded vs now) and its environment (`research_cli.py`, M021).
- ✅ No claim that inputs are unchanged. Each item lists `provenance.verified` and `provenance.unverified`. Experiments before M021 did not record a script hash, so for them the script is listed as unverified.
- ✅ Hash ≠ ownership: this is enforced in the view, and the tests check it.
- ⛔ policy.onnx training membership: under the code defaults, all 52 parts were used. The actual build arguments were not recorded.
- ⛔ board.onnx membership: **uncertain**. The parts listed as unseen are unseen only if the build used its defaults.

## Numerical consistency and determinism
- ✅ policy/board ONNX: batch vs single max abs deviation is under 1e-4; outputs are finite; reruns are bitwise identical (M021).
- ✅ Python sim BASE/A/A2/B: deterministic across processes. Convergence and hit counts are in M016/M018.
- ✅ Native engine (Linux build): deterministic in-process and across processes; 45/45 repo tests pass (M019).
- 🟦 The same checks on the shipped Windows `.pyd`.

## State encoding
- ✅ 14/14 input-encoding invariants (M020).
- ✅ policy wrapper: hand-order invariant; the playable mask equals a renormalised subset; unknown cards are dropped; the tile is in our half (M021).

## Failure handling
- ✅ Native engine: a bad deck raises ValueError; there are no hangs or crashes (M021).
- ⚠️ Native engine: it **accepts NaN coordinates and an invalid hand slot silently**. Recorded only; the engine is not changed.
- ⚠️ policy wrapper: NaN time or infinite elixir gives **non-finite output**, because there is no input guard. Out-of-vocabulary ids raise InvalidArgument.
- ✅ Python sim variants A/A2/B raise on invalid dt. ⚠️ BASE hangs on dt ≤ 0 (M016).

## Model quality (separate from functional success)
- ✅ (preliminary) The cloud v8 detector on the Yogurt v2 test: mAP50 0.2858, recall 0.2207. Training overlap is unknown.
- 🟦 The user's fine-tuned detector on the same images.
- ⛔ policy/board accuracy: only author-reported numbers exist, from a leaky split.
- ⛔ Agent strength (win rate) and simulator fidelity to the real game.
