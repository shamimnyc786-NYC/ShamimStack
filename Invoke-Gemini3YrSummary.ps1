param(
    [string]$TakeoutPath = "",
    [string]$Recipient   = $env:GEMINI_DIGEST_RECIPIENT,
    [int]$MaxDaysPerRun  = 7,
    [switch]$SendAllPending,
    [switch]$ConfigureSmtp
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($Recipient)) {
    throw "No recipient set. Pass -Recipient you@example.com or set the GEMINI_DIGEST_RECIPIENT environment variable."
}
$StateDir   = Join-Path $HOME "ShamimStack\gemini_digest"
$StateFile  = Join-Path $StateDir "digest_state.json"
$CredFile   = Join-Path $StateDir "smtp_cred.xml"
$ReportDir  = Join-Path $StateDir "reports"
New-Item -ItemType Directory -Path $StateDir, $ReportDir -Force | Out-Null

function Write-DigestLog([string]$Msg) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Msg"
    Write-Host $line
    Add-Content -Path (Join-Path $StateDir "digest.log") -Value $line -Encoding UTF8
}

# --- Step A: Resolve SMTP Credentials (Reuse ReMoni Send-TranscriptSummaryEmail.ps1 or DPAPI) ---
function Get-SmtpConfig {
    if ($ConfigureSmtp -or -not (Test-Path $CredFile)) {
        # Check if ReMoni / Konnected transcript emailer already stores SMTP settings
        $remoniScript = Get-ChildItem -Path $HOME -Filter "Send-TranscriptSummaryEmail.ps1" -Recurse -Depth 4 -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($remoniScript -and -not $ConfigureSmtp) {
            $raw = Get-Content $remoniScript.FullName -Raw
            if ($raw -match 'SmtpServer\s*=\s*["'']([^"'']+)["'']' -and $raw -match 'From\s*=\s*["'']([^"'']+)["'']') {
                Write-DigestLog "Found existing SMTP config in $($remoniScript.FullName)"
            }
        }
        if ($ConfigureSmtp -or -not (Test-Path $CredFile)) {
            Write-Host "Enter Gmail App Password for $Recipient (stored encrypted via Windows DPAPI):" -ForegroundColor Cyan
            $secPass = Read-Host "App Password" -AsSecureString
            $cfg = [PSCustomObject]@{
                SmtpServer = "smtp.gmail.com"
                Port       = 587
                User       = $Recipient
                Password   = ($secPass | ConvertFrom-SecureString)
            }
            $cfg | Export-Clixml -Path $CredFile
        }
    }
    $loaded = Import-Clixml -Path $CredFile
    $plain  = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR(($loaded.Password | ConvertTo-SecureString))
    )
    return @{
        SmtpServer = $loaded.SmtpServer
        Port       = [int]$loaded.Port
        User       = $loaded.User
        PlainPass  = $plain
    }
}

# --- Step B: Locate Google Takeout Gemini MyActivity.json ---
function Resolve-GeminiActivityJson([string]$ExplicitPath) {
    if ($ExplicitPath -and (Test-Path $ExplicitPath)) { return $ExplicitPath }

    $searchRoots = @(
        "$HOME\Downloads",
        "$HOME\Documents",
        "$HOME\Desktop",
        "$HOME\ShamimStack"
    ) | Where-Object { Test-Path $_ }

    foreach ($root in $searchRoots) {
        $hits = Get-ChildItem -Path $root -Filter "MyActivity.json" -Recurse -Depth 5 -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match 'Gemini|Bard|Takeout' } |
            Sort-Object LastWriteTime -Descending
        if ($hits) { return $hits[0].FullName }
    }
    return $null
}

# --- Step B2: Discover & Parse Local Jarvis HUD Chat Logs ---
function Resolve-JarvisHudLogFiles {
    $roots = @(
        "$HOME\ShamimStack",
        "$HOME\Tools",
        "$HOME\AppData\Local\ShamimStack"
    ) | Where-Object { Test-Path $_ }

    $files = [System.Collections.Generic.List[string]]::new()
    foreach ($r in $roots) {
        $hits = Get-ChildItem -Path $r -Include "*.log","*.txt","*.jsonl" -Recurse -Depth 4 -ErrorAction SilentlyContinue |
            Where-Object {
                $_.FullName -notmatch '\\gemini_digest\\' -and
                $_.Name -notmatch '^(digest|watchdog|health|backup|rclone)' -and
                $_.Length -gt 0 -and $_.Length -lt 50MB
            }
        foreach ($f in $hits) {
            $sample = Get-Content -Path $f.FullName -TotalCount 40 -ErrorAction SilentlyContinue | Out-String
            if ($f.Name -match 'hud|jarvis|chat|transcript' -or $sample -match '\[YOU\b|YOU\s*\[|JARVIS:|Jarvis HUD') {
                if (-not $files.Contains($f.FullName)) { $files.Add($f.FullName) }
            }
        }
    }
    return @($files)
}

function Add-JarvisHudLogsToGroups([hashtable]$GroupedMap, [string[]]$LogFiles, [string]$FallbackDay) {
    $addedTurns = 0
    foreach ($lf in $LogFiles) {
        if (-not (Test-Path $lf)) { continue }
        $fileDate = ([IO.FileInfo]$lf).LastWriteTime.ToString("yyyy-MM-dd")
        $rawLines = Get-Content -Path $lf -Encoding UTF8 -ErrorAction SilentlyContinue
        if (-not $rawLines) { continue }

        $currentDay  = if ($fileDate) { $fileDate } else { $FallbackDay }
        $currentTime = "00:00"
        $bufRole     = $null
        $bufLines    = [System.Collections.Generic.List[string]]::new()

        $flushTurn = {
            if ($bufRole -and $bufLines.Count -gt 0) {
                $bodyText = ($bufLines -join " ").Trim()
                if (-not [string]::IsNullOrWhiteSpace($bodyText)) {
                    if (-not $GroupedMap.ContainsKey($currentDay)) {
                        $GroupedMap[$currentDay] = [System.Collections.Generic.List[string]]::new()
                    }
                    $GroupedMap[$currentDay].Add("[$currentTime] [HUD $bufRole] $bodyText")
                    $script:HudTurnCounter++
                }
            }
            $bufLines.Clear()
        }

        foreach ($line in $rawLines) {
            if ($line -match '^\[(\d{4}-\d{2}-\d{2})[T\s](\d{2}:\d{2})(?::\d{2})?\]\s*(?:YOU\s*\[[^\]]*\]\s*:?\s*(.*)$|JARVIS\s*:\s*(.*)$)') {
                & $flushTurn
                $currentDay  = $Matches[1]
                $currentTime = $Matches[2]
                if ($Matches[3]) {
                    $bufRole = "YOU"
                    [void]$bufLines.Add($Matches[3].Trim())
                } elseif ($Matches[4]) {
                    $bufRole = "JARVIS"
                    [void]$bufLines.Add($Matches[4].Trim())
                }
            } elseif ($line -match '^\[(\d{2}:\d{2})(?::\d{2})?\]\s*(?:YOU\s*\[[^\]]*\]\s*:?\s*(.*)$|JARVIS\s*:\s*(.*)$)') {
                & $flushTurn
                $currentTime = $Matches[1]
                if ($Matches[2]) {
                    $bufRole = "YOU"
                    [void]$bufLines.Add($Matches[2].Trim())
                } elseif ($Matches[3]) {
                    $bufRole = "JARVIS"
                    [void]$bufLines.Add($Matches[3].Trim())
                }
            } elseif ($line -match '^(?:YOU\s*\[[^\]]*\]\s*:?\s*(.+)|JARVIS\s*:\s*(.+))$') {
                & $flushTurn
                if ($Matches[1]) {
                    $bufRole = "YOU"
                    [void]$bufLines.Add($Matches[1].Trim())
                } elseif ($Matches[2]) {
                    $bufRole = "JARVIS"
                    [void]$bufLines.Add($Matches[2].Trim())
                }
            } elseif ($bufRole -and -not [string]::IsNullOrWhiteSpace($line) -and $line -notmatch '^\[[\d\-: ]+\]\s*(?:HEARTBEAT|DEBUG|TRACE)') {
                [void]$bufLines.Add($line.Trim())
            }
        }
        & $flushTurn
    }
    return $script:HudTurnCounter
}
# --- End Step B2 ---

# --- Step C: Ensure Port :1339 Inference Backend is Online ---
function Ensure-Port1339Ready {
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:1339/v1/models" -TimeoutSec 2 -ErrorAction Stop
        if ($r.data) { return $r.data[0].id }
    } catch {}

    Write-DigestLog "Port :1339 offline. Unloading Ollama models and starting Start-Qwen4-1339.ps1..."
    try {
        $ps = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/ps" -TimeoutSec 2 -ErrorAction SilentlyContinue
        foreach ($m in $ps.models) {
            $body = @{ model = $m.name; keep_alive = 0 } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/generate" -Method Post -Body $body -ContentType "application/json" -TimeoutSec 3 -ErrorAction SilentlyContinue | Out-Null
        }
    } catch {}

    Stop-ScheduledTask -TaskName "atc" -ErrorAction SilentlyContinue
    Get-Process -Name "atc","atomic-chat-cli","llama-server" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 400

    $launcher = @(
        "$HOME\Tools\Start-Qwen4-1339.ps1",
        "$HOME\ShamimStack\Start-Qwen4-1339.ps1",
        "$HOME\ShamimStack\jarvis\Start-Qwen4-1339.ps1"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    if (-not $launcher) { throw "Start-Qwen4-1339.ps1 not found." }
    $pwshBin = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { "pwsh.exe" } else { "powershell.exe" }
    Start-Process -FilePath $pwshBin -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$launcher`"" -WindowStyle Minimized

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    while ($sw.Elapsed.TotalSeconds -lt 120) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-RestMethod -Uri "http://127.0.0.1:1339/v1/models" -TimeoutSec 2 -ErrorAction Stop
            if ($r.data) {
                Write-DigestLog "Port :1339 online in $([math]::Round($sw.Elapsed.TotalSeconds,1))s ($($r.data[0].id))"
                return $r.data[0].id
            }
        } catch {}
    }
    throw "Timed out waiting 120s for Port :1339 to come online."
}

function Invoke-LocalSummary([string]$ModelId, [string]$DayLabel, [string]$ChunkText) {
    $sysPrompt = "You summarize Shamim's Gemini conversation logs for a single day into concise, structured bullet points: Projects/Code, Hardware/Networking, Business/Operations, and Decisions/Next Steps. Keep exact filenames, ports, and commands."
    $payload = @{
        model       = $ModelId
        temperature = 0.2
        max_tokens  = 700
        messages    = @(
            @{ role = "system"; content = $sysPrompt },
            @{ role = "user";   content = "Date: $DayLabel`n`nConversation Excerpts:`n$ChunkText" }
        )
    } | ConvertTo-Json -Depth 5

    $resp = Invoke-RestMethod -Uri "http://127.0.0.1:1339/v1/chat/completions" -Method Post -Body $payload -ContentType "application/json; charset=utf-8" -TimeoutSec 180
    return $resp.choices[0].message.content.Trim()
}

# --- Main Execution ---
$smtp = Get-SmtpConfig
$jsonPath = Resolve-GeminiActivityJson -ExplicitPath $TakeoutPath

if (-not $jsonPath) {
    Write-DigestLog "WARNING: No Google Takeout Gemini MyActivity.json found in Downloads, Documents, Desktop, or ShamimStack."
    Write-Host "Place your Google Takeout 'MyActivity.json' (from Takeout -> My Activity -> Gemini Apps -> JSON) in Downloads or ShamimStack, then re-run." -ForegroundColor Yellow
    return
}

Write-DigestLog "Loading Gemini history from: $jsonPath"
$items = Get-Content -Path $jsonPath -Raw -Encoding UTF8 | ConvertFrom-Json

$doneDays = @{}
if (Test-Path $StateFile) {
    $saved = Get-Content $StateFile -Raw | ConvertFrom-Json
    foreach ($d in $saved.completed_days) { $doneDays[$d] = $true }
}

# Group entries by YYYY-MM-DD
$grouped = @{}
foreach ($entry in $items) {
    if (-not $entry.time) { continue }
    $dt = [DateTime]::Parse($entry.time).ToLocalTime()
    $dayKey = $dt.ToString("yyyy-MM-dd")
    if (-not $grouped.ContainsKey($dayKey)) { $grouped[$dayKey] = [System.Collections.Generic.List[string]]::new() }
    $title = ($entry.title -replace '^Prompted\s+', '').Trim()
    $sub   = if ($entry.subtitles) { ($entry.subtitles | ForEach-Object { $_.name }) -join " | " } else { "" }
    $line  = "[$($dt.ToString('HH:mm'))] $title"
    if ($sub) { $line += " -> $sub" }
    $grouped[$dayKey].Add($line)
}

$script:HudTurnCounter = 0
$hudLogFiles = Resolve-JarvisHudLogFiles
if ($hudLogFiles.Count -gt 0) {
    Write-DigestLog "Merging $($hudLogFiles.Count) Jarvis HUD log file(s) into daily timeline..."
    Add-JarvisHudLogsToGroups -GroupedMap $grouped -LogFiles $hudLogFiles -FallbackDay (Get-Date -Format "yyyy-MM-dd") | Out-Null
    Write-DigestLog "Merged $($script:HudTurnCounter) Jarvis HUD chat turn(s) across $($grouped.Count) total day(s)."
}

$pendingDays = $grouped.Keys | Sort-Object | Where-Object { -not $doneDays.ContainsKey($_) }
if (-not $pendingDays) {
    Write-DigestLog "All $($grouped.Count) days in $jsonPath have already been summarized and emailed."
    return
}

$batchDays = if ($SendAllPending) { $pendingDays } else { $pendingDays | Select-Object -First $MaxDaysPerRun }
$modelId   = Ensure-Port1339Ready

$digestSections = [System.Collections.Generic.List[string]]::new()
$newlyDone      = [System.Collections.Generic.List[string]]::new()

foreach ($day in $batchDays) {
    Write-DigestLog "Summarizing $day ($($grouped[$day].Count) turns)..."
    $joined = ($grouped[$day] -join "`n")
    # Chunk to ~9,000 chars (~2,600 tokens) to fit safely inside -c 4096 context
    $chunks = [System.Collections.Generic.List[string]]::new()
    for ($pos = 0; $pos -lt $joined.Length; $pos += 9000) {
        $len = [Math]::Min(9000, $joined.Length - $pos)
        $chunks.Add($joined.Substring($pos, $len))
    }

    $partSummaries = foreach ($c in $chunks) {
        Invoke-LocalSummary -ModelId $modelId -DayLabel $day -ChunkText $c
    }
    $daySummary = $partSummaries -join "`n`n"
    $digestSections.Add("### $day ($($grouped[$day].Count) interactions)`n$daySummary")
    $newlyDone.Add($day)
}

$stamp      = Get-Date -Format "yyyyMMdd_HHmmss"
$reportFile = Join-Path $ReportDir "Gemini_Digest_$stamp.md"
$fullBody   = "ShamimStack Daily Gemini Conversation Digest`r`nGenerated: $(Get-Date -Format 'yyyy-MM-dd HH:mm')`r`nDays Covered: $($newlyDone[0]) to $($newlyDone[-1]) ($($newlyDone.Count) days; $($pendingDays.Count - $newlyDone.Count) remaining)`r`n`r`n" + ($digestSections -join "`r`n`r`n---`r`n`r`n")
Set-Content -Path $reportFile -Value $fullBody -Encoding UTF8

# Send Email via System.Net.Mail (zip attachment if report > 20 MB)
$mail = New-Object System.Net.Mail.MailMessage
$mail.From = $smtp.User
$mail.To.Add($Recipient)
$mail.Subject = "[Jarvis Digest] Gemini Summary ($($newlyDone[0]) .. $($newlyDone[-1]))"

$fileBytes = (Get-Item $reportFile).Length
if ($fileBytes -gt 20MB) {
    $zipPath = "$reportFile.zip"
    Compress-Archive -Path $reportFile -DestinationPath $zipPath -Force
    $mail.Body = "Digest exceeded 20 MB; full Markdown summary is attached as $(Split-Path -Leaf $zipPath)."
    $mail.Attachments.Add((New-Object System.Net.Mail.Attachment($zipPath)))
} else {
    $mail.Body = $fullBody
    $mail.Attachments.Add((New-Object System.Net.Mail.Attachment($reportFile)))
}

$client = New-Object System.Net.Mail.SmtpClient($smtp.SmtpServer, $smtp.Port)
$client.EnableSsl = $true
$client.Credentials = New-Object System.Net.NetworkCredential($smtp.User, $smtp.PlainPass)
$client.Send($mail)
$mail.Dispose()
$client.Dispose()

# Persist progress state
foreach ($d in $newlyDone) { $doneDays[$d] = $true }
$totalDaysCount   = $grouped.Count
$completedCount   = $doneDays.Count
$pendingRemaining = [Math]::Max(0, $totalDaysCount - $completedCount)
@{
    updated_at     = (Get-Date).ToString("o")
    source_json    = $jsonPath
    total_days     = $totalDaysCount
    completed_days = @($doneDays.Keys | Sort-Object)
    pending_days   = $pendingRemaining
} | ConvertTo-Json -Depth 4 | Set-Content -Path $StateFile -Encoding UTF8

Write-DigestLog "EMAILED digest for $($newlyDone.Count) day(s) to $Recipient."


