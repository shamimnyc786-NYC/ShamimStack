#requires -Version 7.0
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false

$pwshBin = if (Test-Path -LiteralPath 'C:\Program Files\PowerShell\7\pwsh.exe') {
    'C:\Program Files\PowerShell\7\pwsh.exe'
} else {
    (Get-Command pwsh.exe -ErrorAction Stop).Source
}

if ([System.Threading.Thread]::CurrentThread.GetApartmentState() -ne [System.Threading.ApartmentState]::STA) {
    Start-Process -FilePath $pwshBin -ArgumentList @('-STA', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath)
    return
}

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms, System.Drawing

$AppRoot  = $PSScriptRoot
$WorkRoot = if (Test-Path -LiteralPath 'E:\Workspaces\ShamimStack') { 'E:\Workspaces\ShamimStack' } else { $AppRoot }
$XamlFile = Join-Path $AppRoot 'Jarvis-ChiefOfStaff.xaml'
$BridgePy = Join-Path $AppRoot 'jarvis_cos_bridge.py'
$PyBin    = @(
    (Join-Path $WorkRoot '.venv\Scripts\python.exe'),
    (Join-Path $HOME 'HereticLab\.venv\Scripts\python.exe'),
    (Get-Command python.exe -ErrorAction SilentlyContinue)?.Source
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1

[xml]$xaml = [System.IO.File]::ReadAllText($XamlFile, [System.Text.Encoding]::UTF8)
$reader = New-Object System.Xml.XmlNodeReader $xaml
$window = [Windows.Markup.XamlReader]::Load($reader)

# Bind Controls
$PanelFull       = $window.FindName('PanelFull')
$PanelOrb        = $window.FindName('PanelOrb')
$HeaderDragBar   = $window.FindName('HeaderDragBar')
$OrbOuter        = $window.FindName('OrbOuter')
$TxtOrbStat      = $window.FindName('TxtOrbStat')
$DotCore         = $window.FindName('DotCore')
$TxtBadgeAcp     = $window.FindName('TxtBadgeAcp')
$BtnPin          = $window.FindName('BtnPin')
$BtnOrbMode      = $window.FindName('BtnOrbMode')
$BtnTrayHide     = $window.FindName('BtnTrayHide')
$BtnClose        = $window.FindName('BtnClose')
$TxtHeartPulse   = $window.FindName('TxtHeartPulse')
$TxtHeartIo      = $window.FindName('TxtHeartIo')
$TxtHeartClock   = $window.FindName('TxtHeartClock')
$ArcCpu          = $window.FindName('ArcCpu')
$ArcRam          = $window.FindName('ArcRam')
$ArcDisk         = $window.FindName('ArcDisk')
$ArcHealth       = $window.FindName('ArcHealth')
$TxtCpu          = $window.FindName('TxtCpu')
$TxtCpuGhz       = $window.FindName('TxtCpuGhz')
$TxtRam          = $window.FindName('TxtRam')
$TxtRamGb        = $window.FindName('TxtRamGb')
$TxtDisk         = $window.FindName('TxtDisk')
$TxtCFree        = $window.FindName('TxtCFree')
$TxtHealth       = $window.FindName('TxtHealth')
$TxtHealthLabel  = $window.FindName('TxtHealthLabel')
$TxtDrives       = $window.FindName('TxtDrives')
$TxtNetPower     = $window.FindName('TxtNetPower')
$DotA56          = $window.FindName('DotA56')
$DotS22          = $window.FindName('DotS22')
$TxtA56          = $window.FindName('TxtA56')
$TxtS22          = $window.FindName('TxtS22')
$TxtGitState     = $window.FindName('TxtGitState')
$TxtTopProcs     = $window.FindName('TxtTopProcs')
$BtnOpBriefing   = $window.FindName('BtnOpBriefing')
$BtnOpSyncWires  = $window.FindName('BtnOpSyncWires')
$BtnOpSendDigest = $window.FindName('BtnOpSendDigest')
$BtnOpBackup     = $window.FindName('BtnOpBackup')
$BtnOpReloadAcp  = $window.FindName('BtnOpReloadAcp')
$TxtAcpHeader    = $window.FindName('TxtAcpHeader')
$TxtAcpSub       = $window.FindName('TxtAcpSub')
$BtnNewSession   = $window.FindName('BtnNewSession')
$BtnCopyReply    = $window.FindName('BtnCopyReply')
$TxtTranscript   = $window.FindName('TxtTranscript')
$PanelApproval   = $window.FindName('PanelApproval')
$TxtApprovalCmd  = $window.FindName('TxtApprovalCmd')
$BtnApproveCmd   = $window.FindName('BtnApproveCmd')
$BtnDismissCmd   = $window.FindName('BtnDismissCmd')
$ChipRam         = $window.FindName('ChipRam')
$ChipGit         = $window.FindName('ChipGit')
$ChipFleet       = $window.FindName('ChipFleet')
$ChipNext        = $window.FindName('ChipNext')
$TxtPrompt       = $window.FindName('TxtPrompt')
$BtnAsk          = $window.FindName('BtnAsk')
$TxtDiag         = $window.FindName('TxtDiag')
$TxtAudit        = $window.FindName('TxtAudit')

$Placeholder     = 'Ask Chief of Staff anything about this PC, fleet, repos, or type a command...'
$script:LastReply = ''
$script:PendingCmd = ''
$script:SavedW    = 980.0
$script:SavedH    = 660.0
$script:AskPS     = $null
$script:AskAsync  = $null
$script:TelPS     = $null
$script:TelAsync  = $null
$script:ExecPS    = $null
$script:ExecAsync = $null
$script:HeartIdx  = 0
$heartGlyph       = [char]0x2665
$script:HeartFrames = @(
    "[ $heartGlyph     ]", "[  $heartGlyph    ]", "[   $heartGlyph   ]",
    "[    $heartGlyph  ]", "[     $heartGlyph ]", "[    $heartGlyph  ]",
    "[   $heartGlyph   ]", "[  $heartGlyph    ]"
)
$script:Sw        = [Diagnostics.Stopwatch]::StartNew()
$script:PrevSec   = $script:Sw.Elapsed.TotalSeconds
$script:PrevRead  = $null
$script:PrevWrite = $null

function Get-Brush([string]$Hex) {
    return (New-Object System.Windows.Media.BrushConverter).ConvertFromString($Hex)
}

function Set-Arc {
    param($PathCtrl, [double]$Percent, [double]$Radius = 31.5, [double]$Center = 39)
    $p = [Math]::Min(99.9, [Math]::Max(0.5, $Percent))
    $deg = ($p / 100.0) * 360.0
    $rad = ($deg - 90.0) * [Math]::PI / 180.0
    $sx = $Center
    $sy = $Center - $Radius
    $ex = $Center + ($Radius * [Math]::Cos($rad))
    $ey = $Center + ($Radius * [Math]::Sin($rad))
    $large = if ($deg -gt 180.0) { 1 } else { 0 }
    $g = [string]::Format(
        [System.Globalization.CultureInfo]::InvariantCulture,
        "M {0:F2},{1:F2} A {2:F2},{2:F2} 0 {3} 1 {4:F2},{5:F2}",
        $sx, $sy, $Radius, $large, $ex, $ey
    )
    $PathCtrl.Data = [System.Windows.Media.Geometry]::Parse($g)
}

function Append-Chat {
    param([string]$Speaker, [string]$Body, [string]$Tag = '')
    $ts = Get-Date -Format 'HH:mm:ss'
    $hdr = if ($Tag) { "[$ts] $Speaker ($Tag)" } else { "[$ts] $Speaker" }
    $sep = if ([string]::IsNullOrEmpty($TxtTranscript.Text)) { '' } else { "`r`n`r`n" }
    $TxtTranscript.AppendText("$sep$hdr`r`n$Body")
    $TxtTranscript.ScrollToEnd()
}

# System Tray Icon
$notifyIcon  = New-Object System.Windows.Forms.NotifyIcon
$contextMenu = New-Object System.Windows.Forms.ContextMenuStrip
$bmp = New-Object System.Drawing.Bitmap 16, 16
$gfx = [System.Drawing.Graphics]::FromImage($bmp)
$gfx.Clear([System.Drawing.Color]::FromArgb(255, 5, 11, 22))
$pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(255, 0, 229, 255)), 2
$gfx.DrawEllipse($pen, 2, 2, 12, 12)
$notifyIcon.Icon = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
$notifyIcon.Text = 'J.A.R.V.I.S // Chief of Staff'
$notifyIcon.Visible = $true

function Show-FullHud {
    $PanelOrb.Visibility  = 'Collapsed'
    $PanelFull.Visibility = 'Visible'
    $window.MinWidth      = 840
    $window.MinHeight     = 560
    $window.Width         = $script:SavedW
    $window.Height        = $script:SavedH
    $window.ResizeMode    = 'CanResizeWithGrip'
    $window.Show()
    $window.WindowState   = 'Normal'
    $window.Activate()
}

function Show-OrbMode {
    if ($PanelFull.Visibility -eq 'Visible') {
        $script:SavedW = $window.ActualWidth
        $script:SavedH = $window.ActualHeight
    }
    $PanelFull.Visibility = 'Collapsed'
    $PanelOrb.Visibility  = 'Visible'
    $window.ResizeMode    = 'NoResize'
    $window.MinWidth      = 112
    $window.MinHeight     = 112
    $window.Width         = 112
    $window.Height        = 112
    $window.Show()
}

$mShow = $contextMenu.Items.Add('Open Chief of Staff HUD')
$mOrb  = $contextMenu.Items.Add('Floating Arc-Reactor Orb')
$mCopy = $contextMenu.Items.Add('Copy Last Reply')
$null  = $contextMenu.Items.Add('-')
$mExit = $contextMenu.Items.Add('Exit Jarvis')
$notifyIcon.ContextMenuStrip = $contextMenu
$mShow.Add_Click({ Show-FullHud })
$mOrb.Add_Click({ Show-OrbMode })
$mCopy.Add_Click({ if ($script:LastReply) { try { [System.Windows.Clipboard]::SetText($script:LastReply) } catch {} } })
$mExit.Add_Click({ $notifyIcon.Visible = $false; $notifyIcon.Dispose(); $window.Close() })
$notifyIcon.Add_DoubleClick({ Show-FullHud })

function Reload-AcpStatus {
    if (-not $PyBin -or -not (Test-Path -LiteralPath $BridgePy)) {
        $TxtBadgeAcp.Text = 'ACP: NO PY'
        $TxtBadgeAcp.Foreground = Get-Brush '#F87171'
        return
    }
    try {
        $raw = & $PyBin $BridgePy --status 2>$null | Out-String
        $st  = $raw.Trim() | ConvertFrom-Json
        $TxtAcpHeader.Text = "BRAIN: $($st.entry)"
        $TxtAcpSub.Text    = "SOURCE: $($st.source)  •  FULL DEVICE CONTEXT LIVE"
        if ($st.ok) {
            $TxtBadgeAcp.Text = 'ACP: READY'
            $TxtBadgeAcp.Foreground = Get-Brush '#34D399'
        } else {
            $TxtBadgeAcp.Text = 'ACP: FALLBACK'
            $TxtBadgeAcp.Foreground = Get-Brush '#FBBF24'
        }
        $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Synced Android Studio ACP: $($st.entry)"
    } catch {
        $TxtBadgeAcp.Text = 'ACP: ERR'
        $TxtBadgeAcp.Foreground = Get-Brush '#F87171'
    }
}

function Send-ToChief {
    param([string]$Message)
    $q = $Message.Trim()
    if ([string]::IsNullOrWhiteSpace($q) -or $q -eq $Placeholder) { return }
    if ($null -ne $script:AskAsync) {
        $TxtAudit.Text = 'Busy: waiting for active Chief of Staff response...'
        return
    }
    if (-not $PyBin) {
        Append-Chat -Speaker 'SYSTEM' -Body 'Python interpreter not found.'
        return
    }

    $BtnAsk.IsEnabled = $false
    $BtnAsk.Content   = '...'
    $PanelApproval.Visibility = 'Collapsed'
    $script:PendingCmd = ''
    Append-Chat -Speaker 'YOU' -Body $q
    $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Chief of Staff processing (live device telemetry + OpenCode ACP)..."

    $ps = [powershell]::Create()
    $null = $ps.AddScript({
        param($PyExe, $ScriptFile, $PromptText, $WorkDir)
        try {
            $raw = & $PyExe $ScriptFile --prompt $PromptText --cwd $WorkDir 2>&1 | Out-String
            $line = ($raw -split "`r?`n" | Where-Object { $_.Trim().StartsWith('{') } | Select-Object -Last 1)
            if ($line) { return ($line | ConvertFrom-Json) }
            return [pscustomobject]@{ ok = $false; mode = 'raw'; ms = 0; reply = $raw.Trim(); proposed_cmd = $null; blocked_cmd = $null }
        } catch {
            return [pscustomobject]@{ ok = $false; mode = 'error'; ms = 0; reply = $_.Exception.Message; proposed_cmd = $null; blocked_cmd = $null }
        }
    }).AddArgument($PyBin).AddArgument($BridgePy).AddArgument($q).AddArgument($WorkRoot)

    $script:AskPS    = $ps
    $script:AskAsync = $ps.BeginInvoke()
}

# Window Drag & Chrome Events
$HeaderDragBar.Add_MouseLeftButtonDown({ if ($_.ButtonState -eq 'Pressed') { $window.DragMove() } })
$PanelOrb.Add_MouseLeftButtonDown({
    if ($_.ClickCount -ge 2) { $_.Handled = $true; Show-FullHud; return }
    if ($_.ButtonState -eq 'Pressed') { $window.DragMove() }
})

$BtnPin.Add_Click({
    $window.Topmost = -not $window.Topmost
    $BtnPin.Content = if ($window.Topmost) { 'PIN: ON' } else { 'PIN: OFF' }
})
$BtnOrbMode.Add_Click({ Show-OrbMode })
$BtnTrayHide.Add_Click({ $window.Hide() })
$BtnClose.Add_Click({ $window.Hide() })

$TxtPrompt.Add_GotFocus({ if ($TxtPrompt.Text -eq $Placeholder) { $TxtPrompt.Text = '' } })
$TxtPrompt.Add_PreviewKeyDown({
    if ($_.Key -eq 'Return' -and -not ([System.Windows.Input.Keyboard]::Modifiers.HasFlag([System.Windows.Input.ModifierKeys]::Shift))) {
        $_.Handled = $true
        $msg = $TxtPrompt.Text
        $TxtPrompt.Text = ''
        Send-ToChief -Message $msg
    }
})
$BtnAsk.Add_Click({
    $msg = $TxtPrompt.Text
    if ($msg -ne $Placeholder) { $TxtPrompt.Text = '' }
    Send-ToChief -Message $msg
})
$BtnCopyReply.Add_Click({
    $txt = if ($script:LastReply) { $script:LastReply } else { $TxtTranscript.Text }
    if ($txt) {
        try {
            [System.Windows.Clipboard]::SetText($txt)
            $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Copied last Chief of Staff reply to clipboard."
        } catch {}
    }
})
$BtnNewSession.Add_Click({
    $TxtTranscript.Text = ''
    $PanelApproval.Visibility = 'Collapsed'
    if ($PyBin) { & $PyBin $BridgePy --reset 2>$null | Out-Null }
    Append-Chat -Speaker 'JARVIS' -Tag 'ready' -Body 'New Chief of Staff session started. Connected to live device telemetry and Android Studio OpenCode ACP (stdio, 0 ports).'
})

# Left-Rail Quick Operations
$BtnOpBriefing.Add_Click({ Send-ToChief -Message 'executive briefing' })
$BtnOpSyncWires.Add_Click({ Send-ToChief -Message 'sync wires' })
$BtnOpSendDigest.Add_Click({ Send-ToChief -Message 'send emails' })
$BtnOpBackup.Add_Click({ Send-ToChief -Message 'back up system' })
$BtnOpReloadAcp.Add_Click({ Reload-AcpStatus })

# Quick Prompt Chips
$ChipRam.Add_Click({ Send-ToChief -Message 'Analyze my current RAM usage and top processes. Tell me what is safe to trim right now.' })
$ChipGit.Add_Click({ Send-ToChief -Message 'Review my ShamimStack and ReMoni git status and recommend the cleanest next commit/push sequence.' })
$ChipFleet.Add_Click({ Send-ToChief -Message 'Check my Galaxy A56 and S22 Ultra Tailscale ADB fleet status and tell me if anything needs attention.' })
$ChipNext.Add_Click({ Send-ToChief -Message 'As my Chief of Staff, look at my whole workstation telemetry and give me the top 3 priorities right now.' })

# Tier-2 Approval Buttons
$BtnDismissCmd.Add_Click({
    $PanelApproval.Visibility = 'Collapsed'
    $script:PendingCmd = ''
    $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Tier-2 action dismissed."
})
$BtnApproveCmd.Add_Click({
    if ([string]::IsNullOrWhiteSpace($script:PendingCmd) -or $null -ne $script:ExecAsync) { return }
    $cmdToRun = $script:PendingCmd
    $PanelApproval.Visibility = 'Collapsed'
    $script:PendingCmd = ''
    Append-Chat -Speaker 'TIER-2 APPROVED' -Body $cmdToRun
    $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Running approved device command..."

    $eps = [powershell]::Create()
    $null = $eps.AddScript({
        param($PyExe, $ScriptFile, $CmdStr, $WorkDir)
        try {
            $raw = & $PyExe $ScriptFile --exec-approved $CmdStr --cwd $WorkDir 2>&1 | Out-String
            return ($raw.Trim() | ConvertFrom-Json)
        } catch {
            return [pscustomobject]@{ ok = $false; output = $_.Exception.Message }
        }
    }).AddArgument($PyBin).AddArgument($BridgePy).AddArgument($cmdToRun).AddArgument($WorkRoot)
    $script:ExecPS    = $eps
    $script:ExecAsync = $eps.BeginInvoke()
})

# Live 2-Second Heartbeat + Async Polling Loop
$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromSeconds(2)
$timer.Add_Tick({
    $frame = $script:HeartFrames[$script:HeartIdx % $script:HeartFrames.Count]
    $script:HeartIdx++
    $TxtHeartPulse.Text = "HEARTBEAT $frame  LIVE"
    $TxtHeartClock.Text = Get-Date -Format 'HH:mm:ss'

    # 1. Collect Completed Prompt Response
    if ($null -ne $script:AskAsync -and $script:AskAsync.IsCompleted) {
        try {
            $res = $script:AskPS.EndInvoke($script:AskAsync) | Select-Object -Last 1
            $replyText = [string]$res.reply
            $script:LastReply = $replyText
            $tag = "$($res.mode) • $($res.ms)ms"
            Append-Chat -Speaker 'JARVIS' -Tag $tag -Body $replyText
            $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Responded via $($res.mode) in $($res.ms)ms ($($replyText.Length) chars)."

            if ($res.PSObject.Properties['proposed_cmd'] -and -not [string]::IsNullOrWhiteSpace([string]$res.proposed_cmd)) {
                $script:PendingCmd = [string]$res.proposed_cmd
                $TxtApprovalCmd.Text = $script:PendingCmd
                $PanelApproval.Visibility = 'Visible'
            } elseif ($res.PSObject.Properties['blocked_cmd'] -and -not [string]::IsNullOrWhiteSpace([string]$res.blocked_cmd)) {
                Append-Chat -Speaker 'SAFETY POLICY' -Tag 'tier-2 blocked' -Body "Blocked unsafe command: $($res.blocked_cmd)"
            }
        } catch {
            Append-Chat -Speaker 'ERROR' -Body $_.Exception.Message
        } finally {
            $script:AskPS.Dispose(); $script:AskPS = $null; $script:AskAsync = $null
            $BtnAsk.IsEnabled = $true
            $BtnAsk.Content   = 'SEND'
        }
    }

    # 2. Collect Completed Approved Tier-2 Command
    if ($null -ne $script:ExecAsync -and $script:ExecAsync.IsCompleted) {
        try {
            $eres = $script:ExecPS.EndInvoke($script:ExecAsync) | Select-Object -Last 1
            $script:LastReply = [string]$eres.output
            Append-Chat -Speaker 'ACTION OUTPUT' -Tag $(if ($eres.ok) { 'exit 0' } else { 'error' }) -Body $script:LastReply
            $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Approved command finished (ok=$($eres.ok))."
        } catch {
            Append-Chat -Speaker 'ACTION ERROR' -Body $_.Exception.Message
        } finally {
            $script:ExecPS.Dispose(); $script:ExecPS = $null; $script:ExecAsync = $null
        }
    }

    # 3. Collect Background Device Telemetry
    if ($null -ne $script:TelAsync -and $script:TelAsync.IsCompleted) {
        try {
            $t = $script:TelPS.EndInvoke($script:TelAsync) | Select-Object -Last 1
            if ($t -and $t.snap) {
                $s = $t.snap
                Set-Arc -PathCtrl $ArcCpu -Percent ([double]$s.cpu_pct)
                Set-Arc -PathCtrl $ArcRam -Percent ([double]$s.ram_pct)
                $TxtCpu.Text    = "$([Math]::Round([double]$s.cpu_pct))%"
                $TxtCpuGhz.Text = "{0:F1}G" -f [double]$s.cpu_ghz
                $TxtRam.Text    = "$([Math]::Round([double]$s.ram_pct))%"
                $TxtRamGb.Text  = "{0:F0}/{1:F0}G" -f [double]$s.ram_used_gb, [double]$s.ram_total_gb
                $TxtOrbStat.Text = "$([Math]::Round([double]$s.cpu_pct))%"

                $cUsed = 0.0; $cFree = 0.0; $dFree = 0.0; $eFree = 0.0
                if ($s.drives.PSObject.Properties['C']) { $cUsed = [double]$s.drives.C.used_pct; $cFree = [double]$s.drives.C.free_gb }
                if ($s.drives.PSObject.Properties['D']) { $dFree = [double]$s.drives.D.free_gb }
                if ($s.drives.PSObject.Properties['E']) { $eFree = [double]$s.drives.E.free_gb }
                Set-Arc -PathCtrl $ArcDisk -Percent $cUsed
                $TxtDisk.Text   = "$([Math]::Round($cUsed))%"
                $TxtCFree.Text  = "C:{0:F0}G" -f $cFree
                $TxtDrives.Text = ("C:{0:F1}G | D:{1:F0}G | E:{2:F1}G FREE" -f $cFree, $dFree, $eFree)
                $TxtNetPower.Text = "NET: $($t.net) | PWR: $($s.power)"

                # Health Score
                $score = 100
                if ([double]$s.ram_pct -ge 90) { $score -= 25 } elseif ([double]$s.ram_pct -ge 80) { $score -= 10 }
                if ($cFree -lt 10) { $score -= 20 }
                if (-not $s.fleet.a56.adb) { $score -= 5 }
                if (-not $s.fleet.s22u.adb) { $score -= 5 }
                $score = [Math]::Max(15, $score)
                Set-Arc -PathCtrl $ArcHealth -Percent $score
                $TxtHealth.Text = "$score"
                if ($score -ge 85) {
                    $TxtHealthLabel.Text = 'NOMINAL'
                    $TxtHealthLabel.Foreground = Get-Brush '#34D399'
                    $ArcHealth.Stroke = Get-Brush '#10B981'
                    $TxtDiag.Text = 'ALL SYSTEMS NOMINAL'
                    $TxtDiag.Foreground = Get-Brush '#34D399'
                    $DotCore.Fill = Get-Brush '#00E5FF'
                } else {
                    $TxtHealthLabel.Text = 'WATCH'
                    $TxtHealthLabel.Foreground = Get-Brush '#FBBF24'
                    $ArcHealth.Stroke = Get-Brush '#F59E0B'
                    $TxtDiag.Text = "ATTENTION: RAM $([Math]::Round([double]$s.ram_pct))% | C: ${cFree}G FREE"
                    $TxtDiag.Foreground = Get-Brush '#FBBF24'
                    $DotCore.Fill = Get-Brush '#FBBF24'
                }

                # Fleet Dots
                $a56St = [string]$s.fleet.a56.status
                $s22St = [string]$s.fleet.s22u.status
                $DotA56.Fill = Get-Brush $(if ($a56St -eq 'ADB OK') { '#10B981' } elseif ($a56St -eq 'TCP ONLY') { '#FBBF24' } else { '#64748B' })
                $TxtA56.Text = "A56: $a56St"
                $DotS22.Fill = Get-Brush $(if ($s22St -eq 'ADB OK') { '#10B981' } elseif ($s22St -eq 'TCP ONLY') { '#FBBF24' } else { '#64748B' })
                $TxtS22.Text = "S22U: $s22St"

                # Git & Top Processes
                $gs = $s.git.ShamimStack
                $gr = $s.git.ReMoni
                $TxtGitState.Text = "GIT: Stack($($gs.dirty) dirty) | ReMoni($($gr.dirty) dirty)"
                $topList = @($s.top_procs | Select-Object -First 3)
                $TxtTopProcs.Text = 'TOP RAM: ' + ($topList -join ', ')

                # Heartbeat I/O
                $nowSec = $script:Sw.Elapsed.TotalSeconds
                $dt = $nowSec - $script:PrevSec
                $rMBs = 0.0; $wMBs = 0.0
                if ($dt -gt 0.2 -and $null -ne $script:PrevRead -and $null -ne $script:PrevWrite) {
                    $rMBs = [Math]::Round(([Math]::Max(0.0, ($t.readMB - $script:PrevRead)) / $dt), 2)
                    $wMBs = [Math]::Round(([Math]::Max(0.0, ($t.writeMB - $script:PrevWrite)) / $dt), 2)
                }
                $script:PrevSec   = $nowSec
                $script:PrevRead  = $t.readMB
                $script:PrevWrite = $t.writeMB
                $TxtHeartIo.Text  = ("W:{0} | {1:F2}/{2:F2} MB/s | {3}" -f $t.workers, $rMBs, $wMBs, $s.power)
            }
        } catch {} finally {
            $script:TelPS.Dispose(); $script:TelPS = $null; $script:TelAsync = $null
        }
    }

    # 4. Launch Next Telemetry Sample
    if ($null -eq $script:TelAsync -and $PyBin) {
        $tps = [powershell]::Create()
        $null = $tps.AddScript({
            param($PyExe, $ScriptFile)
            $raw = & $PyExe $ScriptFile --telemetry 2>$null | Out-String
            $snap = if ($raw.Trim().StartsWith('{')) { $raw.Trim() | ConvertFrom-Json } else { $null }
            $procs = @(Get-CimInstance Win32_Process -Filter "Name='node.exe' OR Name='python.exe' OR Name='adb.exe' OR Name='git.exe' OR Name='studio64.exe' OR Name='Code.exe'" -ErrorAction SilentlyContinue)
            $r = 0.0; $w = 0.0
            foreach ($p in $procs) {
                if ($null -ne $p.ReadTransferCount)  { $r += [double]$p.ReadTransferCount }
                if ($null -ne $p.WriteTransferCount) { $w += [double]$p.WriteTransferCount }
            }
            $netOk = [bool](Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' })
            [pscustomobject]@{
                snap    = $snap
                workers = $procs.Count
                readMB  = ($r / 1MB)
                writeMB = ($w / 1MB)
                net     = if ($netOk) { 'ONLINE' } else { 'OFFLINE' }
            }
        }).AddArgument($PyBin).AddArgument($BridgePy)
        $script:TelPS    = $tps
        $script:TelAsync = $tps.BeginInvoke()
    }
})

$window.Add_ContentRendered({
    Reload-AcpStatus
    Append-Chat -Speaker 'JARVIS' -Tag 'chief of staff' -Body "Online and connected to full device telemetry (zero local ports, zero Ollama, Android Studio OpenCode ACP stdio).`r`nClick any Chief of Staff command on the left, pick a quick prompt chip, or ask me anything about your machine, repos, or fleet."
})
$window.Add_Closed({
    $timer.Stop()
    $notifyIcon.Visible = $false
    $notifyIcon.Dispose()
})
$timer.Start()
# === JARVIS_EMBED_AVD_CGUARD ===
try {
    if (Test-Path -LiteralPath 'E:\Tools\Jarvis-AvdHudPanel.ps1') {
        . 'E:\Tools\Jarvis-AvdHudPanel.ps1'
        Mount-JarvisAvdPanel -Window $window
    }
} catch {}
# === END_JARVIS_EMBED_AVD_CGUARD ===
$null = $window.ShowDialog()
