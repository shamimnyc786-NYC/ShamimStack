#requires -Version 7.0
Set-StrictMode -Version Latest
$ErrorActionPreference = 'SilentlyContinue'
$hudFile = 'E:\Workspaces\ShamimStack\assistant\Jarvis-ChiefOfStaff-HUD.ps1'
$pwshExe = 'C:\Users\Shamim\AppData\Local\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe\pwsh.exe'
Get-CimInstance Win32_Process -Filter "Name='pwsh.exe' OR Name='powershell.exe'" |
    Where-Object { [string]$_.CommandLine -like '*Jarvis-ChiefOfStaff-HUD.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 300
Start-Process -FilePath $pwshExe -WorkingDirectory (Split-Path -Parent $hudFile) -WindowStyle Hidden -ArgumentList @('-STA', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $hudFile)

# Watchdog: keeps the engine (:8771) and relay up. Start it once; it inherits this task's elevation.
$watchdog = 'E:\Workspaces\ShamimStack\Jarvis-ChiefOfStaff.ps1'
$running = Get-CimInstance Win32_Process -Filter "Name='pwsh.exe' OR Name='powershell.exe'" |
    Where-Object { [string]$_.CommandLine -like '*Jarvis-ChiefOfStaff.ps1*' }
if (-not $running) {
    Start-Process -FilePath $pwshExe -WorkingDirectory (Split-Path -Parent $watchdog) -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $watchdog)
}
