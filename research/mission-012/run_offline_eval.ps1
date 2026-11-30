<#
Mission 019 - Windows entry point (run from the CoC_Bot repo root, branch research/mission-012 checked out).
Installs nothing, downloads nothing, uploads nothing, never starts the game or the bot.

  Stage 1 (always): READ-ONLY inventory -> Python, GPU (nvidia-smi), onnxruntime version + providers,
                    SHA-256 of every model in %USERPROFILE%\.CoC_Bot\models, shipped native engine builds.
  Stage 2 (-Runtime): loads models / engine. CUDA or TensorRT session creation can WRITE provider caches
                    (e.g. TensorRT engine cache) - that is why it is opt-in.

  powershell -ExecutionPolicy Bypass -File research\mission-012\run_offline_eval.ps1 [-Out research_out] [-Yogurt D:\yogurt] [-Runtime]
Exit code: 1 if any step FAILED, else 0. Results: <Out>\inventory.json, <Out>\summary.json, per-step JSON.
#>
param([string]$Out = "research_out", [string]$Yogurt = "", [switch]$Runtime, [string]$Python = "python")
$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$S = "research/mission-012/scripts"; $T = "research/mission-012/tests"
$steps = New-Object System.Collections.ArrayList; $fails = 0

function Record($name, $status, $sec, $detail) {
  [void]$steps.Add([ordered]@{ step = $name; status = $status; seconds = $sec; detail = $detail })
  Write-Host ("   -> {0} {1}" -f $status, $detail)
}
function Step($name, [string[]]$argv) {
  Write-Host "== $name"; $t0 = Get-Date
  & $Python @argv; $rc = $LASTEXITCODE
  $sec = [int]((Get-Date) - $t0).TotalSeconds
  if ($rc -eq 0) { Record $name "PASS" $sec "" } else { Record $name "FAIL" $sec "exit $rc"; $script:fails++ }
}
function Skip($name, $missing) { Write-Host "== $name"; Record $name "SKIPPED" 0 "missing: $missing" }

if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) { Write-Host "missing dependency: $Python"; exit 2 }

# ---- Stage 1: read-only inventory -------------------------------------------------------------------------------
$inv = [ordered]@{ stage = "inventory (read-only)" }
$inv.python = (& $Python -c "import sys,platform; print(sys.version.split()[0], platform.platform())") -join " "
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
$inv.gpu = if ($smi) { (& nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader) -join "; " } else { "nvidia-smi not found" }
$inv.onnxruntime = (& $Python -c "import onnxruntime as o; print(o.__version__, o.get_available_providers())" 2>&1) -join " "
$md = Join-Path $env:USERPROFILE ".CoC_Bot\models"
$inv.user_models = @()
if (Test-Path $md) {
  foreach ($f in Get-ChildItem $md -File -Include *.onnx, *.json, *.engine -Recurse) {
    $inv.user_models += [ordered]@{ file = $f.FullName.Substring($md.Length + 1); bytes = $f.Length; sha256 = (Get-FileHash $f.FullName -Algorithm SHA256).Hash.ToLower() }
  }
} else { $inv.user_models = "missing: $md" }
$inv.engine_builds = @(Get-ChildItem "assets/royale/engine/clash_royale_env*" -ErrorAction SilentlyContinue |
  ForEach-Object { [ordered]@{ file = $_.Name; sha256 = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower() } })
$inv.note = "cloud reference: cr_detector_v8.onnx sha256 b9c39616... (Mission 013); a different hash only shows the bytes differ; it does not establish who trained the model or on what data"
$inv | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $Out "inventory.json")
Record "inventory (read-only)" "PASS" 0 ""

# ---- offline experiments (CPU, no model caches) ------------------------------------------------------------------
Step "sim mechanics (M011)"          @("-B", "$S/mission011_sim.py", ".", "$Out/m011.json")
Step "final validation (M016)"       @("-B", "$S/mission016.py", ".", "$Out/m016.json")
Step "A2 + replay membership (M018)" @("-B", "$S/mission018.py", ".", "$Out/m018.json")
Step "regression tests (sim A/B)"    @("-B", "-m", "unittest", "$T/test_sim_numerics.py")
Step "regression tests (sim A2)"     @("-B", "-m", "unittest", "$T/test_sim_a2.py")

# ---- Stage 2: runtime activation (opt-in) ------------------------------------------------------------------------
if ($Runtime) {
  Step "policy/board functional (M006)" @("-B", "$S/mission006_experiments.py", ".", "$Out/m006.json")
  Step "model inventory + dt sweep (M013)" @("-B", "$S/mission013.py", ".", "$Out/m013.json")
  Step "component diagnostics (M021)" @("-B", "$S/mission021_diag.py", ".", "$Out/m021_diag.json")
  Step "state representation (M020)" @("-B", "$S/mission020_state.py", ".", "$Out/m020_state.json")
  if ($inv.engine_builds.Count -gt 0) { Step "native engine validation (M019)" @("-B", "$S/mission019_native.py", ".", "$Out/m019_native.json") }
  else { Skip "native engine validation (M019)" "assets/royale/engine/clash_royale_env*.pyd" }
  $det = Join-Path $md "cr_detector_v8.onnx"
  if (-not $Yogurt) { Skip "detector on Yogurt test (M013)" "-Yogurt <extracted Yogurt v2 dir>" }
  elseif (-not (Test-Path $Yogurt)) { Skip "detector on Yogurt test (M013)" "directory $Yogurt" }
  elseif (-not (Test-Path $det)) { Skip "detector on Yogurt test (M013)" $det }
  else { Step "detector on Yogurt test (M013)" @("-B", "$S/mission013_yogurt_eval.py", ".", $Yogurt, "$Out/m013_yogurt.json") }
} else {
  foreach ($n in "policy/board functional (M006)", "model inventory + dt sweep (M013)", "component diagnostics (M021)", "state representation (M020)", "native engine validation (M019)", "detector on Yogurt test (M013)") {
    Skip $n "-Runtime switch (loads models / may write provider caches)" }
}

[ordered]@{ counts = @{}; aggregate = "PENDING"; steps = $steps } | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $Out "summary.json")
Step "unified research view" @("-B", "research/mission-012/research_cli.py", "view", "--results", $Out, "--out", $Out)
$c = [ordered]@{ PASS = @($steps | Where-Object { $_.status -eq "PASS" }).Count; FAIL = $fails
                 SKIPPED = @($steps | Where-Object { $_.status -eq "SKIPPED" }).Count }
[ordered]@{ counts = $c; aggregate = $(if ($fails) { "FAIL" } else { "PASS" }); steps = $steps } |
  ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $Out "summary.json")
$steps | ForEach-Object { "{0,-8} {1}  {2}" -f $_.status, $_.step, $_.detail } | Write-Host
if ($fails) { exit 1 } else { exit 0 }
