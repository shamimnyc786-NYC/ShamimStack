#requires -Version 7.0
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$enginePy = "C:\Users\Shamim\ShamimStack\hud_engine.py"
if (-not (Test-Path -LiteralPath $enginePy)) {
    throw "Missing $enginePy"
}

# 1. Confirm helper & injection presence in hud_engine.py
$hits = Select-String -Path $enginePy -Pattern "def get_active_editor_context|get_active_editor_context\(\)|ctx_note"
if (-not $hits) {
    throw "Expected get_active_editor_context and ctx_note in $enginePy"
}
$hits | Select-Object LineNumber, Line | Format-Table -AutoSize

# 2. Restart existing hud_engine.py processes cleanly
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match "hud_engine\.py" } |
    ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Host "[STOPPED] Old hud_engine.py PID $($_.ProcessId)" -ForegroundColor Yellow
    }

$venvDir  = "C:\Users\Shamim\ShamimStack\.venv"
$pywExe   = Join-Path $venvDir "Scripts\pythonw.exe"
$pyExe    = Join-Path $venvDir "Scripts\python.exe"
$runner   = if (Test-Path -LiteralPath $pywExe) { $pywExe } elseif (Test-Path -LiteralPath $pyExe) { $pyExe } else { "python" }

Start-Process -FilePath $runner -ArgumentList "`"$enginePy`"" -WindowStyle Hidden | Out-Null

# 3. Wait for http://127.0.0.1:8771/health
$healthy = $false
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:8771/health" -TimeoutSec 2 -ErrorAction Stop
        if ($h.ok) {
            $healthy = $true
            break
        }
    } catch { }
}

if (-not $healthy) {
    throw "hud_engine.py did not respond on http://127.0.0.1:8771/health within 7.5s"
}
Write-Host "[OK] http://127.0.0.1:8771/health -> ok: True" -ForegroundColor Green

# 4. Probe /ask for active window & recent workspace file context
$askBody = @{
    prompt = "Report the exact foreground_process, foreground_title, and recent_workspace_file from the [Active Window: ...] prefix."
} | ConvertTo-Json

$askResp = Invoke-RestMethod -Uri "http://127.0.0.1:8771/ask" `
    -Method Post `
    -ContentType "application/json; charset=utf-8" `
    -Body $askBody `
    -TimeoutSec 60

Write-Host "[/ask REPLY]" -ForegroundColor Cyan
$askResp.reply
