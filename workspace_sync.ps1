#requires -Version 7.0
<#
.SYNOPSIS
    Comprehensive workspace sync and fleet health check script for ShamimStack & ReMoni.

.DESCRIPTION
    This script performs:
    1. Git status check across both workspaces
    2. Build status verification (Python deps, Docker, Gradle)
    3. Fleet health check (ADB connections, Tailscale)
    4. Summary report generation

.AUTHOR
    J.A.R.V.I.S. - Executive Chief of Staff
#>

param(
    [switch]$SkipBuild,
    [switch]$VerboseOutput
)

$ErrorActionPreference = 'Stop'
$UTF8NoBom = [System.Text.UTF8Encoding]::new($false)

# === Configuration ===
$SHAMIMSTACK = 'E:\Workspaces\ShamimStack'
$REMONI = 'E:\Workspaces\ReMoni'
$ANDROIDE_HOME = 'E:\Android\Sdk'

# === Helper Functions ===
function Write-Section {
    param([string]$Title)
    Write-Host "`n=== $Title ===" -ForegroundColor Cyan
}

function Test-PortOpen {
    param([string]$Host, [int]$Port, [int]$TimeoutMs = 500)
    try {
        $tcp = New-Object System.Net.Sockets.TcpClient
        $AsyncResult = $tcp.BeginConnect($Host, $Port, $null, $null)
        $Wait = $AsyncResult.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if ($Wait) { $tcp.EndConnect($AsyncResult) | Out-Null; $tcp.Close(); return $true }
        $tcp.Close(); return $false
    } catch { return $false }
}

function Invoke-ADB {
    param([string]$Command)
    $adbPath = Get-Command adb -ErrorAction SilentlyContinue
    if (-not $adbPath) { return $null }
    $proc = Start-Process -FilePath "adb" -ArgumentList $Command -NoNewWindow -RedirectStandardOutput -RedirectStandardError -PassThru
    $proc.WaitForExit(3000)
    return [PSCustomObject]@{
        ExitCode = $proc.ExitCode
        Output = $proc.StandardOutput.ReadToEnd()
        Error = $proc.StandardError.ReadToEnd()
    }
}

# === Git Status Check ===
Write-Section "1. GIT STATUS"

$gitStatus = [ordered]@{}

# ShamimStack
Set-Location $SHAMIMSTACK
$shamimGit = git status --short 2>&1
$shamimDirty = ($shamimGit | Where-Object { $_ -and $_ -notmatch '^\s*$' }).Count
$gitStatus['ShamimStack'] = [PSCustomObject]@{
    Path = $SHAMIMSTACK
    DirtyFiles = $shamimDirty
    Branch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
    Status = if ($shamimDirty -gt 0) { "DIRTY ($shamimDirty files)" } else { "CLEAN" }
}
Write-Host " ShamimStack: $(if($shamimDirty -gt 0){"DIRTY ($shamimDirty files)"}else{"CLEAN"})" -ForegroundColor $(if($shamimDirty -gt 0){'Yellow'}else{'Green'})

# ReMoni
Set-Location $REMONI
$remoniGit = git status --short 2>&1
$remoniDirty = ($remoniGit | Where-Object { $_ -and $_ -notmatch '^\s*$' }).Count
$gitStatus['ReMoni'] = [PSCustomObject]@{
    Path = $REMONI
    DirtyFiles = $remoniDirty
    Branch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
    Status = if ($remoniDirty -gt 0) { "DIRTY ($remoniDirty files)" } else { "CLEAN" }
}
Write-Host " ReMoni: $(if($remoniDirty -gt 0){"DIRTY ($remoniDirty files)"}else{"CLEAN"})" -ForegroundColor $(if($remoniDirty -gt 0){'Yellow'}else{'Green'})

# === Build System Status ===
Write-Section "2. BUILD STATUS"

$buildStatus = [ordered]@{}

# ShamimStack Python deps
Write-Host " ShamimStack Python deps..." -NoNewline
$reqLock = Join-Path $SHAMIMSTACK 'requirements.lock.txt'
$buildStatus['ShamimStack_Python'] = if (Test-Path $reqLock) {
    $size = (Get-Item $reqLock).Length
    if ($size -gt 0) { "OK (lock file valid)" } else { "WARN (empty lock file)" }
} else { "MISSING" }
Write-Host " $($buildStatus['ShamimStack_Python'])"

# Docker compose file
$dockerFile = Join-Path $SHAMIMSTACK 'docker-compose.yml'
$dockerfile = Join-Path $SHAMIMSTACK 'Dockerfile'
$buildStatus['ShamimStack_Docker'] = if (Test-Path $dockerFile -and Test-Path $dockerfile) { "OK" } else { "MISSING" }
Write-Host " ShamimStack Docker: $($buildStatus['ShamimStack_Docker'])"

# ReMoni Gradle
$gradlew = Join-Path $REMONI 'gradlew.bat'
$buildFile = Join-Path $REMONI 'build.gradle.kts'
$buildStatus['ReMoni_Gradle'] = if (Test-Path $gradlew -and Test-Path $buildFile) { "OK" } else { "MISSING" }
Write-Host " ReMoni Gradle: $($buildStatus['ReMoni_Gradle'])"

# Android SDK
$buildStatus['Android_SDK'] = if (Test-Path $ANDROIDE_HOME) { "OK ($ANDROIDE_HOME)" } else { "NOT FOUND" }
Write-Host " Android SDK: $($buildStatus['Android_SDK'])"

# === Fleet Health Check ===
Write-Section "3. FLEET HEALTH"

$fleetStatus = [ordered]@{}

# FreeLLMAPI status
$fleetStatus['FreeLLMAPI'] = if (Test-PortOpen '127.0.0.1' 3001) { "UP" } else { "DOWN" }
Write-Host " FreeLLMAPI (:3001): $($fleetStatus['FreeLLMAPI'])" -ForegroundColor $(if($fleetStatus['FreeLLMAPI'] -eq 'UP'){'Green'}else{'Red'})

# ADB Fleet
$fleetStatus['Galaxy_A56'] = if (Test-PortOpen '100.80.120.118' 5555) { "UP" } else { "OFFLINE" }
Write-Host " Galaxy A56 (100.80.120.118:5555): $($fleetStatus['Galaxy_A56'])" -ForegroundColor $(if($fleetStatus['Galaxy_A56'] -eq 'UP'){'Green'}else{'Red'})

$fleetStatus['Galaxy_S22U'] = if (Test-PortOpen '100.83.234.40' 5555) { "UP" } else { "OFFLINE" }
Write-Host " Galaxy S22U (100.83.234.40:5555): $($fleetStatus['Galaxy_S22U'])" -ForegroundColor $(if($fleetStatus['Galaxy_S22U'] -eq 'UP'){'Green'}else{'Yellow'})

# ADB connect attempt for A56
if ($fleetStatus['Galaxy_A56'] -eq 'OFFLINE') {
    Write-Host "  Attempting ADB reconnect..." -ForegroundColor Yellow
    $adbResult = Invoke-ADB 'connect 100.80.120.118:5555'
    if ($adbResult) {
        $fleetStatus['Galaxy_A56_AfterConnect'] = $adbResult.Output.Trim()
        Write-Host "  A56 Connect Result: $($adbResult.Output.Trim())"
    }
}

# ADB devices list
$adbList = Invoke-ADB 'devices -l'
if ($adbList -and $adbList.Output) {
    $fleetStatus['ADB_Devices'] = $adbList.Output
}

# === Storage Status ===
Write-Section "4. STORAGE"

$storage = [ordered]@{}
foreach ($drive in 'C', 'D', 'E') {
    $free = (Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($drive):'").FreeSpace / 1GB
    $total = (Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($drive):'").Size / 1GB
    $pct = if ($total) { [math]::Round(($total - $free) / $total * 100, 1) } else { 0 }
    $storage[$drive] = [PSCustomObject]@{
        FreeGB = [math]::Round($free, 1)
        TotalGB = [math]::Round($total, 1)
        UsedPercent = $pct
    }
    $color = if ($pct -lt 70) { 'Green' } elseif ($pct -lt 85) { 'Yellow' } else { 'Red' }
    Write-Host " $drive`: $($free.ToString('0.0')) GB free ($pct% used)" -ForegroundColor $color
}

# === Summary Report ===
Write-Section "5. SUMMARY"

$alerts = @()

if ($shamimDirty -gt 0) { $alerts += "ShamimStack has $shamimDirty dirty files" }
if ($remoniDirty -gt 0) { $alerts += "ReMoni has $remoniDirty dirty files" }
if ($fleetStatus['Galaxy_S22U'] -eq 'OFFLINE') { $alerts += "Galaxy S22U ADB is OFFLINE (alert from telemetry)" }
if ($storage['C'].UsedPercent -gt 70) { $alerts += "C: drive critical at $($storage['C'].UsedPercent)%" }

if ($alerts.Count -eq 0) {
    Write-Host " All systems nominal." -ForegroundColor Green
} else {
    Write-Host " Alerts:" -ForegroundColor Yellow
    foreach ($a in $alerts) { Write-Host "  - $a" -ForegroundColor Yellow }
}

# === Return Summary Object ===
[PSCustomObject]@{
    Git = $gitStatus
    Build = $buildStatus
    Fleet = $fleetStatus
    Storage = $storage
    Alerts = $alerts
    Timestamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
} | ConvertTo-Json -Depth 4