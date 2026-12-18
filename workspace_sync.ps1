# J.A.R.V.I.S. - Workspace Sync & Fleet Health Automation
# Zero-C compliant: All outputs to E:\Workspaces\ShamimStack

Write-Host "=== 1. GIT STATUS ===" -ForegroundColor Cyan

# ShamimStack
Set-Location "E:\Workspaces\ShamimStack"
$shamimGit = git status --short 2>&1
$shamimLines = $shamimGit | Where-Object { $_ -and $_ -notmatch '^\s*$' }
$shamimDirty = $shamimLines.Count
$shamimBranch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
$statusColor = if ($shamimDirty -gt 0) { 'Yellow' } else { 'Green' }
$statusText = if ($shamimDirty -gt 0) { "DIRTY ($shamimDirty files)" } else { "CLEAN" }
Write-Host " ShamimStack: $statusText (Branch: $shamimBranch)" -ForegroundColor $statusColor

# ReMoni
Set-Location "E:\Workspaces\ReMoni"
$remoniGit = git status --short 2>&1
$remoniLines = $remoniGit | Where-Object { $_ -and $_ -notmatch '^\s*$' }
$remoniDirty = $remoniLines.Count
$remoniBranch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
$statusColor = if ($remoniDirty -gt 0) { 'Yellow' } else { 'Green' }
$statusText = if ($remoniDirty -gt 0) { "DIRTY ($remoniDirty files)" } else { "CLEAN" }
Write-Host " ReMoni: $statusText (Branch: $remoniBranch)" -ForegroundColor $statusColor

Write-Host "`n=== 2. BUILD TOOLS ===" -ForegroundColor Cyan

# Check build tools
$tools = @{
    'ShamimStack' = @(
        @{Name='docker-compose.yml'; Path='E:\Workspaces\ShamimStack\docker-compose.yml'},
        @{Name='Dockerfile'; Path='E:\Workspaces\ShamimStack\Dockerfile'},
        @{Name='requirements.lock.txt'; Path='E:\Workspaces\ShamimStack\requirements.lock.txt'}
    )
    'ReMoni' = @(
        @{Name='gradlew.bat'; Path='E:\Workspaces\ReMoni\gradlew.bat'},
        @{Name='build.gradle.kts'; Path='E:\Workspaces\ReMoni\build.gradle.kts'},
        @{Name='gradle.properties'; Path='E:\Workspaces\ReMoni\gradle.properties'}
    )
}

foreach ($ws in $tools.Keys) {
    Write-Host (" {0}:" -f $ws)
    foreach ($t in $tools[$ws]) {
        $exists = Test-Path $t.Path
        $color = if ($exists) { 'Green' } else { 'Red' }
        Write-Host "   $($t.Name): $(if($exists){'OK'}else{'MISSING'})" -ForegroundColor $color
    }
}

Write-Host "`n=== 3. FLEET HEALTH ===" -ForegroundColor Cyan

# ADB Check
$adbPath = 'D:\SDKs\Android\Sdk\platform-tools\adb.exe'
if (Test-Path $adbPath) {
    $adbDevices = & $adbPath devices -l 2>&1
    Write-Host " ADB Devices:" ($adbDevices | Out-String)
    
    if ($adbDevices -match '100\.80\.120\.118') {
        Write-Host " Galaxy A56 (100.80.120.118:5555): UP" -ForegroundColor Green -NoNewline
    } else {
        Write-Host " Galaxy A56 (100.80.120.118:5555): OFFLINE" -ForegroundColor Red -NoNewline
    }
    
    if ($adbDevices -match '100\.83\.234\.40') {
        Write-Host "`n Galaxy S22U (100.83.234.40:5555): UP" -ForegroundColor Green -NoNewline
    } else {
        Write-Host "`n Galaxy S22U (100.83.234.40:5555): OFFLINE" -ForegroundColor Red -NoNewline
    }
}

# Service status
Write-Host ""
$ports = @(@{Name='FreeLLMAPI'; Port=3001}, @{Name='JARVIS HUD'; Port=8771})
foreach ($p in $ports) {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $result = $tcp.BeginConnect('127.0.0.1', $p.Port, $null, $null)
    $success = $result.AsyncWaitHandle.WaitOne(500, $false)
    $tcp.Close()
    $color = if ($success) { 'Green' } else { 'Red' }
    Write-Host " $($p.Name) (127.0.0.1:$($p.Port)): $(if($success){'UP'}else{'DOWN'})" -ForegroundColor $color
}

Write-Host "`n=== 4. DOCKER STATUS ===" -ForegroundColor Cyan

# Docker status
$dockerVersion = docker version --format '{{.Server.Version}}' 2>$null
if ($dockerVersion) {
    Write-Host " Docker: v$dockerVersion" -ForegroundColor Green
}

$containers = docker ps --format 'table {{.Names}}\t{{.Status}}' 2>$null
if ($containers) {
    Write-Host " Containers:" ($containers | Out-String)
}

Write-Host "`n=== 5. STORAGE ===" -ForegroundColor Cyan

# Storage status
foreach ($drive in 'C', 'D', 'E') {
    $disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($drive):'"
    if ($disk) {
        $freeGB = [math]::Round($disk.FreeSpace / 1GB, 1)
        $totalGB = [math]::Round($disk.Size / 1GB, 1)
        $usedPct = [math]::Round((1 - $disk.FreeSpace / $disk.Size) * 100, 1)
        $color = if ($usedPct -lt 70) { 'Green' } elseif ($usedPct -lt 85) { 'Yellow' } else { 'Red' }
        Write-Host " $drive`: $freeGB GB free / $totalGB GB total ($usedPct% used)" -ForegroundColor $color
    }
}

Write-Host "`n=== 6. ALERTS ===" -ForegroundColor Cyan

$alerts = @()
if ($shamimDirty -gt 0) { $alerts += "ShamimStack: $shamimDirty dirty files" }
if ($remoniDirty -gt 0) { $alerts += "ReMoni: $remoniDirty dirty files" }
if (-not $adbDevices -match '100\.83\.234\.40') { $alerts += "Galaxy S22U ADB is OFFLINE (alert from telemetry)" }

if ($alerts.Count -eq 0) {
    Write-Host " All systems nominal." -ForegroundColor Green
} else {
    foreach ($a in $alerts) {
        Write-Host " - $a" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "=== END OF REPORT ===" -ForegroundColor Cyan