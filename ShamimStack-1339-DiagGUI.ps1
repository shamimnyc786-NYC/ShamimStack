param()
if ([Threading.Thread]::CurrentThread.ApartmentState -ne 'STA') {
    $pwshExe = (Get-Process -Id $PID).MainModule.FileName
    Start-Process -FilePath $pwshExe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -STA -File `"$PSCommandPath`""
    exit
}

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

[xml]$Xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="ShamimStack // Port :1339 Diagnostic &amp; Cold-Load Benchmarker"
        Height="760" Width="1020" WindowStartupLocation="CenterScreen"
        Background="#0D1117" Foreground="#E6EDF3" FontFamily="Segoe UI">
    <Grid Margin="14">
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="185"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>

        <!-- HEADER & LIVE TELEMETRY -->
        <Border Grid.Row="0" Background="#161B22" BorderBrush="#30363D" BorderThickness="1" CornerRadius="6" Padding="12" Margin="0,0,0,10">
            <Grid>
                <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="Auto"/>
                </Grid.ColumnDefinitions>
                <StackPanel>
                    <TextBlock Text="PORT :1339 ISOLATION &amp; COLD-LOAD DIAGNOSTIC" FontSize="16" FontWeight="Bold" Foreground="#58A6FF"/>
                    <TextBlock x:Name="LblSystemBar" Text="Scanning RAM, Ports, and Inference Processes..." FontSize="12" Foreground="#8B949E" Margin="0,4,0,0"/>
                </StackPanel>
                <StackPanel Grid.Column="1" Orientation="Horizontal" VerticalAlignment="Center">
                    <Border Background="#21262D" BorderBrush="#30363D" BorderThickness="1" CornerRadius="4" Padding="10,5" Margin="0,0,8,0">
                        <TextBlock x:Name="LblPortStatus" Text=":1339 = CHECKING" FontWeight="Bold" Foreground="#D29922"/>
                    </Border>
                    <Border Background="#21262D" BorderBrush="#30363D" BorderThickness="1" CornerRadius="4" Padding="10,5">
                        <TextBlock x:Name="LblTimer" Text="Cold Load: 0.0s / 150.0s" FontWeight="Bold" Foreground="#E6EDF3"/>
                    </Border>
                </StackPanel>
            </Grid>
        </Border>

        <!-- STEP 1: TOP CPU & ORPHANED INFERENCE PROCESSES -->
        <Border Grid.Row="1" Background="#161B22" BorderBrush="#30363D" BorderThickness="1" CornerRadius="6" Padding="10" Margin="0,0,0,10">
            <Grid>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="*"/>
                </Grid.RowDefinitions>
                <Grid Grid.Row="0" Margin="0,0,0,6">
                    <TextBlock Text="STEP 1: Top CPU Consumers &amp; Orphaned Inference Servers" FontWeight="SemiBold" Foreground="#79C0FF" VerticalAlignment="Center"/>
                    <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
                        <Button x:Name="BtnRefreshProc" Content="Refresh CPU List" Background="#21262D" Foreground="#E6EDF3" BorderBrush="#30363D" Padding="10,4" Margin="0,0,8,0"/>
                        <Button x:Name="BtnUnloadOllama" Content="Unload Ollama (heretic-qwen3-4b)" Background="#9E6A03" Foreground="White" BorderThickness="0" Padding="10,4" Margin="0,0,8,0"/>
                        <Button x:Name="BtnKillOrphans" Content="Kill Orphaned llama-server" Background="#DA3633" Foreground="White" BorderThickness="0" Padding="10,4"/>
                    </StackPanel>
                </Grid>
                <DataGrid x:Name="GridProcs" Grid.Row="1" AutoGenerateColumns="False" IsReadOnly="True"
                          Background="#0D1117" Foreground="#E6EDF3" RowBackground="#0D1117" AlternatingRowBackground="#161B22"
                          GridLinesVisibility="Horizontal" HorizontalGridLinesBrush="#21262D" BorderBrush="#30363D"
                          HeadersVisibility="Column" SelectionMode="Single">
                    <DataGrid.Resources>
                        <Style TargetType="DataGridColumnHeader">
                            <Setter Property="Background" Value="#21262D"/>
                            <Setter Property="Foreground" Value="#8B949E"/>
                            <Setter Property="Padding" Value="8,4"/>
                            <Setter Property="FontWeight" Value="SemiBold"/>
                        </Style>
                    </DataGrid.Resources>
                    <DataGrid.Columns>
                        <DataGridTextColumn Header="PID" Binding="{Binding Id}" Width="75"/>
                        <DataGridTextColumn Header="Process Name" Binding="{Binding Name}" Width="190"/>
                        <DataGridTextColumn Header="CPU (Total Sec)" Binding="{Binding CpuSec}" Width="125"/>
                        <DataGridTextColumn Header="RAM (GB)" Binding="{Binding RamGB}" Width="105"/>
                        <DataGridTextColumn Header="Role / Flag" Binding="{Binding Flag}" Width="*"/>
                    </DataGrid.Columns>
                </DataGrid>
            </Grid>
        </Border>

        <!-- STEP 2: LAUNCHER DISCOVERY & CONTROLS -->
        <Border Grid.Row="2" Background="#161B22" BorderBrush="#30363D" BorderThickness="1" CornerRadius="6" Padding="10" Margin="0,0,0,10">
            <Grid>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>
                <TextBlock Grid.Row="0" Text="STEP 2 &amp; 3: Launch :1339 Backend Visibly &amp; Benchmark /v1/models Cold-Load Time" FontWeight="SemiBold" Foreground="#79C0FF" Margin="0,0,0,6"/>
                <Grid Grid.Row="1">
                    <Grid.ColumnDefinitions>
                        <ColumnDefinition Width="Auto"/>
                        <ColumnDefinition Width="*"/>
                        <ColumnDefinition Width="Auto"/>
                        <ColumnDefinition Width="Auto"/>
                        <ColumnDefinition Width="Auto"/>
                    </Grid.ColumnDefinitions>
                    <TextBlock Grid.Column="0" Text="Command / Script:" VerticalAlignment="Center" Foreground="#8B949E" Margin="0,0,8,0"/>
                    <TextBox x:Name="TxtCommand" Grid.Column="1" Background="#0D1117" Foreground="#E6EDF3" BorderBrush="#30363D" Padding="6,5" FontFamily="Consolas" FontSize="12"/>
                    <Button x:Name="BtnAutoFind" Grid.Column="2" Content="Auto-Locate" Background="#21262D" Foreground="#E6EDF3" BorderBrush="#30363D" Padding="10,5" Margin="6,0,0,0"/>
                    <Button x:Name="BtnLaunchTest" Grid.Column="3" Content="▶ Launch &amp; Benchmark :1339" Background="#238636" Foreground="White" FontWeight="Bold" BorderThickness="0" Padding="14,5" Margin="6,0,0,0"/>
                    <Button x:Name="BtnStopTest" Grid.Column="4" Content="■ Stop" Background="#30363D" Foreground="#E6EDF3" BorderThickness="0" Padding="12,5" Margin="6,0,0,0"/>
                </Grid>
            </Grid>
        </Border>

        <!-- LIVE STDOUT / STDERR CONSOLE -->
        <Border Grid.Row="3" Background="#090D12" BorderBrush="#30363D" BorderThickness="1" CornerRadius="6" Padding="8" Margin="0,0,0,10">
            <Grid>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="*"/>
                </Grid.RowDefinitions>
                <Grid Grid.Row="0" Margin="0,0,0,4">
                    <TextBlock Text="LIVE STDOUT / STDERR &amp; DIAGNOSTIC VERDICT" FontSize="11" FontWeight="Bold" Foreground="#8B949E"/>
                    <Button x:Name="BtnCopyLog" Content="Copy Diagnostics" HorizontalAlignment="Right" Background="#21262D" Foreground="#E6EDF3" BorderBrush="#30363D" Padding="8,2" FontSize="11"/>
                </Grid>
                <TextBox x:Name="TxtLog" Grid.Row="1" Background="Transparent" Foreground="#3FB950" BorderThickness="0"
                         FontFamily="Consolas" FontSize="12" IsReadOnly="True" TextWrapping="Wrap"
                         VerticalScrollBarVisibility="Auto" AcceptsReturn="True"/>
            </Grid>
        </Border>

        <!-- VERDICT FOOTER -->
        <Border Grid.Row="4" Background="#161B22" BorderBrush="#30363D" BorderThickness="1" CornerRadius="6" Padding="10,7">
            <TextBlock x:Name="LblVerdict" Text="Ready. Review Step 1 CPU processes or click '▶ Launch &amp; Benchmark :1339' to isolate the timeout." Foreground="#E6EDF3" FontWeight="SemiBold"/>
        </Border>
    </Grid>
</Window>
"@

$Reader = New-Object System.Xml.XmlNodeReader $Xaml
$Window = [Windows.Markup.XamlReader]::Load($Reader)

# Bind UI Controls
$LblSystemBar    = $Window.FindName("LblSystemBar")
$LblPortStatus   = $Window.FindName("LblPortStatus")
$LblTimer        = $Window.FindName("LblTimer")
$GridProcs       = $Window.FindName("GridProcs")
$BtnRefreshProc  = $Window.FindName("BtnRefreshProc")
$BtnUnloadOllama = $Window.FindName("BtnUnloadOllama")
$BtnKillOrphans  = $Window.FindName("BtnKillOrphans")
$TxtCommand      = $Window.FindName("TxtCommand")
$BtnAutoFind     = $Window.FindName("BtnAutoFind")
$BtnLaunchTest   = $Window.FindName("BtnLaunchTest")
$BtnStopTest     = $Window.FindName("BtnStopTest")
$TxtLog          = $Window.FindName("TxtLog")
$BtnCopyLog      = $Window.FindName("BtnCopyLog")
$LblVerdict      = $Window.FindName("LblVerdict")

$script:ManagedProc     = $null
$script:LogQueue        = [System.Collections.Concurrent.ConcurrentQueue[string]]::new()
$script:BenchmarkSW     = $null
$script:BenchmarkActive = $false
$script:ModelReady      = $false

function Write-GuiLog([string]$Message) {
    $ts = (Get-Date).ToString("HH:mm:ss")
    $TxtLog.AppendText("[$ts] $Message`r`n")
    $TxtLog.ScrollToEnd()
}

function Test-TcpPort([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(250, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Update-ProcessGrid {
    $inferenceRegex = 'llama|ollama|python|vllm|lmstudio|kobold|jan'
    $procs = Get-Process -ErrorAction SilentlyContinue |
        Sort-Object CPU -Descending |
        Select-Object -First 12 |
        ForEach-Object {
            $flag = if ($_.ProcessName -match $inferenceRegex) { "⚠ INFERENCE / AI ENGINE" } else { "System / App" }
            [PSCustomObject]@{
                Id     = $_.Id
                Name   = $_.ProcessName
                CpuSec = [math]::Round($_.CPU, 1)
                RamGB  = [math]::Round($_.WorkingSet64 / 1GB, 2)
                Flag   = $flag
            }
        }
    $GridProcs.ItemsSource = @($procs)
}

function Find-1339Launcher {
    Write-GuiLog "Scanning workspace for Port :1339 launcher script or llama-server..."
    $candidatePaths = @(
        "$HOME\ShamimStack",
        "$HOME\Tools",
        "$HOME",
        "$HOME\Desktop",
        "$HOME\Documents",
        "C:\ShamimStack",  # hygiene-ok: optional fixed-drive workspace root, scanned only if present
        "C:\AI",            # hygiene-ok: optional fixed-drive workspace root, scanned only if present
        "C:\LLM"            # hygiene-ok: optional fixed-drive workspace root, scanned only if present
    ) | Where-Object { Test-Path $_ }

    # 1. Look specifically for *1339*.ps1 (e.g., Start-Qwen4-1339.ps1)
    foreach ($root in $candidatePaths) {
        $foundScript = Get-ChildItem -Path $root -Filter "*1339*.ps1" -Recurse -Depth 3 -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -ne "ShamimStack-1339-DiagGUI.ps1" } |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($foundScript) {
            $TxtCommand.Text = "pwsh.exe -NoProfile -ExecutionPolicy Bypass -File `"$($foundScript.FullName)`""
            Write-GuiLog "Discovered :1339 launcher script: $($foundScript.FullName)"
            return
        }
    }

    # 2. Fallback: look for any ps1 mentioning 1339 in top-level folders
    foreach ($root in $candidatePaths) {
        $ps1s = Get-ChildItem -Path $root -Filter "*.ps1" -Recurse -Depth 2 -ErrorAction SilentlyContinue
        foreach ($f in $ps1s) {
            if ($f.Name -eq "ShamimStack-1339-DiagGUI.ps1") { continue }
            $hit = Select-String -Path $f.FullName -Pattern "1339" -SimpleMatch -Quiet -ErrorAction SilentlyContinue
            if ($hit -and $f.Name -match "Start|Launch|1339|Qwen|Gemma|Llama") {
                $TxtCommand.Text = "pwsh.exe -NoProfile -ExecutionPolicy Bypass -File `"$($f.FullName)`""
                Write-GuiLog "Discovered script referencing :1339 -> $($f.FullName)"
                return
            }
        }
    }

    # 3. Fallback: locate llama-server.exe and newest GGUF
    $llamaExe = (Get-Command "llama-server.exe" -ErrorAction SilentlyContinue).Source
    if (-not $llamaExe) {
        foreach ($root in $candidatePaths) {
            $exe = Get-ChildItem -Path $root -Filter "llama-server.exe" -Recurse -Depth 3 -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($exe) { $llamaExe = $exe.FullName; break }
        }
    }

    $gguf = $null
    foreach ($root in $candidatePaths) {
        $g = Get-ChildItem -Path $root -Filter "*.gguf" -Recurse -Depth 3 -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($g) { $gguf = $g.FullName; break }
    }

    if ($llamaExe -and $gguf) {
        $TxtCommand.Text = "`"$llamaExe`" -m `"$gguf`" --host 127.0.0.1 --port 1339 -ngl 12 -c 4096"
        Write-GuiLog "Built direct llama-server command using: $gguf"
    } elseif ($llamaExe) {
        $TxtCommand.Text = "`"$llamaExe`" -m `"C:\Path\To\Model.gguf`" --host 127.0.0.1 --port 1339 -ngl 12"  # hygiene-ok: placeholder path the user edits
        Write-GuiLog "Found llama-server.exe ($llamaExe), but could not auto-locate GGUF. Edit model path above."
    } else {
        $TxtCommand.Text = ""
        Write-GuiLog "Could not auto-locate Start-*-1339.ps1 or llama-server.exe. Paste your :1339 launch command in the box above."
    }
}

function Stop-BenchProcess {
    $script:BenchmarkActive = $false
    if ($script:BenchmarkSW) { $script:BenchmarkSW.Stop() }
    if ($script:ManagedProc -and -not $script:ManagedProc.HasExited) {
        try {
            Stop-Process -Id $script:ManagedProc.Id -Force -ErrorAction SilentlyContinue
            Write-GuiLog "Stopped benchmark process PID $($script:ManagedProc.Id)."
        } catch {}
    }
}

# Button Handlers
$BtnRefreshProc.Add_Click({
    Update-ProcessGrid
    Write-GuiLog "Refreshed top CPU processes."
})

$BtnUnloadOllama.Add_Click({
    Write-GuiLog "Running: ollama stop heretic-qwen3-4b:latest ..."
    try {
        $out = & ollama stop heretic-qwen3-4b:latest 2>&1 | Out-String
        if ($LASTEXITCODE -eq 0) {
            Write-GuiLog "Unloaded heretic-qwen3-4b:latest from Ollama to free VRAM/RAM."
            $LblVerdict.Text = "Ollama model unloaded. Re-check free RAM in header, then test :1339 launch."
        } else {
            Write-GuiLog "Ollama returned: $($out.Trim())"
        }
    } catch {
        Write-GuiLog "Failed to invoke ollama CLI: $($_.Exception.Message)"
    }
    Update-ProcessGrid
})

$BtnKillOrphans.Add_Click({
    $targets = Get-Process -Name "llama-server","llama-cli" -ErrorAction SilentlyContinue
    if (-not $targets) {
        Write-GuiLog "No running llama-server / llama-cli processes found."
    } else {
        foreach ($t in $targets) {
            Stop-Process -Id $t.Id -Force -ErrorAction SilentlyContinue
            Write-GuiLog "Terminated orphaned process: $($t.ProcessName) (PID $($t.Id))"
        }
    }
    Update-ProcessGrid
})

$BtnAutoFind.Add_Click({ Find-1339Launcher })

$BtnCopyLog.Add_Click({
    [System.Windows.Clipboard]::SetText($TxtLog.Text)
    $LblVerdict.Text = "Diagnostic log copied to clipboard."
})

$BtnStopTest.Add_Click({
    Stop-BenchProcess
    $LblVerdict.Text = "Benchmark stopped manually."
})

$BtnLaunchTest.Add_Click({
    $cmdRaw = $TxtCommand.Text.Trim()
    if ([string]::IsNullOrWhiteSpace($cmdRaw)) {
        Write-GuiLog "ERROR: Command box is empty. Click Auto-Locate or paste your :1339 command."
        return
    }
    Stop-BenchProcess
    Write-GuiLog "============================================================"
    Write-GuiLog "STARTING COLD-LOAD BENCHMARK: $cmdRaw"
    Write-GuiLog "Polling http://127.0.0.1:1339/v1/models against JARVIS 150.0s cutoff..."
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = "cmd.exe"
        $psi.Arguments = "/c $cmdRaw"
        $psi.UseShellExecute = $false
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.CreateNoWindow = $true

        $proc = New-Object System.Diagnostics.Process
        $proc.StartInfo = $psi
        $proc.EnableRaisingEvents = $true

        $q = $script:LogQueue
        $outHandler = [System.Diagnostics.DataReceivedEventHandler]{
            param($sender, $e)
            if (-not [string]::IsNullOrEmpty($e.Data)) { $q.Enqueue("[OUT] " + $e.Data) }
        }
        $errHandler = [System.Diagnostics.DataReceivedEventHandler]{
            param($sender, $e)
            if (-not [string]::IsNullOrEmpty($e.Data)) { $q.Enqueue("[ERR] " + $e.Data) }
        }
        $proc.add_OutputDataReceived($outHandler)
        $proc.add_ErrorDataReceived($errHandler)

        [void]$proc.Start()
        $proc.BeginOutputReadLine()
        $proc.BeginErrorReadLine()

        $script:ManagedProc = $proc
        $script:ModelReady = $false
        $script:BenchmarkSW = [System.Diagnostics.Stopwatch]::StartNew()
        $script:BenchmarkActive = $true
        $LblVerdict.Text = "Benchmark running... watching stdout/stderr and probing :1339/v1/models."
    } catch {
        Write-GuiLog "LAUNCH EXCEPTION: $($_.Exception.Message)"
        $LblVerdict.Text = "Failed to spawn process. Check command syntax."
    }
})

# Main Telemetry & Probe Timer
$UiTimer = New-Object System.Windows.Threading.DispatcherTimer
$UiTimer.Interval = [TimeSpan]::FromMilliseconds(800)
$script:TickCount = 0

$UiTimer.Add_Tick({
    $script:TickCount++

    # 1. Drain live stdout/stderr queue
    $line = $null
    $batch = New-Object System.Text.StringBuilder
    $count = 0
    while ($count -lt 40 -and $script:LogQueue.TryDequeue([ref]$line)) {
        [void]$batch.AppendLine($line)
        $count++
    }
    if ($batch.Length -gt 0) {
        $TxtLog.AppendText($batch.ToString())
        $TxtLog.ScrollToEnd()
    }

    # 2. System RAM & Port Status (every ~1.6s)
    if ($script:TickCount % 2 -eq 0) {
        $os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
        if ($os) {
            $totalGB = [math]::Round($os.TotalVisibleMemorySize / 1MB, 2)
            $freeGB  = [math]::Round($os.FreePhysicalMemory / 1MB, 2)
            $usedGB  = [math]::Round($totalGB - $freeGB, 2)
            $ollamaUp = if (Test-TcpPort 11434) { "UP" } else { "FREE" }
            $LblSystemBar.Text = "RAM: $usedGB / $totalGB GB ($freeGB GB Free)   |   Ollama (:11434): $ollamaUp   |   JARVIS Auto-Start Limit: 150.0s"
        }
        $p1339 = Test-TcpPort 1339
        if ($p1339) {
            $LblPortStatus.Text = ":1339 = LISTENING"
            $LblPortStatus.Foreground = "#3FB950"
        } else {
            $LblPortStatus.Text = ":1339 = FREE"
            $LblPortStatus.Foreground = "#F85149"
        }
    }

    # 3. Active Benchmark Stopwatch & /v1/models Probe
    if ($script:BenchmarkActive -and $script:BenchmarkSW) {
        $elapsed = [math]::Round($script:BenchmarkSW.Elapsed.TotalSeconds, 1)
        $LblTimer.Text = "Cold Load: ${elapsed}s / 150.0s"
        if ($elapsed -gt 75) {
            $LblTimer.Foreground = "#F85149"
        } else {
            $LblTimer.Foreground = "#58A6FF"
        }

        # Check if process exited prematurely
        if ($script:ManagedProc -and $script:ManagedProc.HasExited -and -not $script:ModelReady) {
            $script:BenchmarkActive = $false
            $script:BenchmarkSW.Stop()
            $code = $script:ManagedProc.ExitCode
            Write-GuiLog "VERDICT: Backend process exited prematurely after ${elapsed}s (ExitCode: $code)."
            $LblVerdict.Text = "❌ CRASHED AT ${elapsed}s (Exit $code) - Check [ERR] lines above (missing GGUF path, OOM, or Vulkan init error)."
            $LblVerdict.Foreground = "#F85149"
            Update-ProcessGrid
            return
        }

        # Probe /v1/models if port 1339 is open
        if (Test-TcpPort 1339) {
            try {
                $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:1339/v1/models")
                $req.Timeout = 600
                $resp = $req.GetResponse()
                if ($resp.StatusCode -eq [System.Net.HttpStatusCode]::OK) {
                    $sr = New-Object System.IO.StreamReader($resp.GetResponseStream())
                    $json = $sr.ReadToEnd()
                    $resp.Close()
                    $script:ModelReady = $true
                    $script:BenchmarkActive = $false
                    $script:BenchmarkSW.Stop()
                    Write-GuiLog "SUCCESS! /v1/models responded HTTP 200 in ${elapsed}s -> $json"
                    if ($elapsed -le 75.0) {
                        $LblVerdict.Text = "✅ ONLINE IN ${elapsed}s (Under 150s limit!) - Port :1339 is ready; type 'upgrade' in JARVIS now."
                        $LblVerdict.Foreground = "#3FB950"
                    } else {
                        $LblVerdict.Text = "⚠ ONLINE IN ${elapsed}s (Exceeded 150s JARVIS timeout!) - Increase JARVIS auto-start timeout > $([math]::Ceiling($elapsed + 15))s or unload Ollama first."
                        $LblVerdict.Foreground = "#D29922"
                    }
                    Update-ProcessGrid
                }
            } catch {
                # Server socket open, still loading weights (503 / connection reset)
            }
        }
    }
})

$Window.Add_Loaded({
    Write-GuiLog "Diagnostic GUI initialized."
    Update-ProcessGrid
    Find-1339Launcher
    $UiTimer.Start()
})

$Window.Add_Closing({
    $UiTimer.Stop()
    if ($script:BenchmarkActive -and -not $script:ModelReady) {
        Stop-BenchProcess
    }
})

[void]$Window.ShowDialog()

