# Clash Royale Stage 1 handoff

Run the commands below in a checkout of [royale-selfplay-lab](https://github.com/tiktok7daniel-stack/royale-selfplay-lab). The trainers, evaluator, and preview tools live there. Check the linked branch before using each command, since the work is on separate branches.

## 1. Start and resume Hog 2.6 training

Use [the restart guide on `codex/stage1-restart`](https://github.com/tiktok7daniel-stack/royale-selfplay-lab/blob/codex/stage1-restart/docs/training/stage1-restart.md). From the lab checkout root in PowerShell, with its Python 3.12 virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-16635.txt
.\.venv\Scripts\python.exe scripts\train_stage1.py --config configs\stage1-hog-mirror.json --run runs\stage1-hog-mirror-restart --checkpoint-every 1
```

Resume the replacement run after it has created its first checkpoint:

```powershell
.\.venv\Scripts\python.exe scripts\train_stage1.py --run runs\stage1-hog-mirror-restart --resume --checkpoint-every 1
```

The previous run, `stage1-hog-mirror-w3-p50`, had no checkpoint. Linux tests verified termination, recovery from a corrupt checkpoint, and continuation after a forced kill in a tiny configuration. Windows restart still needs verification on DANIEL's PC.

## 2. Qualify a checkpoint for live preview

Use [the Stage 1 gate guide on `codex/stage1-gate`](https://github.com/tiktok7daniel-stack/royale-selfplay-lab/blob/codex/stage1-gate/docs/training/stage1-gate.md). First pin the approved Gate 0 bot's `actor.safetensors` and `policy.json` hashes in `runs\stage1-gate-v1-pinned.json` as shown there. Select the replacement run's newest committed checkpoint:

```powershell
$Checkpoint = (Get-ChildItem runs\stage1-hog-mirror-restart\checkpoints -Directory | Where-Object { $_.Name -match '^\d+$' -and (Test-Path (Join-Path $_.FullName 'manifest.json')) } | Sort-Object Name -Descending | Select-Object -First 1).FullName
.\.venv\Scripts\python.exe scripts\eval_stage1_gate.py --checkpoint "$Checkpoint" --config runs\stage1-gate-v1-pinned.json --games 400 --out "runs\stage1-gate-$(Split-Path -Leaf $Checkpoint)"
```

Gate 0 checks repeatability. The Stage 1 gate checks strength against random legal play, scripted push, and the approved Gate 0 bot. It requires at least 400 completed games per opponent and a lower 95% Wilson bound strictly above 55% against scripted push. The six-game smoke test verified reporting and rejection of an undersized sample. The full evaluation remains pending.

## 3. Verify preview without sending input

- [PR 5](https://github.com/tiktok7daniel-stack/royale-selfplay-lab/pull/5) documents the vision adapter and HP rules. Its hand-label replay found zero tap-eligible frames out of 34. All 34 contained a detected card outside the pinned Hog 2.6 deck.
- Capture an ordered set of real Hog 2.6 frames and test with the intended pinned actor and the detector assets. Record verdicts and abstention reasons. Check timing and screen coordinates in dry run with Null's Royale in the foreground.
- [The draft live-play runbook](https://github.com/tiktok7daniel-stack/royale-selfplay-lab/blob/claude-api/live-play-runbook/docs/live-play/RUNBOOK.md) describes the hardware and preview prerequisites. Use the restart and gate guides above for those two workflows. Hardware commands in the draft still need validation.
- Leave input dispatch disabled. Passing the strength gate qualifies a checkpoint for preview. Dry-run evidence is still required for any later tap decision.
