#!/usr/bin/env python3
"""
Apply fixes to hud_engine.py:
1. Add missing sync_all_wires() method
2. Upgrade ask_jarvis with deterministic command router + :1339 auto-routing & fallback
"""

import datetime
import shutil
from pathlib import Path

TARGET = Path(r"C:\Users\Shamim\ShamimStack\hud_engine.py")
if not TARGET.exists():
    raise FileNotFoundError(f"Missing target file: {TARGET}")

stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
backup = TARGET.with_name(f"hud_engine.py.bak_{stamp}")
shutil.copy2(TARGET, backup)
print(f"[OK] Backed up hud_engine.py -> {backup}")

src = TARGET.read_text(encoding="utf-8")

# ============================================================
# Fix 1: Add sync_all_wires() method after _evaluate_healing
# ============================================================
# Find the end of _evaluate_healing method and add sync_all_wires before _probe_port_3001

old_heal_tail = """return {"ok": False, "msg": "Unknown or expired approval ID."}

    def _probe_port_3001(self) -> tuple[bool, str | None]:"""

new_heal_tail = """return {"ok": False, "msg": "Unknown or expired approval ID."}

    def sync_all_wires(self) -> dict:
        \"\"\"Sync all ADB wires (Tailscale mesh) and return summary.\"\"\"
        summary_lines = []
        adb_bin = find_adb()
        if not adb_bin:
            return {"summary": "ADB not found in PATH", "ok": False}

        deploy_lock = BASE_DIR / "adb_deploy.lock"
        if deploy_lock.exists():
            return {"summary": "Deployment lock active, skipping ADB mesh sync", "ok": True}

        if not self.auto_heal_enabled:
            return {"summary": "Auto-heal disabled, skipping ADB mesh sync", "ok": True}

        healed = 0
        checked = 0
        for d in ADB_FLEET:
            target = f"{d['ip']}:{d['port']}"
            checked += 1
            if self._tcp_open(d["ip"], d["port"], timeout=0.6):
                try:
                    devs = subprocess.check_output(
                        [adb_bin, "devices"], timeout=4, text=True, creationflags=CREATE_NO_WINDOW
                    )
                    if f"{target}\\tdevice" not in devs:
                        out = subprocess.check_output(
                            [adb_bin, "connect", target], timeout=5, text=True, creationflags=CREATE_NO_WINDOW
                        ).strip()
                        self._audit("TIER-0", "adb_mesh", f"adb connect {target}", out)
                        healed += 1
                except Exception as exc:
                    self._audit("TIER-0", "adb_mesh", f"adb connect {target}", f"Failed: {exc}")

        summary = f"Checked {checked} targets, healed {healed} connections"
        return {"summary": summary, "ok": True, "checked": checked, "healed": healed}

    def _probe_port_3001(self) -> tuple[bool, str | None]:"""

if old_heal_tail not in src:
    raise RuntimeError("Could not locate _evaluate_healing tail in hud_engine.py")
src = src.replace(old_heal_tail, new_heal_tail, 1)
print("[OK] Added sync_all_wires() method")

# ============================================================
# Fix 2: Upgrade ask_jarvis with deterministic command router
# ============================================================
# Find the ask_jarvis method and replace it entirely

start_marker = "    def ask_jarvis(self, prompt: str) -> str:"
end_marker = "    def _main_loop(self):"

s_idx = src.find(start_marker)
e_idx = src.find(end_marker)
if s_idx == -1 or e_idx == -1 or e_idx <= s_idx:
    raise RuntimeError("Could not locate ask_jarvis method boundaries in hud_engine.py")

# PowerShell command - carefully escaped for Python string
ps_cmd_template = r'$a = Get-NetAdapter | Where-Object { $_.HardwareInterface -and $_.InterfaceType -eq 71 -and $_.Name -notmatch \'[*?]\' } | Select-Object -First 1; if (-not $a) { \'No physical Wi-Fi adapter found.\' } else { $ip = (Get-NetIPConfiguration -InterfaceIndex $a.ifIndex -ErrorAction SilentlyContinue); $v4 = ($ip.IPv4Address | Select-Object -First 1).IPAddress; $gw = ($ip.IPv4DefaultGateway | Select-Object -First 1).NextHop; \'"$($a.Name) [ifIndex $($a.ifIndex)]: Status=$($a.Status), IPv4=$v4, GW=$gw"\' }'

new_ask_jarvis = f'''    def _probe_port_1339(self) -> tuple[bool, str | None]:
        try:
            with urllib.request.urlopen("http://127.0.0.1:1339/v1/models", timeout=1.5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                models = payload.get("data") or []
                if models and isinstance(models[0], dict) and models[0].get("id"):
                    return True, str(models[0]["id"])
        except Exception:
            pass
        return False, None

    def _start_port_1339_fallback(self, wait_sec: int = 25) -> tuple[bool, str | None, str]:
        local_app = Path.home() / "AppData" / "Local"
        candidates = [
            local_app / "llama-cpp-vulkan" / "Start-Qwen4-1339.ps1",
            BASE_DIR / "Start-Qwen4-1339.ps1",
            Path(r"C:\\\\Users\\\\Shamim\\\\Tools\\\\Start-Qwen4-1339.ps1"),
        ]
        launcher = next((p for p in candidates if p.exists()), None)
        if not launcher:
            return False, None, "Start-Qwen4-1339.ps1 not found in llama-cpp-vulkan, ShamimStack, or Tools."

        pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
        if not pwsh_bin:
            return False, None, "PowerShell executable not found in PATH."

        try:
            subprocess.Popen(
                [pwsh_bin, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(launcher)],
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            return False, None, f"Failed launching {{launcher.name}}: {{exc}}"

        deadline = time.time() + wait_sec
        while time.time() < deadline:
            time.sleep(1.0)
            ok, model_id = self._probe_port_1339()
            if ok:
                return True, model_id, f"Started via {{launcher.name}}"
        return False, None, f"Timed out after {{wait_sec}}s waiting for 127.0.0.1:1339/v1/models."

    def ask_jarvis(self, prompt: str) -> str:
        clean = prompt.strip()
        low = clean.lower().rstrip("?!.")

        def _select_ollama_model(candidates: list[str]) -> str:
            if not candidates:
                return "heretic-qwen3-4b:latest"
            def _rank(tag: str) -> tuple[int, int, str]:
                t = tag.lower()
                hq = 1 if ("heretic" in t and "qwen" in t) else 0
                ver_pts = 0
                for tok, pts in [("qwen3.8", 380), ("qwen3.6", 360), ("qwen3.5", 350), ("qwen3", 300), ("qwen2.5", 250), ("qwen", 200)]:
                    if tok in t:
                        ver_pts = max(ver_pts, pts)
                fit_pts = 20 if any(sz in t for sz in ("4b", "7b", "8b", "9b", "12b", "14b")) else 0
                return (hq, ver_pts + fit_pts, tag)
            return max(candidates, key=_rank)

        def _get_ollama_models() -> list[str]:
            try:
                with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as resp:
                    tags = json.loads(resp.read().decode("utf-8")).get("models", [])
                    return [str(m.get("name", "")).strip() for m in tags if str(m.get("name", "")).strip()]
            except Exception:
                return []

        p3001_ok, p3001_model = self._probe_port_3001()
        if p3001_ok and p3001_model:
            p1339_ok, p1339_model = False, None
            ollama_active_model = None
            active_route = f"FreeLLM API (:3001) -> `{{p3001_model}}`"
        else:
            p1339_ok, p1339_model = self._probe_port_1339()
            ollama_models = _get_ollama_models()
            ollama_active_model = _select_ollama_model(ollama_models) if ollama_models else None
            active_route = (
                f"llama-server (:1339) -> `{{p1339_model}}`"
                if p1339_ok
                else (f"Ollama (:11434) -> `{{ollama_active_model}}`" if ollama_active_model else "Offline")
            )

        # Deterministic operational routing (instant response, zero 4B timeouts/hallucinations)
        if low in {{"status", "sys", "health", "system status", "check status"}}:
            with self.lock:
                st = self.state
            return "\\\\n".join([
                "**System Status - ThinkPad P16s Gen 2 (Ryzen 7 PRO 7840U / Radeon 780M)**",
                f"- **Active AI Route:** {{active_route}}",
                f"- **Compute:** CPU {{st.get('cpu_pct', 0)}}% ({{st.get('cpu_mhz', 0)}} MHz) | GPU {{st.get('gpu_pct', 0)}}% | VRAM {{st.get('vram_ded_gb', 0)}} GB ded / {{st.get('vram_shr_gb', 0)}} GB shr",
                f"- **Memory & Power:** RAM {{st.get('ram_used_gb', 0)}}/{{st.get('ram_total_gb', 0)}} GB ({{st.get('ram_pct', 0)}}%) | Vmmem {{st.get('vmmem_gb', 0)}} GB | Batt {{st.get('battery_pct', 100)}}% {{'AC' if st.get('ac_plugged') else 'DC'}}",
                f"- **Network:** Wi-Fi APIPA = `{{st.get('wifi_apipa', False)}}` | FreeLLM(:3001) = `{{'UP' if st.get('freellmapi_3001') else 'DOWN'}}` | Port :31415 = `{{'CLOSED' if st.get('port_31415_closed') else 'OPEN'}}`",
                f"- **ADB Fleet:** " + (
                    ", ".join(
                        f"{{d.get('name')}} ({{d.get('ip')}}: {{'ADB+TCP' if d.get('adb') else ('TCP' if d.get('tcp') else 'DOWN')}})"
                        for d in st.get('fleet', {{}}).values()
                    ) or "No fleet targets configured"
                ),
                f"- **Auto-Heal:** `{{'Enabled' if st.get('auto_heal_enabled') else 'Disabled'}}`",
            ])

        if low in {{"monitor wifi", "test wifi issues", "test wifi", "check wifi", "wifi"}}:
            with self.lock:
                apipa_flag = bool(self.state.get("wifi_apipa", False))
            pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
            detail = "Physical Wi-Fi adapter check unavailable."
            if pwsh_bin:
                ps_cmd = {ps_cmd_template!r}
                try:
                    detail = subprocess.check_output(
                        [pwsh_bin, "-NoProfile", "-Command", ps_cmd],
                        timeout=5, text=True, creationflags=CREATE_NO_WINDOW
                    ).strip()
                except Exception as exc:
                    detail = f"Adapter probe error: {{exc}}"
            assessment = (
                "Confirmed APIPA fault on physical Wi-Fi; run `ipconfig /renew Wi-Fi`."
                if apipa_flag
                else "Physical Wi-Fi is healthy (virtual Wi-Fi Direct 169.254 adapters ignored)."
            )
            return f"**Wi-Fi Telemetry (Deterministic)**\\\\n- {{detail}}\\\\n- **APIPA Fault:** `{{apipa_flag}}` ({{assessment}})"

        if low in {{"adb", "heal adb", "sync wires", "wires"}}:
            res = self.sync_all_wires()
            return f"**WIRES & ADB Watchdog Sync**\\\\n- {{res.get('summary', 'Completed')}}"

        if any(k in low for k in ("upgrade", "switch", "use", "restart", "reconfigure")) and any(
            m in low for m in ("qwen4", "heretic", "35b", "1339", "model")
        ):
            if p1339_ok:
                return f"**Endpoint Active:** JARVIS is already routed to `{{p1339_model}}` on `http://127.0.0.1:1339/v1`"
            started, booted_model, note = self._start_port_1339_fallback()
            if started:
                with self.lock:
                    self.state["port_1339_owner"] = "ACTIVE"
                return f"**Port :1339 Started ({{note}}):** JARVIS is now routed to `{{booted_model}}` on `http://127.0.0.1:1339/v1`"
            return f"**Port :1339 Auto-Start Fallback:** {{note}} Staying on {{active_route}}."

        # General chat prompts -> prefer FreeLLM API on :3001, then :1339, then Ollama :11434
        with self.lock:
            snap = json.dumps(self.state)

        sys_msg = (
            "You are Jarvis, Shamim's chief of staff for his local workstation and workflows. "
            "Be concise, distinguish measured telemetry from inference, and never invent CLI flags or Linux commands "
            "on Windows. Use the live state JSON as ground truth."
        )

        if p3001_ok and p3001_model:
            endpoint = "http://127.0.0.1:3001/v1/chat/completions"
            model = p3001_model
        elif p1339_ok and p1339_model:
            endpoint = "http://127.0.0.1:1339/v1/chat/completions"
            model = p1339_model
        else:
            endpoint = "http://127.0.0.1:11434/api/chat"
            model = ollama_active_model or "heretic-qwen3-4b:latest"

        payload = json.dumps({{
            "model": model,
            "messages": [
                {{"role": "system", "content": sys_msg + "\\\\n\\\\n[Workstation Telemetry]\\\\n" + snap}},
                {{"role": "user", "content": clean}},
            ],
            "stream": False,
        }}).encode("utf-8")

        req = urllib.request.Request(endpoint, data=payload, headers={{"Content-Type": "application/json"}}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=90.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "choices" in data:
                    return data["choices"][0]["message"]["content"].strip()
                if "message" in data:
                    return data["message"]["content"].strip()
                return str(data)
        except Exception as e:
            return f"Jarvis query failed ({{model}}): {{e}}"

'''

# Replace the entire ask_jarvis method (from start_marker to just before end_marker)
src = src[:s_idx] + new_ask_jarvis + src[e_idx:]

print("[OK] Upgraded ask_jarvis with deterministic command router + :1339 auto-routing")

# ============================================================
# Write the patched file
# ============================================================
TARGET.write_text(src, encoding="utf-8")
print(f"[OK] Wrote patched hud_engine.py ({len(src)} chars)")

# Validate syntax
import py_compile
try:
    py_compile.compile(str(TARGET), doraise=True)
    print("[OK] Syntax validation passed")
except py_compile.PyCompileError as e:
    print(f"[ERROR] Syntax validation failed: {e}")
    # Restore backup
    shutil.copy2(backup, TARGET)
    print(f"[OK] Restored backup")
    raise

print("\nAll fixes applied successfully!")
print(f"Backup saved at: {backup}")