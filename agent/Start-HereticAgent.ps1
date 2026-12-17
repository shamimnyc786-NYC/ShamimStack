# Launches Heretic Agent. Local Ollama by default; -Cloud routes through FreeLLMAPI on 127.0.0.1:3001.
param(
    [switch]$Cloud,
    [string]$Prompt,
    [string]$Model,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
$agent = Join-Path $PSScriptRoot 'heretic_agent.py'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

$argv = @($agent)
if ($Cloud) {
    if (-not $env:FREELLM_API_KEY) {
        $keyFile = if ($env:FREELLM_KEY_FILE) { $env:FREELLM_KEY_FILE } else { Join-Path $HOME 'secrets\freellm-key.clixml' }
        if (-not (Test-Path -LiteralPath $keyFile)) {
            throw "FreeLLM key not found. Set FREELLM_API_KEY, or point FREELLM_KEY_FILE at a Clixml-encrypted key file."
        }
        $env:FREELLM_API_KEY = [System.Net.NetworkCredential]::new('', (Import-Clixml $keyFile)).Password
    }
    $argv += '--cloud'
}
if ($Prompt) { $argv += @('-p', $Prompt) }
if ($Model)  { $argv += @('--model', $Model) }
if ($Yes)    { $argv += '--yes' }

try { & $python @argv } finally { Remove-Item Env:FREELLM_API_KEY -ErrorAction SilentlyContinue }
