param(
    [switch]$WaitForDownload,
    [int]$WaitMinutes = 30
)

$ErrorActionPreference = 'Stop'
$DigestDir  = "$HOME\ShamimStack\gemini_digest"
$ExtractDir = Join-Path $DigestDir "takeout"
$StateFile  = Join-Path $DigestDir "digest_state.json"
$Worker     = @("$HOME\Tools\Invoke-Gemini3YrSummary.ps1", "$HOME\ShamimStack\Invoke-Gemini3YrSummary.ps1") | Where-Object { Test-Path $_ } | Select-Object -First 1
New-Item -ItemType Directory -Path $DigestDir, $ExtractDir -Force | Out-Null

function Find-And-ExtractTakeout {
    # A. Check for already-extracted Gemini MyActivity.json across fixed drives
    $drives = (Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free -ne $null }).Root
    foreach ($root in $drives) {
        $searchBases = if ($root -eq "C:\") {  # hygiene-ok: compares the enumerated drive root, not a fixed user path
            @($ExtractDir, "$HOME\Downloads", "$HOME\Documents", "$HOME\Desktop", "$HOME\ShamimStack")
        } else {
            @($root)
        }
        foreach ($base in ($searchBases | Where-Object { Test-Path $_ })) {
            $json = Get-ChildItem -Path $base -Filter "MyActivity.json" -Recurse -Depth 5 -ErrorAction SilentlyContinue |
                Where-Object { $_.FullName -match 'Gemini|Bard|Takeout' } |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1
            if ($json) { return $json.FullName }
        }
    }

    # B. Check for takeout-*.zip and extract Gemini MyActivity.json automatically
    Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
    foreach ($base in @("$HOME\Downloads", "$HOME\Desktop", "$HOME\Documents", "$HOME\ShamimStack") | Where-Object { Test-Path $_ }) {
        $zips = Get-ChildItem -Path $base -Filter "takeout-*.zip" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending
        foreach ($z in $zips) {
            try {
                $archive = [System.IO.Compression.ZipFile]::OpenRead($z.FullName)
                $entry = $archive.Entries | Where-Object { $_.FullName -match '(Gemini|Bard).*MyActivity\.json$' } | Select-Object -First 1
                if ($entry) {
                    $outJson = Join-Path $ExtractDir "MyActivity.json"
                    [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $outJson, $true)
                    $archive.Dispose()
                    Write-Host "[EXTRACTED] $($entry.FullName) from $($z.Name) -> $outJson" -ForegroundColor Green
                    return $outJson
                }
                $archive.Dispose()
            } catch {
                # ZIP may still be downloading/locked; ignore and retry next poll
            }
        }
    }
    return $null
}

$jsonPath = Find-And-ExtractTakeout

if (-not $jsonPath -and $WaitForDownload) {
    Write-Host "`n[ACTION REQUIRED] Opening Google Takeout in your browser..." -ForegroundColor Cyan
    Write-Host "  1. Click 'Deselect all' -> check 'My Activity'" -ForegroundColor White
    Write-Host "  2. Click 'All activity data included' -> select ONLY 'Gemini Apps'" -ForegroundColor White
    Write-Host "  3. Click 'Multiple formats' -> change Activity format from HTML to JSON" -ForegroundColor White
    Write-Host "  4. Click 'Next step' -> 'Create export' -> Download the ZIP to Downloads." -ForegroundColor White
    Write-Host "`nWatching Downloads/Desktop/Documents for up to $WaitMinutes minutes (auto-starts on arrival)...`n" -ForegroundColor Yellow

    Start-Process "https://takeout.google.com/settings/takeout/custom/my_activity"

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    while ($sw.Elapsed.TotalMinutes -lt $WaitMinutes) {
        Start-Sleep -Seconds 5
        $jsonPath = Find-And-ExtractTakeout
        if ($jsonPath) { break }
    }
}

if (-not $jsonPath) {
    Write-Host "[WAITING] No Gemini MyActivity.json or takeout-*.zip detected yet. Once downloaded, run: & '$PSCommandPath'" -ForegroundColor Yellow
    return
}

Write-Host "[FOUND] Using Gemini archive: $jsonPath" -ForegroundColor Cyan

# Step 1: Run a 1-day test batch first if no days have been completed yet
$completedCount = if (Test-Path $StateFile) { (Get-Content $StateFile -Raw | ConvertFrom-Json).completed_days.Count } else { 0 }
if ($completedCount -eq 0) {
    Write-Host "[TEST RUN] Summarizing and emailing first 1 day to verify end-to-end delivery..." -ForegroundColor Green
    & $Worker -TakeoutPath $jsonPath -MaxDaysPerRun 1
}

# Step 2: Process remaining 3-year backlog in 30-day checkpointed batches
Write-Host "[BACKLOG] Processing remaining days in 30-day checkpointed batches..." -ForegroundColor Cyan
while ($true) {
    $before = if (Test-Path $StateFile) { (Get-Content $StateFile -Raw | ConvertFrom-Json).completed_days.Count } else { 0 }
    & $Worker -TakeoutPath $jsonPath -MaxDaysPerRun 30
    $after  = if (Test-Path $StateFile) { (Get-Content $StateFile -Raw | ConvertFrom-Json).completed_days.Count } else { 0 }
    Write-Host "[PROGRESS] Completed days: $after" -ForegroundColor Green
    if ($after -le $before) { break }
}

Write-Host "[COMPLETE] All Gemini Takeout days have been summarized and emailed!" -ForegroundColor Green
