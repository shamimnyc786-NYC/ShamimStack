# Launches Heretic Agent. Local Ollama by default; -Cloud routes through FreeLLMAPI on 127.0.0.1:3001.
param(
    [switch]$Cloud,
    [string]$Prompt,
    [string]$Model,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
$agent = Join-Path $PSScriptRoot 'heretic_agent.py'
$python = 'C:\Users\Shamim\HereticLab\heretic-win-AMD\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

$argv = @($agent)
if ($Cloud) {
    $keyFile = 'C:\Users\Shamim\HereticLab\secrets\freellm-key.clixml'
    $env:FREELLM_API_KEY = [System.Net.NetworkCredential]::new('', (Import-Clixml $keyFile)).Password
    $argv += '--cloud'
}
if ($Prompt) { $argv += @('-p', $Prompt) }
if ($Model)  { $argv += @('--model', $Model) }
if ($Yes)    { $argv += '--yes' }

try { & $python @argv } finally { Remove-Item Env:FREELLM_API_KEY -ErrorAction SilentlyContinue }
