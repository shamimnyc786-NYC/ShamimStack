#requires -Version 7.0
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$scriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $PSCommandPath }
$hudTarget  = Join-Path $scriptRoot 'ShamimStack-HUD.ps1'
if (-not (Test-Path -LiteralPath $hudTarget)) {
    throw "Canonical HUD missing: $hudTarget"
}

$pwshExe = (Get-Process -Id $PID).Path
$isSta   = [System.Threading.Thread]::CurrentThread.GetApartmentState() -eq [System.Threading.ApartmentState]::STA
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

if (-not $isSta -or -not $isAdmin) {
    Start-Process -FilePath $pwshExe -Verb RunAs -ArgumentList "-STA -NoProfile -ExecutionPolicy Bypass -File `"$hudTarget`"" | Out-Null
    return
}

& $hudTarget