import py_compile
from pathlib import Path

target = Path(r"C:\Users\Shamim\ShamimStack\hud_engine.py")
src = target.read_text(encoding="utf-8")

# A. Filter _is_llama_server_running specifically to port 1339 (ignore :1340 HereticLab)
old_llama_check = """    def _is_llama_server_running(self) -> bool:
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/NH"],
                timeout=3, text=True, creationflags=CREATE_NO_WINDOW
            )
            return "llama-server.exe" in out.lower()
        except Exception:
            return False"""

new_llama_check = """    def _is_llama_server_running(self) -> bool:
        try:
            out = subprocess.check_output(
                ["wmic", "process", "where", "name='llama-server.exe'", "get", "CommandLine"],
                timeout=3, text=True, creationflags=CREATE_NO_WINDOW
            )
            return "1339" in out
        except Exception:
            return False"""

if old_llama_check in src:
    src = src.replace(old_llama_check, new_llama_check, 1)
    print("[OK] Filtered _is_llama_server_running() to port 1339")

# B. Prevent cold-start 0.0/0.0 GB RAM & FreeLLM=DOWN in status right after :8771 restart
old_status_block = """        if low in {"status", "sys", "health", "system status", "check status"}:
            with self.lock:
                st = dict(self.state)"""

new_status_block = """        if low in {"status", "sys", "health", "system status", "check status"}:
            with self.lock:
                st = dict(self.state)
            if not st.get("ram_total_gb"):
                vm = psutil.virtual_memory()
                st["cpu_pct"] = round(psutil.cpu_percent(interval=None), 1)
                freq = psutil.cpu_freq()
                st["cpu_mhz"] = int(freq.current) if freq else 0
                st["ram_pct"] = round(vm.percent, 1)
                st["ram_used_gb"] = round(vm.used / (1024 ** 3), 2)
                st["ram_total_gb"] = round(vm.total / (1024 ** 3), 2)
                st["freellmapi_3001"] = self._tcp_open("127.0.0.1", 3001, timeout=0.4)"""

if old_status_block in src:
    src = src.replace(old_status_block, new_status_block, 1)
    print("[OK] Added live psutil/port-3001 fallback for cold-start status queries")

# C. Replace 5s pwsh.exe Wi-Fi subprocess with instant (<30ms) psutil + netsh probe
old_wifi_probe = """            pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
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
                    detail = f"Adapter probe error: {exc}" """

new_wifi_probe = """            wifi_addrs = [
                a.address for a in psutil.net_if_addrs().get("Wi-Fi", [])
                if getattr(a.family, "name", "") == "AF_INET"
            ]
            ipv4_str = ", ".join(wifi_addrs) if wifi_addrs else "None"
            ssid_str = "Disconnected"
            state_str = "Unknown"
            try:
                wlan_out = subprocess.check_output(
                    ["netsh", "wlan", "show", "interfaces"],
                    timeout=2, text=True, creationflags=CREATE_NO_WINDOW
                )
                for line in wlan_out.splitlines():
                    s = line.strip()
                    if s.startswith("State"):
                        state_str = s.split(":", 1)[1].strip()
                    elif s.startswith("SSID") and "BSSID" not in s:
                        ssid_str = s.split(":", 1)[1].strip()
            except Exception:
                pass
            detail = f"Wi-Fi: State={state_str}, SSID={ssid_str}, IPv4={ipv4_str}" """

if old_wifi_probe.strip() in src:
    src = src.replace(old_wifi_probe.strip(), new_wifi_probe.strip(), 1)
    print("[OK] Replaced pwsh Wi-Fi probe with instant psutil + netsh check")

compile(src, str(target), "exec")
target.write_text(src, encoding="utf-8")
py_compile.compile(str(target), doraise=True)
print("[PASS] Bytecode-compiled C:\\Users\\Shamim\\ShamimStack\\hud_engine.py")