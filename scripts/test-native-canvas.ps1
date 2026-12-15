param([switch]$Desktop)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
function Get-CanvasTestWindow {
    $desktop = [System.Windows.Automation.AutomationElement]::RootElement
    foreach ($process in Get-Process -Name 'lceda-pro' -ErrorAction SilentlyContinue) {
        $filter = [System.Windows.Automation.PropertyCondition]::new(
            [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $process.Id)
        foreach ($item in $desktop.FindAll([System.Windows.Automation.TreeScope]::Children, $filter)) {
            if ($item.Current.Name -like 'BREATH-555-R3 | *') { $item.Current.NativeWindowHandle }
        }
    }
}
$before = @(Get-CanvasTestWindow)
$env:REDA_CANVAS_SMOKE = '1'
if ($Desktop) {
    $env:REDA_CANVAS_DESKTOP = '1'
    python -B scripts/isolated_regression.py --desktop
} else {
    python -B scripts/isolated_regression.py test_canvas
}
$result = $LASTEXITCODE
for ($i=0; $i -lt 10; $i++) {
    $extra = @(Get-CanvasTestWindow | Where-Object { $_ -notin $before })
    if (!$extra.Count) { break }
    Start-Sleep -Milliseconds 300
}
if ($extra.Count) { throw "LCEDA windows still open after regression: $extra" }
Write-Output 'PASS: no additional BREATH-555-R3 windows'
exit $result
