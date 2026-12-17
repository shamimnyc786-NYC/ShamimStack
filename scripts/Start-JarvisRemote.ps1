<#
.SYNOPSIS
  Start the Jarvis proxy, publish it to your tailnet, and print the phone link.

.DESCRIPTION
  Run with no switches to start everything now and copy a one-tap phone link to
  the clipboard. Run with -Install once to do the same automatically at every
  Windows login (no admin rights needed). Run with -Uninstall to remove it.

  Nothing machine-specific is stored in the repository. The server address is
  read from your own Tailscale at run time.

  Requires Tailscale signed in on this PC and Python (the project .venv is used
  if it exists, otherwise python from PATH).
#>
param(
    [switch]$Install,
    [switch]$Uninstall,
    [switch]$Quiet
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$TaskName = 'JarvisRemote'
$ProxyPort = 1339

function Say($text) { if (-not $Quiet) { Write-Host $text } }

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host 'Login start removed.'
    return
}

if ($Install) {
    $self = Join-Path $PSScriptRoot 'Start-JarvisRemote.ps1'
    $shell = (Get-Process -Id $PID).Path
    $action = New-ScheduledTaskAction -Execute $shell `
        -Argument "-NoProfile -WindowStyle Hidden -File `"$self`" -Quiet"
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Description 'Start the Jarvis proxy and publish it to the tailnet' -Force | Out-Null
    Write-Host 'Installed. Jarvis Remote will start at every login.'
    Write-Host 'Run this script once without -Install to get your phone link.'
    return
}

function Test-Port([int]$Port) {
    [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

# 1. Proxy
if (-not (Test-Port $ProxyPort)) {
    $venvPython = Join-Path $Root '.venv\Scripts\python.exe'
    if (Test-Path $venvPython) { $python = $venvPython }
    else { $python = (Get-Command python -ErrorAction Stop).Source }
    $proxy = Join-Path $Root 'proxy_1339.py'
    Start-Process -FilePath $python -ArgumentList "`"$proxy`"" `
        -WindowStyle Hidden -WorkingDirectory $Root
    Start-Sleep -Seconds 2
}
if (-not (Test-Port $ProxyPort)) { throw "Proxy did not start on port $ProxyPort." }
if (-not (Test-Port 11434)) { Write-Warning 'Ollama is not listening on 11434. Start Ollama so Jarvis can answer.' }

# 2. Publish to the tailnet only (Serve, not Funnel)
if (-not (Get-Command tailscale -ErrorAction SilentlyContinue)) {
    throw 'tailscale not found. Install it from tailscale.com/download and sign in.'
}
& tailscale serve --bg --https=443 "http://127.0.0.1:$ProxyPort" | Out-Null

# 3. Build the phone link from your own tailnet name
$status = & tailscale status --json | ConvertFrom-Json
$dns = $status.Self.DNSName.TrimEnd('.')
$url = "https://$dns"
$link = 'jarvisremote://connect?url=' + [uri]::EscapeDataString($url)
Set-Clipboard -Value $link

Say ''
Say "Jarvis is up. Server URL: $url"
Say 'One-tap link copied to the clipboard:'
Say "  $link"
Say 'Send the link to your phone (message yourself, or Taildrop) and tap it.'
Say 'Or open the app, tap Settings, then Paste link.'
