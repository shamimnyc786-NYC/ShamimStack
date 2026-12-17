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
- If an installer hardcodes `%LOCALAPPDATA%\Programs\*`, `%APPDATA%\*`, or `%USERPROFILE.\*`, **pre-junction** (`mklink /J`) that path to `D:\Apps\*` or `E:\Apps\*` *before* running the installer, and re-verify/relocate *after* install in case the installer replaced the junction.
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