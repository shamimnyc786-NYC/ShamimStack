#requires -Version 7.0
param(
    [string]$ProjectDir = 'E:\Workspaces\ReMoni',
    [string]$SdkDir = 'E:\Android\Sdk',
    [switch]$SkipInstall
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
if (-not (Test-Path -LiteralPath $ProjectDir)) { Write-Host "[FAIL] ReMoni dir not found: $ProjectDir" -ForegroundColor Red; return }
if (Test-Path -LiteralPath $SdkDir) {
    $env:ANDROID_HOME = $SdkDir
    $env:ANDROID_SDK_ROOT = $SdkDir
    $lp = Join-Path $ProjectDir 'local.properties'
    $esc = $SdkDir.Replace('\', '\\').Replace(':', '\:')
    [System.IO.File]::WriteAllText($lp, "sdk.dir=$esc`n", $utf8NoBom)
}

Push-Location $ProjectDir
try {
    Write-Host "[BUILD] Running Gradle unit tests + assembleDebug for :androidApp and :viewerApp..." -ForegroundColor Cyan
    & .\gradlew.bat --no-daemon :androidApp:testDebugUnitTest :viewerApp:testDebugUnitTest :androidApp:assembleDebug :viewerApp:assembleDebug --console=plain
    if ($LASTEXITCODE -ne 0) { Write-Host "[FAIL] Gradle build/test failed (exit $LASTEXITCODE)" -ForegroundColor Red; return }
    Write-Host "[PASS] Debug APKs built successfully." -ForegroundColor Green
} finally { Pop-Location }

if (-not $SkipInstall -and (Get-Command adb -ErrorAction SilentlyContinue)) {
    $targets = @('100.80.120.118:5555', '100.83.234.40:5555')
    $apks = Get-ChildItem -Path $ProjectDir -Filter '*-debug.apk' -Recurse -ErrorAction SilentlyContinue
    foreach ($t in $targets) {
        & adb connect $t 2>$null | Out-Null
        foreach ($apk in $apks) {
            Write-Host "[ADB] Installing $($apk.Name) -> $t" -ForegroundColor Yellow
            & adb -s $t install -r -t --no-streaming $apk.FullName
        }
    }
    & adb devices -l
}
