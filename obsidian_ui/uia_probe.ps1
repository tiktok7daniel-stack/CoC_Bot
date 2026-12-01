param(
    [string]$PythonExe = "C:\Users\tikto\.gemini\antigravity\scratch\clash-workspace\.venv-obsidian\Scripts\python.exe",
    [string]$Launcher = "C:\Users\tikto\.gemini\antigravity\scratch\clash-workspace\CoC_Bot_Obsidian_RC\obsidian_ui\standalone_launcher.py",
    [string]$OutJson = "C:\Users\tikto\.gemini\antigravity\scratch\clash-workspace\CoC_Bot_Obsidian_RC\obsidian_ui\results\uia_audit.json"
)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$proc = Start-Process -FilePath $PythonExe -ArgumentList @("-B", $Launcher, "--ephemeral") -PassThru
Start-Sleep -Milliseconds 1800

$root = [System.Windows.Automation.AutomationElement]::RootElement
$cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $proc.Id)
$win = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)

$items = @()
if ($null -ne $win) {
    $all = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($el in $all) {
        $ct = $el.Current.ControlType.ProgrammaticName
        $nm = $el.Current.Name
        if ($nm -or $ct -in @("ControlType.Button", "ControlType.Edit", "ControlType.CheckBox", "ControlType.ComboBox", "ControlType.Window", "ControlType.Dialog")) {
            $items += [PSCustomObject]@{
                ControlType = $ct
                Name = $nm
                IsEnabled = $el.Current.IsEnabled
                IsKeyboardFocusable = $el.Current.IsKeyboardFocusable
                HasKeyboardFocus = $el.Current.HasKeyboardFocus
            }
        }
    }
}

$outObj = [PSCustomObject]@{
    window_found = ($null -ne $win)
    window_name = if ($null -ne $win) { $win.Current.Name } else { $null }
    total_uia_nodes = $items.Count
    sample_nodes = $items | Select-Object -First 40
}
New-Item -ItemType Directory -Force -Path (Split-Path $OutJson) | Out-Null
$outObj | ConvertTo-Json -Depth 5 | Set-Content -Path $OutJson -Encoding UTF8
Write-Host "WINDOW_FOUND:$($outObj.window_found) NODES:$($outObj.total_uia_nodes)"
$items | Select-Object -First 15 | Format-Table -AutoSize

if (!$proc.HasExited) { $proc.Kill() }
