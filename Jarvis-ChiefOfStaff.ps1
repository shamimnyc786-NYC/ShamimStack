#requires -Version 7.0
param([int]$JarvisPort = 8771, [int]$RelayPort              = 8773, [int]$PollSeconds = 60)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"
$PSNativeCommandUseErrorActionPreference = $false
$createdNew = $false
$mutex = [System.Threading.Mutex]::new($true, "Global\ShamimStack-Jarvis-ChiefOfStaff", [ref]$createdNew)
if (-not $createdNew) { return }
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$StackDir  = Join-Path $env:USERPROFILE "ShamimStack"
$LogDir    = $env:SHAMIMSTACK_DATA_DIR ?? (Join-Path $env:USERPROFILE ".shamimstack")
if (-not $env:SHAMIMSTACK_RELAY_TOKEN) {
    $env:SHAMIMSTACK_RELAY_TOKEN = [Environment]::GetEnvironmentVariable('SHAMIMSTACK_RELAY_TOKEN', 'User')
}
if ([string]::IsNullOrWhiteSpace($env:SHAMIMSTACK_RELAY_TOKEN)) {
    throw "SHAMIMSTACK_RELAY_TOKEN is required; relay startup aborted."
}
$StateFile = Join-Path $LogDir "jarvis_chief_state.json"
$TriageLog = Join-Path $LogDir "jarvis_triage.jsonl"
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
if (-not $env:SHAMIMSTACK_DATA_DIR) {
    foreach ($name in 'jarvis_triage.jsonl','jarvis_chief_state.json') {
        $old = Join-Path 'E:\Telemetry\JarvisLogs' $name
        $dest = Join-Path $LogDir $name
        if ([IO.File]::Exists($old) -and -not [IO.File]::Exists($dest)) { [IO.File]::Copy($old, $dest) }
    }
}
function Get-RealPy { foreach ($p in @((Join-Path $StackDir ".venv\Scripts\pythonw.exe"), (Join-Path $StackDir ".venv\Scripts\python.exe"), (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\pythonw.exe"), (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"))) { if (Test-Path -LiteralPath $p) { return $p } }; return $null }
function Test-PortUp { param([int]$Port) $c = [System.Net.Sockets.TcpClient]::new(); try { return ($c.ConnectAsync("127.0.0.1", $Port).Wait(1000) -and $c.Connected) } catch { return $false } finally { $c.Dispose() } }
$PyRunner = Get-RealPy
$lastEscalation = [datetime]::MinValue
try {
    while ($true) {
        $issues = [System.Collections.Generic.List[string]]::new()
        if (-not (Test-PortUp -Port $RelayPort)) {
            $relayScript = Join-Path $StackDir "chatgpt_relay.py"
            if ($PyRunner -and (Test-Path -LiteralPath $relayScript)) { Start-Process -FilePath $PyRunner -ArgumentList "`"$relayScript`"" -WorkingDirectory $StackDir -WindowStyle Hidden; Start-Sleep -Seconds 2 }
            if (-not (Test-PortUp -Port $RelayPort)) { $issues.Add("ChatGPT Relay :$RelayPort offline") }
        }
        if (-not (Test-PortUp -Port $JarvisPort)) {
            $hudPy = Join-Path $StackDir "hud_engine.py"
            if ($PyRunner -and (Test-Path -LiteralPath $hudPy)) { Start-Process -FilePath $PyRunner -ArgumentList "`"$hudPy`"" -WorkingDirectory $StackDir -WindowStyle Hidden; Start-Sleep -Seconds 2 }
            if (-not (Test-PortUp -Port $JarvisPort)) { $issues.Add("JARVIS HUD Engine :$JarvisPort offline") }
        }
        $cFree = [math]::Round((Get-Volume -DriveLetter C).SizeRemaining / 1GB, 2)
        if ($cFree -lt 10.0) { $issues.Add("Low C: drive space (${cFree} GB remaining)") }
        if ($issues.Count -gt 0 -and (Test-PortUp -Port $RelayPort) -and ((Get-Date) - $lastEscalation).TotalMinutes -ge 15) {
            $lastEscalation = Get-Date
            try {
                $body = (@{ source = "JARVIS-ChiefOfStaff"; task_type = "ecosystem_health_triage"; host = $env:COMPUTERNAME; c_free_gb = $cFree; issues = @($issues) } | ConvertTo-Json -Depth 5)
                $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$RelayPort/v1/relay" -Headers @{Authorization="Bearer $env:SHAMIMSTACK_RELAY_TOKEN"} -Method Post -ContentType "application/json" -Body $body -TimeoutSec 25 -ErrorAction Stop
                $rec = (@{ timestamp = (Get-Date -Format "yyyy-MM-ddTHH:mm:sszzz"); issues = @($issues); relay_ok = [bool]$resp.ok; route = $resp.route } | ConvertTo-Json -Depth 4 -Compress) + "`n"
                [System.IO.File]::AppendAllText($TriageLog, $rec, $Utf8NoBom)
            } catch {}
        }
        $state = [ordered]@{ heartbeat = (Get-Date -Format "yyyy-MM-ddTHH:mm:sszzz"); jarvis_8771_up = (Test-PortUp -Port $JarvisPort); relay_8773_up = (Test-PortUp -Port $RelayPort); ollama_11434_up = (Test-PortUp -Port 11434); freellmapi_3001_up = (Test-PortUp -Port 3001); c_free_gb = $cFree; active_issues = @($issues) }
        [System.IO.File]::WriteAllText($StateFile, (($state | ConvertTo-Json -Depth 4) + "`n"), $Utf8NoBom)
        Start-Sleep -Seconds $PollSeconds
    }
} finally {
    try { $mutex.ReleaseMutex() } catch {}
    $mutex.Dispose()
}
