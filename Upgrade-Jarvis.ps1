#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$OutDir = $PSScriptRoot,
    [string[]]$WorkspaceRoots = @(
        (Join-Path $HOME 'AndroidStudioProjects\ReMoni'),
        (Join-Path $HOME 'StudioProjects\ReMoni'),
        (Join-Path $HOME 'ShamimStack'),
        (Join-Path $HOME 'Documents\PowerShell')
    ),
    [double]$MinFreeRamGB = 10.0
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}

$enginePath = Join-Path $OutDir 'Jarvis.Upgraded.psm1'

$engineCode = @'
Set-StrictMode -Version Latest

if (-not ([System.Management.Automation.PSTypeName]'JarvisWin32Api').Type) {
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class JarvisWin32Api {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
}
"@
}

function Get-JarvisContextSnapshot {
    [CmdletBinding()]
    param(
        [string[]]$Roots = @(
            (Join-Path $HOME 'AndroidStudioProjects\ReMoni'),
            (Join-Path $HOME 'StudioProjects\ReMoni'),
            (Join-Path $HOME 'ShamimStack'),
            (Join-Path $HOME 'Documents\PowerShell')
        )
    )

    $hwnd = [JarvisWin32Api]::GetForegroundWindow()
    $sb = [System.Text.StringBuilder]::new(512)
    [void][JarvisWin32Api]::GetWindowText($hwnd, $sb, $sb.Capacity)
    $fgTitle = $sb.ToString()

    $procId = [uint32]0
    [void][JarvisWin32Api]::GetWindowThreadProcessId($hwnd, [ref]$procId)
    $fgProc = 'unknown'
    if ($procId -gt 0) {
        $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($p) { $fgProc = $p.ProcessName }
    }

    $recentFile = 'none'
    $files = foreach ($root in $Roots) {
        if (Test-Path -LiteralPath $root) {
            Get-ChildItem -LiteralPath $root -File -Recurse -ErrorAction SilentlyContinue |
                Where-Object {
                    $_.FullName -notmatch '\\(\.git|build|\.gradle|node_modules|__pycache__|\.venv|venv)\\' -and
                    $_.Extension -match '\.(kt|kts|java|xml|json|ps1|psm1|py|md|toml|yaml|yml)$'
                }
        }
    }
    $newest = $files | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($newest) { $recentFile = $newest.FullName }

    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $freeRamGB = [math]::Round(($os.FreePhysicalMemory * 1KB) / 1GB, 2)

    [PSCustomObject]@{
        foreground_process    = $fgProc
        foreground_title      = $fgTitle
        recent_workspace_file = $recentFile
        free_ram_gb           = $freeRamGB
        timestamp             = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    }
}

function Resolve-JarvisEndpoint {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Prompt,
        [double]$FreeRamGB,
        [double]$MinFreeRamGB = 10.0
    )

    $p1339 = [bool](Get-NetTCPConnection -LocalPort 1339 -State Listen -ErrorAction SilentlyContinue)
    $p11434 = [bool](Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)

    $needsHeavy = ($Prompt -match '\b(architect|refactor|debug|root cause|compare|audit|review|design)\b') -or ($Prompt.Length -gt 240)

    if ($p1339 -and $needsHeavy -and ($FreeRamGB -ge $MinFreeRamGB)) {
        return [PSCustomObject]@{
            Mode     = 'llama-1339'
            Uri      = 'http://127.0.0.1:1339/v1/chat/completions'
            Format   = 'openai'
            Model    = 'qwen4-35b-a3b'
            FreeRam  = $FreeRamGB
        }
    }

    if ($p11434) {
        return [PSCustomObject]@{
            Mode     = 'ollama-11434'
            Uri      = 'http://127.0.0.1:11434/api/chat'
            Format   = 'ollama'
            Model    = 'heretic-qwen3-4b:latest'
            FreeRam  = $FreeRamGB
        }
    }

    return [PSCustomObject]@{
        Mode     = 'llama-1339-fallback'
        Uri      = 'http://127.0.0.1:1339/v1/chat/completions'
        Format   = 'openai'
        Model    = 'qwen4-35b-a3b'
        FreeRam  = $FreeRamGB
    }
}

function Invoke-JarvisTurn {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Prompt,
        [double]$MinFreeRamGB = 10.0,
        [int]$TimeoutSec = 90
    )

    $ctx = Get-JarvisContextSnapshot
    $route = Resolve-JarvisEndpoint -Prompt $Prompt -FreeRamGB $ctx.free_ram_gb -MinFreeRamGB $MinFreeRamGB

    $systemPrompt = @"
You are JARVIS on Shamim's ThinkPad P16s Gen 2 workstation.
Direct Answer Rules:
1. Answer the user's question directly and match requested constraints (such as one sentence when requested).
2. Never output canned "Telemetry does not include/capture" refusal templates on coding, design, or general questions.
3. Only state runtime metrics, model names, or port statuses actually observed in context; never invent values.
4. Observed context: [Active Window: foreground_process=$($ctx.foreground_process) | foreground_title=$($ctx.foreground_title) | recent_workspace_file=$($ctx.recent_workspace_file) | free_ram_gb=$($ctx.free_ram_gb)]. If an edit requires a file not listed and not pasted, ask once for the exact path or snippet.
"@

    if ($route.Format -eq 'ollama') {
        $body = @{
            model    = $route.Model
            stream   = $false
            messages = @(
                @{ role = 'system'; content = $systemPrompt }
                @{ role = 'user';   content = $Prompt }
            )
        } | ConvertTo-Json -Depth 6

        $resp = Invoke-RestMethod -Uri $route.Uri -Method Post -ContentType 'application/json' -Body $body -TimeoutSec $TimeoutSec
        return [PSCustomObject]@{
            Route   = $route.Mode
            FreeRam = $route.FreeRam
            Reply   = $resp.message.content.Trim()
        }
    }
    else {
        $body = @{
            model    = $route.Model
            messages = @(
                @{ role = 'system'; content = $systemPrompt }
                @{ role = 'user';   content = $Prompt }
            )
            temperature = 0.2
        } | ConvertTo-Json -Depth 6

        $resp = Invoke-RestMethod -Uri $route.Uri -Method Post -ContentType 'application/json' -Body $body -TimeoutSec $TimeoutSec
        return [PSCustomObject]@{
            Route   = $route.Mode
            FreeRam = $route.FreeRam
            Reply   = $resp.choices[0].message.content.Trim()
        }
    }
}

Export-ModuleMember -Function Get-JarvisContextSnapshot, Resolve-JarvisEndpoint, Invoke-JarvisTurn
'@

Set-Content -LiteralPath $enginePath -Value $engineCode -Encoding UTF8
Write-Host "Upgraded module written to: $enginePath"