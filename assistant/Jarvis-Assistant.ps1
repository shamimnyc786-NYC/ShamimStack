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

$AppRoot    = $PSScriptRoot
$WorkRoot   = if (Test-Path -LiteralPath 'E:\Workspaces\ShamimStack') { 'E:\Workspaces\ShamimStack' } else { $AppRoot }
$XamlFile   = Join-Path $AppRoot 'Jarvis-Assistant.xaml'
$BridgePy   = Join-Path $AppRoot 'jarvis_acp_stdio.py'
$PyBin      = @(
    (Join-Path $WorkRoot '.venv\Scripts\python.exe'),
    (Join-Path $HOME 'HereticLab\.venv\Scripts\python.exe'),
    (Get-Command python.exe -ErrorAction SilentlyContinue)?.Source
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1

[xml]$xaml = [System.IO.File]::ReadAllText($XamlFile, [System.Text.Encoding]::UTF8)
$reader = New-Object System.Xml.XmlNodeReader $xaml
$window = [Windows.Markup.XamlReader]::Load($reader)

$workArea = [System.Windows.SystemParameters]::WorkArea
$window.Left = [Math]::Max(24.0, $workArea.Right - 584.0)
$window.Top  = [Math]::Max(24.0, $workArea.Top + 28.0)

# Bind Controls
$PanelFull      = $window.FindName('PanelFull')
$PanelOrb       = $window.FindName('PanelOrb')
$OrbOuter       = $window.FindName('OrbOuter')
$TxtOrbStat     = $window.FindName('TxtOrbStat')
$DotCore        = $window.FindName('DotCore')
$TxtHeartPulse  = $window.FindName('TxtHeartPulse')
$TxtHeartIo     = $window.FindName('TxtHeartIo')
$TxtHeartClock  = $window.FindName('TxtHeartClock')
$BtnSyncAcp     = $window.FindName('BtnSyncAcp')
$TxtBadgeAcp    = $window.FindName('TxtBadgeAcp')
$BtnPin         = $window.FindName('BtnPin')
$BtnOrbMode     = $window.FindName('BtnOrbMode')
$BtnTrayHide    = $window.FindName('BtnTrayHide')
$ArcCpu         = $window.FindName('ArcCpu')
$ArcRam         = $window.FindName('ArcRam')
$ArcDisk        = $window.FindName('ArcDisk')
$ArcHealth      = $window.FindName('ArcHealth')
$TxtCpu         = $window.FindName('TxtCpu')
$TxtCpuMhz      = $window.FindName('TxtCpuMhz')
$TxtRam         = $window.FindName('TxtRam')
$TxtDisk        = $window.FindName('TxtDisk')
$TxtHealth      = $window.FindName('TxtHealth')
$TxtHealthLabel = $window.FindName('TxtHealthLabel')
$TxtRamDetail   = $window.FindName('TxtRamDetail')
$TxtDiskDetail  = $window.FindName('TxtDiskDetail')
$TxtClock       = $window.FindName('TxtClock')
$TxtPower       = $window.FindName('TxtPower')
$TxtWifi        = $window.FindName('TxtWifi')
$TxtDiag        = $window.FindName('TxtDiag')
$TxtSamples     = $window.FindName('TxtSamples')
$TxtAcpServer   = $window.FindName('TxtAcpServer')
$TxtAcpState    = $window.FindName('TxtAcpState')
$TxtAcpSource   = $window.FindName('TxtAcpSource')
$DotA56         = $window.FindName('DotA56')
$DotS22         = $window.FindName('DotS22')
$TxtA56         = $window.FindName('TxtA56')
$TxtS22         = $window.FindName('TxtS22')
$TxtPrompt      = $window.FindName('TxtPrompt')
$BtnAsk         = $window.FindName('BtnAsk')
$BtnCopyReply   = $window.FindName('BtnCopyReply')
$TxtJarvisReply = $window.FindName('TxtJarvisReply')
$TxtAudit       = $window.FindName('TxtAudit')

$PlaceholderText = 'Ask Jarvis (Android Studio OpenCode ACP)...'

function Set-Brush([string]$Hex) {
    return (New-Object System.Windows.Media.BrushConverter).ConvertFromString($Hex)
}

function Set-ArcGeometry {
    param($PathCtrl, [double]$Percent, [double]$Radius = 35, [double]$Center = 43)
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

# System Tray Icon
$notifyIcon  = New-Object System.Windows.Forms.NotifyIcon
$contextMenu = New-Object System.Windows.Forms.ContextMenuStrip
$bmp = New-Object System.Drawing.Bitmap 16, 16
$gfx = [System.Drawing.Graphics]::FromImage($bmp)
$gfx.Clear([System.Drawing.Color]::FromArgb(255, 7, 14, 28))
$pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(255, 0, 229, 255)), 2
$gfx.DrawEllipse($pen, 2, 2, 12, 12)
$notifyIcon.Icon = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
$notifyIcon.Text = 'ShamimStack Jarvis (OpenCode ACP)'
$notifyIcon.Visible = $true

$showHudAction = {
    $window.Show()
    $window.WindowState   = 'Normal'
    $PanelOrb.Visibility  = 'Collapsed'
    $PanelFull.Visibility = 'Visible'
    $window.Activate()
}

$itemShow = $contextMenu.Items.Add('Show / Focus HUD')
$itemOrb  = $contextMenu.Items.Add('Floating Orb')
$itemCopy = $contextMenu.Items.Add('Copy Last Reply')
$null     = $contextMenu.Items.Add('-')
$itemExit = $contextMenu.Items.Add('Quit Jarvis')
$notifyIcon.ContextMenuStrip = $contextMenu

$itemShow.Add_Click($showHudAction)
$itemOrb.Add_Click({ $window.Show(); $PanelFull.Visibility = 'Collapsed'; $PanelOrb.Visibility = 'Visible' })
$itemCopy.Add_Click({ try { [System.Windows.Clipboard]::SetText([string]$TxtJarvisReply.Text) } catch {} })
$itemExit.Add_Click({ $notifyIcon.Visible = $false; $notifyIcon.Dispose(); $window.Close() })
$notifyIcon.Add_DoubleClick($showHudAction)

$script:AcpReady   = $false
$script:AskPS      = $null
$script:AskAsync   = $null
$script:TelPS      = $null
$script:TelAsync   = $null
$script:Samples    = 0
$script:HeartIdx   = 0
$heartGlyph        = [char]0x2665
$script:HeartFrames = @(
    "[ $heartGlyph     ]", "[  $heartGlyph    ]", "[   $heartGlyph   ]",
    "[    $heartGlyph  ]", "[     $heartGlyph ]", "[    $heartGlyph  ]",
    "[   $heartGlyph   ]", "[  $heartGlyph    ]"
)
$script:HeartSw    = [Diagnostics.Stopwatch]::StartNew()
$script:PrevTime   = $script:HeartSw.Elapsed.TotalSeconds
$script:PrevReadMB = $null
$script:PrevWriteMB = $null

function Refresh-AcpStatus {
    if (-not $PyBin -or -not (Test-Path -LiteralPath $BridgePy)) {
        $script:AcpReady = $false
        $TxtBadgeAcp.Text = 'ACP: NO PYTHON'
        $TxtBadgeAcp.Foreground = Set-Brush '#F87171'
        $TxtAcpState.Text = 'OFFLINE'
        $TxtAcpState.Foreground = Set-Brush '#F87171'
        return
    }
    try {
        $raw = & $PyBin $BridgePy --status 2>$null | Out-String
        $st  = $raw | ConvertFrom-Json
        $script:AcpReady = [bool]$st.ok
        $TxtAcpServer.Text = "ACP: $($st.entry)"
        $TxtAcpSource.Text = "SOURCE: $($st.source)"
        if ($script:AcpReady) {
            $TxtBadgeAcp.Text = 'ACP: READY'
            $TxtBadgeAcp.Foreground = Set-Brush '#34D399'
            $TxtAcpState.Text = 'STDIO READY'
            $TxtAcpState.Foreground = Set-Brush '#34D399'
            $TxtHealth.Text = '100'
            $TxtHealthLabel.Text = 'ACP READY'
            $TxtHealthLabel.Foreground = Set-Brush '#34D399'
            $ArcHealth.Stroke = Set-Brush '#10B981'
            $DotCore.Fill = Set-Brush '#00E5FF'
            $OrbOuter.Stroke = Set-Brush '#00E5FF'
            Set-ArcGeometry -PathCtrl $ArcHealth -Percent 100
        } else {
            $TxtBadgeAcp.Text = 'ACP: CHECK'
            $TxtBadgeAcp.Foreground = Set-Brush '#FBBF24'
            $TxtAcpState.Text = 'NOT FOUND'
            $TxtAcpState.Foreground = Set-Brush '#FBBF24'
            $TxtHealth.Text = '50'
            $TxtHealthLabel.Text = 'ACP CHECK'
            $TxtHealthLabel.Foreground = Set-Brush '#FBBF24'
            $ArcHealth.Stroke = Set-Brush '#F59E0B'
            Set-ArcGeometry -PathCtrl $ArcHealth -Percent 50
        }
        $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Synced Android Studio ACP: $($st.entry)"
    } catch {
        $script:AcpReady = $false
        $TxtBadgeAcp.Text = 'ACP: ERROR'
        $TxtBadgeAcp.Foreground = Set-Brush '#F87171'
        $TxtAudit.Text = "ACP sync error: $($_.Exception.Message)"
    }
}

function Submit-Prompt {
    $q = $TxtPrompt.Text.Trim()
    if ([string]::IsNullOrWhiteSpace($q) -or $q -eq $PlaceholderText) { return }
    if ($null -ne $script:AskAsync) { return }
    if (-not $PyBin) {
        $TxtJarvisReply.Text = 'Python interpreter not found for stdio ACP bridge.'
        return
    }

    $BtnAsk.IsEnabled = $false
    $TxtJarvisReply.Text = "[$(Get-Date -Format 'HH:mm')] you: $q`r`n`r`n[$(Get-Date -Format 'HH:mm')] jarvis (OpenCode ACP): thinking..."
    $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Sending prompt over Android Studio OpenCode ACP stdio..."

    $ps = [powershell]::Create()
    $null = $ps.AddScript({
        param($PyExe, $BridgeScript, $PromptText, $WorkDir)
        try {
            $out = & $PyExe $BridgeScript --prompt $PromptText --cwd $WorkDir 2>&1 | Out-String
            return ($out.Trim() | ConvertFrom-Json)
        } catch {
            return [pscustomobject]@{ ok = $false; mode = 'error'; reply = $_.Exception.Message }
        }
    }).AddArgument($PyBin).AddArgument($BridgePy).AddArgument($q).AddArgument($WorkRoot)

    $script:AskPS    = $ps
    $script:AskAsync = $ps.BeginInvoke()
}

# Window & Button Events
$window.Add_MouseLeftButtonDown({
    if ($_.OriginalSource -isnot [System.Windows.Controls.TextBox] -and $_.ButtonState -eq 'Pressed') {
        $window.DragMove()
    }
})
$TxtPrompt.Add_GotFocus({ if ($TxtPrompt.Text -eq $PlaceholderText) { $TxtPrompt.Text = '' } })
$TxtPrompt.Add_KeyDown({ if ($_.Key -eq 'Return') { Submit-Prompt } })
$BtnAsk.Add_Click({ Submit-Prompt })
$BtnSyncAcp.Add_Click({ Refresh-AcpStatus })
$BtnTrayHide.Add_Click({ $window.Hide() })
$BtnPin.Add_Click({
    $window.Topmost = -not $window.Topmost
    $BtnPin.Content = if ($window.Topmost) { 'PIN' } else { 'FREE' }
})
$BtnOrbMode.Add_Click({ $PanelFull.Visibility = 'Collapsed'; $PanelOrb.Visibility = 'Visible' })
$PanelOrb.Add_MouseLeftButtonUp({ $PanelOrb.Visibility = 'Collapsed'; $PanelFull.Visibility = 'Visible' })
$BtnCopyReply.Add_Click({
    try {
        if (-not [string]::IsNullOrWhiteSpace($TxtJarvisReply.Text)) {
            [System.Windows.Clipboard]::SetText([string]$TxtJarvisReply.Text)
            $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Copied reply to clipboard."
        }
    } catch {}
})

# Live Heartbeat + Non-Blocking Telemetry Loop (0 local ports)
$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromSeconds(2)
$timer.Add_Tick({
    $frame = $script:HeartFrames[$script:HeartIdx % $script:HeartFrames.Count]
    $script:HeartIdx++
    $TxtHeartPulse.Text = "HEARTBEAT $frame  LIVE"
    $TxtHeartClock.Text = Get-Date -Format 'HH:mm:ss'

    # Collect completed Ask response
    if ($null -ne $script:AskAsync -and $script:AskAsync.IsCompleted) {
        try {
            $res = $script:AskPS.EndInvoke($script:AskAsync) | Select-Object -Last 1
            $ts  = Get-Date -Format 'HH:mm'
            $TxtJarvisReply.Text = "[$ts] jarvis ($($res.mode)):`r`n$($res.reply)"
            $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Reply received via $($res.mode) ($([string]$res.reply).Length chars)."
        } catch {
            $TxtJarvisReply.Text = "ACP Error: $($_.Exception.Message)"
        } finally {
            $script:AskPS.Dispose(); $script:AskPS = $null; $script:AskAsync = $null
            $BtnAsk.IsEnabled = $true
        }
    }

    # Collect completed background telemetry
    if ($null -ne $script:TelAsync -and $script:TelAsync.IsCompleted) {
        try {
            $t = $script:TelPS.EndInvoke($script:TelAsync) | Select-Object -Last 1
            if ($t) {
                $script:Samples++
                Set-ArcGeometry -PathCtrl $ArcCpu  -Percent $t.CpuPct
                Set-ArcGeometry -PathCtrl $ArcRam  -Percent $t.RamPct
                Set-ArcGeometry -PathCtrl $ArcDisk -Percent $t.DiskPct

                $TxtCpu.Text        = "$([Math]::Round($t.CpuPct))%"
                $TxtCpuMhz.Text     = "{0:F1}G" -f $t.CpuGhz
                $TxtRam.Text        = "$([Math]::Round($t.RamPct))%"
                $TxtDisk.Text       = "$([Math]::Round($t.DiskPct))%"
                $TxtRamDetail.Text  = "RAM: {0:F1} / {1:F1} GB" -f $t.RamUsedGb, $t.RamTotalGb
                $TxtDiskDetail.Text = "C: {0:F1}G FREE | E: {1:F1}G FREE" -f $t.CFreeGb, $t.EFreeGb
                $TxtClock.Text      = "CLOCK: {0:F2} GHz" -f $t.CpuGhz
                $TxtPower.Text      = $t.PowerText
                $TxtWifi.Text       = $t.WifiText
                $TxtSamples.Text    = "$($script:Samples) SMP"
                $TxtOrbStat.Text    = "$([Math]::Round($t.CpuPct))%"

                # I/O rate
                $nowT = $script:HeartSw.Elapsed.TotalSeconds
                $dt   = $nowT - $script:PrevTime
                $rRate = 0.0; $wRate = 0.0
                if ($dt -gt 0.2 -and $null -ne $script:PrevReadMB -and $null -ne $script:PrevWriteMB) {
                    $rRate = [Math]::Round(([Math]::Max(0.0, ($t.ReadMB - $script:PrevReadMB)) / $dt), 2)
                    $wRate = [Math]::Round(([Math]::Max(0.0, ($t.WriteMB - $script:PrevWriteMB)) / $dt), 2)
                }
                $script:PrevTime    = $nowT
                $script:PrevReadMB  = $t.ReadMB
                $script:PrevWriteMB = $t.WriteMB
                $TxtHeartIo.Text    = ("W:{0} | {1:F2}/{2:F2} MB/s" -f $t.Workers, $rRate, $wRate)

                if ($t.RamPct -ge 88) {
                    $TxtDiag.Text = "HIGH RAM PRESSURE ($([Math]::Round($t.RamPct))%)"
                    $TxtDiag.Foreground = Set-Brush '#FBBF24'
                } else {
                    $TxtDiag.Text = 'ALL SYSTEMS NOMINAL'
                    $TxtDiag.Foreground = Set-Brush '#34D399'
                }

                $DotA56.Fill = Set-Brush $(if ($t.A56Up) { '#10B981' } else { '#64748B' })
                $TxtA56.Text = if ($t.A56Up) { 'A56: ADB OK' } else { 'A56: IDLE' }
                $DotS22.Fill = Set-Brush $(if ($t.S22Up) { '#10B981' } else { '#64748B' })
                $TxtS22.Text = if ($t.S22Up) { 'S22U: ADB OK' } else { 'S22U: IDLE' }
            }
        } catch {} finally {
            $script:TelPS.Dispose(); $script:TelPS = $null; $script:TelAsync = $null
        }
    }

    # Kick off next background telemetry sample if idle
    if ($null -eq $script:TelAsync) {
        $tps = [powershell]::Create()
        $null = $tps.AddScript({
            $cpu = Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
            $os  = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
            $bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
            $cDrv = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'" -ErrorAction SilentlyContinue
            $eDrv = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='E:'" -ErrorAction SilentlyContinue

            $cpuPct = if ($cpu -and $null -ne $cpu.LoadPercentage) { [double]$cpu.LoadPercentage } else { 0.0 }
            $cpuGhz = if ($cpu -and $cpu.CurrentClockSpeed) { [double]$cpu.CurrentClockSpeed / 1000.0 } else { 0.0 }
            $ramTot = if ($os) { [double]$os.TotalVisibleMemorySize / 1MB } else { 0.0 }
            $ramFree = if ($os) { [double]$os.FreePhysicalMemory / 1MB } else { 0.0 }
            $ramUsed = [Math]::Max(0.0, $ramTot - $ramFree)
            $ramPct = if ($ramTot -gt 0) { ($ramUsed / $ramTot) * 100.0 } else { 0.0 }

            $cPct = if ($cDrv -and $cDrv.Size -gt 0) { (($cDrv.Size - $cDrv.FreeSpace) / $cDrv.Size) * 100.0 } else { 0.0 }
            $cFree = if ($cDrv) { [double]$cDrv.FreeSpace / 1GB } else { 0.0 }
            $eFree = if ($eDrv) { [double]$eDrv.FreeSpace / 1GB } else { 0.0 }

            $pwr = if ($bat) {
                $src = if ($bat.BatteryStatus -eq 2) { 'AC' } else { 'BAT' }
                "$src $($bat.EstimatedChargeRemaining)%"
            } else { 'AC 100%' }

            $wifiOk = [bool](Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' })
            $wifiTxt = if ($wifiOk) { 'NET: OK' } else { 'NET: OFFLINE' }

            $procs = @(Get-CimInstance Win32_Process -Filter "Name='node.exe' OR Name='python.exe' OR Name='adb.exe' OR Name='git.exe' OR Name='studio64.exe'" -ErrorAction SilentlyContinue)
            $rSum = 0.0; $wSum = 0.0
            foreach ($p in $procs) {
                if ($null -ne $p.ReadTransferCount)  { $rSum += [double]$p.ReadTransferCount }
                if ($null -ne $p.WriteTransferCount) { $wSum += [double]$p.WriteTransferCount }
            }

            $a56 = $false; $s22 = $false
            if (Get-Command adb -ErrorAction SilentlyContinue) {
                $adbOut = (& adb devices 2>$null | Out-String)
                $a56 = $adbOut -match '100\.80\.120\.118:5555\s+device'
                $s22 = $adbOut -match '100\.83\.234\.40:5555\s+device'
            }

            [pscustomobject]@{
                CpuPct = $cpuPct; CpuGhz = $cpuGhz
                RamPct = $ramPct; RamUsedGb = $ramUsed; RamTotalGb = $ramTot
                DiskPct = $cPct; CFreeGb = $cFree; EFreeGb = $eFree
                PowerText = $pwr; WifiText = $wifiTxt
                Workers = $procs.Count; ReadMB = ($rSum / 1MB); WriteMB = ($wSum / 1MB)
                A56Up = $a56; S22Up = $s22
            }
        })
        $script:TelPS    = $tps
        $script:TelAsync = $tps.BeginInvoke()
    }
})

$window.Add_ContentRendered({ Refresh-AcpStatus })
$window.Add_Closed({
    $timer.Stop()
    $notifyIcon.Visible = $false
    $notifyIcon.Dispose()
})
$timer.Start()
$null = $window.ShowDialog()
