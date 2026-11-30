# Windows execution package (the only remaining runs that need the user's PC)

**Requirements:** the CoC_Bot repository on branch `research/mission-012`, and the Python the bot already uses (with onnxruntime).
Nothing gets installed, downloaded or uploaded. The game is never started.

```powershell
cd <CoC_Bot folder>
git fetch origin research/mission-012; git checkout research/mission-012
# 1) read-only inventory + CPU simulators (safe, writes only to research_out\)
powershell -ExecutionPolicy Bypass -File research\mission-012\run_offline_eval.ps1 -Out research_out
# 2) + model loading, shipped native .pyd, M020/M021 diagnostics, user's detector on Yogurt (may write ORT/TensorRT caches)
powershell -ExecutionPolicy Bypass -File research\mission-012\run_offline_eval.ps1 -Out research_out -Runtime -Yogurt <extracted Yogurt v2 folder>
```
Send back the whole `research_out\` folder. The files that matter most are `inventory.json`, `summary.json`, `research_view.md` and `m013_yogurt.json`.

| What it closes | Why it needs the PC |
|---|---|
| Python, RTX 4060 driver, onnxruntime providers, SHA-256 of `%USERPROFILE%\.CoC_Bot\models` | the hardware and those files exist only there |
| The shipped `clash_royale_env.cp3xx-win_amd64.pyd` running M019/M021 engine checks | only the Linux rebuild was tested here |
| The user's fine-tuned detector on the same 108 Yogurt test images | the model file is only on the PC |
| GPU latency | there is no GPU here |

A hash that differs from the cloud copy (`b9c39616…`) proves only that the file is different. Who trained the model, and on which data, must come from the training run's own record (for example the trainer's log or `cr_detector_v8.json`).

**Not closable on the PC alone:**
- **Board training membership:** needs the original build arguments, plus one authorized IL_Replay download.
- **Active-agent strength:** needs 200 or more side-swapped matches; this is a separate, authorized benchmark.
- **Real-game fidelity:** needs ground-truth game traces, and a game client is excluded.
