#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$StackRoot = 'C:\Users\Shamim\ShamimStack',
    [string]$ModelRoot = 'C:\Users\Shamim\ShamimStack\\models',
    [string]$LlamaServerExe = '',
    [int]$Port1339 = 1339,
    [int]$Port8771 = 8771,
    [int]$GpuLayers = 12,
    [int]$ContextSize = 2048,
    [int]$StartupTimeoutSec = 300
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$logDir      = Join-Path $env:LOCALAPPDATA 'JARVIS\logs'
$errLog      = Join-Path $logDir 'llama-1339.err.log'
$outLog      = Join-Path $logDir 'llama-1339.out.log'
$coldLoadCsv = Join-Path $logDir 'qwen4_1339_coldload.csv'
$enginePy    = Join-Path $StackRoot 'hud_engine.py'

New-Item -ItemType Directory -Path $logDir -Force | Out-Null

function Get-FreeRamGB {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    return [math]::Round(($os.FreePhysicalMemory * 1KB) / 1GB, 2)
}

function Stop-PortListener {
    param([int]$Port)
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique |
        ForEach-Object {
            Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
            Write-Host "[CLEAN] Stopped PID $_ on port :$Port" -ForegroundColor Yellow
        }
}

# 1. Resolve local model file (supports HF cache blobs/ or direct *.gguf directories)
$blobsDir = Join-Path $ModelRoot 'blobs'
if ((Test-Path -LiteralPath $ModelRoot) -and (Test-Path -LiteralPath $blobsDir)) {
    $modelFile = Get-ChildItem -LiteralPath $blobsDir -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Length -gt 4GB } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
} else {
    $modelFile = Get-ChildItem -LiteralPath $ModelRoot -Recurse -File -Filter "*.gguf" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
}

if (-not $modelFile) {
    throw "Could not find any model blob (>4GB) or *.gguf under $ModelRoot"
}
$modelPath = $modelFile.FullName
$sizeGB = [math]::Round($modelFile.Length / 1GB, 2)
Write-Host "[MODEL] $modelPath ($sizeGB GB)" -ForegroundColor Cyan

# 2. Resolve llama-server.exe
if (-not $LlamaServerExe -or -not (Test-Path -LiteralPath $LlamaServerExe)) {
    $cmd = Get-Command llama-server.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        $LlamaServerExe = $cmd.Source
    } else {
        $candidates = @(
            'C:\Users\Shamim\ShamimStack\llama\llama-server.exe',
            'C:\Users\Shamim\Tools\llama\llama-server.exe',
            'C:\Users\Shamim\Tools\llamacpp\llama-server.exe',
            'C:\llama.cpp\llama-server.exe'
        )
        $LlamaServerExe = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
}
if (-not $LlamaServerExe) {
    throw "llama-server.exe not found. Pass -LlamaServerExe 'C:\path\to\llama-server.exe'."
}
Write-Host "[BIN]   $LlamaServerExe" -ForegroundColor Cyan

# 3. Free unified RAM: stop :1340, old :1339, and unload any loaded Ollama models
Stop-PortListener -Port 1340
Stop-PortListener -Port $Port1339

if (Get-Command ollama -ErrorAction SilentlyContinue) {
    try {
        $psLines = ollama ps 2>$null | Select-Object -Skip 1
        foreach ($line in $psLines) {
            $name = ($line -split '\s+')[0]
            if ($name) {
                ollama stop $name 2>$null | Out-Null
                Write-Host "[CLEAN] Unloaded Ollama model: $name" -ForegroundColor Yellow
            }
        }
    } catch { }
}

Start-Sleep -Seconds 1
$freeBefore = Get-FreeRamGB
Write-Host "[RAM]   Free before :$Port1339 launch = ${freeBefore} GB" -ForegroundColor Green

# 4. Launch llama-server exclusively on port 1339
$llamaArgs = @(
    '-m', $modelPath,
    '--host', '127.0.0.1',
    '--port', "$Port1339",
    '-ngl', "$GpuLayers",
    '-c', "$ContextSize",
    '-fa', 'on',
    '-ctk', 'q8_0',
    '-ctv', 'q8_0',
    '--jinja',
    '--reasoning', 'off',
    '--temp', '0.7',
    '--top-p', '0.8',
    '--top-k', '20',
    '--presence-penalty', '1.5'
)

$sw = [System.Diagnostics.Stopwatch]::StartNew()
Start-Process -FilePath $LlamaServerExe `
    -ArgumentList $llamaArgs `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError $errLog `
    -WindowStyle Hidden | Out-Null

$ready = $false
while ($sw.Elapsed.TotalSeconds -lt $StartupTimeoutSec) {
    Start-Sleep -Milliseconds 750
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$Port1339/health" -TimeoutSec 2 -ErrorAction Stop
        if ($h.status -eq 'ok') {
            $ready = $true
            break
        }
    } catch { }
}
$sw.Stop()

if (-not $ready) {
    $tail = if (Test-Path -LiteralPath $errLog) { (Get-Content -LiteralPath $errLog -Tail 25) -join "`n" } else { 'No stderr log.' }
    throw "llama-server on :$Port1339 did not become healthy within ${StartupTimeoutSec}s.`n$tail"
}

$freeAfter   = Get-FreeRamGB
$coldLoadSec = [math]::Round($sw.Elapsed.TotalSeconds, 2)
Write-Host "[OK]    :$Port1339 ready in ${coldLoadSec}s | Size = ${sizeGB} GB | Free RAM after = ${freeAfter} GB" -ForegroundColor Green

[PSCustomObject]@{
    Timestamp        = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    Model            = $modelFile.Name
    SizeGB           = $sizeGB
    GpuLayers        = $GpuLayers
    ContextSize      = $ContextSize
    ColdLoadSec      = $coldLoadSec
    FreeRamBeforeGB  = $freeBefore
    FreeRamAfterGB   = $freeAfter
} | Export-Csv -LiteralPath $coldLoadCsv -Append -NoTypeInformation -Force

# 5. Verify hud_engine.py exists (preserving existing tool-calling ask_jarvis)
if (-not (Test-Path -LiteralPath $enginePy)) {
    throw "Missing $enginePy"
}

# 6. Syntax-check hud_engine.py and restart :8771 cleanly
$venvDir = Join-Path $StackRoot '.venv'
$pyExe   = Join-Path $venvDir 'Scripts\python.exe'
$pywExe  = Join-Path $venvDir 'Scripts\pythonw.exe'
$pyCheck = if (Test-Path -LiteralPath $pyExe) { $pyExe } else { 'python' }
$runner  = if (Test-Path -LiteralPath $pywExe) { $pywExe } elseif (Test-Path -LiteralPath $pyExe) { $pyExe } else { 'python' }

& $pyCheck -m py_compile $enginePy
if ($LASTEXITCODE -ne 0) {
    throw "py_compile failed on $enginePy"
}
Write-Host "[OK]    py_compile passed on hud_engine.py" -ForegroundColor Green

Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match 'hud_engine\.py' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Start-Process -FilePath $runner -ArgumentList "`"$enginePy`"" -WindowStyle Hidden | Out-Null

$hudReady = $false
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$Port8771/health" -TimeoutSec 2 -ErrorAction Stop
        if ($h.ok) { $hudReady = $true; break }
    } catch { }
}
if (-not $hudReady) {
    throw "hud_engine.py did not come up on :$Port8771"
}
Write-Host "[OK]    :$Port8771 healthy" -ForegroundColor Green

# 7. Final end-to-end verification probe
$probeBody = @{
    prompt = "In one sentence, confirm Qwen4-35B-A3B-Uncensored on :1339 is active and report foreground_process and recent_workspace_file."
} | ConvertTo-Json

$probe = Invoke-RestMethod -Uri "http://127.0.0.1:$Port8771/ask" `
    -Method Post `
    -ContentType 'application/json; charset=utf-8' `
    -Body $probeBody `
    -TimeoutSec 90

Write-Host "`n=== GOLD STANDARD VERIFICATION ===" -ForegroundColor Cyan
$probe.reply

