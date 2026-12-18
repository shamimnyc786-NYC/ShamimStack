import datetime
import py_compile
import shutil
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "hud_engine.py"
if not TARGET.exists():
    raise FileNotFoundError(f"Missing target file: {TARGET}")

stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
bak = TARGET.with_name(f"hud_engine.py.bak_{stamp}")
shutil.copy2(TARGET, bak)
print(f"[OK] Backed up hud_engine.py -> {bak}")

src = TARGET.read_text(encoding="utf-8")

# 1. Normalize accidental :1340 launcher references back to :1339
src = src.replace("Start-Qwen4-1340.ps1", "Start-Qwen4-1339.ps1")
src = src.replace("127.0.0.1:1340", "127.0.0.1:1339")
src = src.replace("Port :1340", "Port :1339")
src = src.replace("port_1340", "port_1339")

# 2. Throttle background ADB reconnect checks (45s cooldown) so they never trip the 3/15m breaker
old_adb_heal = """        deploy_lock = BASE_DIR / "adb_deploy.lock"
        if self.auto_heal_enabled and not deploy_lock.exists() and self._can_heal("adb_mesh"):"""

new_adb_heal = """        deploy_lock = BASE_DIR / "adb_deploy.lock"
        now_ts = time.time()
        last_adb_heal = getattr(self, "_last_adb_heal_ts", 0.0)
        if self.auto_heal_enabled and not deploy_lock.exists() and (now_ts - last_adb_heal >= 45.0):
            self._last_adb_heal_ts = now_ts"""

if old_adb_heal in src:
    src = src.replace(old_adb_heal, new_adb_heal, 1)
    print("[OK] Decoupled ADB reconnect loop from the 3-attempt breaker")

# 3. Locate ask_jarvis and helper boundaries cleanly
candidates_start = [
    src.find("    def _probe_port_1339(self)"),
    src.find("    def _probe_openai_port(self"),
    src.find("    def ask_jarvis(self, prompt: str) -> str:"),
]
valid_starts = [i for i in candidates_start if i != -1]
s_idx = min(valid_starts) if valid_starts else -1
e_idx = src.find("    def _main_loop(self):")

if s_idx == -1 or e_idx == -1 or e_idx <= s_idx:
    raise RuntimeError(
        f"Invalid boundaries in hud_engine.py: s_idx={s_idx}, e_idx={e_idx}"
    )

replacement_block = """    def _probe_openai_port(self, port: int) -> tuple[bool, str | None]:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=1.5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                models = payload.get("data") or []
                if models and isinstance(models[0], dict) and models[0].get("id"):
                    return True, str(models[0]["id"])
        except Exception:
            pass
        return False, None

    def _is_llama_server_running(self) -> bool:
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/NH"],
                timeout=3, text=True, creationflags=CREATE_NO_WINDOW
            )
            return "llama-server.exe" in out.lower()
        except Exception:
            return False

    def _start_port_1339_fallback(self, wait_sec: int = 150) -> tuple[bool, str | None, str]:
        local_app = Path.home() / "AppData" / "Local"
        candidates = [
            local_app / "llama-cpp-vulkan" / "Start-Qwen4-1339.ps1",
            BASE_DIR / "Start-Qwen4-1339.ps1",
            Path.home() / "Tools" / "Start-Qwen4-1339.ps1",
        ]
        launcher = next((p for p in candidates if p.exists()), None)
        if not launcher:
            return False, None, "Start-Qwen4-1339.ps1 not found in llama-cpp-vulkan, ShamimStack, or Tools."

        already_booting = self._is_llama_server_running()
        if not already_booting:
            pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
            if not pwsh_bin:
                return False, None, "PowerShell executable not found in PATH."
            try:
                subprocess.Popen(
                    [pwsh_bin, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(launcher)],
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:
                return False, None, f"Failed launching {launcher.name}: {exc}"

        deadline = time.time() + wait_sec
        while time.time() < deadline:
            time.sleep(1.5)
            ok, model_id = self._probe_openai_port(1339)
            if ok:
                note = "Attached to loading llama-server" if already_booting else f"Started via {launcher.name}"
                return True, model_id, note
        return False, None, f"Timed out after {wait_sec}s waiting for 127.0.0.1:1339/v1/models."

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

        p1339_ok, p1339_model = self._probe_openai_port(1339)
        p1340_ok, p1340_model = self._probe_openai_port(1340)
        ollama_models = _get_ollama_models()
        ollama_active_model = _select_ollama_model(ollama_models) if ollama_models else None

        if p1339_ok:
            active_route = f"llama-server (:1339) -> `{p1339_model}`"
        elif p1340_ok:
            active_route = f"HereticLab (:1340) -> `{p1340_model}`"
        elif ollama_active_model:
            active_route = f"Ollama (:11434) -> `{ollama_active_model}`"
        else:
            active_route = "Offline"

        # 1. Deterministic status
        if low in {"status", "sys", "health", "system status", "check status"}:
            with self.lock:
                st = dict(self.state)
            fleet = st.get("fleet") or {}
            devs = fleet.get("devices") or []
            if devs:
                adb_summary = ", ".join(
                    f"{d.get('name')} ({d.get('ip')}: {'ADB+TCP' if d.get('adb') else ('TCP' if d.get('tcp') else 'DOWN')})"
                    for d in devs
                )
            else:
                adb_summary = ", ".join(
                    f"{d['name']} ({d['ip']}:{d['port']}: {'TCP_UP' if self._tcp_open(d['ip'], d['port'], timeout=0.4) else 'DOWN'})"
                    for d in ADB_FLEET
                ) or "No fleet targets configured"

            fllm_lbl = "UP" if st.get("freellmapi_3001") else "DOWN"
            p1339_lbl = "ACTIVE" if p1339_ok else "FREE"
            p1340_lbl = "ACTIVE" if p1340_ok else "FREE"
            pwr_lbl = "AC" if st.get("ac_plugged") else "Battery"
            heal_lbl = "Enabled" if st.get("auto_heal_enabled") else "Disabled"

            return "\\n".join([
                "**System Status - ThinkPad P16s Gen 2 (Ryzen 7 PRO 7840U / Radeon 780M)**",
                f"- **Active AI Route:** {active_route}",
                f"- **Compute:** CPU {st.get('cpu_pct', 0)}% ({st.get('cpu_mhz', 0)} MHz) | GPU {st.get('gpu_pct', 0)}% | VRAM {st.get('vram_ded_gb', 0)} GB ded + {st.get('vram_shr_gb', 0)} GB shr",
                f"- **Memory & Power:** RAM {st.get('ram_used_gb', 0)}/{st.get('ram_total_gb', 0)} GB ({st.get('ram_pct', 0)}%) | Battery {st.get('battery_pct', 100)}% ({pwr_lbl})",
                f"- **Network:** Wi-Fi APIPA = `{st.get('wifi_apipa', False)}` | FreeLLM(:3001) = `{fllm_lbl}` | :1339 = `{p1339_lbl}` | :1340 = `{p1340_lbl}`",
                f"- **ADB Fleet:** {adb_summary}",
                f"- **Auto-Heal:** `{heal_lbl}`",
            ])

        # 2. Deterministic Wi-Fi telemetry (uses single quotes inside ps_cmd to avoid escaping issues)
        if low in {"monitor wifi", "test wifi issues", "test wifi", "check wifi", "wifi"}:
            with self.lock:
                apipa_flag = bool(self.state.get("wifi_apipa", False))
            pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
            detail = "Physical Wi-Fi adapter check unavailable."
            if pwsh_bin:
                ps_cmd = (
                    "$a = Get-NetAdapter | Where-Object { $_.HardwareInterface -and $_.InterfaceType -eq 71 -and $_.Name -notmatch '[*?]' } | Select-Object -First 1; "
                    "if (-not $a) { 'No physical Wi-Fi adapter found.' } else { "
                    "$ip = Get-NetIPConfiguration -InterfaceIndex $a.ifIndex -ErrorAction SilentlyContinue; "
                    "$v4 = ($ip.IPv4Address | Select-Object -First 1).IPAddress; "
                    "$gw = ($ip.IPv4DefaultGateway | Select-Object -First 1).NextHop; "
                    "'{0} [ifIndex {1}]: Status={2}, IPv4={3}, GW={4}' -f $a.Name, $a.ifIndex, $a.Status, $v4, $gw }"
                )
                try:
                    detail = subprocess.check_output(
                        [pwsh_bin, "-NoProfile", "-Command", ps_cmd],
                        timeout=5, text=True, creationflags=CREATE_NO_WINDOW
                    ).strip()
                except Exception as exc:
                    detail = f"Adapter probe error: {exc}"
            assessment = (
                "Confirmed APIPA fault on physical Wi-Fi; run `ipconfig /renew Wi-Fi`."
                if apipa_flag
                else "Physical Wi-Fi is healthy (virtual Wi-Fi Direct 169.254 adapters ignored)."
            )
            return f"**Wi-Fi Telemetry (Deterministic)**\\n- {detail}\\n- **APIPA Fault:** `{apipa_flag}` ({assessment})"

        # 3. Deterministic WIRES & ADB sync
        if low in {"adb", "heal adb", "sync wires", "wires"}:
            res = self.sync_all_wires()
            return f"**WIRES & ADB Watchdog Sync**\\n- {res.get('summary', 'Completed')}"

        # 4. Deterministic :1339 / Qwen4 upgrade & auto-start
        has_action = any(k in low for k in ("upgrade", "switch", "use", "restart", "reconfigure"))
        has_target = any(m in low for m in ("qwen4", "heretic", "35b", "1339", "model"))
        if low in {"upgrade", "upgrade model", "start 1339", "start qwen4"} or (has_action and has_target):
            if p1339_ok:
                return f"**Endpoint Active:** JARVIS is already routed to `{p1339_model}` on `http://127.0.0.1:1339/v1`."
            started, booted_model, note = self._start_port_1339_fallback(wait_sec=150)
            if started:
                with self.lock:
                    self.state["port_1339_owner"] = "ACTIVE"
                return f"**Port :1339 Ready ({note}):** JARVIS is now routed to `{booted_model}` on `http://127.0.0.1:1339/v1`."
            return f"**Port :1339 Auto-Start Fallback:** {note} Staying on {active_route}."

        # 5. General chat prompts -> prefer :1339, then :1340, then Ollama :11434
        with self.lock:
            snap = json.dumps(self.state)

        sys_msg = (
            "You are Jarvis, Shamim's chief of staff for his local workstation and workflows. "
            "Be concise, distinguish measured telemetry from inference, and never invent CLI flags or Linux commands on Windows."
        )

        for port, m_id in ((1339, p1339_model if p1339_ok else None), (1340, p1340_model if p1340_ok else None)):
            if not m_id:
                continue
            chat_payload = json.dumps({
                "model": m_id,
                "temperature": 0.3,
                "stream": False,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": f"Live telemetry: {snap}\\n\\nUser request: {prompt}"},
                ],
            }).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=chat_payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=90.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    choices = data.get("choices") or []
                    if choices:
                        content = ((choices[0].get("message") or {}).get("content") or "").strip()
                        if content:
                            return content
            except Exception as exc:
                if not ollama_active_model and port == 1340:
                    return f"Port :{port} query failed ({m_id}): {exc}"

        if not ollama_active_model:
            return "Ports :1339, :1340, and Ollama (:11434) are all offline."

        payload = json.dumps({
            "model": ollama_active_model,
            "stream": False,
            "options": {"num_ctx": 4096},
            "prompt": f"{sys_msg}\\nLive telemetry: {snap}\\n\\nUser request: {prompt}",
        }).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("response", "").strip() or "(Empty response)"
        except Exception as e:
            return f"Jarvis query failed ({ollama_active_model}): {e}"

"""

patched = src[:s_idx] + replacement_block + src[e_idx:]
compile(patched, str(TARGET), "exec")
TARGET.write_text(patched, encoding="utf-8")
py_compile.compile(str(TARGET), doraise=True)
print("[PASS] Patched and bytecode-compiled hud_engine.py (V2)")
