#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$StackRoot = 'C:\Users\Shamim\ShamimStack',
    [int]$Port8771 = 8771
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$enginePy = Join-Path $StackRoot 'hud_engine.py'
if (-not (Test-Path -LiteralPath $enginePy)) {
    throw "Missing $enginePy"
}

$bakPath = "$enginePy.$((Get-Date).ToString('yyyyMMdd_HHmmss')).bak"
Copy-Item -LiteralPath $enginePy -Destination $bakPath -Force
Write-Host "[BAK] $bakPath" -ForegroundColor DarkGray

$pyCode = Get-Content -LiteralPath $enginePy -Raw

# 1. Inject safe local tool helpers right before class TelemetryEngine:
$toolHelpers = @'
# --- JARVIS OPERATOR TOOLS (SAFE READ-ONLY) ---
_USER_HOME = os.environ.get("USERPROFILE", os.path.expanduser("~"))
_ALLOWED_TOOL_ROOTS = [
    os.path.normcase(os.path.abspath(str(Path(__file__).resolve().parent))),
    os.path.normcase(os.path.abspath(os.path.join(_USER_HOME, "AndroidStudioProjects", "ReMoni"))),
    os.path.normcase(os.path.abspath(os.path.join(_USER_HOME, "StudioProjects", "ReMoni"))),
    os.path.normcase(os.path.abspath(os.path.join(_USER_HOME, "Tools"))),
    os.path.normcase(os.path.abspath(os.path.join(_USER_HOME, "Documents", "PowerShell"))),
    os.path.normcase(os.path.abspath(os.path.join(os.environ.get("LOCALAPPDATA", ""), "JARVIS", "logs"))),
]

def _is_allowed_path(path_str: str) -> bool:
    try:
        target = os.path.normcase(os.path.abspath(path_str))
        return any(target == root or target.startswith(root + os.sep) for root in _ALLOWED_TOOL_ROOTS)
    except Exception:
        return False

def _jarvis_exec_tool(name: str, args: dict) -> str:
    try:
        if name == "read_file":
            p = str(args.get("path", "")).strip()
            start = max(1, int(args.get("start_line", 1)))
            max_lines = min(160, max(1, int(args.get("max_lines", 80))))
            if not p or not _is_allowed_path(p) or not os.path.isfile(p):
                return f"Error: file not found or outside allowed workspace roots: {p}"
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            chunk = lines[start - 1 : start - 1 + max_lines]
            return f"File: {p} (lines {start}-{start + len(chunk) - 1} of {len(lines)})\n" + "".join(chunk)

        if name == "tail_log":
            p = str(args.get("path", "")).strip()
            n = min(80, max(1, int(args.get("lines", 30))))
            if p and not os.path.isabs(p):
                p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "JARVIS", "logs", p)
            if not p or not _is_allowed_path(p) or not os.path.isfile(p):
                return f"Error: log not found or outside allowed roots: {p}"
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            return f"Tail {n} of {p}:\n" + "".join(lines[-n:])

        if name == "list_recent_files":
            limit = min(15, max(1, int(args.get("limit", 8))))
            found = []
            for root in _ALLOWED_TOOL_ROOTS[:3]:
                if not os.path.isdir(root):
                    continue
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d not in {".git", "build", ".gradle", "node_modules", "__pycache__", ".venv", "venv"}]
                    for fn in filenames:
                        if fn.endswith((".kt", ".kts", ".py", ".ps1", ".psm1", ".json", ".log", ".md")):
                            full = os.path.join(dirpath, fn)
                            try:
                                found.append((os.path.getmtime(full), full))
                            except OSError:
                                pass
            found.sort(reverse=True)
            return "\n".join(f for _, f in found[:limit]) or "No recent files found."

        if name == "run_safe_diag":
            check = str(args.get("check", "ports")).strip().lower()
            if check == "adb_devices":
                out = subprocess.check_output(["adb", "devices", "-l"], timeout=6, text=True, stderr=subprocess.STDOUT)
                return out.strip()
            if check == "ram_procs":
                procs = []
                for proc in psutil.process_iter(["pid", "name", "memory_info"]):
                    try:
                        mb = round(proc.info["memory_info"].rss / (1024 * 1024), 1)
                        procs.append((mb, proc.info["pid"], proc.info["name"]))
                    except Exception:
                        pass
                procs.sort(reverse=True)
                vm = psutil.virtual_memory()
                top = "\n".join(f"{name} (PID {pid}): {mb} MB" for mb, pid, name in procs[:8])
                return f"RAM Free: {round(vm.available / (1024**3), 2)} GB / {round(vm.total / (1024**3), 2)} GB\n{top}"
            if check == "ports":
                import socket
                res = []
                for port in (1339, 1340, 3001, 8771, 11434):
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                        s.settimeout(0.4)
                        up = (s.connect_ex(("127.0.0.1", port)) == 0)
                    res.append(f":{port}={'UP' if up else 'DOWN'}")
                return " | ".join(res)
            return f"Unknown diag check: {check}"

        return f"Unknown tool: {name}"
    except Exception as e:
        return f"Tool {name} failed: {e}"

_JARVIS_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read lines from a local workspace file (ShamimStack, ReMoni, Tools, PowerShell, or JARVIS logs).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file."},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                    "max_lines": {"type": "integer", "description": "Max lines to read (default 80, max 160)."}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "tail_log",
            "description": "Tail the last N lines of a log file (pass filename like llama-1339.err.log or full path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Log filename in JARVIS logs or full path."},
                    "lines": {"type": "integer", "description": "Number of lines to return (default 30, max 80)."}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_recent_files",
            "description": "List the most recently modified files across ShamimStack, ReMoni, and Tools.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Max files to return (default 8, max 15)."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_safe_diag",
            "description": "Run a safe read-only diagnostic: 'ports', 'ram_procs', or 'adb_devices'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "check": {"type": "string", "enum": ["ports", "ram_procs", "adb_devices"]}
                },
                "required": ["check"]
            }
        }
    }
]
# --- END JARVIS OPERATOR TOOLS ---

'@

if ($pyCode -notmatch '# --- JARVIS OPERATOR TOOLS') {
    $pyCode = [regex]::Replace($pyCode, '(?m)^class TelemetryEngine:', ($toolHelpers + 'class TelemetryEngine:'), 1)
}

# 2. Replace ask_jarvis with rolling memory + 3-step tool-calling loop on :1339
$newAskMethod = @'
    def ask_jarvis(self, prompt: str) -> str:
        if not hasattr(self, "chat_history"):
            self.chat_history = []

        if prompt.strip().lower() in {"/clear", "reset", "clear"}:
            self.chat_history.clear()
            return "Conversation memory cleared."

        editor_ctx = get_active_editor_context()
        with self.lock:
            state_copy = dict(self.state)
        state_copy["foreground_process"] = editor_ctx.get("foreground_process", "unknown")
        state_copy["foreground_title"] = editor_ctx.get("foreground_title", "")
        state_copy["recent_workspace_file"] = editor_ctx.get("recent_workspace_file", "none")

        system_prompt = (
            "You are JARVIS, an active local systems and coding operator on Shamim's ThinkPad P16s Gen 2, "
            "powered by Qwen4-35B-A3B-Uncensored on :1339.\n"
            "Rules:\n"
            "1. Never give dead-end answers. Use your tools (read_file, tail_log, list_recent_files, run_safe_diag) "
            "whenever you need to inspect files, logs, RAM, ports, or ADB instead of saying data is missing.\n"
            "2. Keep answers concise, direct, and actionable. If a fix requires a command, provide the exact PowerShell 7 or ADB command.\n"
            "3. Never fabricate metrics, file contents, or tool results.\n\n"
            f"Active Window: {state_copy['foreground_process']} | {state_copy['foreground_title']}\n"
            f"Recent File: {state_copy['recent_workspace_file']}\n"
            f"Live State: {json.dumps(state_copy)}"
        )

        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(self.chat_history[-8:])
        messages.append({"role": "user", "content": prompt})

        try:
            final_reply = ""
            for _ in range(3):
                payload = json.dumps({
                    "model": "Qwen4-35B-A3B-Uncensored-Q4_K_M",
                    "messages": messages,
                    "tools": _JARVIS_TOOL_SCHEMAS,
                    "tool_choice": "auto",
                    "temperature": 0.7,
                    "top_p": 0.8,
                    "top_k": 20,
                    "presence_penalty": 1.5,
                    "reasoning_effort": "none",
                    "stream": False,
                }).encode("utf-8")

                req = urllib.request.Request(
                    "http://127.0.0.1:1339/v1/chat/completions",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90.0) as resp:
                    msg = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]

                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    final_reply = (msg.get("content") or "").strip()
                    break

                messages.append(msg)
                for tc in tool_calls:
                    fn = tc.get("function", {})
                    t_name = fn.get("name", "")
                    raw_args = fn.get("arguments", "{}")
                    t_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                    t_out = _jarvis_exec_tool(t_name, t_args)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", "call_0"),
                        "name": t_name,
                        "content": t_out[:2500],
                    })

            if not final_reply:
                final_reply = "Completed tool checks, but no final summary was returned."

            self.chat_history.append({"role": "user", "content": prompt})
            self.chat_history.append({"role": "assistant", "content": final_reply})
            self.chat_history = self.chat_history[-10:]
            return final_reply
        except Exception as e:
            return f"Qwen4 (:1339) operator request failed: {e}"
'@

$pattern = '(?ms)^    def ask_jarvis\(self, prompt: str\) -> str:.*?(?=^    def |\nclass |\nif __name__)'
if ($pyCode -notmatch $pattern) {
    throw "Could not locate 'def ask_jarvis(self, prompt: str) -> str:' in $enginePy"
}

$updatedPy = [regex]::Replace($pyCode, $pattern, ($newAskMethod + "`r`n`r`n"), 1)
Set-Content -LiteralPath $enginePy -Value $updatedPy -Encoding UTF8

# 3. Compile check with automatic rollback on error
$venvDir = Join-Path $StackRoot '.venv'
$pyExe   = Join-Path $venvDir 'Scripts\python.exe'
$pywExe  = Join-Path $venvDir 'Scripts\pythonw.exe'
$pyCheck = if (Test-Path -LiteralPath $pyExe) { $pyExe } else { 'python' }
$runner  = if (Test-Path -LiteralPath $pywExe) { $pywExe } elseif (Test-Path -LiteralPath $pyExe) { $pyExe } else { 'python' }

& $pyCheck -m py_compile $enginePy
if ($LASTEXITCODE -ne 0) {
    Copy-Item -LiteralPath $bakPath -Destination $enginePy -Force
    throw "py_compile failed; rolled back $enginePy from $bakPath"
}
Write-Host "[OK] py_compile passed" -ForegroundColor Green

# 4. Restart hud_engine.py cleanly
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match 'hud_engine\.py' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Start-Process -FilePath $runner -ArgumentList "`"$enginePy`"" -WindowStyle Hidden | Out-Null

$hudReady = $false
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$Port8771/health" -TimeoutSec 2 -ErrorAction Stop
        if ($h.ok) { $hudReady = $true; break }
    } catch { }
}
if (-not $hudReady) {
    throw "hud_engine.py did not respond on :$Port8771/health"
}
Write-Host "[OK] :$Port8771 healthy" -ForegroundColor Green

# 5. Live tool-call + memory verification
$probe = Invoke-RestMethod -Uri "http://127.0.0.1:$Port8771/ask" `
    -Method Post `
    -ContentType 'application/json; charset=utf-8' `
    -Body (@{ prompt = "Use your tools to check which local ports are up and list my 3 most recent workspace files." } | ConvertTo-Json) `
    -TimeoutSec 90

Write-Host "`n=== OPERATOR VERIFICATION ===" -ForegroundColor Cyan
$probe.reply
