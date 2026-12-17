Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$pwshBin = if (Test-Path -LiteralPath 'C:\Program Files\PowerShell\7\pwsh.exe') { # hygiene-ok: standard PowerShell 7 install location, guarded by the Get-Command fallback below
    'C:\Program Files\PowerShell\7\pwsh.exe' # hygiene-ok: standard PowerShell 7 install location
} elseif ($null -ne (Get-Command pwsh.exe -ErrorAction SilentlyContinue)) {
    (Get-Command pwsh.exe).Source
} else {
    throw 'pwsh.exe not found'
}

$isSta = [System.Threading.Thread]::CurrentThread.GetApartmentState() -eq [System.Threading.ApartmentState]::STA
if (-not $isSta) {
    Start-Process -FilePath $pwshBin -WorkingDirectory (Split-Path -Parent $PSCommandPath) -ArgumentList "-STA -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    return
}

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms, System.Drawing

$StackDir  = Join-Path $env:USERPROFILE 'ShamimStack'
$CrashLog  = Join-Path $StackDir 'hud-crash.log'
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$ApiBase   = 'http://127.0.0.1:8771'

$notifyIcon = New-Object System.Windows.Forms.NotifyIcon
$contextMenu = New-Object System.Windows.Forms.ContextMenuStrip

try {
    [xml]$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="ShamimStack Jarvis Agent"
        Width="560" MinWidth="520" MaxWidth="760"
        MinHeight="600" MaxHeight="880"
        SizeToContent="Height" WindowStyle="None" AllowsTransparency="True"
        Background="Transparent" Topmost="True" ShowInTaskbar="True"
        ResizeMode="CanResizeWithGrip" WindowStartupLocation="Manual"
        FontFamily="Segoe UI" TextOptions.TextFormattingMode="Display"
        TextOptions.TextRenderingMode="ClearType" UseLayoutRounding="True" SnapsToDevicePixels="True">

    <Window.Resources>
        <!-- Core palette and glass -->
        <LinearGradientBrush x:Key="PanelGlass" StartPoint="0,0" EndPoint="0,1">
            <GradientStop Color="#F2070E1C" Offset="0"/>
            <GradientStop Color="#F20A1426" Offset="0.5"/>
            <GradientStop Color="#F2060A16" Offset="1"/>
        </LinearGradientBrush>

        <LinearGradientBrush x:Key="FrameStroke" StartPoint="0,0" EndPoint="1,1">
            <GradientStop Color="#CC00E5FF" Offset="0"/>
            <GradientStop Color="#5500E5FF" Offset="0.5"/>
            <GradientStop Color="#AA3B82F6" Offset="1"/>
        </LinearGradientBrush>

        <LinearGradientBrush x:Key="CardGlass" StartPoint="0,0" EndPoint="0,1">
            <GradientStop Color="#CC0C1830" Offset="0"/>
            <GradientStop Color="#CC0A1326" Offset="1"/>
        </LinearGradientBrush>

        <LinearGradientBrush x:Key="ArcCyan" StartPoint="0,0" EndPoint="1,1">
            <GradientStop Color="#FF22D3EE" Offset="0"/>
            <GradientStop Color="#FF00E5FF" Offset="1"/>
        </LinearGradientBrush>

        <SolidColorBrush x:Key="Ink" Color="#FFE6EDF3"/>
        <SolidColorBrush x:Key="InkMuted" Color="#FF8DA2B5"/>

        <!-- Sophisticated button chrome: translucent, rounded, hover glow -->
        <Style TargetType="Button">
            <Setter Property="Foreground" Value="#FFE6EDF3"/>
            <Setter Property="BorderThickness" Value="1"/>
            <Setter Property="BorderBrush" Value="#3348617A"/>
            <Setter Property="FontFamily" Value="Consolas"/>
            <Setter Property="FontSize" Value="11"/>
            <Setter Property="FontWeight" Value="SemiBold"/>
            <Setter Property="SnapsToDevicePixels" Value="True"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="Button">
                        <Border x:Name="Chrome" CornerRadius="6"
                                Background="{TemplateBinding Background}"
                                BorderBrush="{TemplateBinding BorderBrush}"
                                BorderThickness="{TemplateBinding BorderThickness}"
                                Padding="{TemplateBinding Padding}">
                            <Border.Effect>
                                <DropShadowEffect x:Name="Glow" Color="#FF00E5FF" BlurRadius="0" ShadowDepth="0" Opacity="0"/>
                            </Border.Effect>
                            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsMouseOver" Value="True">
                                <Setter TargetName="Chrome" Property="BorderBrush" Value="#AA00E5FF"/>
                                <Trigger.EnterActions>
                                    <BeginStoryboard>
                                        <Storyboard>
                                            <DoubleAnimation Storyboard.TargetName="Glow" Storyboard.TargetProperty="BlurRadius" To="12" Duration="0:0:0.18"/>
                                            <DoubleAnimation Storyboard.TargetName="Glow" Storyboard.TargetProperty="Opacity" To="0.75" Duration="0:0:0.18"/>
                                        </Storyboard>
                                    </BeginStoryboard>
                                </Trigger.EnterActions>
                                <Trigger.ExitActions>
                                    <BeginStoryboard>
                                        <Storyboard>
                                            <DoubleAnimation Storyboard.TargetName="Glow" Storyboard.TargetProperty="BlurRadius" To="0" Duration="0:0:0.25"/>
                                            <DoubleAnimation Storyboard.TargetName="Glow" Storyboard.TargetProperty="Opacity" To="0" Duration="0:0:0.25"/>
                                        </Storyboard>
                                    </BeginStoryboard>
                                </Trigger.ExitActions>
                            </Trigger>
                            <Trigger Property="IsPressed" Value="True">
                                <Setter TargetName="Chrome" Property="RenderTransform">
                                    <Setter.Value>
                                        <ScaleTransform ScaleX="0.97" ScaleY="0.97"/>
                                    </Setter.Value>
                                </Setter>
                                <Setter TargetName="Chrome" Property="RenderTransformOrigin" Value="0.5,0.5"/>
                            </Trigger>
                            <Trigger Property="IsEnabled" Value="False">
                                <Setter TargetName="Chrome" Property="Opacity" Value="0.45"/>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>

        <!-- Rounded field chrome for text boxes -->
        <Style TargetType="TextBox">
            <Setter Property="Foreground" Value="#FFF1F5FB"/>
            <Setter Property="CaretBrush" Value="#FF00E5FF"/>
            <Setter Property="BorderThickness" Value="1"/>
            <Setter Property="SelectionBrush" Value="#5500E5FF"/>
            <Setter Property="Template">
                <Setter.Value>
                    <ControlTemplate TargetType="TextBox">
                        <Border x:Name="Field" CornerRadius="6"
                                Background="{TemplateBinding Background}"
                                BorderBrush="{TemplateBinding BorderBrush}"
                                BorderThickness="{TemplateBinding BorderThickness}">
                            <ScrollViewer x:Name="PART_ContentHost" Margin="{TemplateBinding Padding}"/>
                        </Border>
                        <ControlTemplate.Triggers>
                            <Trigger Property="IsKeyboardFocusWithin" Value="True">
                                <Setter TargetName="Field" Property="BorderBrush" Value="#AA00E5FF"/>
                                <Setter TargetName="Field" Property="Effect">
                                    <Setter.Value>
                                        <DropShadowEffect Color="#FF00E5FF" BlurRadius="9" ShadowDepth="0" Opacity="0.5"/>
                                    </Setter.Value>
                                </Setter>
                            </Trigger>
                        </ControlTemplate.Triggers>
                    </ControlTemplate>
                </Setter.Value>
            </Setter>
        </Style>
    </Window.Resources>

    <Grid>
        <!-- ===================== FULL HUD ===================== -->
        <Border x:Name="PanelFull" Background="{StaticResource PanelGlass}"
                BorderBrush="{StaticResource FrameStroke}" BorderThickness="1.4" CornerRadius="16" Padding="16">
            <Border.Effect>
                <DropShadowEffect Color="#FF00E5FF" BlurRadius="26" ShadowDepth="0" Opacity="0.28"/>
            </Border.Effect>
            <Grid>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="138"/>
                    <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>

                <!-- Corner bracket accents (span the full content area to pin to panel corners) -->
                <Path Grid.RowSpan="10" Data="M 0,22 L 0,0 L 22,0" Stroke="#CC00E5FF" StrokeThickness="2" HorizontalAlignment="Left" VerticalAlignment="Top" Margin="-6,-6,0,0" IsHitTestVisible="False"/>
                <Path Grid.RowSpan="10" Data="M 0,0 L 22,0 L 22,22" Stroke="#AA3B82F6" StrokeThickness="2" HorizontalAlignment="Right" VerticalAlignment="Top" Margin="0,-6,-6,0" IsHitTestVisible="False"/>
                <Path Grid.RowSpan="10" Data="M 0,0 L 0,22 L 22,22" Stroke="#AA3B82F6" StrokeThickness="2" HorizontalAlignment="Left" VerticalAlignment="Bottom" Margin="-6,0,0,-6" IsHitTestVisible="False"/>
                <Path Grid.RowSpan="10" Data="M 22,0 L 22,22 L 0,22" Stroke="#CC00E5FF" StrokeThickness="2" HorizontalAlignment="Right" VerticalAlignment="Bottom" Margin="0,0,-6,-6" IsHitTestVisible="False"/>

                <!-- Header -->
                <DockPanel Grid.Row="0" Margin="0,0,0,10">
                    <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                        <Button x:Name="BtnSyncWires" Content="SYNC WIRES" Background="#330F766E" Foreground="#99F6E4" BorderBrush="#5514B8A6" Padding="9,4" Margin="0,0,6,0" Cursor="Hand"/>
                        <Button x:Name="BtnDiag1339" Content="DIAG :1339" Background="#331F6FEB" Foreground="#BFD9FF" BorderBrush="#551F6FEB" Padding="9,4" Margin="0,0,6,0" Cursor="Hand" ToolTip="Open Port :1339 Isolation and Cold-Load Benchmarker"/>
                        <Border x:Name="BadgePort1339" Background="#2210223A" BorderBrush="#3348617A" BorderThickness="1" CornerRadius="5" Padding="8,4" Margin="0,0,6,0" VerticalAlignment="Center" ToolTip="Live HTTP /v1/models health and latency on 127.0.0.1:1339"><TextBlock x:Name="TxtBadge1339" Text=":1339 CHECKING" FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#8B949E"/></Border>
                        <Button x:Name="BtnSwitch1339" Content="SWITCH :1339" Background="#2210223A" Foreground="#E6EDF3" BorderBrush="#3348617A" Padding="9,4" Margin="0,0,6,0" Cursor="Hand" ToolTip="Switch between ATC and the standalone model when port 1339 is idle"/>
                        <Button x:Name="BtnGeminiDigest" Content="GEMINI DIGEST" Background="#336E40C9" Foreground="#D6C4FF" BorderBrush="#556E40C9" Padding="9,4" Margin="0,0,6,0" Cursor="Hand" ToolTip="Summarize pending Gemini Takeout days on :1339 and email digest"/>
                        <Button x:Name="BtnHealToggle" Content="HEAL: ON" Background="#33064E3B" Foreground="#34D399" BorderBrush="#5510B981" Padding="9,4" Margin="0,0,6,0" Cursor="Hand"/>
                        <Button x:Name="BtnPin" Content="PIN" Background="#331E3A8A" Foreground="#93C5FD" BorderBrush="#553B82F6" Padding="8,4" Margin="0,0,6,0" Cursor="Hand"/>
                        <Button x:Name="BtnOrbMode" Content="ORB" Background="#33312E81" Foreground="#C4B5FD" BorderBrush="#556E40C9" Padding="8,4" Margin="0,0,6,0" Cursor="Hand"/>
                        <Button x:Name="BtnTrayHide" Content="TRAY" Background="#33334155" Foreground="#E2E8F0" BorderBrush="#5564748B" Padding="8,4" Cursor="Hand"/>
                    </StackPanel>
                    <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
                        <!-- Animated core reticle -->
                        <Grid Width="30" Height="30" Margin="0,0,10,0">
                            <Ellipse Width="28" Height="28" Stroke="#2200E5FF" StrokeThickness="1"/>
                            <Ellipse x:Name="CoreRing" Width="24" Height="24" Stroke="#AA00E5FF" StrokeThickness="1.6"
                                     StrokeDashArray="5 3" RenderTransformOrigin="0.5,0.5">
                                <Ellipse.RenderTransform><RotateTransform Angle="0"/></Ellipse.RenderTransform>
                                <Ellipse.Triggers>
                                    <EventTrigger RoutedEvent="FrameworkElement.Loaded">
                                        <BeginStoryboard>
                                            <Storyboard>
                                                <DoubleAnimation Storyboard.TargetProperty="(UIElement.RenderTransform).(RotateTransform.Angle)"
                                                                 From="0" To="360" Duration="0:0:7" RepeatBehavior="Forever"/>
                                            </Storyboard>
                                        </BeginStoryboard>
                                    </EventTrigger>
                                </Ellipse.Triggers>
                            </Ellipse>
                            <Ellipse x:Name="DotCore" Width="9" Height="9" Fill="#00E5FF" RenderTransformOrigin="0.5,0.5">
                                <Ellipse.Effect><DropShadowEffect Color="#FF00E5FF" BlurRadius="10" ShadowDepth="0" Opacity="0.9"/></Ellipse.Effect>
                                <Ellipse.RenderTransform><ScaleTransform ScaleX="1" ScaleY="1"/></Ellipse.RenderTransform>
                                <Ellipse.Triggers>
                                    <EventTrigger RoutedEvent="FrameworkElement.Loaded">
                                        <BeginStoryboard>
                                            <Storyboard>
                                                <DoubleAnimation Storyboard.TargetProperty="(UIElement.RenderTransform).(ScaleTransform.ScaleX)" From="0.7" To="1.25" Duration="0:0:1.1" AutoReverse="True" RepeatBehavior="Forever"/>
                                                <DoubleAnimation Storyboard.TargetProperty="(UIElement.RenderTransform).(ScaleTransform.ScaleY)" From="0.7" To="1.25" Duration="0:0:1.1" AutoReverse="True" RepeatBehavior="Forever"/>
                                            </Storyboard>
                                        </BeginStoryboard>
                                    </EventTrigger>
                                </Ellipse.Triggers>
                            </Ellipse>
                        </Grid>
                        <StackPanel VerticalAlignment="Center">
                            <TextBlock Text="SHAMIMSTACK  //  J.A.R.V.I.S" FontFamily="Consolas" FontSize="14" FontWeight="Bold" Foreground="#00E5FF">
                                <TextBlock.Effect><DropShadowEffect Color="#FF00E5FF" BlurRadius="12" ShadowDepth="0" Opacity="0.55"/></TextBlock.Effect>
                            </TextBlock>
                            <TextBlock x:Name="TxtTagline" Text="JUST A RATHER VERY INTELLIGENT SYSTEM" FontFamily="Consolas" FontSize="8.5" FontWeight="Bold" Foreground="#4A6376" Margin="0,1,0,0"/>
                        </StackPanel>
                    </StackPanel>
                </DockPanel>

                <!-- Heartbeat Strip with scanning sweep -->
                <Border Grid.Row="1" Background="#CC081222" BorderBrush="#3348617A" BorderThickness="1" CornerRadius="8" Padding="0" Margin="0,0,0,10" ClipToBounds="True">
                    <Grid>
                        <Rectangle HorizontalAlignment="Left" Width="120" Opacity="0.5" RenderTransformOrigin="0,0">
                            <Rectangle.Fill>
                                <LinearGradientBrush StartPoint="0,0" EndPoint="1,0">
                                    <GradientStop Color="#0000E5FF" Offset="0"/>
                                    <GradientStop Color="#3300E5FF" Offset="0.5"/>
                                    <GradientStop Color="#0000E5FF" Offset="1"/>
                                </LinearGradientBrush>
                            </Rectangle.Fill>
                            <Rectangle.RenderTransform><TranslateTransform X="-120"/></Rectangle.RenderTransform>
                            <Rectangle.Triggers>
                                <EventTrigger RoutedEvent="FrameworkElement.Loaded">
                                    <BeginStoryboard>
                                        <Storyboard>
                                            <DoubleAnimation Storyboard.TargetProperty="(UIElement.RenderTransform).(TranslateTransform.X)" From="-120" To="560" Duration="0:0:3.4" RepeatBehavior="Forever"/>
                                        </Storyboard>
                                    </BeginStoryboard>
                                </EventTrigger>
                            </Rectangle.Triggers>
                        </Rectangle>
                        <DockPanel Margin="10,6">
                            <TextBlock x:Name="TxtHeartClock" DockPanel.Dock="Right" Text="--:--:--"
                                       FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#38BDF8" VerticalAlignment="Center"/>
                            <TextBlock x:Name="TxtHeartPulse" DockPanel.Dock="Left" Text="HEARTBEAT [ LIVE ]  LIVE"
                                       FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#34D399" Margin="0,0,12,0" VerticalAlignment="Center"/>
                            <TextBlock x:Name="TxtHeartIo" Text="W:0 | 0.00/0.00 MB/s"
                                       FontFamily="Consolas" FontSize="11" Foreground="#CBD5E1" TextTrimming="CharacterEllipsis" VerticalAlignment="Center"/>
                        </DockPanel>
                    </Grid>
                </Border>

                <!-- 4 Arc Gauges -->
                <UniformGrid Grid.Row="2" Columns="4" Margin="0,2,0,12">
                    <StackPanel HorizontalAlignment="Center">
                        <Grid Width="86" Height="86">
                            <Ellipse Width="78" Height="78" Stroke="#14233B" StrokeThickness="8"/>
                            <Ellipse Width="60" Height="60" Stroke="#1A2A44" StrokeThickness="1"/>
                            <Path x:Name="ArcCpu" Stroke="{StaticResource ArcCyan}" StrokeThickness="7" StrokeStartLineCap="Round" StrokeEndLineCap="Round">
                                <Path.Effect><DropShadowEffect Color="#FF00E5FF" BlurRadius="8" ShadowDepth="0" Opacity="0.6"/></Path.Effect>
                            </Path>
                            <StackPanel HorizontalAlignment="Center" VerticalAlignment="Center">
                                <TextBlock x:Name="TxtCpu" Text="0%" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="14" FontWeight="Bold" Foreground="#F8FAFC"/>
                                <TextBlock x:Name="TxtCpuMhz" Text="0.0G" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="8" Foreground="#5E7488"/>
                            </StackPanel>
                        </Grid>
                        <TextBlock Text="RYZEN CPU" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="10" FontWeight="Bold" Foreground="#94A3B8" Margin="0,2,0,0"/>
                    </StackPanel>
                    <StackPanel HorizontalAlignment="Center">
                        <Grid Width="86" Height="86">
                            <Ellipse Width="78" Height="78" Stroke="#14233B" StrokeThickness="8"/>
                            <Ellipse Width="60" Height="60" Stroke="#1A2A44" StrokeThickness="1"/>
                            <Path x:Name="ArcGpu" Stroke="#A855F7" StrokeThickness="7" StrokeStartLineCap="Round" StrokeEndLineCap="Round">
                                <Path.Effect><DropShadowEffect Color="#FFA855F7" BlurRadius="8" ShadowDepth="0" Opacity="0.6"/></Path.Effect>
                            </Path>
                            <TextBlock x:Name="TxtGpu" Text="0%" HorizontalAlignment="Center" VerticalAlignment="Center" FontFamily="Consolas" FontSize="14" FontWeight="Bold" Foreground="#F8FAFC"/>
                        </Grid>
                        <TextBlock Text="780M GPU" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="10" FontWeight="Bold" Foreground="#94A3B8" Margin="0,2,0,0"/>
                    </StackPanel>
                    <StackPanel HorizontalAlignment="Center">
                        <Grid Width="86" Height="86">
                            <Ellipse Width="78" Height="78" Stroke="#14233B" StrokeThickness="8"/>
                            <Ellipse Width="60" Height="60" Stroke="#1A2A44" StrokeThickness="1"/>
                            <Path x:Name="ArcRam" Stroke="#3B82F6" StrokeThickness="7" StrokeStartLineCap="Round" StrokeEndLineCap="Round">
                                <Path.Effect><DropShadowEffect Color="#FF3B82F6" BlurRadius="8" ShadowDepth="0" Opacity="0.6"/></Path.Effect>
                            </Path>
                            <TextBlock x:Name="TxtRam" Text="0%" HorizontalAlignment="Center" VerticalAlignment="Center" FontFamily="Consolas" FontSize="14" FontWeight="Bold" Foreground="#F8FAFC"/>
                        </Grid>
                        <TextBlock Text="UNIFIED RAM" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="10" FontWeight="Bold" Foreground="#94A3B8" Margin="0,2,0,0"/>
                    </StackPanel>
                    <StackPanel HorizontalAlignment="Center">
                        <Grid Width="86" Height="86">
                            <Ellipse Width="78" Height="78" Stroke="#14233B" StrokeThickness="8"/>
                            <Ellipse Width="60" Height="60" Stroke="#1A2A44" StrokeThickness="1"/>
                            <Path x:Name="ArcMl" Stroke="#10B981" StrokeThickness="7" StrokeStartLineCap="Round" StrokeEndLineCap="Round">
                                <Path.Effect><DropShadowEffect Color="#FF10B981" BlurRadius="8" ShadowDepth="0" Opacity="0.6"/></Path.Effect>
                            </Path>
                            <TextBlock x:Name="TxtMl" Text="100" HorizontalAlignment="Center" VerticalAlignment="Center" FontFamily="Consolas" FontSize="14" FontWeight="Bold" Foreground="#34D399"/>
                        </Grid>
                        <TextBlock x:Name="TxtMlLabel" Text="ML NOMINAL" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="10" FontWeight="Bold" Foreground="#34D399" Margin="0,2,0,0"/>
                    </StackPanel>
                </UniformGrid>

                <!-- Telemetry: Memory, Clock & Power -->
                <Border Grid.Row="3" Background="{StaticResource CardGlass}" BorderBrush="#2248617A" BorderThickness="1" CornerRadius="9" Padding="12,9" Margin="0,0,0,10">
                    <Grid>
                        <Grid.ColumnDefinitions>
                            <ColumnDefinition Width="*"/>
                            <ColumnDefinition Width="*"/>
                        </Grid.ColumnDefinitions>
                        <StackPanel Grid.Column="0">
                            <TextBlock x:Name="TxtVram" Text="VRAM: 0.0D / 0.0S GB" FontFamily="Consolas" FontSize="11.5" Foreground="#E2E8F0"/>
                            <TextBlock x:Name="TxtWsl"  Text="RAM: 0/0G | WSL: 0.0G" FontFamily="Consolas" FontSize="11.5" Foreground="#94A3B8" Margin="0,4,0,0"/>
                            <TextBlock x:Name="TxtClock" Text="CLOCK: 0.00 GHz" FontFamily="Consolas" FontSize="11.5" Foreground="#94A3B8" Margin="0,4,0,0"/>
                        </StackPanel>
                        <StackPanel Grid.Column="1" HorizontalAlignment="Right">
                            <TextBlock x:Name="TxtPower" Text="AC 100%" FontFamily="Consolas" FontSize="11.5" Foreground="#34D399" HorizontalAlignment="Right"/>
                            <TextBlock x:Name="TxtWifi"  Text="WI-FI: OK" FontFamily="Consolas" FontSize="11.5" Foreground="#38BDF8" HorizontalAlignment="Right" Margin="0,4,0,0"/>
                            <TextBlock x:Name="TxtLink"  Text="LINK: SYNCING" FontFamily="Consolas" FontSize="11.5" Foreground="#64748B" HorizontalAlignment="Right" Margin="0,4,0,0"/>
                        </StackPanel>
                    </Grid>
                </Border>

                <!-- System Diagnostics / Anomaly readout -->
                <Border Grid.Row="4" Background="{StaticResource CardGlass}" BorderBrush="#2248617A" BorderThickness="1" CornerRadius="9" Padding="12,8" Margin="0,0,0,10">
                    <DockPanel>
                        <TextBlock x:Name="TxtMlSamples" DockPanel.Dock="Right" Text="0 SMP" FontFamily="Consolas" FontSize="10.5" FontWeight="Bold" Foreground="#5E7488" VerticalAlignment="Center"/>
                        <TextBlock Text="DIAGNOSTICS" DockPanel.Dock="Left" FontFamily="Consolas" FontSize="10.5" FontWeight="Bold" Foreground="#64748B" Margin="0,0,10,0" VerticalAlignment="Center"/>
                        <TextBlock x:Name="TxtAnomaly" Text="ALL SYSTEMS NOMINAL" FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#34D399" TextTrimming="CharacterEllipsis" VerticalAlignment="Center"/>
                    </DockPanel>
                </Border>

                <!-- Ollama, Gateways & Fleet -->
                <Border Grid.Row="5" Background="{StaticResource CardGlass}" BorderBrush="#2248617A" BorderThickness="1" CornerRadius="9" Padding="12,9" Margin="0,0,0,10">
                    <StackPanel>
                        <DockPanel Margin="0,0,0,5">
                            <TextBlock x:Name="TxtOllamaGpu" DockPanel.Dock="Right" Text="OFFLINE" FontFamily="Consolas" FontSize="11.5" FontWeight="Bold" Foreground="#FBBF24"/>
                            <TextBlock x:Name="TxtOllamaModel" Text="OLLAMA: Idle" FontFamily="Consolas" FontSize="11.5" Foreground="#E2E8F0" TextTrimming="CharacterEllipsis"/>
                        </DockPanel>
                        <DockPanel Margin="0,0,0,7">
                            <TextBlock x:Name="TxtPort1339" DockPanel.Dock="Right" Text="1339: FREE" FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#C4B5FD"/>
                            <TextBlock x:Name="TxtGate3001" Text=":3001: -- | :31415: --" FontFamily="Consolas" FontSize="11" Foreground="#94A3B8"/>
                        </DockPanel>
                        <Grid>
                            <Grid.ColumnDefinitions>
                                <ColumnDefinition Width="*"/>
                                <ColumnDefinition Width="*"/>
                            </Grid.ColumnDefinitions>
                            <StackPanel Grid.Column="0" Orientation="Horizontal">
                                <Ellipse x:Name="DotA56" Width="9" Height="9" Fill="#64748B" Margin="0,0,7,0"/>
                                <TextBlock x:Name="TxtA56" Text="A56 (.118)" FontFamily="Consolas" FontSize="11.5" Foreground="#CBD5E1"/>
                            </StackPanel>
                            <StackPanel Grid.Column="1" Orientation="Horizontal" HorizontalAlignment="Right">
                                <Ellipse x:Name="DotS22" Width="9" Height="9" Fill="#64748B" Margin="0,0,7,0"/>
                                <TextBlock x:Name="TxtS22" Text="S22U (.40)" FontFamily="Consolas" FontSize="11.5" Foreground="#CBD5E1"/>
                            </StackPanel>
                        </Grid>
                    </StackPanel>
                </Border>

                <!-- Tier 1 Approval -->
                <Border Grid.Row="6" x:Name="PanelApproval" Visibility="Collapsed" Background="#3B2405" BorderBrush="#F59E0B" BorderThickness="1" CornerRadius="9" Padding="11" Margin="0,0,0,10">
                    <StackPanel>
                        <TextBlock x:Name="TxtApprovalTitle" Text="TIER-1 APPROVAL REQUIRED" FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#FCD34D"/>
                        <TextBlock x:Name="TxtApprovalDesc" Text="" FontSize="11" Foreground="#FEF3C7" TextWrapping="Wrap" Margin="0,2,0,6"/>
                        <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
                            <Button x:Name="BtnApprove" Content="APPROVE" Background="#059669" Foreground="White" BorderBrush="#5510B981" Padding="12,5" Margin="0,0,6,0" Cursor="Hand"/>
                            <Button x:Name="BtnDismiss" Content="DISMISS" Background="#475569" Foreground="White" BorderBrush="#5564748B" Padding="12,5" Cursor="Hand"/>
                        </StackPanel>
                    </StackPanel>
                </Border>

                <!-- Prompt & Buttons -->
                <Grid Grid.Row="7" Margin="0,0,0,8">
                    <Grid.ColumnDefinitions>
                        <ColumnDefinition Width="*"/>
                        <ColumnDefinition Width="Auto"/>
                        <ColumnDefinition Width="Auto"/>
                    </Grid.ColumnDefinitions>
                    <TextBox x:Name="TxtPrompt" Grid.Column="0" Background="#CC081222" BorderBrush="#3348617A"
                             Padding="9,7" FontFamily="Consolas" FontSize="12" Text="Ask Jarvis (local Ollama)..."/>
                    <Button x:Name="BtnAsk" Grid.Column="1" Content="ASK" Background="#0284C7" Foreground="White" BorderBrush="#5538BDF8" Padding="14,7" Margin="6,0,0,0" Cursor="Hand"/>
                    <Button x:Name="BtnCopyReply" Grid.Column="2" Content="COPY" Background="#1E293B" Foreground="#E2E8F0" BorderBrush="#5564748B" Padding="11,7" Margin="6,0,0,0" Cursor="Hand"/>
                </Grid>

                <!-- Selectable, Copyable Reply Box -->
                <TextBox x:Name="TxtJarvisReply" Grid.Row="8" IsReadOnly="True" TextWrapping="Wrap"
                         VerticalScrollBarVisibility="Auto" Background="#CC040A16" Foreground="#9FD0FF"
                         BorderBrush="#2248617A" BorderThickness="1" Padding="9,7" FontFamily="Consolas"
                         FontSize="11.5" Margin="0,0,0,8"
                         Text="Ready. Click SYNC WIRES to reconcile ports, ADB fleet, MCP and ReMoni wires, or ask Jarvis and click COPY."/>

                <TextBlock Grid.Row="9" x:Name="TxtAudit" Text="Audit: Ready" FontFamily="Consolas" FontSize="10" Foreground="#5E7488" TextTrimming="CharacterEllipsis"/>
            </Grid>
        </Border>

        <!-- ===================== ARC-REACTOR ORB ===================== -->
        <Grid x:Name="PanelOrb" Visibility="Collapsed" Width="108" Height="108" Cursor="Hand">
            <Ellipse Width="104" Height="104" Fill="#F0060C18"/>
            <Ellipse x:Name="OrbOuter" Width="100" Height="100" Stroke="#00E5FF" StrokeThickness="2.4">
                <Ellipse.Effect><DropShadowEffect Color="#FF00E5FF" BlurRadius="22" ShadowDepth="0" Opacity="0.7"/></Ellipse.Effect>
            </Ellipse>
            <!-- Rotating outer reticle -->
            <Ellipse Width="90" Height="90" Stroke="#6600E5FF" StrokeThickness="2" StrokeDashArray="2 6" RenderTransformOrigin="0.5,0.5">
                <Ellipse.RenderTransform><RotateTransform Angle="0"/></Ellipse.RenderTransform>
                <Ellipse.Triggers>
                    <EventTrigger RoutedEvent="FrameworkElement.Loaded">
                        <BeginStoryboard><Storyboard>
                            <DoubleAnimation Storyboard.TargetProperty="(UIElement.RenderTransform).(RotateTransform.Angle)" From="0" To="360" Duration="0:0:12" RepeatBehavior="Forever"/>
                        </Storyboard></BeginStoryboard>
                    </EventTrigger>
                </Ellipse.Triggers>
            </Ellipse>
            <!-- Counter-rotating inner reticle -->
            <Ellipse Width="70" Height="70" Stroke="#55A855F7" StrokeThickness="1.6" StrokeDashArray="8 5" RenderTransformOrigin="0.5,0.5">
                <Ellipse.RenderTransform><RotateTransform Angle="0"/></Ellipse.RenderTransform>
                <Ellipse.Triggers>
                    <EventTrigger RoutedEvent="FrameworkElement.Loaded">
                        <BeginStoryboard><Storyboard>
                            <DoubleAnimation Storyboard.TargetProperty="(UIElement.RenderTransform).(RotateTransform.Angle)" From="360" To="0" Duration="0:0:9" RepeatBehavior="Forever"/>
                        </Storyboard></BeginStoryboard>
                    </EventTrigger>
                </Ellipse.Triggers>
            </Ellipse>
            <Ellipse Width="52" Height="52" Stroke="#3300E5FF" StrokeThickness="1"/>
            <StackPanel HorizontalAlignment="Center" VerticalAlignment="Center">
                <TextBlock Text="JARVIS" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="11" FontWeight="Bold" Foreground="#00E5FF"/>
                <TextBlock x:Name="TxtOrbStat" Text="100%" HorizontalAlignment="Center" FontFamily="Consolas" FontSize="13" FontWeight="Bold" Foreground="#34D399"/>
            </StackPanel>
        </Grid>
    </Grid>
</Window>
"@

    $reader = New-Object System.Xml.XmlNodeReader $xaml
    $window = [Windows.Markup.XamlReader]::Load($reader)

    $workArea = [System.Windows.SystemParameters]::WorkArea
    $window.Left = [Math]::Max(24.0, $workArea.Right - 544.0)
    $window.Top  = [Math]::Max(24.0, $workArea.Top + 28.0)

    $PanelFull        = $window.FindName('PanelFull')
    $PanelOrb         = $window.FindName('PanelOrb')
    $OrbOuter         = $window.FindName('OrbOuter')
    $TxtOrbStat       = $window.FindName('TxtOrbStat')
    $DotCore          = $window.FindName('DotCore')
    $TxtHeartPulse    = $window.FindName('TxtHeartPulse')
    $TxtHeartIo       = $window.FindName('TxtHeartIo')
    $TxtHeartClock    = $window.FindName('TxtHeartClock')
    $BtnSyncWires     = $window.FindName('BtnSyncWires')
    $BtnHealToggle    = $window.FindName('BtnHealToggle')
    $BtnPin           = $window.FindName('BtnPin')
    $BtnOrbMode       = $window.FindName('BtnOrbMode')
    $BtnTrayHide      = $window.FindName('BtnTrayHide')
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
    $BtnCopyReply     = $window.FindName('BtnCopyReply')
    $TxtJarvisReply   = $window.FindName('TxtJarvisReply')
    $TxtAudit         = $window.FindName('TxtAudit')
    $TxtCpuMhz        = $window.FindName('TxtCpuMhz')
    $TxtClock         = $window.FindName('TxtClock')
    $TxtLink          = $window.FindName('TxtLink')
    $TxtAnomaly       = $window.FindName('TxtAnomaly')
    $TxtMlSamples     = $window.FindName('TxtMlSamples')

    # Taskbar Tray Icon setup
    $bmp = New-Object System.Drawing.Bitmap 16, 16
    $gfx = [System.Drawing.Graphics]::FromImage($bmp)
    $gfx.Clear([System.Drawing.Color]::FromArgb(255, 7, 13, 25))
    $pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(255, 0, 240, 255)), 2
    $gfx.DrawEllipse($pen, 2, 2, 12, 12)
    $hIcon = $bmp.GetHicon()
    $notifyIcon.Icon = [System.Drawing.Icon]::FromHandle($hIcon)
    $notifyIcon.Text = 'ShamimStack Jarvis Agent'
    $notifyIcon.Visible = $true

    $itemShow = $contextMenu.Items.Add('Show / Focus HUD')
    $itemOrb  = $contextMenu.Items.Add('Toggle Floating Orb')
    $itemSync = $contextMenu.Items.Add('Sync All Wires')
    $itemCopy = $contextMenu.Items.Add('Copy Last Reply')
    $null = $contextMenu.Items.Add('-')
    $itemExit = $contextMenu.Items.Add('Quit Agent')
    $notifyIcon.ContextMenuStrip = $contextMenu

    $showHudAction = {

        $window.Show()
        $window.WindowState = 'Normal'
        $PanelOrb.Visibility  = 'Collapsed'
        $PanelFull.Visibility = 'Visible'
        $window.Activate()
    }

    $syncWiresAction = {
        $TxtJarvisReply.Text = 'Synchronizing wires (ports, fleet ADB, MCP, ReMoni)...'
        try {
            $res = Invoke-RestMethod -Uri "$ApiBase/sync-wires" -Method Post -TimeoutSec 15
            $summary = if ($res.summary) { [string]$res.summary } elseif ($res.reply) { [string]$res.reply } else { 'Wire sync complete.' }
            $TxtJarvisReply.Text = $summary
            $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Wire sync complete."
        } catch {
            $TxtJarvisReply.Text = "Wire sync error: $($_.Exception.Message)"
        }
    }

    $itemShow.Add_Click($showHudAction)
    $itemOrb.Add_Click({

        $window.Show()
        $PanelFull.Visibility = 'Collapsed'
        $PanelOrb.Visibility  = 'Visible'
    })
    $itemSync.Add_Click($syncWiresAction)
    $itemCopy.Add_Click({
        try { [System.Windows.Clipboard]::SetText([string]$TxtJarvisReply.Text) } catch {}
    })
    $itemExit.Add_Click({
        $notifyIcon.Visible = $false
        $notifyIcon.Dispose()
        $window.Close()
    })
    $notifyIcon.Add_DoubleClick($showHudAction)

    $heartGlyph = [char]0x2665
    $script:HeartFrames = @(
        "[ $heartGlyph     ]", "[  $heartGlyph    ]", "[   $heartGlyph   ]",
        "[    $heartGlyph  ]", "[     $heartGlyph ]", "[    $heartGlyph  ]",
        "[   $heartGlyph   ]", "[  $heartGlyph    ]"
    )
    $script:HeartIdx = 0
    $script:HeartSw = [Diagnostics.Stopwatch]::StartNew()
    $script:PrevTime = $script:HeartSw.Elapsed.TotalSeconds
    $script:PrevReadMB = $null
    $script:PrevWriteMB = $null
    $script:CurrentApprovalId = $null
    $script:AskPS = $null
    $script:AskAsync = $null

    function Set-ArcGeometry {
        param($PathCtrl, [double]$Percent, [double]$Radius = 34, [double]$Center = 41)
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

    function Set-Brush([string]$Hex) {
        return (New-Object System.Windows.Media.BrushConverter).ConvertFromString($Hex)
    }

    function Update-Heartbeat {
        $frame = $script:HeartFrames[$script:HeartIdx % $script:HeartFrames.Count]
        $script:HeartIdx++
        $TxtHeartPulse.Text = "HEARTBEAT $frame  LIVE"
        $TxtHeartClock.Text = Get-Date -Format 'HH:mm:ss'
        try {
            $filter = "Name LIKE '%docker%' OR Name='ollama.exe' OR Name='adb.exe' OR Name='git.exe' OR Name='python.exe' OR Name='rclone.exe' OR Name='llama-server.exe'"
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
    $BtnTrayHide.Add_Click({ $window.Hide() })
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
    $BtnSyncWires.Add_Click($syncWiresAction)
    $BtnCopyReply.Add_Click({
        try {
            $txt = [string]$TxtJarvisReply.Text
            if (-not [string]::IsNullOrWhiteSpace($txt)) {
                [System.Windows.Clipboard]::SetText($txt)
                $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Copied Jarvis reply to clipboard."
            }
        } catch {
            $TxtAudit.Text = "Copy failed: $($_.Exception.Message)"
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
                $res = Invoke-RestMethod -Uri "$Url/ask" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 45
                return $res.reply
            } catch { return "Error: $($_.Exception.Message)" }
        }).AddArgument($ApiBase).AddArgument($q)
        $script:AskPS    = $ps
        $script:AskAsync = $ps.BeginInvoke()
    })

    $timer = New-Object System.Windows.Threading.DispatcherTimer
    $timer.Interval = [TimeSpan]::FromSeconds(2)
    $timer.Add_Tick({
        Update-Heartbeat

        if ($null -ne $script:AskAsync -and $script:AskAsync.IsCompleted) {
            try {
                $reply = [string]($script:AskPS.EndInvoke($script:AskAsync) | Select-Object -Last 1)
                if (-not [string]::IsNullOrWhiteSpace($reply)) {
                    $TxtJarvisReply.Text = $reply.Trim()
                    $TxtJarvisReply.ScrollToHome()
                    $TxtAudit.Text = "[$(Get-Date -Format 'HH:mm:ss')] Jarvis replied ($($reply.Length) chars)."
                } else {
                    $TxtJarvisReply.Text = 'Jarvis returned an empty reply.'
                }
            }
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
            $notifyIcon.Text = "Jarvis ML $([Math]::Round($s.ml.health))% ($($s.ml.status))"

            # CPU clock readout (under the CPU gauge and in the telemetry line)
            $cpuGhz = [Math]::Round(([double]$s.cpu_mhz / 1000.0), 2)
            if ($TxtCpuMhz) { $TxtCpuMhz.Text = ("{0:0.0}G" -f $cpuGhz) }
            if ($TxtClock)  { $TxtClock.Text  = ("CLOCK: {0:0.00} GHz" -f $cpuGhz) }

            # Link freshness: how stale is the telemetry snapshot
            if ($TxtLink) {
                $ageSec = [Math]::Max(0, [int]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 - [double]$s.timestamp))
                if ($ageSec -le 4) {
                    $TxtLink.Text = "LINK: LIVE ${ageSec}s"
                    $TxtLink.Foreground = Set-Brush '#34D399'
                } elseif ($ageSec -le 15) {
                    $TxtLink.Text = "LINK: LAGGING ${ageSec}s"
                    $TxtLink.Foreground = Set-Brush '#FBBF24'
                } else {
                    $TxtLink.Text = "LINK: STALE ${ageSec}s"
                    $TxtLink.Foreground = Set-Brush '#F87171'
                }
            }

            # Diagnostics: ML anomaly feed and sample count
            if ($TxtMlSamples) { $TxtMlSamples.Text = "$([int]$s.ml.samples) SMP" }
            if ($TxtAnomaly) {
                $anoms = @($s.ml.anomalies)
                if ($anoms.Count -gt 0) {
                    $TxtAnomaly.Text = (($anoms | Select-Object -First 3) -join '  |  ').ToUpper()
                    $TxtAnomaly.Foreground = Set-Brush '#FBBF24'
                } else {
                    $TxtAnomaly.Text = 'ALL SYSTEMS NOMINAL'
                    $TxtAnomaly.Foreground = Set-Brush '#34D399'
                }
            }

            $mlColor = switch ($s.ml.status) {
                'NOMINAL'     { '#10B981' }
                'CALIBRATING' { '#00E5FF' }
                'WATCH'       { '#F59E0B' }
                default       { '#EF4444' }
            }
            $ArcMl.Stroke = Set-Brush $mlColor
            $TxtMlLabel.Text = "ML $($s.ml.status)"
            $TxtMlLabel.Foreground = Set-Brush $mlColor
            $DotCore.Fill = Set-Brush $mlColor
            $OrbOuter.Stroke = Set-Brush $mlColor

            $TxtVram.Text  = "VRAM: $($s.vram_ded_gb)D / $($s.vram_shr_gb)S GB"
            $TxtWsl.Text   = "RAM: $($s.ram_used_gb)/$($s.ram_total_gb)G | WSL: $($s.vmmem_gb)G"
            $TxtPower.Text = "$(if ($s.ac_plugged) { 'AC' } else { 'BAT' }) $($s.battery_pct)%"
            $TxtWifi.Text  = if ($s.wifi_apipa) { 'WI-FI: APIPA DROP' } else { 'WI-FI: OK' }

            $p3001Lbl  = if ($s.freellmapi_3001) { 'UP' } else { 'DOWN' }
            $p31415Lbl = if ($s.port_31415_closed) { 'CLOSED' } else { 'OPEN!' }
            $TxtGate3001.Text = ":3001: $p3001Lbl | :31415: $p31415Lbl"
            $TxtPort1339.Text = "1339: $($s.port_1339_owner)"

            if ($s.ollama.online) {
                $TxtOllamaModel.Text = "OLLAMA: $($s.ollama.model)"
                if ($s.ollama.model -eq 'Idle') {
                    $TxtOllamaGpu.Text = 'VULKAN READY'
                } else {
                    $vg = [Math]::Round([double]$s.ollama.vram_gb, 1)
                    $backend = if ($s.ollama.cpu_fallback) { 'CPU' } else { 'GPU' }
                    $TxtOllamaGpu.Text = "$($s.ollama.gpu_pct)% $backend | ${vg}G"
                }
            } else {
                $TxtOllamaModel.Text = 'OLLAMA: Stopped'
                $TxtOllamaGpu.Text   = 'OFFLINE'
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
        function Sync-JarvisHistory {
        try {
            $hist = Invoke-RestMethod -Uri "$ApiBase/history" -Method Get -TimeoutSec 2
            $entries = @($hist.entries)
            if ($entries.Count -gt 0) {
                $formatted = foreach ($e in $entries) {
                    "[{0}] {1}: {2}" -f $e.ts, $e.role, $e.text
                }
                $TxtJarvisReply.Text = ($formatted -join "`r`n`r`n")
                $TxtJarvisReply.ScrollToEnd()
            }
        } catch {}
    }

    Sync-JarvisHistory

    $timer.Start()
    $window.Add_Closed({
        $timer.Stop()
        $notifyIcon.Visible = $false
        $notifyIcon.Dispose()
    })

# --- Port :1339 Diag GUI, Live Latency Badge & Ollama-Unloading Switcher ---
Add-Type -AssemblyName System.Net.Http -ErrorAction SilentlyContinue
$BtnDiag1339   = $window.FindName("BtnDiag1339")
$BadgePort1339 = $window.FindName("BadgePort1339")
$TxtBadge1339  = $window.FindName("TxtBadge1339")
$BtnSwitch1339 = $window.FindName("BtnSwitch1339")

$OpenPort1339Diagnostics = {
    $diagScript = Join-Path $PSScriptRoot 'ShamimStack-1339-DiagGUI.ps1'
    if (Test-Path -LiteralPath $diagScript -PathType Leaf) {
        $hostExecutable = (Get-Process -Id $PID).Path
        $arguments = '-NoProfile -STA -File "' + $diagScript + '"'
        Start-Process -FilePath $hostExecutable -ArgumentList $arguments
    } else {
        [System.Windows.MessageBox]::Show('The installed port diagnostic script is missing.', 'Missing Diagnostic GUI') | Out-Null
    }
}
if ($BtnDiag1339) {
    $BtnDiag1339.Add_Click($OpenPort1339Diagnostics)
}

if ($BadgePort1339 -and $TxtBadge1339) {
    $script:Http1339 = [System.Net.Http.HttpClient]::new()
    $script:Http1339.Timeout = [TimeSpan]::FromMilliseconds(850)
    $script:Sw1339   = [System.Diagnostics.Stopwatch]::new()
    $script:Task1339 = $null

    $script:TimerBadge1339 = [System.Windows.Threading.DispatcherTimer]::new()
    $script:TimerBadge1339.Interval = [TimeSpan]::FromSeconds(2)

    $script:TimerBadge1339.Add_Tick({
        if ($script:Task1339) {
            if (-not $script:Task1339.IsCompleted) { return }
            $script:Sw1339.Stop()
            $ms = [math]::Round($script:Sw1339.Elapsed.TotalMilliseconds)

            if ($script:Task1339.Status -eq [System.Threading.Tasks.TaskStatus]::RanToCompletion) {
                $resp = $script:Task1339.Result
                if ($resp.IsSuccessStatusCode) {
                    $TxtBadge1339.Text = ":1339 ONLINE • ${ms}ms"
                    $TxtBadge1339.Foreground = "#3FB950"
                    $BadgePort1339.Background = "#12261E"
                    $BadgePort1339.BorderBrush = "#238636"
                } else {
                    $code = [int]$resp.StatusCode
                    $TxtBadge1339.Text = ":1339 LOADING ($code)"
                    $TxtBadge1339.Foreground = "#D29922"
                    $BadgePort1339.Background = "#272115"
                    $BadgePort1339.BorderBrush = "#9E6A03"
                }
                $resp.Dispose()
            } else {
                $errMsg = if ($script:Task1339.Exception) { $script:Task1339.Exception.GetBaseException().Message } else { "" }
                if ($errMsg -match '503|reset|forcibly|empty') {
                    $TxtBadge1339.Text = ":1339 LOADING"
                    $TxtBadge1339.Foreground = "#D29922"
                    $BadgePort1339.Background = "#272115"
                    $BadgePort1339.BorderBrush = "#9E6A03"
                } else {
                    $TxtBadge1339.Text = ":1339 OFFLINE"
                    $TxtBadge1339.Foreground = "#F85149"
                    $BadgePort1339.Background = "#25171C"
                    $BadgePort1339.BorderBrush = "#DA3633"
                }
            }
            $script:Task1339 = $null
        }

        try {
            $script:Sw1339.Restart()
            $script:Task1339 = $script:Http1339.GetAsync("http://127.0.0.1:1339/v1/models")
        } catch {
            $script:Task1339 = $null
        }
    })

    $window.Add_Loaded({ $script:TimerBadge1339.Start() })
    $window.Add_Closing({
        $script:TimerBadge1339.Stop()
        if ($script:Http1339) { $script:Http1339.Dispose() }
    })
}

if ($BtnSwitch1339) {
    $atcBinary = Join-Path $env:LOCALAPPDATA 'atc\atc.exe'
    $llamaBinary = Join-Path $env:LOCALAPPDATA 'llama-cpp-vulkan\llama-server.exe'
    $standaloneLauncher = Join-Path $PSScriptRoot 'Start-Qwen4-1339.ps1'
    $StartStandalone1339 = {
        $hostExe = (Get-Process -Id $PID).Path
        Start-Process -FilePath $hostExe -ArgumentList ('-NoProfile -File "' + $standaloneLauncher + '"') -WindowStyle Hidden
    }

    $GetPort1339Owner = {
        $sockets = @(Get-NetTCPConnection -ErrorAction Stop)
        $listeners = @($sockets | Where-Object { $_.LocalPort -eq 1339 -and $_.State -eq 'Listen' })
        if (-not $listeners) { return @{ Kind = 'Free' } }
        $ids = @($listeners.OwningProcess | Sort-Object -Unique)
        if ($ids.Count -ne 1 -or ($listeners | Where-Object { $_.LocalAddress -notin '127.0.0.1','::1' })) {
            return @{ Kind = 'Unknown' }
        }

        $process = Get-Process -Id $ids[0] -ErrorAction SilentlyContinue
        $kind = switch ($process.Path) {
            $atcBinary { 'ATC' }
            $llamaBinary { 'Standalone' }
            default { 'Unknown' }
        }
        $clients = @($sockets | Where-Object {
            $_.OwningProcess -eq $ids[0] -and $_.LocalPort -in 1338,1339 -and $_.State -eq 'Established'
        })
        return @{ Kind = $kind; Process = $process; ClientCount = $clients.Count }
    }

    $UpdateSwitchLabel = {
        try {
            $state = & $GetPort1339Owner
            $BtnSwitch1339.Content = switch ($state.Kind) {
                'Standalone' { 'Switch :1339 to ATC' }
                'ATC' { 'Switch :1339 to Qwen4' }
                'Free' { 'Start Qwen4 :1339' }
                default { 'Port :1339 in use' }
            }
        } catch { $BtnSwitch1339.Content = 'Check :1339' }
    }

    $window.Add_Loaded({ & $UpdateSwitchLabel })
    $BtnSwitch1339.Add_Click({
        $BtnSwitch1339.IsEnabled = $false
        try {
            $state = & $GetPort1339Owner
            if ($state.Kind -eq 'Unknown') { throw 'Port 1339 belongs to an unrecognized process.' }
            if ($state.ClientCount -gt 0) { throw 'The current server has active clients. Wait for them to finish.' }
            if (-not (Test-Path -LiteralPath $standaloneLauncher -PathType Leaf)) { throw 'The standalone launcher is missing.' }

            if ($state.Kind -eq 'Standalone') {
                if (-not (Test-Path -LiteralPath $atcBinary -PathType Leaf)) { throw 'ATC executable is missing.' }
                $task = Get-ScheduledTask -TaskName 'atc' -ErrorAction SilentlyContinue
                if ($task -and -not $task.Settings.Enabled) { throw 'The ATC scheduled task is disabled.' }

                $latest = & $GetPort1339Owner
                if ($latest.Kind -ne 'Standalone' -or $latest.Process.Id -ne $state.Process.Id -or $latest.ClientCount -gt 0) { throw 'Port ownership or client activity changed.' }
                Stop-Process -InputObject $state.Process -ErrorAction Stop
                if (-not $state.Process.WaitForExit(4000)) { throw 'The standalone server did not release port 1339.' }
                if ((& $GetPort1339Owner).Kind -ne 'Free') { throw 'Port 1339 is busy.' }
                try {
                    if ($task) { Start-ScheduledTask -TaskName 'atc' -ErrorAction Stop }
                    else {
                        & $atcBinary start
                        if ($LASTEXITCODE -ne 0) { throw 'ATC could not start.' }
                    }
                } catch {
                    if ((& $GetPort1339Owner).Kind -eq 'Free') { & $StartStandalone1339 }
                    throw
                }
            } else {
                if ($state.Kind -eq 'ATC') {
                    $data = Join-Path $env:APPDATA 'atomic-chat-cli\data'
                    $status = (& $atcBinary status --data-folder $data 2>&1 | Out-String)
                    if ($LASTEXITCODE -ne 0 -or $status -match '(?m)^download\s+') { throw 'ATC is busy or its status is unavailable.' }
                    $latest = & $GetPort1339Owner
                    if ($latest.Kind -ne 'ATC' -or $latest.Process.Id -ne $state.Process.Id -or $latest.ClientCount -gt 0) { throw 'Port ownership or client activity changed.' }
                    & $atcBinary stop --data-folder $data
                    if ($LASTEXITCODE -ne 0) { throw 'ATC declined a graceful stop.' }
                }
                if ((& $GetPort1339Owner).Kind -ne 'Free') { throw 'Port 1339 is busy.' }
                & $StartStandalone1339
            }
        } catch {
            [System.Windows.MessageBox]::Show($_.Exception.Message, 'Port 1339 switch') | Out-Null
        } finally {
            & $UpdateSwitchLabel
            $BtnSwitch1339.IsEnabled = $true
        }
    })
}

# --- Gemini Daily Digest Runner & Live Progress Readout ---
$BtnGeminiDigest = $window.FindName("BtnGeminiDigest")
if ($BtnGeminiDigest) {
    $UpdateGeminiDigestBadge = {
        $statePath = Join-Path $HOME "ShamimStack\gemini_digest\digest_state.json"
        if (Test-Path $statePath) {
            try {
                $st = Get-Content -Path $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
                $done  = if ($st.completed_days) { @($st.completed_days).Count } else { 0 }
                $total = if ($null -ne $st.total_days) { [int]$st.total_days } else { $done }
                $pend  = if ($null -ne $st.pending_days) { [int]$st.pending_days } else { [Math]::Max(0, $total - $done) }
                $lastRun = if ($st.updated_at) { ([DateTime]::Parse($st.updated_at)).ToString("MM-dd HH:mm") } else { "never" }

                if ($total -gt 0 -and $pend -eq 0) {
                    $BtnGeminiDigest.Content    = "Gemini Digest ($done/$total ✓)"
                    $BtnGeminiDigest.Background = "#238636"
                    $BtnGeminiDigest.ToolTip    = "All $total days summarized and emailed (Last sync: $lastRun). Click to check for new Takeout entries."
                } elseif ($total -gt 0) {
                    $BtnGeminiDigest.Content    = "Gemini Digest ($done/$total • $pend left)"
                    $BtnGeminiDigest.Background = "#6E40C9"
                    $BtnGeminiDigest.ToolTip    = "Completed: $done | Pending: $pend | Total: $total days (Last sync: $lastRun). Click to run next batch."
                } else {
                    $BtnGeminiDigest.Content    = "Gemini Digest (0 days)"
                    $BtnGeminiDigest.Background = "#6E40C9"
                }
            } catch {
                $BtnGeminiDigest.Content = "Gemini Digest (ERR)"
            }
        } else {
            $hasTakeout = @(
                "$HOME\ShamimStack\gemini_digest\takeout\MyActivity.json",
                "$HOME\Downloads\MyActivity.json"
            ) | Where-Object { Test-Path $_ } | Select-Object -First 1
            if ($hasTakeout) {
                $BtnGeminiDigest.Content = "Gemini Digest (READY)"
                $BtnGeminiDigest.ToolTip = "MyActivity.json detected. Click to summarize and email first batch."
            } else {
                $BtnGeminiDigest.Content = "Gemini Digest (NO JSON)"
                $BtnGeminiDigest.ToolTip = "Waiting for Google Takeout MyActivity.json in Downloads or ShamimStack\gemini_digest\takeout."
            }
        }
    }

    $script:TimerGeminiDigest = [System.Windows.Threading.DispatcherTimer]::new()
    $script:TimerGeminiDigest.Interval = [TimeSpan]::FromSeconds(5)
    $script:TimerGeminiDigest.Add_Tick({ & $UpdateGeminiDigestBadge })

    $window.Add_Loaded({
        & $UpdateGeminiDigestBadge
        $script:TimerGeminiDigest.Start()
    })
    $window.Add_Closing({
        $script:TimerGeminiDigest.Stop()
    })

    $BtnGeminiDigest.Add_Click({
        $worker = @(
            (Join-Path $PSScriptRoot "Invoke-Gemini3YrSummary.ps1"),
            "$HOME\Tools\Invoke-Gemini3YrSummary.ps1",
            "$HOME\ShamimStack\Invoke-Gemini3YrSummary.ps1"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1

        if ($worker) {
            $BtnGeminiDigest.Content = "Gemini Digest (RUNNING...)"
            $pwshBin = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { "pwsh.exe" } else { "powershell.exe" }
            Start-Process -FilePath $pwshBin -ArgumentList "-NoProfile -ExecutionPolicy Bypass -NoExit -File `"$worker`""
        } else {
            [System.Windows.MessageBox]::Show("Invoke-Gemini3YrSummary.ps1 not found.", "Missing Digest Worker")
        }
    })
}
# --- End Gemini Daily Digest Runner ---
# --- Right-Click Context Menu on BtnGeminiDigest ---
if ($BtnGeminiDigest) {
    $ctxGemini = New-Object System.Windows.Controls.ContextMenu

    $miOpenReports = New-Object System.Windows.Controls.MenuItem
    $miOpenReports.Header = "Open Reports Folder"
    $miOpenReports.Add_Click({
        $repDir = Join-Path $HOME "ShamimStack\gemini_digest\reports"
        New-Item -ItemType Directory -Path $repDir -Force | Out-Null
        Start-Process -FilePath "explorer.exe" -ArgumentList "`"$repDir`""
    })

    $miViewLog = New-Object System.Windows.Controls.MenuItem
    $miViewLog.Header = "View digest.log"
    $miViewLog.Add_Click({
        $logFile = Join-Path $HOME "ShamimStack\gemini_digest\digest.log"
        if (Test-Path $logFile) {
            Start-Process -FilePath "notepad.exe" -ArgumentList "`"$logFile`""
        } else {
            [System.Windows.MessageBox]::Show("digest.log not found at:`n$logFile", "Digest Log Missing")
        }
    })

    $miSendAll = New-Object System.Windows.Controls.MenuItem
    $miSendAll.Header = "Run Full Backlog (-SendAllPending)"
    $miSendAll.Add_Click({
        $worker = @(
            (Join-Path $PSScriptRoot "Invoke-Gemini3YrSummary.ps1"),
            "$HOME\Tools\Invoke-Gemini3YrSummary.ps1",
            "$HOME\ShamimStack\Invoke-Gemini3YrSummary.ps1"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1

        if ($worker) {
            $BtnGeminiDigest.Content = "Gemini Digest (ALL PENDING...)"
            $pwshBin = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { "pwsh.exe" } else { "powershell.exe" }
            Start-Process -FilePath $pwshBin -ArgumentList "-NoProfile -ExecutionPolicy Bypass -NoExit -File `"$worker`" -SendAllPending"
        } else {
            [System.Windows.MessageBox]::Show("Invoke-Gemini3YrSummary.ps1 not found.", "Missing Digest Worker")
        }
    })

    [void]$ctxGemini.Items.Add($miOpenReports)
    [void]$ctxGemini.Items.Add($miViewLog)
    [void]$ctxGemini.Items.Add((New-Object System.Windows.Controls.Separator))
    [void]$ctxGemini.Items.Add($miSendAll)

    $BtnGeminiDigest.ContextMenu = $ctxGemini
}
# --- End Right-Click Context Menu on BtnGeminiDigest ---
# Open the same installed diagnostic from the port badge.
if ($BadgePort1339) {
    $BadgePort1339.Cursor = [System.Windows.Input.Cursors]::Hand
    $BadgePort1339.Add_MouseLeftButtonUp({
        param($sender, $e)
        if ($e.ChangedButton -ne [System.Windows.Input.MouseButton]::Left) { return }
        & $OpenPort1339Diagnostics
        $e.Handled = $true
    })
}
# --- End Left-Click Handler on BadgePort1339 ---
# --- Right-Click Context Menu on BadgePort1339 ---
if ($BadgePort1339) {
    $ctxBadge1339 = New-Object System.Windows.Controls.ContextMenu

    $miCopyModel = New-Object System.Windows.Controls.MenuItem
    $miCopyModel.Header = "Copy Active Model ID"
    $miCopyModel.Add_Click({
        try {
            $modelsResp = Invoke-RestMethod -Uri "http://127.0.0.1:1339/v1/models" -TimeoutSec 2 -ErrorAction Stop
            $activeModel = if ($modelsResp.data -and $modelsResp.data.Count -gt 0) { [string]$modelsResp.data[0].id } else { "" }
            if (-not [string]::IsNullOrWhiteSpace($activeModel)) {
                [System.Windows.Clipboard]::SetText($activeModel)
                if ($TxtBadge1339) {
                    $prevText = $TxtBadge1339.Text
                    $TxtBadge1339.Text = ":1339 COPIED"
                    $resetTimer = [System.Windows.Threading.DispatcherTimer]::new()
                    $resetTimer.Interval = [TimeSpan]::FromMilliseconds(1400)
                    $resetTimer.Tag = $prevText
                    $resetTimer.Add_Tick({
                        param($s, $e)
                        if ($TxtBadge1339 -and $TxtBadge1339.Text -eq ":1339 COPIED") {
                            $TxtBadge1339.Text = [string]$s.Tag
                        }
                        $s.Stop()
                    })
                    $resetTimer.Start()
                }
            } else {
                [System.Windows.MessageBox]::Show("Port :1339 responded, but no model ID was returned in /v1/models.", "No Active Model")
            }
        } catch {
            [System.Windows.MessageBox]::Show("Could not read /v1/models on 127.0.0.1:1339.`n$($_.Exception.Message)", "Port :1339 Unavailable")
        }
    })

    $miBench1339 = New-Object System.Windows.Controls.MenuItem
    $miBench1339.Header = "Quick Latency Benchmark"
    $miBench1339.Add_Click({
        $miBench1339.IsEnabled = $false
        if ($TxtBadge1339) { $TxtBadge1339.Text = ":1339 BENCHING..." }
        [System.Windows.Threading.Dispatcher]::CurrentDispatcher.Invoke([Action]{}, [System.Windows.Threading.DispatcherPriority]::Background)

        try {
            $modelsResp = Invoke-RestMethod -Uri "http://127.0.0.1:1339/v1/models" -TimeoutSec 3 -ErrorAction Stop
            $modelId = if ($modelsResp.data -and $modelsResp.data.Count -gt 0) { [string]$modelsResp.data[0].id } else { "qwen4" }

            $payload = @{
                model       = $modelId
                temperature = 0
                max_tokens  = 16
                stream      = $false
                messages    = @(
                    @{ role = "user"; content = "Reply with OK only." }
                )
            } | ConvertTo-Json -Depth 5

            $hc = [System.Net.Http.HttpClient]::new()
            $hc.Timeout = [TimeSpan]::FromSeconds(30)
            $swBench = [System.Diagnostics.Stopwatch]::StartNew()
            $contentObj = [System.Net.Http.StringContent]::new($payload, [System.Text.Encoding]::UTF8, "application/json")
            $httpTask = $hc.PostAsync("http://127.0.0.1:1339/v1/chat/completions", $contentObj)

            $pollTimer = [System.Windows.Threading.DispatcherTimer]::new()
            $pollTimer.Interval = [TimeSpan]::FromMilliseconds(100)
            $pollTimer.Add_Tick({
                param($s, $e)
                if (-not $httpTask.IsCompleted) { return }
                $s.Stop()
                $swBench.Stop()
                $elapsedMs = [math]::Round($swBench.Elapsed.TotalMilliseconds)
                $elapsedSec = [math]::Max(0.001, $swBench.Elapsed.TotalSeconds)

                try {
                    if ($httpTask.Status -eq [System.Threading.Tasks.TaskStatus]::RanToCompletion) {
                        $resp = $httpTask.Result
                        $bodyStr = $resp.Content.ReadAsStringAsync().GetAwaiter().GetResult()
                        $resp.Dispose()
                        if ($resp.IsSuccessStatusCode) {
                            $parsed = $bodyStr | ConvertFrom-Json -ErrorAction SilentlyContinue
                            $compToks = if ($parsed.usage -and $parsed.usage.completion_tokens) { [int]$parsed.usage.completion_tokens } else { 16 }
                            $tokPerSec = [math]::Round(($compToks / $elapsedSec), 1)
                            $replyText = if ($parsed.choices -and $parsed.choices.Count -gt 0) { [string]$parsed.choices[0].message.content } else { "" }
                            [System.Windows.MessageBox]::Show(
                                "Model: $modelId`nTotal Latency: ${elapsedMs} ms`nCompletion Tokens: $compToks (~${tokPerSec} tok/s)`nReply: $($replyText.Trim())",
                                "Port :1339 Latency Benchmark"
                            )
                        } else {
                            [System.Windows.MessageBox]::Show("HTTP $([int]$resp.StatusCode) after ${elapsedMs} ms:`n$bodyStr", "Benchmark HTTP Error")
                        }
                    } else {
                        $exMsg = if ($httpTask.Exception) { $httpTask.Exception.GetBaseException().Message } else { "Request failed" }
                        [System.Windows.MessageBox]::Show("Benchmark failed after ${elapsedMs} ms:`n$exMsg", "Benchmark Error")
                    }
                } finally {
                    $contentObj.Dispose()
                    $hc.Dispose()
                    $miBench1339.IsEnabled = $true
                }
            })
            $pollTimer.Start()
        } catch {
            $miBench1339.IsEnabled = $true
            [System.Windows.MessageBox]::Show("Could not start benchmark on 127.0.0.1:1339.`n$($_.Exception.Message)", "Benchmark Unavailable")
        }
    })

    [void]$ctxBadge1339.Items.Add($miCopyModel)
    [void]$ctxBadge1339.Items.Add($miBench1339)

    $BadgePort1339.ContextMenu = $ctxBadge1339
}
# --- End Right-Click Context Menu on BadgePort1339 ---


    # >>> REMONI_WORKFLOW_PANEL_BEGIN >>>
    $remoniPanelScript = Join-Path $HOME "Tools\ShamimStack-ReMoniPanel.ps1"
    if (Test-Path -LiteralPath $remoniPanelScript) {
        . $remoniPanelScript
        $remoniRoot = if (Test-Path -LiteralPath "$HOME\AndroidStudioProjects\ReMoni") { "$HOME\AndroidStudioProjects\ReMoni" } else { "$HOME\StudioProjects\ReMoni" }
        try { [void](Add-ReMoniWorkflowPanel -Window $window -RepoRoot $remoniRoot) } catch { "[$(Get-Date -Format o)] $($_.Exception.Message)`r`n$($_.ScriptStackTrace)" | Out-File -LiteralPath (Join-Path $PSScriptRoot "remoni_panel_error.log") -Encoding utf8NoBOM }
    }
    # <<< REMONI_WORKFLOW_PANEL_END <<<
    $null = $window.ShowDialog()
} catch {
    $notifyIcon.Visible = $false
    $notifyIcon.Dispose()
    $msg = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $($_.Exception.Message)`r`n$($_.ScriptStackTrace)`r`n"
    try { [System.IO.File]::AppendAllText($CrashLog, $msg, $Utf8NoBom) } catch {}
    throw
}










# --- Qwen4 Uncensored (:1339) & Clipboard Helpers ---
function Start-Qwen4Uncensored1339 {
    [CmdletBinding()]
    param(
        [ValidateSet("CpuOnly", "MoEVulkan")]
        [string]$Mode = "CpuOnly",
        [int]$ContextSize = 2048
    )
    $scriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $PSCommandPath }
    $scriptFile = Join-Path $scriptRoot 'Start-Qwen4-1339.ps1'
    if (-not (Test-Path -LiteralPath $scriptFile)) {
        throw "Launcher not found: $scriptFile"
    }
    $pwshExe = (Get-Process -Id $PID).Path
    $argList = "-NoProfile -ExecutionPolicy Bypass -File `"$scriptFile`" -BackendMode $Mode -ContextSize $ContextSize -ForceKillAllLlama"
    Start-Process -FilePath $pwshExe -ArgumentList $argList -WindowStyle Minimized | Out-Null
}

function Copy-JarvisReplyText {
    param([string]$Text)
    if (-not [string]::IsNullOrWhiteSpace($Text)) {
        Set-Clipboard -Value $Text
    }
}