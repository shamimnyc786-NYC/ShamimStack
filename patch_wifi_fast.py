import py_compile
from pathlib import Path

target = Path(__file__).resolve().parent / "hud_engine.py"
src = target.read_text(encoding="utf-8")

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
            try:
                wlan_out = subprocess.check_output(
                    ["netsh", "wlan", "show", "interfaces"],
                    timeout=2, text=True, creationflags=CREATE_NO_WINDOW
                )
                for line in wlan_out.splitlines():
                    if line.strip().startswith("SSID") and "BSSID" not in line:
                        ssid_str = line.split(":", 1)[1].strip()
                        break
            except Exception:
                pass
            detail = f"Wi-Fi: SSID={ssid_str}, IPv4={ipv4_str}" """

if old_wifi_probe.strip() in src:
    src = src.replace(old_wifi_probe.strip(), new_wifi_probe.strip(), 1)
    compile(src, str(target), "exec")
    target.write_text(src, encoding="utf-8")
    py_compile.compile(str(target), doraise=True)
    print("[PASS] Upgraded monitor wifi probe to instant Python netsh/psutil")
else:
    print("[SKIP] Wi-Fi probe block already updated")
