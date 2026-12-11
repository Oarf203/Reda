param([string]$Binary = "$PSScriptRoot/../shell/target/debug/reda-shell.exe", [int]$Count = 10)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $Binary).Path
if ($Count -lt 1) { throw 'Count must be positive' }
foreach ($round in 1..$Count) {
    $app = Start-Process -FilePath $exe -PassThru
    try {
        $deadline = (Get-Date).AddSeconds(30)
        do {
            Start-Sleep -Milliseconds 150
            $app.Refresh()
            if ($app.HasExited) { throw "App exited before ping: $($app.ExitCode)" }
        } until ($app.MainWindowTitle -eq 'Reda - engine online' -or (Get-Date) -ge $deadline)
        if ($app.MainWindowTitle -ne 'Reda - engine online') { throw "Round $round timed out awaiting engine ping" }
        if (-not $app.CloseMainWindow() -or -not $app.WaitForExit(10000)) { throw 'App did not close normally' }
        if ($app.ExitCode -ne 0) { throw "App exit code: $($app.ExitCode)" }
        $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($app.Id)" | Where-Object { $_.Name -like 'python*.exe' })
        if ($children.Count) { throw "Orphaned engine: $($children.ProcessId)" }
        Write-Output "Round $round PASS: ping acknowledged, normal exit, zero Python children"
    } finally {
        if (-not $app.HasExited) { $app.Kill() }
        $app.Dispose()
    }
}
