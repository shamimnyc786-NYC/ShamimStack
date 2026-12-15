#requires -Version 7.0
param(
    [string]$RemoteRoot = 'gdrive:ShamimStack-Backups/Auto20Min',
    [switch]$DryRun,
    [switch]$VerifiedCommitOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false
if ($VerifiedCommitOnly) {
    $repo = 'E:\Workspaces\ShamimStack'
    $rev = git -C $repo rev-parse HEAD
    if ($LASTEXITCODE -or $rev -notmatch '^[0-9a-f]{40}$') { throw 'Cannot resolve commit' }
    $folder = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
    $null = New-Item -ItemType Directory -Path $folder
    $zip = Join-Path $folder "$rev.zip"
    try {
        git -C $repo archive --format=zip "--output=$zip" $rev
        if ($LASTEXITCODE) { throw 'Archive failed' }
        if ($DryRun) { return }
        $remote = "$RemoteRoot/ShamimStack-commits"
        rclone copy $zip $remote
        if ($LASTEXITCODE) { throw 'Upload failed' }
        rclone check $folder $remote --one-way --download
        if ($LASTEXITCODE) { throw 'Remote verification failed' }
        Write-Output "Verified commit backup $rev"
    } finally {
        if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
        [IO.Directory]::Delete($folder)
    }
    return
}

$createdNew = $false
$mutex = [System.Threading.Mutex]::new($true, 'Global\ShamimStack-Rclone-20Min-Backup', [ref]$createdNew)
if (-not $createdNew) {
    Write-Host '[SKIP] Another 20-minute rclone cloud sync is already running.' -ForegroundColor Yellow
    return
}

$utf8NoBom  = [System.Text.UTF8Encoding]::new($false)
$logDir     = 'E:\Telemetry\JarvisLogs'
$logFile    = Join-Path $logDir 'rclone_20min_sync.log'
$statusJson = Join-Path $logDir 'rclone_20min_status.json'
$histJsonl  = Join-Path $logDir 'rclone_20min_history.jsonl'
$startTime  = Get-Date
$tempStage  = Join-Path $env:TEMP ("ShamimStack_RcloneCloudStage_" + $PID + "_" + (Get-Date -Format 'yyyyMMddHHmmss'))
$cfgStage   = Join-Path $tempStage 'Configs'

New-Item -ItemType Directory -Path $logDir, $cfgStage -Force | Out-Null

$skipFileNames = @('.smtp_cred.xml', 'rclone.conf', 'local.properties', 'transcribe-settings.json', 'desktop.ini', 'thumbs.db')
$skipExts      = @('.vhdx', '.vhd', '.raw', '.iso', '.gguf', '.safetensors', '.tmp', '.lock', '.hprof', '.keystore', '.jks')
$textExts      = @('.ps1', '.psm1', '.psd1', '.json', '.jsonl', '.xml', '.toml', '.yaml', '.yml', '.txt', '.md', '.log', '.cfg', '.conf', '.ini', '.properties', '.py', '.kt', '.kts', '.java', '.sh', '.bat', '.cmd', '.csv', '.xaml')

function Write-RedactedCopy {
    param([string]$SourceFile, [string]$DestFile)
    try {
        $fi = Get-Item -LiteralPath $SourceFile -Force -ErrorAction SilentlyContinue
        if (-not $fi -or $fi.PSIsContainer) { return $false }
        if ($skipFileNames -contains $fi.Name.ToLowerInvariant()) { return $false }
        if ($skipExts -contains $fi.Extension.ToLowerInvariant()) { return $false }
        if ($fi.Name -match '(?i)^\.env(\.|$)') { return $false }

        $parent = Split-Path -Path $DestFile -Parent
        if ($parent -and -not (Test-Path -LiteralPath $parent)) {
            New-Item -ItemType Directory -Path $parent -Force | Out-Null
        }

        if (($textExts -contains $fi.Extension.ToLowerInvariant()) -and $fi.Length -le 15MB) {
            $text = [System.IO.File]::ReadAllText($SourceFile, $utf8NoBom)
            $redacted = $text `
                -replace '(?im)^(\s*["'']?(?:[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|ENCRYPTION_KEY|REFRESH_TOKEN|ACCESS_TOKEN))["'']?\s*[:=]\s*)(.+)$', '$1<REDACTED>' `
                -replace 'GOCSPX-[A-Za-z0-9_\-]{12,}', '<REDACTED_GOCSPX>' `
                -replace 'sk-[A-Za-z0-9_\-]{16,}', '<REDACTED_SK>' `
                -replace 'AIza[0-9A-Za-z_\-]{25,}', '<REDACTED_GOOGLE_KEY>' `
                -replace 'AQ\.[A-Za-z0-9_\-\.]{20,}', '<REDACTED_AI_STUDIO_KEY>' `
                -replace 'freellmapi-[A-Za-z0-9_\-]{16,}', '<REDACTED_FREELLMAPI_KEY>'
            [System.IO.File]::WriteAllText($DestFile, $redacted, $utf8NoBom)
        } else {
            Copy-Item -LiteralPath $SourceFile -Destination $DestFile -Force
        }
        return $true
    } catch { return $false }
}

$jobResults    = [System.Collections.Generic.List[object]]::new()
$errorsList    = [System.Collections.Generic.List[string]]::new()
$stagedCount   = 0
$leakHitsCount = 0

try {
    $rcloneCmd = Get-Command rclone.exe -ErrorAction SilentlyContinue
    if (-not $rcloneCmd) { throw 'rclone.exe not found in PATH.' }
    $rcloneExe = $rcloneCmd.Source

    function Invoke-RcloneJob {
        param([string]$JobName, [string]$SourcePath, [string]$RemoteDest, [string[]]$ExtraArgs = @())
        if (-not (Test-Path -LiteralPath $SourcePath)) { return }
        Write-Host "  [*] Syncing $JobName -> $RemoteDest ..." -ForegroundColor Cyan
        $t0 = Get-Date
        $argsList = @(
            'copy', $SourcePath, $RemoteDest,
            '--fast-list', '--transfers', '8', '--checkers', '16',
            '--drive-chunk-size', '64M',
            '--log-file', $logFile, '--log-level', 'NOTICE', '--stats', '2m', '--stats-log-level', 'NOTICE', '--stats-one-line'
        )
        if ($ExtraArgs.Count -gt 0) { $argsList += $ExtraArgs }
        if ($DryRun) { $argsList += '--dry-run' }

        & $rcloneExe @argsList 2>&1 | Out-Null
        $code = $LASTEXITCODE
        $dur  = [math]::Round(((Get-Date) - $t0).TotalSeconds, 2)
        $st   = if ($code -eq 0) { 'PASS' } else { 'FAIL' }
        Write-Host "  [$st] $JobName (${dur}s, exit=$code)" -ForegroundColor $(if ($code -eq 0) { 'Green' } else { 'Red' })
        $jobResults.Add([ordered]@{
            job = $JobName; source = $SourcePath; remote = $RemoteDest
            exit_code = $code; duration_sec = $dur; status = $st
        })
        if ($code -ne 0) { $errorsList.Add("$JobName failed (exit=$code)") }
    }

    # 1. Ephemeral redacted configs (deleted automatically in finally)
    $configRoots = @(
        @{ Tag = 'shamimstack_cfg'; Path = (Join-Path $env:USERPROFILE '.shamimstack'); Exts = @('.json', '.toml', '.yaml', '.yml', '.md', '.txt') }
        @{ Tag = 'codex_cfg';       Path = (Join-Path $env:USERPROFILE '.codex');       Exts = @('.toml', '.md', '.json') }
        @{ Tag = 'Tools';           Path = (Join-Path $env:USERPROFILE 'Tools');        Exts = @('.ps1', '.json', '.xaml', '.md', '.txt') }
        @{ Tag = 'ShamimStack';     Path = 'E:\Workspaces\ShamimStack';               Exts = @('.ps1', '.py', '.json', '.xaml', '.yml', '.yaml', '.md', '.vbs', '.txt') }
        @{ Tag = 'ShamimStack_config'; Path = 'E:\Workspaces\ShamimStack\config';    Exts = @('.toml', '.json', '.yaml', '.yml', '.md') }
        @{ Tag = 'ShamimStack_ops';    Path = 'E:\Workspaces\ShamimStack\ops';       Exts = @('.ps1', '.md', '.json') }
        @{ Tag = 'machine-config';     Path = 'E:\Workspaces\machine-config';         Exts = @('.ps1', '.json', '.md', '.txt') }
    )
    foreach ($cr in $configRoots) {
        if (-not (Test-Path -LiteralPath $cr.Path -PathType Container)) { continue }
        Get-ChildItem -LiteralPath $cr.Path -File -Force -ErrorAction SilentlyContinue |
            Where-Object { $cr.Exts -contains $_.Extension.ToLowerInvariant() } |
            ForEach-Object {
                if (Write-RedactedCopy -SourceFile $_.FullName -DestFile (Join-Path (Join-Path $cfgStage $cr.Tag) $_.Name)) { $stagedCount++ }
            }
    }

    $secretPattern = 'GOCSPX-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{25,}|AQ\.[A-Za-z0-9_\-\.]{20,}|freellmapi-[A-Za-z0-9_\-]{16,}|sk-[A-Za-z0-9_\-]{20,}'
    $leaks = @(Get-ChildItem -LiteralPath $cfgStage -Recurse -File -Force -ErrorAction SilentlyContinue |
        Select-String -Pattern $secretPattern -ErrorAction SilentlyContinue)
    $leakHitsCount = $leaks.Count
    if ($leakHitsCount -gt 0) { throw "Redaction verification failed ($leakHitsCount hit(s))." }

    if ($stagedCount -gt 0) {
        Invoke-RcloneJob -JobName 'Configs_Redacted' -SourcePath $cfgStage -RemoteDest "$RemoteRoot/Configs"
    }

    Invoke-RcloneJob -JobName 'UserFiles' -SourcePath 'D:\UserFiles' -RemoteDest "$RemoteRoot/UserFiles" -ExtraArgs @(
        '--exclude', '*.tmp', '--exclude', '*.hprof', '--exclude', '*.iso', '--exclude', '*.vhdx',
        '--exclude', '*.vhd', '--exclude', '*.raw', '--exclude', '*.gguf', '--exclude', 'desktop.ini',
        '--exclude', 'Thumbs.db', '--exclude', '.env*',
        # App internals that change constantly or hold tokens/keys (adb keys have their own job below)
        '--exclude', '.codex/**', '--exclude', '.cache/**', '--exclude', '.qoder-cn/**',
        '--exclude', '.docker/**', '--exclude', '.android/**', '--exclude', '*.sock'
    )

    Invoke-RcloneJob -JobName 'Desktop' -SourcePath ([Environment]::GetFolderPath('Desktop')) -RemoteDest "$RemoteRoot/Desktop" -ExtraArgs @(
        '--exclude', 'desktop.ini', '--exclude', '*.tmp'
    )

    Invoke-RcloneJob -JobName 'ReMoni_Workspace' -SourcePath 'E:\Workspaces\ReMoni' -RemoteDest "$RemoteRoot/Workspaces/ReMoni" -ExtraArgs @(
        '--exclude', '.git/**', '--exclude', '.gradle/**', '--exclude', '**/build/**', '--exclude', 'build/**',
        '--exclude', '.idea/**', '--exclude', '.venv/**', '--exclude', '__pycache__/**', '--exclude', 'node_modules/**',
        '--exclude', 'local.properties', '--exclude', 'transcribe-settings.json', '--exclude', '*.env*',
        '--exclude', '*.apk', '--exclude', '*.aab', '--exclude', '*.hprof', '--exclude', '*.keystore', '--exclude', '*.jks',
        '--exclude', 'logs/**'
    )

    $hereticSrc = if (Test-Path -LiteralPath 'D:\HereticLab') { 'D:\HereticLab' } else { Join-Path $env:USERPROFILE 'HereticLab' }
    if (Test-Path -LiteralPath $hereticSrc) {
        Invoke-RcloneJob -JobName 'HereticLab_Code' -SourcePath $hereticSrc -RemoteDest "$RemoteRoot/HereticLab" -ExtraArgs @(
            '--exclude', '*.gguf', '--exclude', '*.bin', '--exclude', '*.safetensors', '--exclude', '*.pt',
            '--exclude', '.venv/**', '--exclude', '__pycache__/**', '--exclude', 'node_modules/**', '--exclude', '*.env*'
        )
    }

    # Sync only root adbkey, adbkey.pub, and debug.keystore (never recurse into .android\avd or cache)
    $liveAndroidDir = Join-Path $env:USERPROFILE '.android'
    if (Test-Path -LiteralPath (Join-Path $liveAndroidDir 'adbkey.pub')) {
        Invoke-RcloneJob -JobName 'Live_AdbAndKeystore' -SourcePath $liveAndroidDir -RemoteDest 'gdrive:ShamimStack-Backups/adb-keys' -ExtraArgs @(
            '--max-depth', '1', '--include', '/adbkey', '--include', '/adbkey.pub', '--include', '/debug.keystore', '--exclude', '*'
        )
    }

    # Auto-sweep any stray local backup folders via single tar.gz -> gdrive, then remove locally
    foreach ($sbr in @('D:\SystemOptBackups', 'D:\Backups', (Join-Path $env:USERPROFILE 'Backups'))) {
        if (-not (Test-Path -LiteralPath $sbr -PathType Container)) { continue }
        # A .nosweep file in the folder pauses sweeping (remove the file to resume).
        if (Test-Path -LiteralPath (Join-Path $sbr '.nosweep')) { Write-Host "  [SKIP] Sweep of $sbr (.nosweep present)" -ForegroundColor Yellow; continue }
        # Never sweep a folder something is still writing into (e.g. an adb pull in progress):
        # wait until nothing in it has changed for 30 minutes.
        $busy = Get-ChildItem -LiteralPath $sbr -Recurse -File -Force -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTime -gt (Get-Date).AddMinutes(-30) } | Select-Object -First 1
        if ($busy) { Write-Host "  [SKIP] Sweep of $sbr (written to in the last 30 min)" -ForegroundColor Yellow; continue }
        $hasFiles = @(Get-ChildItem -LiteralPath $sbr -Recurse -File -Force -ErrorAction SilentlyContinue | Select-Object -First 1).Count -gt 0
        if ($hasFiles) {
            $tag = ($sbr -replace '[:\\\/]', '_').Trim('_')
            $tgz = Join-Path $tempStage ("$tag-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.tar.gz')
            & tar.exe -czf $tgz --exclude='*.env*' --exclude='.smtp_cred.xml' --exclude='rclone.conf' --exclude='local.properties' --exclude='*.keystore' --exclude='*.jks' -C $sbr . 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $tgz -PathType Leaf)) {
                Invoke-RcloneJob -JobName "Sweep_$tag" -SourcePath $tgz -RemoteDest "$RemoteRoot/SweptLocalBackups"
                if (-not $DryRun -and ($errorsList.Count -eq 0)) {
                    & $rcloneExe check $tgz "$RemoteRoot/SweptLocalBackups" --one-way --fast-list 2>&1 | Out-Null
                    if ($LASTEXITCODE -eq 0) {
                        Remove-Item -LiteralPath $sbr -Recurse -Force -ErrorAction SilentlyContinue
                    }
                }
            }
        } elseif (-not $DryRun) {
            Remove-Item -LiteralPath $sbr -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    $overall  = if ($errorsList.Count -eq 0) { 'PASS' } else { 'PARTIAL' }
    $totalSec = [math]::Round(((Get-Date) - $startTime).TotalSeconds, 2)
    $statusObj = [ordered]@{
        status = $overall; mode = if ($DryRun) { 'DRY_RUN' } else { 'CLOUD_ONLY_ZERO_LOCAL_BACKUP' }
        timestamp = (Get-Date).ToString('o'); duration_sec = $totalSec; remote_root = $RemoteRoot
        staged_config_files = $stagedCount; leak_scan_hits = $leakHitsCount
        jobs = @($jobResults); errors = @($errorsList)
    }

    [System.IO.File]::WriteAllText($statusJson, (($statusObj | ConvertTo-Json -Depth 6) + "`r`n"), $utf8NoBom)
    [System.IO.File]::AppendAllText($histJsonl, (($statusObj | ConvertTo-Json -Depth 6 -Compress) + "`r`n"), $utf8NoBom)
    Write-Host "[$overall] Cloud-Only 20-Min Sync finished in ${totalSec}s (configs=$stagedCount, jobs=$($jobResults.Count), leaks=$leakHitsCount)" -ForegroundColor $(if ($overall -eq 'PASS') { 'Green' } else { 'Yellow' })
} catch {
    $errMsg = $_.Exception.Message
    $failObj = [ordered]@{ status = 'FAIL'; mode = 'CLOUD_ONLY_ZERO_LOCAL_BACKUP'; timestamp = (Get-Date).ToString('o'); error = $errMsg }
    [System.IO.File]::WriteAllText($statusJson, (($failObj | ConvertTo-Json -Depth 5) + "`r`n"), $utf8NoBom)
    Write-Warning "[FAIL] 20-min cloud sync error: $errMsg"
} finally {
    if (Test-Path -LiteralPath $tempStage) {
        Remove-Item -LiteralPath $tempStage -Recurse -Force -ErrorAction SilentlyContinue
    }
    try { $mutex.ReleaseMutex() } catch {}
    $mutex.Dispose()
}
