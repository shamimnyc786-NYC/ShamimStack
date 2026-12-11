Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$pwshBin = if ((Get-Process -Id $PID).Path -and (Get-Process -Id $PID).Path -notmatch 'WindowsApps' -and (Test-Path -LiteralPath (Get-Process -Id $PID).Path)) {
    (Get-Process -Id $PID).Path
} elseif (Test-Path -LiteralPath "$env:ProgramFiles\PowerShell\7\pwsh.exe") {
    "$env:ProgramFiles\PowerShell\7\pwsh.exe"
} elseif (Test-Path -LiteralPath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe") {
    "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
} else {
    'powershell.exe'
}

$isSta   = [System.Threading.Thread]::CurrentThread.GetApartmentState() -eq [System.Threading.ApartmentState]::STA
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

if (-not $isSta -or -not $isAdmin) {
    Start-Process -FilePath $pwshBin -Verb RunAs -ArgumentList "-STA -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    return
}

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

$StackDir     = Join-Path $env:USERPROFILE 'ShamimStack'
$XamlPath     = Join-Path $StackDir 'ShamimStack-HUD.xaml'
$CrashLogPath = Join-Path $StackDir 'orb-hud-crash.log'
$Utf8NoBom    = [System.Text.UTF8Encoding]::new($false)
$ApiBase      = 'http://127.0.0.1:8771'

if (-not (Test-Path -LiteralPath $StackDir)) {
    New-Item -ItemType Directory -Path $StackDir -Force | Out-Null
}

try {
    if (-not (Test-Path -LiteralPath $XamlPath)) {
        throw "Missing XAML layout file: $XamlPath"
    }
    [xml]$xaml = [System.IO.File]::ReadAllText($XamlPath, [System.Text.Encoding]::UTF8)
    $reader = New-Object System.Xml.XmlNodeReader $xaml
    $window = [Windows.Markup.XamlReader]::Load($reader)

    $workArea = [System.Windows.SystemParameters]::WorkArea
    $window.Left = $workArea.Right - 416
    $window.Top  = $workArea.Top + 20

    $PanelFull        = $window.FindName('PanelFull')
    $PanelOrb         = $window.FindName('PanelOrb')
    $OrbOuter         = $window.FindName('OrbOuter')
    $OrbGlow          = $window.FindName('OrbGlow')
    $TxtOrbStat       = $window.FindName('TxtOrbStat')
    $DotCore          = $window.FindName('DotCore')
    $TxtHeartPulse    = $window.FindName('TxtHeartPulse')
    $TxtHeartIo       = $window.FindName('TxtHeartIo')
    $TxtHeartClock    = $window.FindName('TxtHeartClock')
    $BtnHealToggle    = $window.FindName('BtnHealToggle')
    $BtnPin           = $window.FindName('BtnPin')
    $BtnOrbMode       = $window.FindName('BtnOrbMode')
    $BtnClose         = $window.FindName('BtnClose')
    $ArcCpu           = $window.FindName('ArcCpu')
    $ArcGpu           = $window.FindName('ArcGpu')
    $ArcRam           = $window.FindName('ArcRam')
    $ArcMl            = $window.FindName('ArcMl')
    $TxtCpu           = $window.FindName('TxtCpu')
    $TxtGpu           = $window.FindName('TxtGpu')
    $TxtRam           = $window.FindName('TxtRam')
    $TxtMl            = $window.FindName('TxtMl')
    $TxtMlLabel       = $window.FindName('TxtMlLabel')
    $TxtVram          = $window.FindName('TxtVram')
    $TxtWsl           = $window.FindName('TxtWsl')
    $TxtPower         = $window.FindName('TxtPower')
    $TxtWifi          = $window.FindName('TxtWifi')
    $TxtOllamaModel   = $window.FindName('TxtOllamaModel')
    $TxtOllamaGpu     = $window.FindName('TxtOllamaGpu')
    $TxtPort1339      = $window.FindName('TxtPort1339')
    $TxtGate3001      = $window.FindName('TxtGate3001')
    $DotA56           = $window.FindName('DotA56')
    $DotS22           = $window.FindName('DotS22')
    $TxtA56           = $window.FindName('TxtA56')
    $TxtS22           = $window.FindName('TxtS22')
    $PanelApproval    = $window.FindName('PanelApproval')
    $TxtApprovalTitle = $window.FindName('TxtApprovalTitle')
    $TxtApprovalDesc  = $window.FindName('TxtApprovalDesc')
    $BtnApprove       = $window.FindName('BtnApprove')
    $BtnDismiss       = $window.FindName('BtnDismiss')
    $TxtPrompt        = $window.FindName('TxtPrompt')
    $BtnAsk           = $window.FindName('BtnAsk')
    $TxtJarvisReply   = $window.FindName('TxtJarvisReply')
    $TxtAudit         = $window.FindName('TxtAudit')

    $script:CurrentApprovalId = $null
    $script:AskPS = $null
    $script:AskAsync = $null
    $script:HeartFrames = @('[ â™¥     ]', '[  â™¥    ]', '[   â™¥   ]', '[    â™¥  ]', '[     â™¥ ]', '[    â™¥  ]', '[   â™¥   ]', '[  â™¥    ]')
    $script:HeartIdx = 0
    $script:HeartSw = [Diagnostics.Stopwatch]::StartNew()
    $script:PrevTime = $script:HeartSw.Elapsed.TotalSeconds
    $script:PrevReadMB = $null
    $script:PrevWriteMB = $null

    function Set-ArcGeometry {
        param($PathCtrl, [double]$Percent, [double]$Radius = 28, [double]$Center = 34)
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

    function Set-Brush([string]$ColorHex) {
        return (New-Object System.Windows.Media.BrushConverter).ConvertFromString($ColorHex)
    }

    function Update-HeartbeatStrip {
        $frame = $script:HeartFrames[$script:HeartIdx % $script:HeartFrames.Count]
        $script:HeartIdx++
        $TxtHeartPulse.Text = "HEARTBEAT $frame  LIVE"
        $TxtHeartClock.Text = Get-Date -Format 'HH:mm:ss'

        try {
            $filter = "Name LIKE '%docker%' OR Name='ollama.exe' OR Name='adb.exe' OR Name='git.exe' OR Name='python.exe' OR Name='rclone.exe' OR Name='node.exe' OR Name='llama-server.exe'"
            $procs = @(Get-CimInstance -ClassName Win32_Process -Filter $filter -ErrorAction SilentlyContinue)
            $rSum = 0.0; $wSum = 0.0
            foreach ($pr in $procs) {
                if ($null -ne $pr.ReadTransferCount)  { $rSum += [double]$pr.ReadTransferCount }
                if ($null -ne $pr.WriteTransferCount) { $wSum += [double]$pr.WriteTransferCount }
            }
            $totR = [Math]::Round(($rSum / 1MB), 1)
            $totW = [Math]::Round(($wSum / 1MB), 1)
            $nowT = $script:HeartSw.Elapsed.TotalSeconds
            $dt   = $nowT - $script:PrevTime
            $rRate = 0.0; $wRate = 0.0
            if ($dt -gt 0.2 -and $null -ne $script:PrevReadMB -and $null -ne $script:PrevWriteMB) {
                $rRate = [Math]::Round(([Math]::Max(0.0, ($totR - $script:PrevReadMB)) / $dt), 2)
                $wRate = [Math]::Round(([Math]::Max(0.0, ($totW - $script:PrevWriteMB)) / $dt), 2)
            }
            $script:PrevTime = $nowT
            $script:PrevReadMB = $totR
            $script:PrevWriteMB = $totW
            $TxtHeartIo.Text = ("W:{0} | {1:F2}/{2:F2} MB/s" -f $procs.Count, $rRate, $wRate)
        } catch {}
    }

    $window.Add_MouseLeftButtonDown({
        if ($_.OriginalSource -isnot [System.Windows.Controls.TextBox] -and $_.ButtonState -eq 'Pressed') {
            $window.DragMove()
        }
    })

    $TxtPrompt.Add_GotFocus({
        if ($TxtPrompt.Text -eq 'Ask Jarvis (local Ollama)...') { $TxtPrompt.Text = '' }
    })

    $BtnClose.Add_Click({ $window.Close() })

    $BtnPin.Add_Click({
        $window.Topmost = -not $window.Topmost
        $BtnPin.Content = if ($window.Topmost) { 'PIN' } else { 'FREE' }
        $BtnPin.Background = Set-Brush $(if ($window.Topmost) { '#1E3A8A' } else { '#334155' })
    })

    $BtnOrbMode.Add_Click({
        $PanelFull.Visibility = 'Collapsed'
        $PanelOrb.Visibility  = 'Visible'
    })

    $PanelOrb.Add_MouseLeftButtonUp({
        if ($_.ClickCount -ge 1) {
            $PanelOrb.Visibility  = 'Collapsed'
            $PanelFull.Visibility = 'Visible'
        }
    })

    $BtnHealToggle.Add_Click({
        try {
            $r = Invoke-RestMethod -Uri "$ApiBase/toggle-heal" -Method Post -TimeoutSec 2
            $BtnHealToggle.Content = if ($r.auto_heal_enabled) { 'HEAL: ON' } else { 'HEAL: OFF' }
            $BtnHealToggle.Foreground = Set-Brush $(if ($r.auto_heal_enabled) { '#34D399' } else { '#F87171' })
        } catch {}
    })

    $BtnApprove.Add_Click({
        if (-not $script:CurrentApprovalId) { return }
        try {
            $body = @{ id = $script:CurrentApprovalId } | ConvertTo-Json
            $r = Invoke-RestMethod -Uri "$ApiBase/approve" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 12
            $TxtJarvisReply.Text = $r.msg
            $PanelApproval.Visibility = 'Collapsed'
        } catch { $TxtJarvisReply.Text = "Approval error: $($_.Exception.Message)" }
    })

    $BtnDismiss.Add_Click({
        if (-not $script:CurrentApprovalId) { return }
        try {
            $body = @{ id = $script:CurrentApprovalId } | ConvertTo-Json
            Invoke-RestMethod -Uri "$ApiBase/dismiss" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 2 | Out-Null
            $PanelApproval.Visibility = 'Collapsed'
        } catch {}
    })

    $BtnAsk.Add_Click({
        $q = $TxtPrompt.Text.Trim()
        if ([string]::IsNullOrWhiteSpace($q) -or $q -eq 'Ask Jarvis (local Ollama)...') { return }
        if ($null -ne $script:AskAsync) { return }
        $TxtJarvisReply.Text = 'Jarvis thinking locally...'
        $BtnAsk.IsEnabled = $false

        $ps = [powershell]::Create()
        $null = $ps.AddScript({
            param($Url, $Prompt)
            try {
                $body = @{ prompt = $Prompt } | ConvertTo-Json
                $res = Invoke-RestMethod -Uri "$Url/ask" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 35
                return $res.reply
            } catch { return "Error: $($_.Exception.Message)" }
        }).AddArgument($ApiBase).AddArgument($q)
        $script:AskPS    = $ps
        $script:AskAsync = $ps.BeginInvoke()
    })

    $timer = New-Object System.Windows.Threading.DispatcherTimer
    $timer.Interval = [TimeSpan]::FromSeconds(2)
    $timer.Add_Tick({
        Update-HeartbeatStrip

        if ($null -ne $script:AskAsync -and $script:AskAsync.IsCompleted) {
            try { $TxtJarvisReply.Text = ($script:AskPS.EndInvoke($script:AskAsync) | Select-Object -Last 1) }
            catch { $TxtJarvisReply.Text = "Jarvis error: $($_.Exception.Message)" }
            finally {
                $script:AskPS.Dispose(); $script:AskPS = $null; $script:AskAsync = $null
                $BtnAsk.IsEnabled = $true
            }
        }

        try {
            $s = Invoke-RestMethod -Uri "$ApiBase/state" -Method Get -TimeoutSec 1

            Set-ArcGeometry -PathCtrl $ArcCpu -Percent $s.cpu_pct
            Set-ArcGeometry -PathCtrl $ArcGpu -Percent $s.gpu_pct
            Set-ArcGeometry -PathCtrl $ArcRam -Percent $s.ram_pct
            Set-ArcGeometry -PathCtrl $ArcMl  -Percent $s.ml.health

            $TxtCpu.Text = "$([Math]::Round($s.cpu_pct))%"
            $TxtGpu.Text = "$([Math]::Round($s.gpu_pct))%"
            $TxtRam.Text = "$([Math]::Round($s.ram_pct))%"
            $TxtMl.Text  = "$([Math]::Round($s.ml.health))"
            $TxtOrbStat.Text = "$([Math]::Round($s.ml.health))%"

            $mlColor = switch ($s.ml.status) {
                'NOMINAL'     { '#10B981' }
                'CALIBRATING' { '#00F0FF' }
                'WATCH'       { '#F59E0B' }
                default       { '#EF4444' }
            }
            $ArcMl.Stroke = Set-Brush $mlColor
            $TxtMlLabel.Text = "ML $($s.ml.status)"
            $TxtMlLabel.Foreground = Set-Brush $mlColor
            $DotCore.Fill = Set-Brush $mlColor
            $OrbOuter.Stroke = Set-Brush $mlColor
            $OrbGlow.Color = [System.Windows.Media.ColorConverter]::ConvertFromString($mlColor)

            $TxtVram.Text  = "VRAM: $($s.vram_ded_gb)D / $($s.vram_shr_gb)S GB"
            $TxtWsl.Text   = "RAM: $($s.ram_used_gb)/$($s.ram_total_gb)G | WSL: $($s.vmmem_gb)G"
            $TxtPower.Text = "$(if ($s.ac_plugged) { 'AC' } else { 'BAT' }) $($s.battery_pct)%"
            $TxtPower.Foreground = Set-Brush $(if ($s.ac_plugged) { '#34D399' } else { '#FBBF24' })
            $TxtWifi.Text  = if ($s.wifi_apipa) { 'WI-FI: APIPA DROP' } else { 'WI-FI: OK' }
            $TxtWifi.Foreground = Set-Brush $(if ($s.wifi_apipa) { '#F87171' } else { '#38BDF8' })

            $p3001Lbl  = if ($s.freellmapi_3001) { 'UP' } else { 'DOWN' }
            $p31415Lbl = if ($s.port_31415_closed) { 'CLOSED' } else { 'OPEN!' }
            $TxtGate3001.Text = ":3001: $p3001Lbl | :31415: $p31415Lbl"
            $TxtPort1339.Text = "1339: $($s.port_1339_owner)"

            if ($s.ollama.online) {
                $TxtOllamaModel.Text = "OLLAMA: $($s.ollama.model)"
                if ($s.ollama.model -eq 'Idle') {
                    $TxtOllamaGpu.Text = 'VULKAN READY'
                    $TxtOllamaGpu.Foreground = Set-Brush '#34D399'
                } elseif ($s.ollama.cpu_fallback) {
                    $TxtOllamaGpu.Text = '0% GPU (CPU!)'
                    $TxtOllamaGpu.Foreground = Set-Brush '#F87171'
                } else {
                    $TxtOllamaGpu.Text = "$($s.ollama.gpu_pct)% GPU ($($s.ollama.vram_gb)G)"
                    $TxtOllamaGpu.Foreground = Set-Brush '#34D399'
                }
            } else {
                $TxtOllamaModel.Text = 'OLLAMA: Stopped'
                $TxtOllamaGpu.Text   = 'OFFLINE'
                $TxtOllamaGpu.Foreground = Set-Brush '#94A3B8'
            }

            $a56 = $s.fleet.a56
            $DotA56.Fill = Set-Brush $(if ($a56.adb) { '#10B981' } elseif ($a56.tcp) { '#F59E0B' } else { '#EF4444' })
            $TxtA56.Text = "A56: $(if ($a56.adb) { 'ADB OK' } elseif ($a56.tcp) { 'TCP ONLY' } else { 'OFFLINE' })"

            $s22 = $s.fleet.s22u
            $DotS22.Fill = Set-Brush $(if ($s22.adb) { '#10B981' } elseif ($s22.tcp) { '#F59E0B' } else { '#EF4444' })
            $TxtS22.Text = "S22U: $(if ($s22.adb) { 'ADB OK' } elseif ($s22.tcp) { 'TCP ONLY' } else { 'OFFLINE' })"

            $BtnHealToggle.Content = if ($s.auto_heal_enabled) { 'HEAL: ON' } else { 'HEAL: OFF' }
            $TxtAudit.Text = $s.last_audit

            if ($s.pending_approvals -and @($s.pending_approvals).Count -gt 0) {
                $ap = @($s.pending_approvals)[0]
                $script:CurrentApprovalId = $ap.id
                $TxtApprovalTitle.Text = "TIER-1 APPROVAL: $($ap.title)"
                $TxtApprovalDesc.Text  = $ap.action
                $PanelApproval.Visibility = 'Visible'
            } else {
                $script:CurrentApprovalId = $null
                $PanelApproval.Visibility = 'Collapsed'
            }
        } catch {
            $TxtAudit.Text = "Waiting for hud_engine.py on 127.0.0.1:8771..."
        }
    })
    $timer.Start()
    $window.Add_Closed({ $timer.Stop() })

    $null = $window.ShowDialog()
} catch {
    $errText = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] FATAL ORB HUD ERROR: $($_.Exception.Message)`r`n$($_.ScriptStackTrace)`r`n"
    try { [System.IO.File]::AppendAllText($CrashLogPath, $errText, $Utf8NoBom) } catch {}
    try {
        [System.Windows.MessageBox]::Show(
            "ShamimStack Jarvis ML/Orb HUD failed to start:`n`n$($_.Exception.Message)`n`nSaved to: $CrashLogPath",
            'ShamimStack Jarvis HUD â€” Startup Error',
            [System.Windows.MessageBoxButton]::OK,
            [System.Windows.MessageBoxImage]::Error
        ) | Out-Null
    } catch {}
    throw
}