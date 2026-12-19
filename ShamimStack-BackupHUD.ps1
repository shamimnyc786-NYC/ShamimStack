Set-StrictMode -Version Latest
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

$RemoteRoot    = 'gdrive:ShamimStack-Backups/Auto20Min'
$RemoteVolumes = "$RemoteRoot/volumes"
$LogCandidates = @(
    'C:\Users\Shamim\AppData\Local\rclone-ssd-backup\rclone_20min_sync.log',
    'E:\Workspaces\ShamimStack\logs\rclone_20min_sync.log'
)
$StatusJson    = 'C:\Users\Shamim\AppData\Local\rclone-ssd-backup\rclone_20min_status.json'
$AwarenessJson = 'E:\Workspaces\ShamimStack\jarvis_backup_awareness.json'
$LocalBackupRt = 'E:\Workspaces\ShamimStack\backups'
$ComposeDir    = 'E:\Workspaces\ShamimStack'
$TaskName      = 'ShamimStack-Rclone-20Min-Backup'
$BackupScript  = 'E:\Tools\Invoke-Rclone20MinBackup.ps1'
# Zero-C: restore staging never goes to C:. Override with SHAMIMSTACK_STAGING_DIR.
$StageRoot     = if ($env:SHAMIMSTACK_STAGING_DIR) { $env:SHAMIMSTACK_STAGING_DIR } else { 'D:\Temp' }
$KeepHours     = 72
$MinKeep       = 3

[xml]$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="J.A.R.V.I.S // Chief of Staff + Backup HUD"
        Width="1280" Height="760" MinWidth="1020" MinHeight="620"
        WindowStartupLocation="CenterScreen"
        Background="#070D16" Foreground="#E2E8F0" FontFamily="Segoe UI">
    <Grid Margin="14">
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>

        <!-- Top Bar -->
        <Border Grid.Row="0" Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="12,10" Margin="0,0,0,10">
            <DockPanel>
                <StackPanel DockPanel.Dock="Left">
                    <TextBlock Text="J.A.R.V.I.S // CHIEF OF STAFF &amp; BACKUP MONITOR" FontSize="17" FontWeight="Bold" Foreground="#22D3EE"/>
                    <TextBlock x:Name="TxtUpdated" Text="Initializing..." FontSize="11" Foreground="#7DD3FC" Margin="0,2,0,0"/>
                </StackPanel>
                <WrapPanel HorizontalAlignment="Right" VerticalAlignment="Center">
                    <Button x:Name="BtnRunNow" Content="Run Backup Now" Padding="11,6" Margin="0,0,6,0" Background="#0284C7" Foreground="White" BorderThickness="0" Cursor="Hand" FontWeight="SemiBold"/>
                    <Button x:Name="BtnDryPrune" Content="Dry-Run &gt;72h" Padding="11,6" Margin="0,0,6,0" Background="#132238" Foreground="#7DD3FC" BorderBrush="#2563EB" BorderThickness="1" Cursor="Hand"/>
                    <Button x:Name="BtnPrune" Content="Prune &gt;72h" Padding="11,6" Margin="0,0,6,0" Background="#3B1520" Foreground="#FDA4AF" BorderBrush="#BE123C" BorderThickness="1" Cursor="Hand"/>
                    <Button x:Name="BtnRestore" Content="Restore Selected" Padding="11,6" Margin="0,0,6,0" Background="#142C24" Foreground="#6EE7B7" BorderBrush="#059669" BorderThickness="1" Cursor="Hand"/>
                    <Button x:Name="BtnRefresh" Content="Refresh" Padding="11,6" Background="#0F172A" Foreground="#E2E8F0" BorderBrush="#334155" BorderThickness="1" Cursor="Hand"/>
                </WrapPanel>
            </DockPanel>
        </Border>

        <!-- KPI Strip -->
        <UniformGrid Grid.Row="1" Columns="5" Margin="0,0,0,10">
            <Border Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10" Margin="0,0,6,0">
                <StackPanel>
                    <TextBlock Text="20-MIN TASK" FontSize="10" Foreground="#64748B" FontWeight="Bold"/>
                    <TextBlock x:Name="TxtTaskState" Text="--" FontSize="15" FontWeight="Bold" Foreground="#22D3EE" Margin="0,3,0,0"/>
                    <TextBlock x:Name="TxtTaskNext" Text="Next: --" FontSize="11" Foreground="#94A3B8"/>
                </StackPanel>
            </Border>
            <Border Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10" Margin="3,0,3,0">
                <StackPanel>
                    <TextBlock Text="LATEST SNAPSHOT" FontSize="10" Foreground="#64748B" FontWeight="Bold"/>
                    <TextBlock x:Name="TxtLatestVol" Text="--" FontSize="15" FontWeight="Bold" Foreground="#34D399" Margin="0,3,0,0"/>
                    <TextBlock x:Name="TxtVolCount" Text="Folders: --" FontSize="11" Foreground="#94A3B8"/>
                </StackPanel>
            </Border>
            <Border Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10" Margin="3,0,3,0">
                <StackPanel>
                    <TextBlock Text="FREELLMAPI (3001)" FontSize="10" Foreground="#64748B" FontWeight="Bold"/>
                    <TextBlock x:Name="TxtFreeApi" Text="--" FontSize="14" FontWeight="Bold" Foreground="#34D399" Margin="0,3,0,0"/>
                    <TextBlock Text="127.0.0.1:3001 -&gt; 3001" FontSize="11" Foreground="#94A3B8"/>
                </StackPanel>
            </Border>
            <Border Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10" Margin="3,0,3,0">
                <StackPanel>
                    <TextBlock Text="TELEMETRY (8772)" FontSize="10" Foreground="#64748B" FontWeight="Bold"/>
                    <TextBlock x:Name="TxtTelemetry" Text="--" FontSize="14" FontWeight="Bold" Foreground="#34D399" Margin="0,3,0,0"/>
                    <TextBlock Text="127.0.0.1:8772 -&gt; 8771" FontSize="11" Foreground="#94A3B8"/>
                </StackPanel>
            </Border>
            <Border Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10" Margin="6,0,0,0">
                <StackPanel>
                    <TextBlock Text="JARVIS AWARENESS" FontSize="10" Foreground="#64748B" FontWeight="Bold"/>
                    <TextBlock x:Name="TxtAware" Text="SYNCED" FontSize="15" FontWeight="Bold" Foreground="#38BDF8" Margin="0,3,0,0"/>
                    <TextBlock x:Name="TxtAwareAge" Text="Age: --" FontSize="11" Foreground="#94A3B8"/>
                </StackPanel>
            </Border>
        </UniformGrid>

        <!-- Main 3-Column HUD -->
        <Grid Grid.Row="2">
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="330"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="320"/>
            </Grid.ColumnDefinitions>

            <!-- Snapshots + Contents -->
            <Border Grid.Column="0" Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10">
                <Grid>
                    <Grid.RowDefinitions>
                        <RowDefinition Height="*"/>
                        <RowDefinition Height="140"/>
                    </Grid.RowDefinitions>
                    <DockPanel Grid.Row="0" Margin="0,0,0,8">
                        <TextBlock DockPanel.Dock="Top" Text="DRIVE VOLUMES (NEWEST FIRST)" FontSize="11" FontWeight="Bold" Foreground="#22D3EE" Margin="0,0,0,6"/>
                        <ListBox x:Name="LstVolumes" Background="#070D16" Foreground="#E2E8F0" BorderThickness="0" FontFamily="Cascadia Mono, Consolas" FontSize="11"/>
                    </DockPanel>
                    <DockPanel Grid.Row="1">
                        <TextBlock DockPanel.Dock="Top" Text="SELECTED ARCHIVE FILES" FontSize="10" FontWeight="Bold" Foreground="#7DD3FC" Margin="0,0,0,4"/>
                        <ListBox x:Name="LstFiles" Background="#070D16" Foreground="#94A3B8" BorderThickness="0" FontFamily="Cascadia Mono, Consolas" FontSize="11"/>
                    </DockPanel>
                </Grid>
            </Border>

            <!-- Logs & Warnings -->
            <Border Grid.Column="2" Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10">
                <DockPanel>
                    <DockPanel DockPanel.Dock="Top" Margin="0,0,0,6">
                        <TextBlock Text="SYNC LOG &amp; WARNINGS" FontSize="11" FontWeight="Bold" Foreground="#22D3EE"/>
                        <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
                            <CheckBox x:Name="ChkWarnOnly" Content="Warnings/Vol only" Foreground="#94A3B8" Margin="0,0,10,0" VerticalAlignment="Center"/>
                            <TextBlock x:Name="TxtWarnBadge" Text="Warnings: 0" FontSize="11" FontWeight="Bold" Foreground="#34D399" VerticalAlignment="Center"/>
                        </StackPanel>
                    </DockPanel>
                    <TextBox x:Name="TxtLog" IsReadOnly="True" VerticalScrollBarVisibility="Auto" HorizontalScrollBarVisibility="Auto"
                             Background="#070D16" Foreground="#CBD5E1" BorderThickness="0" FontFamily="Cascadia Mono, Consolas" FontSize="11" TextWrapping="NoWrap"/>
                </DockPanel>
            </Border>

            <!-- JARVIS Chief of Staff Command Deck -->
            <Border Grid.Column="4" Background="#0C1624" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="6" Padding="10">
                <DockPanel>
                    <TextBlock DockPanel.Dock="Top" Text="JARVIS CHIEF OF STAFF" FontSize="11" FontWeight="Bold" Foreground="#22D3EE" Margin="0,0,0,6"/>
                    <DockPanel DockPanel.Dock="Bottom" Margin="0,8,0,0">
                        <Button x:Name="BtnSend" DockPanel.Dock="Right" Content="SEND" Padding="12,6" Margin="6,0,0,0" Background="#0E7490" Foreground="White" BorderThickness="0" Cursor="Hand" FontWeight="Bold"/>
                        <TextBox x:Name="TxtCmd" Background="#070D16" Foreground="#E2E8F0" BorderBrush="#1E3A5F" Padding="8,6" FontFamily="Cascadia Mono, Consolas" FontSize="11"/>
                    </DockPanel>
                    <TextBox x:Name="TxtJarvis" IsReadOnly="True" VerticalScrollBarVisibility="Auto" TextWrapping="Wrap"
                             Background="#070D16" Foreground="#A5F3FC" BorderThickness="0" FontFamily="Cascadia Mono, Consolas" FontSize="11"/>
                </DockPanel>
            </Border>
        </Grid>

        <!-- Footer -->
        <DockPanel Grid.Row="3" Margin="0,8,0,0">
            <TextBlock x:Name="TxtStatus" Text="Auto-refresh every 15s" FontSize="11" Foreground="#64748B"/>
            <TextBlock Text="Esc to close | Awareness synced to jarvis_backup_awareness.json" FontSize="11" Foreground="#64748B" HorizontalAlignment="Right"/>
        </DockPanel>
    </Grid>
</Window>
"@

$win  = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
$ctrl = @{}
foreach ($n in 'TxtUpdated','BtnRunNow','BtnDryPrune','BtnPrune','BtnRestore','BtnRefresh','TxtTaskState','TxtTaskNext','TxtLatestVol','TxtVolCount','TxtFreeApi','TxtTelemetry','TxtAware','TxtAwareAge','LstVolumes','LstFiles','ChkWarnOnly','TxtWarnBadge','TxtLog','TxtJarvis','TxtCmd','BtnSend','TxtStatus') {
    $ctrl[$n] = $win.FindName($n)
}

function Write-JarvisNote([string]$Msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $Msg
    $ctrl.TxtJarvis.Text = ($ctrl.TxtJarvis.Text + "`r`n" + $line).Trim()
    $ctrl.TxtJarvis.ScrollToEnd()
    try {
        $obj = if (Test-Path -LiteralPath $AwarenessJson) { Get-Content -LiteralPath $AwarenessJson -Raw | ConvertFrom-Json -AsHashtable } else { @{} }
        $obj['last_hud_note'] = $line
        $obj['hud_updated_at'] = (Get-Date).ToString('o')
        $obj | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $AwarenessJson -Encoding utf8NoBOM
    } catch {}
}

function Get-SnapshotDirs {
    @(rclone lsf $RemoteVolumes --dirs-only 2>$null | ForEach-Object { $_.TrimEnd('/') } | Where-Object { $_ -match '^\d{8}-\d{4}$' } | Sort-Object -Descending)
}

function Invoke-VolumePrune([bool]$DryRunMode) {
    $cutoff = (Get-Date).AddHours(-$KeepHours)
    $dirs   = @(Get-SnapshotDirs)
    $keep   = @($dirs | Select-Object -First $MinKeep)
    $targets = foreach ($d in $dirs) {
        if ($keep -contains $d) { continue }
        $dt = [datetime]::ParseExact($d, 'yyyyMMdd-HHmm', $null)
        if ($dt -lt $cutoff) { $d }
    }
    if (@($targets).Count -eq 0) {
        Write-JarvisNote ("Prune check: 0 folders older than {0}h (kept {1})." -f $KeepHours, ($keep -join ', '))
        return
    }
    foreach ($d in $targets) {
        if ($DryRunMode) {
            Write-JarvisNote "[DRY-RUN] Would purge $RemoteVolumes/$d"
        } else {
            rclone purge "$RemoteVolumes/$d" --log-level NOTICE 2>$null
            Write-JarvisNote "[PURGED] $RemoteVolumes/$d"
        }
    }
    Update-HUD
}

function Restore-SelectedSnapshot {
    $sel = [string]$ctrl.LstVolumes.SelectedItem
    if (-not $sel -or ($sel -notmatch '(\d{8}-\d{4})')) {
        Write-JarvisNote 'Select a snapshot folder in DRIVE VOLUMES first.'
        return
    }
    $snap = $Matches[1]
    $res = [System.Windows.MessageBox]::Show("Restore shamimstack_freellmapi-data from snapshot ${snap}? Current volume will be backed up first.", 'Confirm Restore', 'YesNo', 'Warning')
    if ($res -ne 'Yes') { return }

    $stageDrive = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($StageRoot))
    if ($stageDrive -match '^[Cc]:') {
        Write-JarvisNote "Restore refused: staging dir $StageRoot is on C:. Set SHAMIMSTACK_STAGING_DIR to a D: or E: folder."
        return
    }
    New-Item -ItemType Directory -Path $StageRoot -Force | Out-Null
    $tmp = Join-Path $StageRoot "restore_$snap"
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    $restored = $false
    try {
        rclone copy "$RemoteVolumes/$snap/shamimstack_freellmapi-data.tgz" $tmp 2>$null
        $tgz = Join-Path $tmp 'shamimstack_freellmapi-data.tgz'
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $tgz)) {
            Write-JarvisNote "Restore failed: could not download shamimstack_freellmapi-data.tgz from $snap. Volume untouched."
            return
        }
        # Validate the whole archive before the live volume is touched.
        docker run --rm -v "${tmp}:/backup:ro" alpine tar -tzf /backup/shamimstack_freellmapi-data.tgz 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-JarvisNote "Restore failed: archive from $snap is corrupt or truncated. Volume untouched."
            return
        }
        Push-Location $ComposeDir
        try {
            docker compose stop freellmapi 2>$null | Out-Null
            # Rollback copy of the current volume, kept only until the restore succeeds.
            docker run --rm -v shamimstack_freellmapi-data:/vol:ro -v "${tmp}:/backup" alpine tar -czf /backup/pre-restore.tgz -C /vol . 2>$null
            if ($LASTEXITCODE -ne 0) {
                docker compose start freellmapi 2>$null | Out-Null
                Write-JarvisNote 'Restore aborted: could not snapshot the current volume first. Volume untouched; freellmapi restarted.'
                return
            }
            docker run --rm -v shamimstack_freellmapi-data:/vol -v "${tmp}:/backup:ro" alpine sh -c "rm -rf /vol/* /vol/.[!.]* /vol/..?* && tar -xzf /backup/shamimstack_freellmapi-data.tgz -C /vol" 2>$null
            if ($LASTEXITCODE -ne 0) {
                docker run --rm -v shamimstack_freellmapi-data:/vol -v "${tmp}:/backup:ro" alpine sh -c "rm -rf /vol/* /vol/.[!.]* /vol/..?* && tar -xzf /backup/pre-restore.tgz -C /vol" 2>$null
                $rolledBack = ($LASTEXITCODE -eq 0)
                docker compose start freellmapi 2>$null | Out-Null
                if ($rolledBack) {
                    Write-JarvisNote "Restore from $snap failed during extraction; previous volume rolled back and freellmapi restarted."
                } else {
                    Write-JarvisNote "Restore from $snap failed AND rollback failed. Pre-restore copy kept at $tmp\pre-restore.tgz."
                }
                return
            }
            docker compose start freellmapi 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-JarvisNote "Restored data from $snap, but freellmapi did not start. Pre-restore copy kept at $tmp\pre-restore.tgz."
                return
            }
            $restored = $true
            Write-JarvisNote "Restored shamimstack_freellmapi-data from $snap and restarted freellmapi."
        } finally {
            Pop-Location
        }
    } finally {
        # Keep staging (with pre-restore.tgz) only when a failure left something to recover.
        if ($restored -or -not (Test-Path -LiteralPath (Join-Path $tmp 'pre-restore.tgz'))) {
            Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    Update-HUD
}

function Update-HUD {
    $ctrl.TxtStatus.Text = 'Refreshing...'
    try {
        $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
        $ti = Get-ScheduledTaskInfo -TaskName $TaskName -ErrorAction Stop
        $ctrl.TxtTaskState.Text = ('{0} (0x{1:X})' -f $t.State, $ti.LastTaskResult)
        $ctrl.TxtTaskNext.Text  = 'Next: ' + $ti.NextRunTime.ToString('HH:mm:ss')
    } catch { $ctrl.TxtTaskState.Text = 'Unknown' }

    try {
        $ps = docker ps --format '{{.Names}}|{{.Status}}' 2>$null
        $ctrl.TxtFreeApi.Text   = (($ps | Where-Object { $_ -like 'shamim-freellmapi|*' }) -replace '^[^|]+\|','')
        $ctrl.TxtTelemetry.Text = (($ps | Where-Object { $_ -like 'shamim-telemetry|*' }) -replace '^[^|]+\|','')
        if (-not $ctrl.TxtFreeApi.Text)   { $ctrl.TxtFreeApi.Text = 'STOPPED' }
        if (-not $ctrl.TxtTelemetry.Text) { $ctrl.TxtTelemetry.Text = 'STOPPED' }
    } catch { $ctrl.TxtFreeApi.Text = 'N/A'; $ctrl.TxtTelemetry.Text = 'N/A' }

    $prevSel = if ($ctrl.LstVolumes.SelectedItem -match '(\d{8}-\d{4})') { $Matches[1] } else { $null }
    $ctrl.LstVolumes.Items.Clear()
    $dirs = @(Get-SnapshotDirs)
    $ctrl.TxtVolCount.Text = "Folders: $($dirs.Count)"
    if ($dirs.Count -gt 0) {
        $ctrl.TxtLatestVol.Text = $dirs[0]
        foreach ($d in ($dirs | Select-Object -First 8)) {
            $tag = if ($d -eq $dirs[0]) { 'NEW ' } else { 'SNAP' }
            [void]$ctrl.LstVolumes.Items.Add("$tag $d")
        }
        $idx = 0
        if ($prevSel) {
            for ($i = 0; $i -lt $ctrl.LstVolumes.Items.Count; $i++) {
                if ($ctrl.LstVolumes.Items[$i] -match $prevSel) { $idx = $i; break }
            }
        }
        $ctrl.LstVolumes.SelectedIndex = $idx
    } else { $ctrl.TxtLatestVol.Text = 'None' }

    if (Test-Path -LiteralPath $AwarenessJson) {
        try {
            $aw = Get-Content -LiteralPath $AwarenessJson -Raw | ConvertFrom-Json
            $age = [math]::Round(((Get-Date) - [datetime]$aw.updated_at).TotalMinutes, 1)
            $ctrl.TxtAware.Text    = if ($aw.errors_count -eq 0) { 'AWARE' } else { "WARN ($($aw.errors_count))" }
            $ctrl.TxtAwareAge.Text = "Age: ${age}m"
        } catch {}
    }

    $logPath = ($LogCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1)
    if ($logPath) {
        $lines = @(Get-Content -LiteralPath $logPath -Tail 60 -ErrorAction SilentlyContinue)
        $warns = @($lines | Where-Object { $_ -match 'DOCKER-VOLUMES-BACKUP|\[WARN\]|ERROR|FAILED' })
        if ($ctrl.ChkWarnOnly.IsChecked) { $lines = $warns }
        $ctrl.TxtLog.Text = ($lines -join "`r`n")
        $ctrl.TxtWarnBadge.Text = "Warnings/Vol: $($warns.Count)"
        $ctrl.TxtWarnBadge.Foreground = if ($warns.Count -gt 0) { '#FBBF24' } else { '#34D399' }
        $ctrl.TxtLog.ScrollToEnd()
    } else {
        $ctrl.TxtLog.Text = "[Log not found yet]`r`n" + ($LogCandidates -join "`r`n")
        $ctrl.TxtWarnBadge.Text = 'No log'
    }

    $ctrl.TxtUpdated.Text = 'Last updated: ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss EST')
    $ctrl.TxtStatus.Text  = 'Auto-refresh every 15s'
}

$ctrl.LstVolumes.Add_SelectionChanged({
    $ctrl.LstFiles.Items.Clear()
    $sel = [string]$ctrl.LstVolumes.SelectedItem
    if ($sel -match '(\d{8}-\d{4})') {
        $snap = $Matches[1]
        foreach ($f in @(rclone lsl "$RemoteVolumes/$snap" 2>$null)) {
            [void]$ctrl.LstFiles.Items.Add($f.Trim())
        }
    }
})

$ctrl.BtnRefresh.Add_Click({ Update-HUD })
$runBackup = {
    Write-JarvisNote 'Launching Invoke-Rclone20MinBackup.ps1...'
    Start-Process pwsh.exe -ArgumentList "-NoProfile -File `"$BackupScript`"" -WindowStyle Minimized
}
# Real pruning always goes through this confirmation, from the button or the command deck.
$confirmPrune = {
    if ([System.Windows.MessageBox]::Show("Purge Auto20Min/volumes folders older than ${KeepHours}h (keeping newest $MinKeep)?", 'Confirm Prune', 'YesNo', 'Warning') -eq 'Yes') {
        Invoke-VolumePrune -DryRunMode $false
    }
}
$ctrl.BtnRunNow.Add_Click($runBackup)
$ctrl.BtnDryPrune.Add_Click({ Invoke-VolumePrune -DryRunMode $true })
$ctrl.BtnPrune.Add_Click($confirmPrune)
$ctrl.BtnRestore.Add_Click({ Restore-SelectedSnapshot })

$sendCmd = {
    $q = $ctrl.TxtCmd.Text.Trim()
    if (-not $q) { return }
    $ctrl.TxtCmd.Clear()
    # Whole-word matches with break: a switch -Regex otherwise runs every matching clause,
    # so 'dry prune' used to preview AND purge, and 'prune' also matched 'run'.
    switch -Regex ($q.ToLowerInvariant()) {
        '^(status|health|summary)$' {
            Write-JarvisNote ("Latest={0} | FreeLLMAPI={1} | Telemetry={2}" -f $ctrl.TxtLatestVol.Text, $ctrl.TxtFreeApi.Text, $ctrl.TxtTelemetry.Text)
            break
        }
        '^(backup|sync|run)$' { & $runBackup; break }
        '^dry(\s+prune)?$' { Invoke-VolumePrune -DryRunMode $true; break }
        '^prune$' { & $confirmPrune; break }
        default { Write-JarvisNote "Command '$q' logged to JARVIS awareness. Use: status, backup, dry, prune." }
    }
}
$ctrl.BtnSend.Add_Click($sendCmd)
$ctrl.TxtCmd.Add_KeyDown({ if ($_.Key -eq 'Return') { & $sendCmd } })
$win.Add_KeyDown({ if ($_.Key -eq 'Escape') { $win.Close() } })

$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromSeconds(15)
$timer.Add_Tick({ Update-HUD })
$timer.Start()

$win.Add_Loaded({
    $ctrl.TxtJarvis.Text = "[$(Get-Date -Format 'HH:mm:ss')] JARVIS Chief of Staff online — backup & volume awareness active."
    Update-HUD
})
[void]$win.ShowDialog()
