Set-StrictMode -Version Latest

function Get-RealWiFiTelemetry {
    [CmdletBinding()]
    param(
        [string]$AdapterName = 'Wi-Fi'
    )

    $adapter = Get-NetAdapter -Name $AdapterName -ErrorAction SilentlyContinue
    if (-not $adapter) {
        return [PSCustomObject]@{
            AdapterPresent = $false
            InterfaceIndex = $null
            Status         = 'Missing'
            IPv4           = 'None'
            Gateway        = 'None'
            IsApipa        = $false
            Summary        = "Adapter '$AdapterName' not found."
        }
    }

    $ipConfig = Get-NetIPConfiguration -InterfaceIndex $adapter.ifIndex -ErrorAction SilentlyContinue
    $ipv4     = ($ipConfig.IPv4Address | Select-Object -First 1).IPAddress
    $gateway  = ($ipConfig.IPv4DefaultGateway | Select-Object -First 1).NextHop
    $isUp     = ($adapter.Status -eq 'Up')
    $isApipa  = ($isUp -and ($ipv4 -like '169.254.*') -and (-not $gateway))

    $stateLabel = if (-not $isUp) {
        'Disconnected (Link Down)'
    } elseif ($isApipa) {
        "APIPA Fault ($ipv4 - No DHCP Gateway)"
    } elseif ($ipv4 -and $gateway) {
        "Healthy ($ipv4 via GW $gateway)"
    } else {
        "Initializing ($ipv4)"
    }

    return [PSCustomObject]@{
        AdapterPresent = $true
        InterfaceIndex = $adapter.ifIndex
        Status         = $adapter.Status
        IPv4           = if ($ipv4) { $ipv4 } else { 'None' }
        Gateway        = if ($gateway) { $gateway } else { 'None' }
        IsApipa        = $isApipa
        Summary        = "$AdapterName [ifIndex $($adapter.ifIndex)]: $stateLabel"
    }
}

function Start-Qwen4Port1339Fallback {
    [CmdletBinding()]
    param(
        [int]$WaitSeconds = 30
    )

    $candidates = @(
        (Join-Path $PSScriptRoot 'Start-Qwen4-1339.ps1'),
        (Join-Path $PSScriptRoot 'jarvis\Start-Qwen4-1339.ps1'),
        "$HOME\Tools\Start-Qwen4-1339.ps1"
    )
    $launcher = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1

    if ($launcher) {
        Start-Process -FilePath 'pwsh' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $launcher) -WindowStyle Minimized | Out-Null
    } else {
        $llamaExe = Get-Command llama-server.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1
        $ggufFile = Get-ChildItem -Path $PSScriptRoot -Filter '*Qwen4*35B*A3B*.gguf' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1

        if ($llamaExe -and $ggufFile) {
            $llamaArgs = @('--host', '127.0.0.1', '--port', '1339', '-m', $ggufFile.FullName, '-ngl', '999')
            Start-Process -FilePath $llamaExe -ArgumentList $llamaArgs -WindowStyle Minimized | Out-Null
        } else {
            return [PSCustomObject]@{
                Started = $false
                Model   = $null
                Reason  = 'No Start-Qwen4-1339.ps1 launcher or Qwen4 GGUF + llama-server.exe found.'
            }
        }
    }

    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 1000
        try {
            $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:1339/v1/models' -TimeoutSec 2 -ErrorAction Stop
            if ($resp.data -and $resp.data.Count -gt 0) {
                return [PSCustomObject]@{
                    Started = $true
                    Model   = $resp.data[0].id
                    Reason  = 'Port :1339 /v1/models ready.'
                }
            }
        } catch {
            # Keep polling until timeout
        }
    }

    return [PSCustomObject]@{
        Started = $false
        Model   = $null
        Reason  = "Timed out waiting ${WaitSeconds}s for http://127.0.0.1:1339/v1/models."
    }
}

function Invoke-AdbWatchdogHeal {
    [CmdletBinding()]
    param(
        # Device endpoints come from user config: SHAMIMSTACK_ADB_TARGETS is a
        # semicolon list such as "Phone 1=192.0.2.10:5555;Phone 2=192.0.2.11:5555".
        [hashtable]$Targets = $(
            $map = @{}
            foreach ($pair in ($env:SHAMIMSTACK_ADB_TARGETS -split ';')) {
                $name, $endpoint = $pair -split '=', 2
                if ($name -and $endpoint) { $map[$name.Trim()] = $endpoint.Trim() }
            }
            $map
        ),
        [string]$LockPath = (Join-Path $PSScriptRoot 'adb_deploy.lock')
    )

    if (Test-Path -LiteralPath $LockPath) {
        return @("PAUSED: Deploy lock active at $LockPath")
    }

    $adbCmd = Get-Command adb -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1
    if (-not $adbCmd) {
        $sdkAdb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
        if (Test-Path -LiteralPath $sdkAdb) { $adbCmd = $sdkAdb }
    }

    if (-not $adbCmd) {
        return @('ADB binary not found in PATH or Android SDK.')
    }

    $deviceLines = & $adbCmd devices 2>$null
    $activeSet = @{}
    foreach ($line in $deviceLines) {
        if ($line -match '^(\S+)\s+device\s*$') {
            $activeSet[$matches[1]] = $true
        }
    }

    $statusList = @()
    foreach ($deviceName in ($Targets.Keys | Sort-Object)) {
        $targetEndpoint = $Targets[$deviceName]
        if ($activeSet.ContainsKey($targetEndpoint)) {
            $statusList += "$deviceName ($targetEndpoint): CONNECTED"
        } else {
            & $adbCmd disconnect $targetEndpoint 2>$null | Out-Null
            $connectResult = ((& $adbCmd connect $targetEndpoint 2>$null) -join ' ').Trim()
            if ($connectResult -match 'connected to') {
                $statusList += "$deviceName ($targetEndpoint): RECONNECTED"
            } else {
                $statusList += "$deviceName ($targetEndpoint): OFFLINE ($connectResult)"
            }
        }
    }

    return $statusList
}

function Resolve-JarvisEndpoint {
    [CmdletBinding()]
    param(
        [ValidateSet('Auto', 'Port1339', 'Ollama')]
        [string]$PreferredMode = 'Auto',
        [switch]$AutoStart1339
    )

    $port1339Up = $false
    $port1339Model = $null
    try {
        $modelsResp = Invoke-RestMethod -Uri 'http://127.0.0.1:1339/v1/models' -TimeoutSec 2 -ErrorAction Stop
        if ($modelsResp.data -and $modelsResp.data.Count -gt 0) {
            $port1339Up = $true
            $port1339Model = $modelsResp.data[0].id
        }
    } catch {
        $port1339Up = $false
    }

    if ((-not $port1339Up) -and ($AutoStart1339 -or $PreferredMode -eq 'Port1339')) {
        $bootResult = Start-Qwen4Port1339Fallback
        if ($bootResult.Started) {
            $port1339Up = $true
            $port1339Model = $bootResult.Model
        }
    }

    if (($PreferredMode -in @('Auto', 'Port1339')) -and $port1339Up) {
        return [PSCustomObject]@{
            Backend = 'llama-server (:1339)'
            BaseUrl = 'http://127.0.0.1:1339/v1'
            Model   = $port1339Model
            Online  = $true
        }
    }

    $ollamaUp = $false
    $ollamaModel = 'heretic-qwen3-4b:latest'
    try {
        $tagsResp = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 -ErrorAction Stop
        $ollamaUp = $true
        $preferredModel = $tagsResp.models | Where-Object { $_.name -like '*heretic*qwen*' -or $_.name -like '*qwen3.5:4b*' } | Select-Object -First 1
        if ($preferredModel) {
            $ollamaModel = $preferredModel.name
        } elseif ($tagsResp.models.Count -gt 0) {
            $ollamaModel = $tagsResp.models[0].name
        }
    } catch {
        $ollamaUp = $false
    }

    if ($ollamaUp) {
        return [PSCustomObject]@{
            Backend = 'Ollama (:11434)'
            BaseUrl = 'http://127.0.0.1:11434/v1'
            Model   = $ollamaModel
            Online  = $true
        }
    }

    return [PSCustomObject]@{
        Backend = 'Offline'
        BaseUrl = $null
        Model   = $null
        Online  = $false
    }
}

function Invoke-JarvisDeterministicRouter {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [string]$UserPrompt,
        [ValidateSet('Auto', 'Port1339', 'Ollama')]
        [string]$PreferredMode = 'Auto'
    )

    $trimmed = $UserPrompt.Trim()
    $wifi    = Get-RealWiFiTelemetry
    $adb     = Invoke-AdbWatchdogHeal
    $route   = Resolve-JarvisEndpoint -PreferredMode $PreferredMode

    switch -Regex ($trimmed) {
        '^(status|sys|health|adb|heal adb)$' {
            $os         = Get-CimInstance Win32_OperatingSystem
            $ramUsedGB  = [math]::Round(($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) / 1MB, 2)
            $ramTotalGB = [math]::Round($os.TotalVisibleMemorySize / 1MB, 2)

            $text = @(
                "**System Status - ThinkPad P16s Gen 2 (Ryzen 7 PRO 7840U / Radeon 780M)**",
                "- **Active Route:** $($route.Backend) -> ``$($route.Model)``",
                "- **Network:** $($wifi.Summary)",
                "- **Memory:** $ramUsedGB / $ramTotalGB GB",
                "- **ADB Targets:** $($adb -join ' | ')"
            ) -join "`n"

            return [PSCustomObject]@{
                Handled  = $true
                Response = $text
                Route    = $route
            }
        }

        '^(monitor wifi|test wifi issues|wifi)$' {
            $guidance = if ($wifi.IsApipa) {
                "Active Wi-Fi has APIPA without a default gateway. Run ``ipconfig /renew Wi-Fi`` or toggle the Wi-Fi adapter."
            } elseif ($wifi.Status -ne 'Up') {
                'Wi-Fi adapter link is down; no APIPA fault present.'
            } else {
                'Wi-Fi link, IPv4 address, and default gateway are healthy (virtual 169.254 adapters ignored).'
            }

            return [PSCustomObject]@{
                Handled  = $true
                Response = "**Wi-Fi Telemetry (Deterministic)**`n- $($wifi.Summary)`n- **Guidance:** $guidance"
                Route    = $route
            }
        }

        '(upgrade|switch|use|restart|reconfigure).*(qwen4|heretic|35b|1339|model)' {
            $targetRoute = Resolve-JarvisEndpoint -PreferredMode 'Port1339' -AutoStart1339
            if ($targetRoute.Online) {
                return [PSCustomObject]@{
                    Handled  = $true
                    Response = "**Endpoint Ready:** Routed to ``$($targetRoute.Model)`` on ``$($targetRoute.BaseUrl)``."
                    Route    = $targetRoute
                }
            } else {
                return [PSCustomObject]@{
                    Handled  = $true
                    Response = "**Port :1339 Fallback:** Could not start :1339 automatically; active route is ``$($route.Model)`` on $($route.Backend)."
                    Route    = $route
                }
            }
        }
    }

    return [PSCustomObject]@{
        Handled  = $false
        Response = $null
        Route    = $route
    }
}

Export-ModuleMember -Function Get-RealWiFiTelemetry, Start-Qwen4Port1339Fallback, Invoke-AdbWatchdogHeal, Resolve-JarvisEndpoint, Invoke-JarvisDeterministicRouter
