Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms, System.Drawing

$StackDir     = $PSScriptRoot
$ToolsDir     = Join-Path $env:USERPROFILE 'Tools'
$StateDir     = $env:SHAMIMSTACK_DATA_DIR ?? (Join-Path $env:USERPROFILE '.shamimstack')
[IO.Directory]::CreateDirectory($StateDir) | Out-Null
$CrashLog     = Join-Path $StateDir 'gate4-hud-crash.log'
$XamlPath     = Join-Path $StackDir 'ShamimStack-HUD.xaml'
$ChkPs1       = Join-Path $ToolsDir 'ShamimStack-MasterChecklist.ps1'
$ProvidersToml = Join-Path $StackDir 'config\providers.toml'
function Get-ProviderModelId([string]$Tier) {
    $text = [IO.File]::ReadAllText($ProvidersToml)
    $m = [regex]::Match($text, '(?ms)^\[providers\.' + [regex]::Escape($Tier) + '\][^\[]*?^model\s*=\s*"([^"]+)"')
    if ($m.Success) { $m.Groups[1].Value } else { $null }
}
$FreeLlmModel = try { Get-ProviderModelId 'freellmapi.tiers.auto' } catch { $null }
$FreeLlmLabel = if ($FreeLlmModel) { ":3001 ($FreeLlmModel)" } else { ':3001' }
$ApiBase      = 'http://127.0.0.1:8771'
$script:ApprovalBody = '{}'
function Get-JarvisControlHeaders {
    if ([string]::IsNullOrWhiteSpace($env:SHAMIMSTACK_API_TOKEN)) {
        Append-Log 'HEAL' 'Missing shared control token. Start using Start-JarvisAgent.vbs.'
        throw 'Missing control token'
    }
    return @{Authorization = "Bearer $($env:SHAMIMSTACK_API_TOKEN.Trim())"}
}

$pwshBin = if (Test-Path -LiteralPath 'C:\Program Files\PowerShell\7\pwsh.exe') {
    'C:\Program Files\PowerShell\7\pwsh.exe'
} else { (Get-Command pwsh.exe -ErrorAction Stop).Source }

try {
    $xmlDoc = New-Object System.Xml.XmlDocument
    $xmlDoc.Load($XamlPath)
    $win = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader($xmlDoc)))

    $ctrl = @{}
    foreach ($n in @(
        'PanelFull','PanelOrb','BtnChecklist','BtnPin','BtnOrbMode','BtnTray','BtnClose',
        'TxtHeartPulse','TxtHeartClock','TxtHeartIo','TxtCpu','BarCpu','TxtGpu','BarGpu',
        'TxtRam','BarRam','TxtMlLabel','TxtMl','BarMl','TxtBackend','TxtPower',
        'DotA56','DotS22','TxtGate3001','TxtAudioStatus','TxtHyperV','BtnSyncWires','BtnHealToggle',
        'PanelApproval','BtnApprove','BtnDismiss','TxtApprovalTitle','TxtApprovalDesc',
        'BtnCopy','TxtJarvisReply','TxtPrompt','BtnAsk','TxtOrbStat'
    )) { $ctrl[$n] = $win.FindName($n) }

    $wa = [System.Windows.SystemParameters]::WorkArea
    $win.Left = [math]::Max(20, $wa.Right - $win.Width - 18)
    $win.Top  = 24
    $win.Add_MouseLeftButtonDown({ param($s, $e); if ($e.ButtonState -eq [System.Windows.Input.MouseButtonState]::Pressed) { $win.DragMove() } })

    $script:IsOrb = $false
    $script:PendingAskJobId = $null
    $script:AskPollFailureLogged = $false
    function Set-OrbMode([bool]$enable) {
        $script:IsOrb = $enable
        if ($enable) {
            $ctrl['PanelFull'].Visibility = 'Collapsed'; $ctrl['PanelOrb'].Visibility = 'Visible'
            $win.Width = 96; $win.Height = 96
        } else {
            $ctrl['PanelOrb'].Visibility = 'Collapsed'; $ctrl['PanelFull'].Visibility = 'Visible'
            $win.Width = 540; $win.Height = 640; $win.Show(); $win.Activate()
        }
    }

    $ctrl['PanelOrb'].Add_MouseLeftButtonUp({ param($s, $e); if ($e.ClickCount -ge 2) { Set-OrbMode $false } })
    $ctrl['BtnOrbMode'].Add_Click({ Set-OrbMode $true })
    $ctrl['BtnTray'].Add_Click({ $win.Hide() })
    $ctrl['BtnPin'].Add_Click({ $win.Topmost = -not $win.Topmost; $ctrl['BtnPin'].Content = if ($win.Topmost) { 'PIN' } else { 'FREE' } })
    $ctrl['BtnChecklist'].Add_Click({
        if (Test-Path -LiteralPath $ChkPs1) {
            Start-Process -FilePath $pwshBin -WorkingDirectory $ToolsDir -ArgumentList "-STA -NoProfile -ExecutionPolicy Bypass -File `"$ChkPs1`""
        }
    })

    function Append-Log([string]$role, [string]$msg) {
        $entry = "[$(Get-Date -Format 'HH:mm:ss')] ${role}: $msg"
        if ([string]::IsNullOrWhiteSpace($ctrl['TxtJarvisReply'].Text)) { $ctrl['TxtJarvisReply'].Text = $entry }
        else { $ctrl['TxtJarvisReply'].AppendText("`r`n`r`n$entry") }
        $ctrl['TxtJarvisReply'].ScrollToEnd()
    }

    $ctrl['BtnCopy'].Add_Click({ if (-not [string]::IsNullOrEmpty($ctrl['TxtJarvisReply'].Text)) { [System.Windows.Clipboard]::SetText($ctrl['TxtJarvisReply'].Text) } })
    $ctrl['BtnSyncWires'].Add_Click({
        try { $r = Invoke-RestMethod -Uri "$ApiBase/sync-wires" -Method Post -Headers (Get-JarvisControlHeaders) -TimeoutSec 15; Append-Log 'SYNC' $r.summary }
        catch { Append-Log 'ERR' $_.Exception.Message }
    })
    $ctrl['BtnHealToggle'].Add_Click({
        try { $r = Invoke-RestMethod -Uri "$ApiBase/toggle-heal" -Method Post -Headers (Get-JarvisControlHeaders) -TimeoutSec 3; $ctrl['BtnHealToggle'].Content = if ($r.auto_heal) { 'HEAL: ON' } else { 'HEAL: OFF' } } catch {}
    })
    $ctrl['BtnApprove'].Add_Click({
        try { $r = Invoke-RestMethod -Uri "$ApiBase/approve" -Method Post -Headers (Get-JarvisControlHeaders) -Body $script:ApprovalBody -ContentType 'application/json' -TimeoutSec 8; Append-Log 'HEAL' $r.result; $ctrl['PanelApproval'].Visibility = 'Collapsed' } catch {}
    })
    $ctrl['BtnDismiss'].Add_Click({
        try { $null = Invoke-RestMethod -Uri "$ApiBase/dismiss" -Method Post -Headers (Get-JarvisControlHeaders) -Body $script:ApprovalBody -ContentType 'application/json' -TimeoutSec 3 } catch {}
        $ctrl['PanelApproval'].Visibility = 'Collapsed'
    })
    function Send-Prompt {
        $p = $ctrl['TxtPrompt'].Text.Trim()
        if (-not $p) { return }
        if ($script:PendingAskJobId) { Append-Log 'JARVIS' 'A request is already queued; wait for its reply.'; return }
        $ctrl['TxtPrompt'].Text = ''
        try {
            $body = (@{ prompt = $p } | ConvertTo-Json -Compress)
            $r = Invoke-RestMethod -Uri "$ApiBase/ask" -Method Post -Headers (Get-JarvisControlHeaders) -ContentType 'application/json; charset=utf-8' -Body $body -TimeoutSec 95
            if (-not $r.ok -or -not $r.job_id) { throw 'Engine did not accept the request.' }
            $script:PendingAskJobId = [string]$r.job_id
            Append-Log 'USER' $p
            $ctrl['BtnAsk'].IsEnabled = $false; $ctrl['BtnAsk'].Content = 'QUEUED'
        } catch {
            Append-Log 'ERR' $_.Exception.Message
            $ctrl['BtnAsk'].IsEnabled = $true; $ctrl['BtnAsk'].Content = 'ASK'
        }
    }
    $ctrl['BtnAsk'].Add_Click({ Send-Prompt })
    $ctrl['TxtPrompt'].Add_KeyDown({ param($s, $e); if ($e.Key -eq [System.Windows.Input.Key]::Return) { Send-Prompt } })

    $tray = New-Object System.Windows.Forms.NotifyIcon
    $tray.Icon = [System.Drawing.SystemIcons]::Shield
    $tray.Text = 'ShamimStack Jarvis Agent'
    $tray.Visible = $true
    $menu = New-Object System.Windows.Forms.ContextMenuStrip
    $miShow = $menu.Items.Add('Show / Focus HUD')
    $miOrb  = $menu.Items.Add('Toggle Orb Mode')
    $miChk  = $menu.Items.Add('Open Master Checklist GUI')
    $miSync = $menu.Items.Add('Sync All Wires')
    $miExit = $menu.Items.Add('Exit Jarvis HUD')
    $miShow.Add_Click({ Set-OrbMode $false; $win.Show(); $win.Activate() })
    $miOrb.Add_Click({ Set-OrbMode (-not $script:IsOrb); $win.Show() })
    $miChk.Add_Click({ if (Test-Path -LiteralPath $ChkPs1) { Start-Process -FilePath $pwshBin -WorkingDirectory $ToolsDir -ArgumentList "-STA -NoProfile -ExecutionPolicy Bypass -File `"$ChkPs1`"" } })
    $miSync.Add_Click({ try { $r = Invoke-RestMethod -Uri "$ApiBase/sync-wires" -Method Post -Headers (Get-JarvisControlHeaders) -TimeoutSec 15; Append-Log 'SYNC' $r.summary } catch {} })
    $miExit.Add_Click({ $tray.Visible = $false; $tray.Dispose(); $win.Close() })
    $tray.ContextMenuStrip = $menu
    $tray.Add_DoubleClick({ Set-OrbMode $false; $win.Show(); $win.Activate() })
    $ctrl['BtnClose'].Add_Click({ $tray.Visible = $false; $tray.Dispose(); $win.Close() })

    $script:PulseTick = $false
    $script:HistoryLoaded = $false
    function Restore-History {
        try {
            $res = Invoke-RestMethod -Uri "$ApiBase/history" -TimeoutSec 2
            $past = (@(foreach ($it in @($res.items)) { "[$($it.ts)] $($it.role): $($it.text)" }) -join "`r`n`r`n")
            $now = $ctrl['TxtJarvisReply'].Text
            $ctrl['TxtJarvisReply'].Text = if ([string]::IsNullOrWhiteSpace($now)) { $past } else { "$past`r`n`r`n$now" }
            $ctrl['TxtJarvisReply'].ScrollToEnd()
            $script:HistoryLoaded = $true
        } catch {}
    }
    $bc = [System.Windows.Media.BrushConverter]::new()
    $timer = New-Object System.Windows.Threading.DispatcherTimer
    $timer.Interval = [TimeSpan]::FromSeconds(2)
    $timer.Add_Tick({
        $script:PulseTick = -not $script:PulseTick
        if (-not $script:HistoryLoaded) { Restore-History }
        $ctrl['TxtHeartPulse'].Text = if ($script:PulseTick) { "[ $([char]0x2665) ] LIVE" } else { "[ $([char]0x2661) ] LIVE" }
        if ($script:PendingAskJobId) {
            try {
                $job = Invoke-RestMethod -Uri "$ApiBase/ask-status/$($script:PendingAskJobId)" -TimeoutSec 8
                if ($job.status -eq 'complete') {
                    Append-Log 'JARVIS' ([string]$job.reply)
                    $script:PendingAskJobId = $null
                    $script:AskPollFailureLogged = $false
                    $ctrl['BtnAsk'].IsEnabled = $true; $ctrl['BtnAsk'].Content = 'ASK'
                }
            } catch {
                $statusCode = 0
                try { $statusCode = [int]$_.Exception.Response.StatusCode } catch {}
                if ($statusCode -in 400, 404) {
                    Append-Log 'ERR' 'JARVIS lost this queued job; please retry the prompt.'
                    $script:PendingAskJobId = $null
                    $script:AskPollFailureLogged = $false
                    $ctrl['BtnAsk'].IsEnabled = $true; $ctrl['BtnAsk'].Content = 'ASK'
                } elseif (-not $script:AskPollFailureLogged) {
                    Append-Log 'ERR' 'JARVIS is still working; status check timed out, retrying.'
                    $script:AskPollFailureLogged = $true
                }
            }
        }
        try {
            $d = Invoke-RestMethod -Uri "$ApiBase/telemetry" -TimeoutSec 2
            if ($null -eq $d.PSObject.Properties['ts']) { $ctrl['TxtHeartPulse'].Text = '[ ... ] :8771 WARMING'; return }
            $ctrl['TxtHeartClock'].Text  = [string]$d.ts
            $ctrl['TxtHeartIo'].Text     = "W:$($d.workers) | IO: $($d.io_mbs) MB/s"
            $ctrl['TxtCpu'].Text         = "$($d.cpu)%"; $ctrl['BarCpu'].Value = [double]$d.cpu
            $ctrl['TxtGpu'].Text         = "$($d.gpu)%"; $ctrl['BarGpu'].Value = [double]$d.gpu
            $ctrl['TxtRam'].Text         = "$($d.ram)%"; $ctrl['BarRam'].Value = [double]$d.ram
            $ctrl['TxtMl'].Text          = "$($d.ml_health)"; $ctrl['BarMl'].Value = [double]$d.ml_health
            $ctrl['TxtMlLabel'].Text     = "ML $($d.ml_status)"
            $ctrl['TxtOrbStat'].Text     = "$($d.cpu)% | $($d.ml_health)"
            $ctrl['TxtBackend'].Text = if ($d.gate_3001) { ':8771 UP | FreeLLMAPI :3001 UP' } else { ':8771 UP | FreeLLMAPI :3001 OFF' }
            $ctrl['TxtPower'].Text       = "$($d.power) | Wi-Fi: $($d.wifi)"
            $ctrl['TxtGate3001'].Text    = if ($d.gate_3001) { "$FreeLlmLabel UP" } else { "$FreeLlmLabel OFF" }
            $ctrl['TxtAudioStatus'].Text = if ($d.gate_3001) { 'FreeLLMAPI Whisper :3001 audio OK' } else { 'FreeLLMAPI :3001 audio OFF' }
            $ctrl['TxtHyperV'].Text      = 'Hyper-V: E:\HyperV\VHDs'
            if ($null -ne $d.fleet) {
                $ctrl['DotA56'].Fill = $bc.ConvertFromString($(if ($d.fleet.a56.up) { '#22C55E' } else { '#EF4444' }))
                $ctrl['DotS22'].Fill = $bc.ConvertFromString($(if ($d.fleet.s22u.up) { '#22C55E' } else { '#EF4444' }))
            }
            if ($null -ne $d.pending_approval) {
                $script:ApprovalBody = @{id=$d.pending_approval.id; nonce=$d.pending_approval.nonce} | ConvertTo-Json -Compress
                $ctrl['TxtApprovalTitle'].Text = [string]$d.pending_approval.title
                $ctrl['TxtApprovalDesc'].Text  = [string]$d.pending_approval.desc
                $ctrl['PanelApproval'].Visibility = 'Visible'
            } else { $ctrl['PanelApproval'].Visibility = 'Collapsed' }
        } catch { $ctrl['TxtHeartPulse'].Text = '[ ! ] :8771 OFFLINE' }
    })

    $win.Add_ContentRendered({
        Restore-History
        $timer.Start()
    })
    $null = $win.ShowDialog()
} catch {
    $msg = "[$(Get-Date -Format o)] $($_.Exception.Message)`r`n$($_.ScriptStackTrace)"
    [System.IO.File]::AppendAllText($CrashLog, $msg + "`r`n", [System.Text.UTF8Encoding]::new($false))
    [System.Windows.Forms.MessageBox]::Show($msg, 'ShamimStack Jarvis HUD Error') | Out-Null
}
