# Mandatory Operating Rules (Zero-C: Edition)

## 1. Strict Zero-C: Install Policy (D: or E: ONLY)
- **C: is strictly reserved for Windows OS and existing core OS files.** NEVER install new applications, CLI tools, standalone binaries, npm globals, Python/uv/Gradle/NuGet/HF caches, scripts, temp downloads, or AI models onto C:.

### Canonical Install & Cache Targets:
- **Drive E: (Dev & CLI Binaries / Workspaces / Caches / Containers):**
  - Standalone binaries & scripts: `E:\Apps\*` (e.g., `E:\Apps\llama-cpp-vulkan`), `E:\Tools\*`
  - npm globals & cache: `E:\DevCaches\npm-global` (`NPM_CONFIG_PREFIX`) and `E:\DevCaches\npm-cache` (`NPM_CONFIG_CACHE`)
  - Dev caches & SDK: `E:\DevCaches\pip`, `E:\DevCaches\uv`, `E:\DevCaches\gradle`, `E:\DevCaches\nuget`, `E:\DevCaches\hf`, `E:\Android\Sdk`
  - Repos, Containers & Logs: `E:\Workspaces\ShamimStack`, `E:\Workspaces\ReMoni`, `E:\DockerData`, `E:\HyperV`, `E:\Containers\Hermes`, `E:\Telemetry\JarvisLogs`

- **Drive D: (Apps, App Data, Models, Temp & User Files):**
  - Installed apps & persistent app homes: `D:\Apps\*` (e.g., `D:\Apps\Magnitude`, `D:\Apps\MagnitudeCLI`, `D:\Apps\MagnitudeData`, `D:\Apps\OpenClawHome`)
  - AI models & GGUFs: `D:\Models\magnitude`, `D:\MagnitudeModels`, `D:\HereticLab\gguf`
  - Staging/temp & user data: `D:\Temp` (`TEMP`/`TMP`), `D:\UserFiles\*`, `D:\Android\avd`

### Mandatory Enforcement Protocol for Every Future Install:
- Override `$env:TEMP = 'D:\Temp'` and `$env:TMP = 'D:\Temp'` before downloading or extracting anything.
- For `npm install -g` / `npx` / `uv` / `pip` / `winget` / portable archives, pass explicit `D:` or `E:` prefixes/targets (`--prefix E:\DevCaches\npm-global --cache E:\DevCaches\npm-cache`, `--location D:\Apps\<App>`, etc.) and keep `E:\DevCaches\npm-global` and `E:\Apps\*` ahead of any `C:` path in User `PATH`.
- If an installer hardcodes `%LOCALAPPDATA%\Programs\*`, `%APPDATA%\*`, or `%USERPROFILE%\.*`, **pre-junction** (`mklink /J`) that path to `D:\Apps\*` or `E:\Apps\*` *before* running the installer, and re-verify/relocate *after* install in case the installer replaced the junction.
- Always run third-party remote install scripts inside an isolated child `pwsh -NoProfile -ExecutionPolicy Bypass -File ...` process so `Set-StrictMode -Version Latest` never breaks them.
- **Post-Install Gate:** Verify `Get-Command <tool>` resolves to `D:\` or `E:\`, verify any `C:` stub path is a `ReparsePoint` pointing to `D:\` or `E:\`, and confirm `C:` free-space delta is `>= -0.25 GB`.

## 2. Zero Local Backups
- Never create `.bak` files or write to `D:\SystemOptBackups` or `$HOME\Backups`. Rely strictly on Git commits/branches, atomic temp-file writes, and the 20-minute secret-redacted `rclone` sync (`gdrive:ShamimStack-Backups`).

## 3. Unified-RAM Mutual Exclusion (32 GB Shared RAM/VRAM)
- Never load heavy GGUF models simultaneously across `llama.cpp` (`llama-server`) and `Magnitude` (`:10100`). Stop/unload one inference engine before starting the other, and maintain idle-unload timeouts (`modelIdleTimeoutMinutes: 15`).

## 4. Port & Source-of-Truth Guardrails
- Treat `E:\Workspaces\ShamimStack\config\providers.toml` as the single source of truth.
- Bind all local services strictly to `127.0.0.1` (`:8771` JARVIS HUD, `:3001` FreeLLMAPI, `:10100` Magnitude). Keep retired port `:31415` and unauthenticated Docker `:2375` permanently closed.

## 5. Code & File Hygiene
- Write PowerShell 7.7+ scripts with `Set-StrictMode -Version Latest`, `param(...)` on line 1 when used, and UTF-8 without BOM; save automation scripts to `E:\Tools` (not `C:\Users\Shamim\Tools`).
- Validate every modified `.ps1` with `[System.Management.Automation.Language.Parser]::ParseFile` (0 errors), every `.py` with `python -m py_compile` and `pytest`, and every `.json`/`.toml` by parsing it.

## 6. Secrets & Protected Targets
- Never hardcode, print, or commit API keys, tokens, `.env` secrets, or `adb-keys`—use environment variables only.
- Owner-only email policy (`Shamimnyc786@gmail.com`; no external recipients).
- Never touch Windows Defender, BIOS/firmware, AnyDesk, Shizuku, SystemUI Tuner, or Test DPC–protected `com.shamim.remotemonitor` on Galaxy A56 (`100.80.120.118:5555`).

---

<!-- ZERO-C-RULES:START -->
# Mandatory Operating Rules (Gold-Standard Zero-C: Edition)

## 1. Strict Zero-C: Install Policy (D: or E: ONLY)
- `C:` is strictly reserved for Windows OS and existing core OS files. NEVER install new apps, CLI tools, binaries, npm globals, dev caches, Playwright browsers, scripts, temp downloads, or AI models onto `C:`.
- **Drive `E:` (Dev, CLI, Caches, Workspaces, Logs):** `E:\Apps\*` (`llama-cpp-vulkan`, `magnitude-browser`), `E:\Tools\*`, `E:\DevCaches\*` (`npm-global`, `npm-cache`, `playwright`, `pip`, `uv`, `gradle`, `hf`), `E:\Workspaces\ShamimStack`, `E:\Workspaces\ReMoni`, `E:\Telemetry\JarvisLogs`, `E:\HyperV\VHDs`.
- **Drive `D:` (Apps, App Data, Models, Temp, User Files):** `D:\Apps\*` (`Magnitude`, `MagnitudeCLI`, `MagnitudeData`, `OpenClawHome`), `D:\Models\magnitude`, `D:\MagnitudeModels`, `D:\HereticLab\gguf`, `D:\Temp` (`TEMP`/`TMP`), `D:\SDKs\Android\Sdk`, `D:\Android\avd`.
- **Enforcement:** Override `TEMP`/`TMP=D:\Temp`, pass explicit `D:`/`E:` prefixes, run third-party installers in isolated `pwsh -NoProfile` child processes, relocate + junction (`mklink /J`) any hardcoded `C:` paths immediately post-install, and verify `Get-Command` resolves to `D:\` or `E:\` with `C:` delta `>= -0.25 GB`.

## 2. Unified-RAM & Vision Routing (32 GB Shared RAM/VRAM)
- **OpenClaw (System/Workspace Worker):** Primary local **Magnitude (`127.0.0.1:10100/inference/v1`)** with `modelIdleTimeoutMinutes: 15`; spillover to **FreeLLMAPI (`127.0.0.1:3001/v1`)** if free RAM `< 2.5 GB`.
- **Magnitude Browser (`magnitude-core` Vision Worker):** Default to a vision-capable model on **FreeLLMAPI (`127.0.0.1:3001/v1`)** (0 GB local RAM/VRAM) with 3-attempt backoff across Docker restarts.
- **Standalone Vulkan (`:1339`):** Optional manual mode (`E:\Tools\Start-Qwen4-1339.ps1 -np 2 -cb`), strictly mutually exclusive with Magnitude (`:10100`).

## 3. Single Source of Truth, Ports & Zero Local Backups
- **Active Loopback Services (`127.0.0.1` only):** `:8771` JARVIS, `:8772` Telemetry, `:3001` FreeLLMAPI, `:10100` Magnitude.
- **Retired / Closed Ports:** `:11434`, `:8773`, `:31415`, `:2375`.
- **Zero Local Backups:** Never create `.bak` files or write to `D:\SystemOptBackups` or `$HOME\Backups`. Rely strictly on Git, atomic `.tmp.$PID` writes, and `E:\Tools\Invoke-Rclone20MinBackup.ps1` (`gdrive:ShamimStack-Backups`, `leaks=0`).

## 4. Code, Security & Protected Targets
- PowerShell 7.7+ (`Set-StrictMode -Version Latest`, `param(...)` on line 1, UTF-8 no-BOM, AST parser 0 errors); Python `py_compile` + `pytest`; Node `node --check`.
- Zero hardcoded/printed secrets; owner-only email (`Shamimnyc786@gmail.com`); never touch Windows Defender, AnyDesk, Shizuku, SystemUI Tuner, or Test DPC-protected `com.shamim.remotemonitor` on Galaxy A56 (`100.80.120.118:5555`).
<!-- ZERO-C-RULES:END -->
