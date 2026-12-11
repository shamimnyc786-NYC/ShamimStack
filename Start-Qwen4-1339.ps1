#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ModelPath = "C:\Users\Shamim\models--OpenUncensored--Qwen4-35B-A3B-Uncensored-GGUF\snapshots\81a0b3d826fcfb27cdc3a04ee91df94218a451d7\Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf",
    [string]$LlamaExe = "",
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 1339,
    [int]$ContextSize = 4096,
    [int]$ParallelSlots = 1,
    [ValidateSet("MoEVulkan", "CpuOnly")]
    [string]$BackendMode = "MoEVulkan",
    [int]$GpuLayers = 99,
    [int]$Threads = 8,
    [string]$OllamaUrl = "http://127.0.0.1:11434",
    [int]$TimeoutSeconds = 180,
    [switch]$SkipSmokePrompt,
    [switch]$ForceKillAllLlama
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$oldAndroidPluginExe = "C:\Program Files\Android\Android Studio\plugins\gemini\resources\llamacpp\llama-server.exe"
$mutexName = "Global\Jarvis_LlamaServer_$Port"
$createdNew = $false
$mutex = [System.Threading.Mutex]::new($true, $mutexName, [ref]$createdNew)
$ownsMutex = $createdNew

if (-not $createdNew) {
    try {
        if (-not $mutex.WaitOne([TimeSpan]::FromSeconds(30))) {
            throw "Another launcher instance is currently managing port :$Port."
        }
        $ownsMutex = $true
    } catch [System.Threading.AbandonedMutexException] {
        $ownsMutex = $true
    }
}

try {
    function Quote-Arg {
        param([string]$Value)
        if ($Value -match '[\s"]') {
            return '"' + ($Value -replace '"', '\"') + '"'
        }
        return $Value
    }

    function Resolve-LlamaBinary {
        param([string]$Requested)

        if (-not [string]::IsNullOrWhiteSpace($Requested)) {
            if (-not (Test-Path -LiteralPath $Requested)) {
                throw "Requested -LlamaExe not found: $Requested"
            }
            return (Resolve-Path -LiteralPath $Requested).Path
        }

        $pool = @()
        if (-not [string]::IsNullOrWhiteSpace($env:LLAMA_SERVER_EXE)) { $pool += $env:LLAMA_SERVER_EXE }
        $cmdExe = Get-Command "llama-server.exe" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
        if ($cmdExe) { $pool += $cmdExe }
        $pool += @(
            "C:\Users\Shamim\Tools\llamacpp\llama-server.exe",
            "C:\Users\Shamim\Tools\llama.cpp\llama-server.exe",
            "C:\Users\Shamim\ShamimStack\llamacpp\llama-server.exe",
            "C:\Users\Shamim\AppData\Local\JARVIS\bin\llama-server.exe",
            "C:\Users\Shamim\AppData\Local\llama-cpp-vulkan\llama-server.exe",
            "C:\llama.cpp\llama-server.exe"
        )

        $scanned = Get-ChildItem -Path "C:\Users\Shamim", "C:\Program Files" -Filter "llama-server.exe" -Depth 5 -Recurse -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty FullName
        if ($scanned) { $pool += $scanned }

        $uniqueExes = @($pool |
            Where-Object { -not [string]::IsNullOrWhiteSpace($_) -and (Test-Path -LiteralPath $_) } |
            ForEach-Object { (Resolve-Path -LiteralPath $_).Path } |
            Select-Object -Unique |
            Where-Object { $_ -ne $oldAndroidPluginExe })

        $prioritized = @($uniqueExes | Where-Object { $_ -match "13132|Tools\\llama|ShamimStack\\llama|JARVIS|vulkan|LM Studio|lm-studio|b10|b11|b12|b13|b14|b15" }) +
                       @($uniqueExes | Where-Object { $_ -notmatch "13132|Tools\\llama|ShamimStack\\llama|JARVIS|vulkan|LM Studio|lm-studio|b10|b11|b12|b13|b14|b15" })

        foreach ($candidate in $prioritized) {
            $ver = (& $candidate --version 2>&1 | Out-String)
            if ($ver -notmatch "version:\s*9660\b") {
                return $candidate
            }
        }

        throw "No compatible post-b9660 llama-server.exe found. Pass -LlamaExe '<path>'."
    }

    function Stop-PortListener {
        param([int]$TargetPort)
        try {
            $conns = Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue
            foreach ($c in $conns) {
                if ($c.OwningProcess -gt 4) {
                    $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
                    if ($p) {
                        $null = $p.CloseMainWindow()
                        if (-not $p.WaitForExit(2000)) {
                            Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
                        }
                        Write-Host "      Released :$TargetPort (PID $($p.Id), $($p.ProcessName))" -ForegroundColor Yellow
                    }
                }
            }
        } catch { }
    }

    if (-not (Test-Path -LiteralPath $ModelPath)) {
        $modelParent = "C:\Users\Shamim\models--OpenUncensored--Qwen4-35B-A3B-Uncensored-GGUF"
        $foundBlob = Get-ChildItem -Path $modelParent -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Length -gt 1GB } | Select-Object -First 1
        if ($foundBlob) {
            $ModelPath = $foundBlob.FullName
        } else {
            throw "Model GGUF not found: $ModelPath"
        }
    }

    $resolvedExe = Resolve-LlamaBinary -Requested $LlamaExe
    $verSummary = ((& $resolvedExe --version 2>&1 | Out-String).Trim() -replace '\r?\n', ' | ')
    $helpText = (& $resolvedExe --help 2>&1 | Out-String)
    $modelInfo = Get-Item -LiteralPath $ModelPath
    $modelGb = [math]::Round($modelInfo.Length / 1GB, 2)

    Write-Host "[1/5] Stopping conflicting listeners on :$Port and :1340..." -ForegroundColor Cyan
    Stop-PortListener -TargetPort $Port
    Stop-PortListener -TargetPort 1340
    if ($ForceKillAllLlama) {
        Get-Process -Name "llama-server" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    }

    Write-Host "[2/5] Unloading active Ollama models..." -ForegroundColor Cyan
    try {
        $psData = Invoke-RestMethod -Uri "$OllamaUrl/api/ps" -TimeoutSec 3 -ErrorAction SilentlyContinue
        if ($psData -and $psData.models) {
            foreach ($m in $psData.models) {
                $mName = if ($m.PSObject.Properties["name"]) { $m.name } else { $m.model }
                if ($mName) {
                    $body = @{ model = $mName; keep_alive = 0 } | ConvertTo-Json
                    Invoke-RestMethod -Uri "$OllamaUrl/api/generate" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 10 -ErrorAction SilentlyContinue | Out-Null
                    Write-Host "      Unloaded Ollama model: $mName" -ForegroundColor Yellow
                }
            }
        }
    } catch { }

    $os = Get-CimInstance Win32_OperatingSystem
    $freeRamGb = [math]::Round($os.FreePhysicalMemory / 1MB, 2)
    $totalRamGb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 2)
    Write-Host "[3/5] Binary : $resolvedExe ($verSummary)" -ForegroundColor Cyan
    Write-Host "      Mode   : $BackendMode | Model: $($modelInfo.Name) (${modelGb} GB) | RAM Free: ${freeRamGb}/${totalRamGb} GB" -ForegroundColor DarkCyan

    $logDir = Join-Path $env:LOCALAPPDATA "JARVIS\logs"
    $stackLogDir = Join-Path $HOME "ShamimStack\logs"
    New-Item -ItemType Directory -Path $logDir, $stackLogDir -Force | Out-Null
    $outLog = Join-Path $logDir "llama-$Port.out.log"
    $errLog = Join-Path $logDir "llama-$Port.err.log"
    $csvLog = Join-Path $stackLogDir "qwen4_1339_coldload.csv"

    $env:LLAMA_ARG_CORS_ORIGINS = "localhost"

    $rawArgs = @(
        "-m", $ModelPath,
        "--host", $BindHost,
        "--port", "$Port",
        "-c", "$ContextSize",
        "-np", "$ParallelSlots",
        "-t", "$Threads",
        "-b", "512",
        "-ub", "256",
        "--cache-type-k", "q8_0",
        "--cache-type-v", "q8_0"
    )

    if ($helpText -match "--cors-origins") {
        $rawArgs += @("--cors-origins", "localhost")
    }

    if ($BackendMode -eq "CpuOnly") {
        if ($helpText -match "--device") { $rawArgs += @("--device", "none") }
        $rawArgs += @("-ngl", "0")
    } else {
        $rawArgs += @(
            "-ngl", "$GpuLayers",
            "-ot", ".ffn_.*_exps.=CPU",
            "--flash-attn", "on"
        )
    }

    $argString = ($rawArgs | ForEach-Object { Quote-Arg $_ }) -join " "

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath $resolvedExe `
        -ArgumentList $argString `
        -WorkingDirectory (Split-Path -Parent $resolvedExe) `
        -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog `
        -WindowStyle Minimized `
        -PassThru

    Write-Host "[4/5] Waiting up to ${TimeoutSeconds}s for http://${BindHost}:${Port}/v1/models (PID $($proc.Id))..." -ForegroundColor Cyan
    $modelsUrl = "http://${BindHost}:${Port}/v1/models"
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $loadedModelId = $null

    while ((Get-Date) -lt $deadline) {
        if ($proc.HasExited) {
            $errTail = if (Test-Path -LiteralPath $errLog) { (Get-Content -LiteralPath $errLog -Tail 30) -join "`n" } else { "" }
            throw "llama-server exited early (ExitCode=$($proc.ExitCode)) after $([math]::Round($sw.Elapsed.TotalSeconds, 1))s.`n$errTail"
        }
        try {
            $resp = Invoke-RestMethod -Uri $modelsUrl -TimeoutSec 2 -ErrorAction Stop
            if ($resp -and $resp.data -and $resp.data.Count -gt 0) {
                $loadedModelId = $resp.data[0].id
                break
            }
        } catch { }
        Start-Sleep -Seconds 2
    }
    $sw.Stop()
    $coldLoadSec = [math]::Round($sw.Elapsed.TotalSeconds, 2)

    if (-not $loadedModelId) {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
        $errTail = if (Test-Path -LiteralPath $errLog) { (Get-Content -LiteralPath $errLog -Tail 25) -join "`n" } else { "" }
        throw "Timed out after ${TimeoutSeconds}s waiting for $modelsUrl.`n$errTail"
    }

    Write-Host "      ONLINE in ${coldLoadSec}s -> Model ID: $loadedModelId" -ForegroundColor Green

    $smokeReply = ""
    if (-not $SkipSmokePrompt) {
        Write-Host "[5/5] Running /v1/chat/completions smoke check..." -ForegroundColor Cyan
        $chatPayload = @{
            model       = $loadedModelId
            messages    = @(@{ role = "user"; content = "Reply with OK and confirm :1339 is online." })
            max_tokens  = 128
            temperature = 0.2
        } | ConvertTo-Json -Depth 4

        $chatResp = Invoke-RestMethod -Uri "http://${BindHost}:${Port}/v1/chat/completions" `
            -Method Post -ContentType "application/json; charset=utf-8" `
            -Body $chatPayload -TimeoutSec 120
        $msgObj = $chatResp.choices[0].message
        $smokeReply = if (-not [string]::IsNullOrWhiteSpace([string]$msgObj.content)) { ([string]$msgObj.content).Trim() } elseif ($msgObj.PSObject.Properties["reasoning_content"] -and -not [string]::IsNullOrWhiteSpace([string]$msgObj.reasoning_content)) { ([string]$msgObj.reasoning_content).Trim() } else { "(empty response)" }
        Write-Host "      Smoke Reply: $smokeReply" -ForegroundColor Green
    } else {
        Write-Host "[5/5] Smoke prompt skipped (-SkipSmokePrompt)." -ForegroundColor DarkGray
    }

    [pscustomobject]@{
        Timestamp       = (Get-Date).ToString("o")
        Port            = $Port
        PID             = $proc.Id
        BackendMode     = $BackendMode
        Model           = $modelInfo.Name
        ColdLoadSec     = $coldLoadSec
        ContextSize     = $ContextSize
        FreeRamBeforeGB = $freeRamGb
        Under75sGate    = ($coldLoadSec -lt 75)
    } | Export-Csv -LiteralPath $csvLog -Append -Encoding UTF8

    return [pscustomobject]@{
        Online      = $true
        Port        = $Port
        PID         = $proc.Id
        ModelId     = $loadedModelId
        BackendMode = $BackendMode
        ColdLoadSec = $coldLoadSec
        SmokeReply  = $smokeReply
        CsvLog      = $csvLog
    }
} finally {
    if ($ownsMutex -and $null -ne $mutex) {
        try { $mutex.ReleaseMutex() } catch { }
    }
    if ($null -ne $mutex) { $mutex.Dispose() }
}