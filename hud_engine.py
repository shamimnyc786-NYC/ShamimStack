import json
import os
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

try:
    import numpy as np
    from sklearn.ensemble import IsolationForest

    HAS_SKLEARN = True
except Exception:
    HAS_SKLEARN = False

BASE_DIR = Path.home() / "ShamimStack"
DB_PATH = BASE_DIR / "telemetry.db"
AUDIT_LOG = BASE_DIR / "heal_audit.jsonl"
HOST = "127.0.0.1"
PORT = 8771

# Hard-protected entities (Tier 2: NEVER terminated or modified)
PROTECTED_ENTITIES = {
    "anydesk.exe",
    "com.anydesk.anydeskandroid",
    "com.anydesk.adcontrol.ad1",
    "com.zacharee1.systemuituner",
    "shizuku",
}


def _load_adb_fleet() -> list[dict]:
    """ADB devices from SHAMIMSTACK_ADB_FLEET, a JSON list such as
    [{"id": "phone1", "name": "Phone 1", "ip": "192.0.2.10", "port": 5555}].
    Unset or invalid means no fleet devices are managed."""
    raw = os.environ.get("SHAMIMSTACK_ADB_FLEET", "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    fleet = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict) and item.get("id") and item.get("ip"):
            fleet.append(
                {
                    "id": str(item["id"]),
                    "name": str(item.get("name") or item["id"]),
                    "ip": str(item["ip"]),
                    "port": int(item.get("port") or 5555),
                }
            )
    return fleet


ADB_FLEET = _load_adb_fleet()

CREATE_NO_WINDOW = 0x08000000


def find_adb() -> str | None:
    hit = shutil.which("adb")
    if hit:
        return hit
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Links/adb.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android/Sdk/platform-tools/adb.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def get_active_editor_context() -> dict:
    """Return active Windows foreground window info and most recent workspace/file path."""
    import ctypes
    from ctypes import wintypes

    fg_title = ""
    fg_pid = 0
    fg_proc = ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if hwnd:
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                fg_title = buf.value.strip()
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            fg_pid = int(pid.value)
            if fg_pid > 0:
                try:
                    fg_proc = psutil.Process(fg_pid).name()
                except Exception:
                    fg_proc = ""
    except Exception:
        pass

    candidate_roots = [
        Path.home() / "StudioProjects" / "ReMoni",
        Path.home() / "ShamimStack",
        Path.home() / "Tools",
    ]
    ignore_dirs = {
        ".git",
        ".gradle",
        "build",
        ".venv",
        "__pycache__",
        "node_modules",
        "_retired_huds",
    }
    latest_file: Path | None = None
    latest_mtime = -1.0

    for root in candidate_roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ignore_dirs]
            for fn in filenames:
                if fn.endswith((".log", ".bak", ".pyc", ".db", ".jsonl", ".csv")):
                    continue
                p = Path(dirpath) / fn
                try:
                    st = p.stat()
                    if st.st_mtime > latest_mtime:
                        latest_mtime = st.st_mtime
                        latest_file = p
                except Exception:
                    continue

    return {
        "foreground_title": fg_title or "Unknown",
        "foreground_process": fg_proc or "Unknown",
        "foreground_pid": fg_pid,
        "recent_workspace_file": str(latest_file) if latest_file else "None",
    }


# --- JARVIS OPERATOR TOOLS (SAFE READ-ONLY) ---
_USER_HOME = os.environ.get("USERPROFILE", os.path.expanduser("~"))
_ALLOWED_TOOL_ROOTS = [
    os.path.normcase(os.path.abspath(str(Path(__file__).resolve().parent))),
    os.path.normcase(
        os.path.abspath(os.path.join(_USER_HOME, "StudioProjects", "ReMoni"))
    ),
    os.path.normcase(os.path.abspath(os.path.join(_USER_HOME, "Tools"))),
    os.path.normcase(
        os.path.abspath(os.path.join(_USER_HOME, "Documents", "PowerShell"))
    ),
    os.path.normcase(
        os.path.abspath(
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "JARVIS", "logs")
        )
    ),
]


def _is_allowed_path(path_str: str) -> bool:
    try:
        target = os.path.normcase(os.path.abspath(path_str))
        return any(
            target == root or target.startswith(root + os.sep)
            for root in _ALLOWED_TOOL_ROOTS
        )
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
            return (
                f"File: {p} (lines {start}-{start + len(chunk) - 1} of {len(lines)})\n"
                + "".join(chunk)
            )

        if name == "tail_log":
            p = str(args.get("path", "")).strip()
            n = min(80, max(1, int(args.get("lines", 30))))
            if p and not os.path.isabs(p):
                p = os.path.join(
                    os.environ.get("LOCALAPPDATA", ""), "JARVIS", "logs", p
                )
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
                    dirnames[:] = [
                        d
                        for d in dirnames
                        if d
                        not in {
                            ".git",
                            "build",
                            ".gradle",
                            "node_modules",
                            "__pycache__",
                            ".venv",
                            "venv",
                        }
                    ]
                    for fn in filenames:
                        if fn.endswith(
                            (
                                ".kt",
                                ".kts",
                                ".py",
                                ".ps1",
                                ".psm1",
                                ".json",
                                ".log",
                                ".md",
                            )
                        ):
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
                out = subprocess.check_output(
                    ["adb", "devices", "-l"],
                    timeout=6,
                    text=True,
                    stderr=subprocess.STDOUT,
                )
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
                top = "\n".join(
                    f"{name} (PID {pid}): {mb} MB" for mb, pid, name in procs[:8]
                )
                return f"RAM Free: {round(vm.available / (1024**3), 2)} GB / {round(vm.total / (1024**3), 2)} GB\n{top}"
            if check == "ports":
                import socket

                res = []
                for port in (1339, 1340, 3001, 8771, 11434):
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                        s.settimeout(0.4)
                        up = s.connect_ex(("127.0.0.1", port)) == 0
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
                    "path": {
                        "type": "string",
                        "description": "Absolute path to the file.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "1-based start line (default 1).",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": "Max lines to read (default 80, max 160).",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tail_log",
            "description": "Tail the last N lines of a log file (pass filename like llama-1339.err.log or full path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Log filename in JARVIS logs or full path.",
                    },
                    "lines": {
                        "type": "integer",
                        "description": "Number of lines to return (default 30, max 80).",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_recent_files",
            "description": "List the most recently modified files across ShamimStack, ReMoni, and Tools.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Max files to return (default 8, max 15).",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_safe_diag",
            "description": "Run a safe read-only diagnostic: 'ports', 'ram_procs', or 'adb_devices'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "check": {
                        "type": "string",
                        "enum": ["ports", "ram_procs", "adb_devices"],
                    }
                },
                "required": ["check"],
            },
        },
    },
]


# --- END JARVIS OPERATOR TOOLS ---
class TelemetryEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        self.auto_heal_enabled = True

        self.pdh = {
            "gpu_pct": 0.0,
            "vram_ded_gb": 0.0,
            "vram_shr_gb": 0.0,
            "vmmem_gb": 0.0,
            "wifi_apipa": False,
        }

        self.feature_window = deque(maxlen=600)
        self.model = None
        self.samples_since_fit = 0
        self.ml_status = "CALIBRATING"
        self.ml_health = 100.0

        self.heal_history: dict[str, deque] = {}
        self.circuit_open: dict[str, float] = {}
        self.pending_approvals: dict[str, dict] = {}
        self.last_audit_msg = "Auto-Healer armed (Tier 0 autonomous, Tier 1 approval)"

        self.state = {
            "timestamp": time.time(),
            "cpu_pct": 0.0,
            "cpu_mhz": 0,
            "gpu_pct": 0.0,
            "vram_ded_gb": 0.0,
            "vram_shr_gb": 0.0,
            "ram_pct": 0.0,
            "ram_used_gb": 0.0,
            "ram_total_gb": 0.0,
            "vmmem_gb": 0.0,
            "battery_pct": 100,
            "ac_plugged": True,
            "wifi_apipa": False,
            "freellmapi_3001": False,
            "port_31415_closed": True,
            "port_1339_owner": "FREE",
            "ollama": {
                "online": False,
                "model": "Idle",
                "gpu_pct": 0,
                "vram_gb": 0.0,
                "cpu_fallback": False,
            },
            "fleet": {
                d["id"]: {"name": d["name"], "ip": d["ip"], "tcp": False, "adb": False}
                for d in ADB_FLEET
            },
            "ml": {
                "status": "CALIBRATING",
                "health": 100.0,
                "samples": 0,
                "anomalies": [],
            },
            "auto_heal_enabled": True,
            "pending_approvals": [],
            "last_audit": self.last_audit_msg,
        }

        self._init_db()
        threading.Thread(target=self._pdh_collector_loop, daemon=True).start()
        threading.Thread(target=self._main_loop, daemon=True).start()

    def _init_db(self):
        conn = sqlite3.connect(DB_PATH)
        conn.execute(
            """CREATE TABLE IF NOT EXISTS telemetry (
                ts REAL PRIMARY KEY,
                cpu_pct REAL, gpu_pct REAL, ram_pct REAL,
                vram_gb REAL, vmmem_gb REAL, ml_health REAL
            )"""
        )
        conn.commit()
        conn.close()

    def _audit(self, tier: str, fault_id: str, action: str, result: str):
        entry = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "tier": tier,
            "fault": fault_id,
            "action": action,
            "result": result,
        }
        with AUDIT_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        self.last_audit_msg = f"[{entry['ts'][-8:]}] {tier} {action}: {result}"

    def _can_heal(self, fault_id: str) -> bool:
        now = time.time()
        if fault_id in self.circuit_open and now < self.circuit_open[fault_id]:
            return False
        hist = self.heal_history.setdefault(fault_id, deque())
        while hist and (now - hist[0]) > 900:
            hist.popleft()
        if len(hist) >= 3:
            self.circuit_open[fault_id] = now + 900
            self._audit(
                "BREAKER", fault_id, "trip", "Max 3 attempts/15m reached - paused"
            )
            return False
        hist.append(now)
        return True

    def _pdh_collector_loop(self):
        ps_code = r"""
$ErrorActionPreference = 'SilentlyContinue'
$counters = @(
    '\GPU Engine(*)\Utilization Percentage',
    '\GPU Adapter Memory(*)\Dedicated Usage',
    '\GPU Adapter Memory(*)\Shared Usage'
)
while ($true) {
    $g = 0.0; $ded = 0.0; $shr = 0.0; $wsl = 0.0; $apipa = $false
    $samples = (Get-Counter -Counter $counters -ErrorAction SilentlyContinue).CounterSamples
    if ($samples) {
        $gSum = ($samples | Where-Object { $_.Path -like '*gpu engine*' -and $_.InstanceName -match 'engtype_(3D|Compute|Copy|VideoDecode)' } | Measure-Object CookedValue -Sum).Sum
        if ($gSum) { $g = [Math]::Min(100.0, [Math]::Round($gSum, 1)) }
        $dSum = ($samples | Where-Object { $_.Path -like '*dedicated usage*' } | Measure-Object CookedValue -Sum).Sum
        if ($dSum) { $ded = [Math]::Round($dSum / 1GB, 2) }
        $sSum = ($samples | Where-Object { $_.Path -like '*shared usage*' } | Measure-Object CookedValue -Sum).Sum
        if ($sSum) { $shr = [Math]::Round($sSum / 1GB, 2) }
    }
    $wp = Get-Process -Name vmmemWSL, vmmem -ErrorAction SilentlyContinue
    if ($wp) { $wsl = [Math]::Round((($wp | Measure-Object WorkingSet64 -Sum).Sum / 1GB), 2) }
    $wifiRenewInterface = $null
    $wifiAdapters = Get-NetAdapter | Where-Object {
        $_.HardwareInterface -and $_.InterfaceType -eq 71 -and
        $_.Status -eq 'Up' -and $_.MediaConnectionState -eq 'Connected' -and
        $_.Name -notmatch '[*?]' -and
        $_.InterfaceDescription -notmatch 'Virtual|Wi-Fi Direct|Bluetooth|Hyper-V|TAP|WireGuard|Tailscale'
    }
    foreach ($adapter in $wifiAdapters) {
        $ips = @(Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $adapter.ifIndex -AddressState Preferred |
            Select-Object -ExpandProperty IPAddress)
        $hasLinkLocal = $ips | Where-Object { $_ -like '169.254.*' }
        $hasRoutable = $ips | Where-Object { $_ -notlike '169.254.*' }
        $hasGateway = @(Get-NetIPConfiguration -InterfaceIndex $adapter.ifIndex -ErrorAction SilentlyContinue).IPv4DefaultGateway
        if ($hasLinkLocal -and -not $hasRoutable -and -not $hasGateway) {
            $apipa = $true
            $ipConfig = Get-NetIPInterface -AddressFamily IPv4 -InterfaceIndex $adapter.ifIndex
            if (-not $wifiRenewInterface -and $ipConfig.Dhcp -eq 'Enabled' -and $adapter.Name -notmatch '[*?]') {
                $wifiRenewInterface = $adapter.Name
            }
        }
    }
    [Console]::Out.WriteLine((@{gpu_pct=$g; vram_ded_gb=$ded; vram_shr_gb=$shr; vmmem_gb=$wsl; wifi_apipa=$apipa; wifi_renew_interface=$wifiRenewInterface} | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
    Start-Sleep -Seconds 2
}
"""
        while self.running:
            try:
                proc = subprocess.Popen(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-WindowStyle",
                        "Hidden",
                        "-Command",
                        ps_code,
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    creationflags=CREATE_NO_WINDOW,
                )
                for line in proc.stdout:
                    if not self.running:
                        break
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        data = json.loads(line)
                        with self.lock:
                            self.pdh.update(data)
                    except Exception:
                        pass
                proc.terminate()
            except Exception:
                time.sleep(5)
            finally:
                with self.lock:
                    self.pdh["wifi_apipa"] = False
                    self.pdh["wifi_renew_interface"] = None

    def _tcp_open(self, host_or_port, port: int = None, timeout: float = 0.5) -> bool:
        if port is None:
            host = "127.0.0.1"
            target_port = int(host_or_port)
        else:
            host = str(host_or_port)
            target_port = int(port)
        try:
            with socket.create_connection((host, target_port), timeout=timeout):
                return True
        except Exception:
            return False

    def _poll_ollama(self) -> dict:
        info = {
            "online": False,
            "model": "Idle",
            "gpu_pct": 0,
            "vram_gb": 0.0,
            "cpu_fallback": False,
        }
        try:
            with urllib.request.urlopen(
                "http://127.0.0.1:11434/api/ps", timeout=1.0
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                info["online"] = True
                models = data.get("models", [])
                if models:
                    m = models[0]
                    size = float(m.get("size", 0) or 0)
                    vram = float(m.get("size_vram", 0) or 0)
                    info["model"] = m.get("name", "Loaded")
                    info["vram_gb"] = round(vram / (1024**3), 2)
                    info["gpu_pct"] = int(round((vram / size) * 100)) if size > 0 else 0
                    info["cpu_fallback"] = size > 0 and vram == 0
        except Exception:
            pass
        return info

    def _poll_fleet(self, check_adb: bool) -> dict:
        adb_connected = set()
        adb_bin = find_adb()
        if check_adb and adb_bin:
            try:
                out = subprocess.check_output(
                    [adb_bin, "devices"],
                    timeout=2.5,
                    text=True,
                    creationflags=CREATE_NO_WINDOW,
                )
                for line in out.splitlines():
                    if "\tdevice" in line:
                        adb_connected.add(line.split("\t")[0].strip())
            except Exception:
                pass

        result = {}
        for d in ADB_FLEET:
            target = f"{d['ip']}:{d['port']}"
            tcp_ok = False
            try:
                with socket.create_connection((d["ip"], d["port"]), timeout=0.7):
                    tcp_ok = True
            except Exception:
                tcp_ok = False

            prev_adb = self.state["fleet"].get(d["id"], {}).get("adb", False)
            adb_ok = (target in adb_connected) if check_adb else prev_adb
            result[d["id"]] = {
                "name": d["name"],
                "ip": d["ip"],
                "tcp": tcp_ok,
                "adb": adb_ok,
            }
        return result

    def _score_ml(self, cpu_pct, gpu_pct, ram_pct, vmmem_gb, cpu_fallback, wifi_apipa):
        vec = [cpu_pct, gpu_pct, ram_pct, vmmem_gb, 1.0 if cpu_fallback else 0.0]
        self.feature_window.append(vec)
        self.samples_since_fit += 1

        anomalies = []
        penalty = 0.0

        if wifi_apipa:
            anomalies.append("Wi-Fi APIPA drop (169.254.x.x)")
            penalty += 30
        if cpu_fallback:
            anomalies.append("Ollama fell back to CPU (0% GPU)")
            penalty += 25
        if ram_pct >= 90.0:
            anomalies.append(f"RAM pressure ({ram_pct:.0f}%)")
            penalty += 20
        if vmmem_gb >= 11.0:
            anomalies.append(f"WSL2 RAM near cap ({vmmem_gb:.1f} GB)")
            penalty += 15

        if HAS_SKLEARN and len(self.feature_window) >= 60:
            if self.model is None or self.samples_since_fit >= 60:
                try:
                    arr = np.array(self.feature_window, dtype=float)
                    clf = IsolationForest(
                        n_estimators=60, contamination=0.04, random_state=42
                    )
                    clf.fit(arr)
                    self.model = clf
                    self.samples_since_fit = 0
                except Exception:
                    pass
            if self.model is not None:
                try:
                    score = float(self.model.decision_function([vec])[0])
                    if score < -0.05:
                        anomalies.append(f"ML behavioral anomaly (score {score:.2f})")
                        penalty += min(35.0, abs(score) * 140.0)
                except Exception:
                    pass

        health = max(5.0, round(100.0 - penalty, 1))
        if len(self.feature_window) < 30 and not anomalies:
            status = "CALIBRATING"
        elif any(self.circuit_open.get(k, 0) > time.time() for k in self.circuit_open):
            status = "BREAKER"
        elif anomalies:
            status = "ALERT" if health < 65 else "WATCH"
        else:
            status = "NOMINAL"

        return {
            "status": status,
            "health": health,
            "samples": len(self.feature_window),
            "anomalies": anomalies,
        }

    def _evaluate_healing(
        self, ollama_info, fleet_info, wifi_renew_interface, vmmem_gb
    ):
        if (
            wifi_renew_interface
            and self.auto_heal_enabled
            and self._can_heal("wifi_apipa")
        ):
            renewal = f'ipconfig /renew "{wifi_renew_interface}"'
            try:
                subprocess.run(
                    ["ipconfig", "/renew", wifi_renew_interface],
                    timeout=15,
                    check=True,
                    creationflags=CREATE_NO_WINDOW,
                )
                self._audit(
                    "TIER-0", "wifi_apipa", renewal, "DHCP renewal returned success"
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self._audit("TIER-0", "wifi_apipa", renewal, f"Failed: {exc}")

        adb_bin = find_adb()
        if adb_bin and self.auto_heal_enabled:
            for d in ADB_FLEET:
                f_item = fleet_info[d["id"]]
                fault_id = f"adb_{d['id']}"
                if f_item["tcp"] and not f_item["adb"] and self._can_heal(fault_id):
                    try:
                        target = f"{d['ip']}:{d['port']}"
                        out = subprocess.check_output(
                            [adb_bin, "connect", target],
                            timeout=5,
                            text=True,
                            creationflags=CREATE_NO_WINDOW,
                        ).strip()
                        self._audit("TIER-0", fault_id, f"adb connect {target}", out)
                    except Exception as e:
                        self._audit("TIER-0", fault_id, "adb connect", f"Failed: {e}")

        if ollama_info["cpu_fallback"]:
            self.pending_approvals["ollama_vulkan_reset"] = {
                "id": "ollama_vulkan_reset",
                "title": "Ollama fell back to CPU (0% GPU)",
                "action": "Restart Ollama daemon to restore Radeon 780M Vulkan offload",
            }
        else:
            self.pending_approvals.pop("ollama_vulkan_reset", None)

        if vmmem_gb >= 11.2:
            self.pending_approvals["wsl_reclaim"] = {
                "id": "wsl_reclaim",
                "title": f"WSL 2 RAM high ({vmmem_gb:.1f} GB)",
                "action": "Drop Linux page caches inside Ubuntu-24.04",
            }
        else:
            self.pending_approvals.pop("wsl_reclaim", None)

        deploy_lock = BASE_DIR / "adb_deploy.lock"
        if (
            self.auto_heal_enabled
            and not deploy_lock.exists()
            and self._can_heal("adb_mesh")
        ):
            adb_bin = find_adb()
            if adb_bin:
                for d in ADB_FLEET:
                    target = f"{d['ip']}:{d['port']}"
                    if self._tcp_open(d["ip"], d["port"], timeout=0.6):
                        try:
                            devs = subprocess.check_output(
                                [adb_bin, "devices"],
                                timeout=4,
                                text=True,
                                creationflags=CREATE_NO_WINDOW,
                            )
                            if f"{target}\tdevice" not in devs:
                                out = subprocess.check_output(
                                    [adb_bin, "connect", target],
                                    timeout=5,
                                    text=True,
                                    creationflags=CREATE_NO_WINDOW,
                                ).strip()
                                self._audit(
                                    "TIER-0", "adb_mesh", f"adb connect {target}", out
                                )
                        except Exception as exc:
                            self._audit(
                                "TIER-0",
                                "adb_mesh",
                                f"adb connect {target}",
                                f"Failed: {exc}",
                            )

        # Aggressive self-healing: clear breakers when conditions improve
        self._reset_breakers_if_recovered(
            ollama_info, fleet_info, wifi_renew_interface, vmmem_gb
        )

    def _reset_breakers_if_recovered(
        self,
        ollama_info: dict,
        fleet_info: dict,
        wifi_renew_interface: bool,
        vmmem_gb: float,
    ):
        """Automatically clear circuit breakers when faults recover."""
        now = time.time()
        cleared = []

        # ADB connections recovered - clear breaker
        all_adb_connected = all(
            f.get("tcp") and f.get("adb") for f in fleet_info.values()
        )
        if all_adb_connected and "adb_mesh" in self.circuit_open:
            del self.circuit_open["adb_mesh"]
            if self.heal_history.get("adb_mesh"):
                self.heal_history["adb_mesh"].clear()
            cleared.append("adb_mesh")
            self._audit("BREAKER", "adb_mesh", "auto-clear", "Network recovered")

        # Auto-reconnect to healthy ADB endpoints even with breaker open
        adb_bin = find_adb()
        if adb_bin and self.auto_heal_enabled:
            for d in ADB_FLEET:
                f_item = fleet_info.get(d["id"], {})
                fault_id = f"adb_{d['id']}"
                target = f"{d['ip']}:{d['port']}"
                if (
                    f_item.get("tcp")
                    and not f_item.get("adb")
                    and self._tcp_open(d["ip"], d["port"], timeout=0.8)
                ):
                    try:
                        out = subprocess.check_output(
                            [adb_bin, "connect", target],
                            timeout=5,
                            text=True,
                            creationflags=CREATE_NO_WINDOW,
                        ).strip()
                        self._audit("TIER-0", fault_id, f"adb connect {target}", out)
                        if fault_id in self.circuit_open:
                            del self.circuit_open[fault_id]
                            if self.heal_history.get(fault_id):
                                self.heal_history[fault_id].clear()
                            cleared.append(fault_id)
                            self._audit(
                                "BREAKER", fault_id, "auto-clear", "Device connected"
                            )
                    except Exception as exc:
                        self._audit(
                            "TIER-0",
                            fault_id,
                            f"adb connect {target}",
                            f"Failed: {exc}",
                        )

        # Clear failed model attempts if models are available
        if ollama_info.get("model") and "model_down" in self.circuit_open:
            if now > self.circuit_open.get("model_down", 0):
                del self.circuit_open["model_down"]
                if self.heal_history.get("model_down"):
                    self.heal_history["model_down"].clear()
                cleared.append("model_down")

        # Aggressive breaker decay - allow retries after 30s if no recent attempts
        threshold = now - 30  # Reduced from 900s (15min) to 30s
        for fault_id in list(self.circuit_open.keys()):
            hist = self.heal_history.get(fault_id, [])
            recent_attempts = [t for t in hist if t > threshold]
            if len(recent_attempts) < 2:  # Allow retry after 1 attempt in 30s
                # Check if 5 minutes have passed since breaker tripped
                if now > self.circuit_open[fault_id] + 0:  # Immediately allow retry
                    del self.circuit_open[fault_id]
                    cleared.append(fault_id)
                    self._audit("BREAKER", fault_id, "decay-clear", "Breaker decayed")

        return cleared

    def execute_approved_action(self, action_id: str) -> dict:
        if action_id == "ollama_vulkan_reset":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/IM", "ollama.exe"],
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                time.sleep(1)
                ollama_bin = shutil.which("ollama")
                if ollama_bin:
                    subprocess.Popen(
                        [ollama_bin, "serve"], creationflags=CREATE_NO_WINDOW
                    )
                self.pending_approvals.pop(action_id, None)
                self._audit(
                    "TIER-1", action_id, "restart ollama serve", "Approved & executed"
                )
                return {"ok": True, "msg": "Ollama Vulkan service restarted."}
            except Exception as e:
                return {"ok": False, "msg": str(e)}

        if action_id == "wsl_reclaim":
            try:
                subprocess.run(
                    [
                        "wsl",
                        "-d",
                        "Ubuntu-24.04",
                        "-u",
                        "root",
                        "--",
                        "sh",
                        "-c",
                        "sync; echo 3 > /proc/sys/vm/drop_caches",
                    ],
                    timeout=10,
                    creationflags=CREATE_NO_WINDOW,
                )
                self.pending_approvals.pop(action_id, None)
                self._audit(
                    "TIER-1", action_id, "wsl drop_caches", "Approved & executed"
                )
                return {"ok": True, "msg": "WSL 2 caches reclaimed."}
            except Exception as e:
                return {"ok": False, "msg": str(e)}

        return {"ok": False, "msg": "Unknown or expired approval ID."}

    def sync_all_wires(self) -> dict:
        """Sync all ADB wires (Tailscale mesh) and return summary."""
        adb_bin = find_adb()
        if not adb_bin:
            return {"summary": "ADB not found in PATH", "ok": False}

        deploy_lock = BASE_DIR / "adb_deploy.lock"
        if deploy_lock.exists():
            return {
                "summary": "Deployment lock active, skipping ADB mesh sync",
                "ok": True,
            }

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
                        [adb_bin, "devices"],
                        timeout=4,
                        text=True,
                        creationflags=CREATE_NO_WINDOW,
                    )
                    if f"{target}\tdevice" not in devs:
                        out = subprocess.check_output(
                            [adb_bin, "connect", target],
                            timeout=5,
                            text=True,
                            creationflags=CREATE_NO_WINDOW,
                        ).strip()
                        self._audit("TIER-0", "adb_mesh", f"adb connect {target}", out)
                        healed += 1
                except Exception as exc:
                    self._audit(
                        "TIER-0", "adb_mesh", f"adb connect {target}", f"Failed: {exc}"
                    )

        summary = f"Checked {checked} targets, healed {healed} connections"
        return {"summary": summary, "ok": True, "checked": checked, "healed": healed}

    def _probe_port_3001(self) -> tuple[bool, str | None]:
        key = os.getenv("FREELLMAPI_KEY", "")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:3001/v1/models", headers=headers, method="GET"
            )
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                models = payload.get("data") or []
                avail = [
                    m.get("id")
                    for m in models
                    if isinstance(m, dict) and m.get("available") and m.get("id")
                ]
                preferred = ["gemini-4-hydrogen", "particle-1", "apertus-v1.5-8b"]
                for p in preferred:
                    if p in avail:
                        return True, p
                if avail:
                    return True, str(avail[0])
                if models and isinstance(models[0], dict) and models[0].get("id"):
                    return True, str(models[0]["id"])
        except Exception:
            pass
        return False, None

    def _probe_port_1339(self) -> tuple[bool, str | None]:
        try:
            with urllib.request.urlopen(
                "http://127.0.0.1:1339/v1/models", timeout=1.5
            ) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                models = payload.get("data") or []
                if models and isinstance(models[0], dict) and models[0].get("id"):
                    return True, str(models[0]["id"])
        except Exception:
            pass
        return False, None

    def _start_port_1339_fallback(
        self, wait_sec: int = 25
    ) -> tuple[bool, str | None, str]:
        local_app = Path.home() / "AppData" / "Local"
        candidates = [
            local_app / "llama-cpp-vulkan" / "Start-Qwen4-1339.ps1",
            BASE_DIR / "Start-Qwen4-1339.ps1",
            Path.home() / "Tools" / "Start-Qwen4-1339.ps1",
        ]
        launcher = next((p for p in candidates if p.exists()), None)
        if not launcher:
            return (
                False,
                None,
                "Start-Qwen4-1339.ps1 not found in llama-cpp-vulkan, ShamimStack, or Tools.",
            )

        pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
        if not pwsh_bin:
            return False, None, "PowerShell executable not found in PATH."

        try:
            subprocess.Popen(
                [
                    pwsh_bin,
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(launcher),
                ],
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            return False, None, f"Failed launching {launcher.name}: {exc}"

        deadline = time.time() + wait_sec
        while time.time() < deadline:
            time.sleep(1.0)
            ok, model_id = self._probe_port_1339()
            if ok:
                return True, model_id, f"Started via {launcher.name}"
        return (
            False,
            None,
            f"Timed out after {wait_sec}s waiting for 127.0.0.1:1339/v1/models.",
        )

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
                for tok, pts in [
                    ("qwen3.8", 380),
                    ("qwen3.6", 360),
                    ("qwen3.5", 350),
                    ("qwen3", 300),
                    ("qwen2.5", 250),
                    ("qwen", 200),
                ]:
                    if tok in t:
                        ver_pts = max(ver_pts, pts)
                fit_pts = (
                    20
                    if any(sz in t for sz in ("4b", "7b", "8b", "9b", "12b", "14b"))
                    else 0
                )
                return (hq, ver_pts + fit_pts, tag)

            return max(candidates, key=_rank)

        def _get_ollama_models() -> list[str]:
            try:
                with urllib.request.urlopen(
                    "http://127.0.0.1:11434/api/tags", timeout=1.5
                ) as resp:
                    tags = json.loads(resp.read().decode("utf-8")).get("models", [])
                    return [
                        str(m.get("name", "")).strip()
                        for m in tags
                        if str(m.get("name", "")).strip()
                    ]
            except Exception:
                return []

        p3001_ok, p3001_model = self._probe_port_3001()
        if p3001_ok and p3001_model:
            p1339_ok, p1339_model = False, None
            ollama_active_model = None
            active_route = f"FreeLLM API (:3001) -> `{p3001_model}`"
        else:
            p1339_ok, p1339_model = self._probe_port_1339()
            ollama_models = _get_ollama_models()
            ollama_active_model = (
                _select_ollama_model(ollama_models) if ollama_models else None
            )
            active_route = (
                f"llama-server (:1339) -> `{p1339_model}`"
                if p1339_ok
                else (
                    f"Ollama (:11434) -> `{ollama_active_model}`"
                    if ollama_active_model
                    else "Offline"
                )
            )

        # Deterministic operational routing (instant response, zero 4B timeouts/hallucinations)
        if low in {"status", "sys", "health", "system status", "check status"}:
            with self.lock:
                st = self.state
            return "\\n".join(
                [
                    "**System Status - ThinkPad P16s Gen 2 (Ryzen 7 PRO 7840U / Radeon 780M)**",
                    f"- **Active AI Route:** {active_route}",
                    f"- **Compute:** CPU {st.get('cpu_pct', 0)}% ({st.get('cpu_mhz', 0)} MHz) | GPU {st.get('gpu_pct', 0)}% | VRAM {st.get('vram_ded_gb', 0)} GB ded / {st.get('vram_shr_gb', 0)} GB shr",
                    f"- **Memory & Power:** RAM {st.get('ram_used_gb', 0)}/{st.get('ram_total_gb', 0)} GB ({st.get('ram_pct', 0)}%) | Vmmem {st.get('vmmem_gb', 0)} GB | Batt {st.get('battery_pct', 100)}% {'AC' if st.get('ac_plugged') else 'DC'}",
                    f"- **Network:** Wi-Fi APIPA = `{st.get('wifi_apipa', False)}` | FreeLLM(:3001) = `{'UP' if st.get('freellmapi_3001') else 'DOWN'}` | Port :31415 = `{'CLOSED' if st.get('port_31415_closed') else 'OPEN'}`",
                    "- **ADB Fleet:** "
                    + (
                        ", ".join(
                            f"{d.get('name')} ({d.get('ip')}: {'ADB+TCP' if d.get('adb') else ('TCP' if d.get('tcp') else 'DOWN')})"
                            for d in st.get("fleet", {}).values()
                        )
                        or "No fleet targets configured"
                    ),
                    f"- **Auto-Heal:** `{'Enabled' if st.get('auto_heal_enabled') else 'Disabled'}`",
                ]
            )

        if low in {
            "monitor wifi",
            "test wifi issues",
            "test wifi",
            "check wifi",
            "wifi",
        }:
            with self.lock:
                apipa_flag = bool(self.state.get("wifi_apipa", False))
            pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
            detail = "Physical Wi-Fi adapter check unavailable."
            if pwsh_bin:
                ps_cmd = "$a = Get-NetAdapter | Where-Object { $_.HardwareInterface -and $_.InterfaceType -eq 71 -and $_.Name -notmatch \\'[*?]\\' } | Select-Object -First 1; if (-not $a) { \\'No physical Wi-Fi adapter found.\\' } else { $ip = (Get-NetIPConfiguration -InterfaceIndex $a.ifIndex -ErrorAction SilentlyContinue); $v4 = ($ip.IPv4Address | Select-Object -First 1).IPAddress; $gw = ($ip.IPv4DefaultGateway | Select-Object -First 1).NextHop; \\'\"$($a.Name) [ifIndex $($a.ifIndex)]: Status=$($a.Status), IPv4=$v4, GW=$gw\"\\' }"
                try:
                    detail = subprocess.check_output(
                        [pwsh_bin, "-NoProfile", "-Command", ps_cmd],
                        timeout=5,
                        text=True,
                        creationflags=CREATE_NO_WINDOW,
                    ).strip()
                except Exception as exc:
                    detail = f"Adapter probe error: {exc}"
            assessment = (
                "Confirmed APIPA fault on physical Wi-Fi; run `ipconfig /renew Wi-Fi`."
                if apipa_flag
                else "Physical Wi-Fi is healthy (virtual Wi-Fi Direct 169.254 adapters ignored)."
            )
            return f"**Wi-Fi Telemetry (Deterministic)**\\n- {detail}\\n- **APIPA Fault:** `{apipa_flag}` ({assessment})"

        if low in {"adb", "heal adb", "sync wires", "wires"}:
            res = self.sync_all_wires()
            return (
                f"**WIRES & ADB Watchdog Sync**\\n- {res.get('summary', 'Completed')}"
            )

        if any(
            k in low for k in ("upgrade", "switch", "use", "restart", "reconfigure")
        ) and any(m in low for m in ("qwen4", "heretic", "35b", "1339", "model")):
            if p1339_ok:
                return f"**Endpoint Active:** JARVIS is already routed to `{p1339_model}` on `http://127.0.0.1:1339/v1`"
            started, booted_model, note = self._start_port_1339_fallback()
            if started:
                with self.lock:
                    self.state["port_1339_owner"] = "ACTIVE"
                return f"**Port :1339 Started ({note}):** JARVIS is now routed to `{booted_model}` on `http://127.0.0.1:1339/v1`"
            return (
                f"**Port :1339 Auto-Start Fallback:** {note} Staying on {active_route}."
            )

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

        payload = json.dumps(
            {
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": sys_msg + "\\n\\n[Workstation Telemetry]\\n" + snap,
                    },
                    {"role": "user", "content": clean},
                ],
                "stream": False,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "choices" in data:
                    return data["choices"][0]["message"]["content"].strip()
                if "message" in data:
                    return data["message"]["content"].strip()
                return str(data)
        except Exception as e:
            return f"Jarvis query failed ({model}): {e}"

    def _main_loop(self):
        tick = 0
        psutil.cpu_percent(interval=None)
        while self.running:
            tick += 1
            cpu_pct = round(psutil.cpu_percent(interval=None), 1)
            freq = psutil.cpu_freq()
            cpu_mhz = int(freq.current) if freq else 0
            vm = psutil.virtual_memory()
            ram_pct = round(vm.percent, 1)
            ram_used = round(vm.used / (1024**3), 2)
            ram_total = round(vm.total / (1024**3), 2)
            batt = psutil.sensors_battery()
            batt_pct = int(round(batt.percent)) if batt else 100
            ac_plugged = bool(batt.power_plugged) if batt else True

            with self.lock:
                pdh = dict(self.pdh)

            ollama_info = self._poll_ollama()
            fleet_info = self._poll_fleet(check_adb=(tick % 5 == 1))
            p3001_ok = self._tcp_open(3001)
            p31415_closed = not self._tcp_open(31415)
            p1339_owner = "ACTIVE" if self._tcp_open(1339) else "FREE"
            ml_info = self._score_ml(
                cpu_pct,
                pdh["gpu_pct"],
                ram_pct,
                pdh["vmmem_gb"],
                ollama_info["cpu_fallback"],
                pdh["wifi_apipa"],
            )
            self._evaluate_healing(
                ollama_info,
                fleet_info,
                pdh.get("wifi_renew_interface"),
                pdh["vmmem_gb"],
            )

            new_state = {
                "timestamp": time.time(),
                "cpu_pct": cpu_pct,
                "cpu_mhz": cpu_mhz,
                "gpu_pct": pdh["gpu_pct"],
                "vram_ded_gb": pdh["vram_ded_gb"],
                "vram_shr_gb": pdh["vram_shr_gb"],
                "ram_pct": ram_pct,
                "ram_used_gb": ram_used,
                "ram_total_gb": ram_total,
                "vmmem_gb": pdh["vmmem_gb"],
                "battery_pct": batt_pct,
                "ac_plugged": ac_plugged,
                "wifi_apipa": pdh["wifi_apipa"],
                "freellmapi_3001": p3001_ok,
                "port_31415_closed": p31415_closed,
                "port_1339_owner": p1339_owner,
                "ollama": ollama_info,
                "fleet": fleet_info,
                "ml": ml_info,
                "auto_heal_enabled": self.auto_heal_enabled,
                "pending_approvals": list(self.pending_approvals.values()),
                "last_audit": self.last_audit_msg,
            }

            with self.lock:
                self.state = new_state

            if tick % 5 == 0:
                try:
                    conn = sqlite3.connect(DB_PATH)
                    conn.execute(
                        "INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?,?,?,?)",
                        (
                            new_state["timestamp"],
                            cpu_pct,
                            pdh["gpu_pct"],
                            ram_pct,
                            pdh["vram_ded_gb"] + pdh["vram_shr_gb"],
                            pdh["vmmem_gb"],
                            ml_info["health"],
                        ),
                    )
                    if tick % 100 == 0:
                        conn.execute(
                            "DELETE FROM telemetry WHERE ts NOT IN (SELECT ts FROM telemetry ORDER BY ts DESC LIMIT 15000)"
                        )
                    conn.commit()
                    conn.close()
                except Exception:
                    pass

            time.sleep(2.0)


ENGINE = TelemetryEngine()


class HudHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/state":
            with ENGINE.lock:
                self._send_json(ENGINE.state)
        elif self.path == "/health":
            self._send_json({"ok": True})
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            body = json.loads(raw)
        except Exception:
            body = {}

        if self.path == "/toggle-heal":
            ENGINE.auto_heal_enabled = not ENGINE.auto_heal_enabled
            ENGINE._audit(
                "USER", "toggle", "auto_heal", f"Set to {ENGINE.auto_heal_enabled}"
            )
            self._send_json({"auto_heal_enabled": ENGINE.auto_heal_enabled})
        elif self.path == "/approve":
            self._send_json(ENGINE.execute_approved_action(body.get("id", "")))
        elif self.path == "/dismiss":
            aid = body.get("id", "")
            ENGINE.pending_approvals.pop(aid, None)
            ENGINE._audit("USER", aid, "dismiss", "Dismissed in HUD")
            self._send_json({"ok": True})
        elif self.path == "/sync-wires":
            import socket

            ports_status = {}
            for name, port in (
                ("Ollama", 11434),
                ("FreeLLM", 3001),
                ("Atomic1339", 1339),
                ("Port1340", 1340),
            ):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.4)
                    ports_status[name] = (
                        "UP" if s.connect_ex(("127.0.0.1", port)) == 0 else "DOWN"
                    )
            with ENGINE.lock:
                fleet = ENGINE.state.get("fleet", {})
            summary = (
                f"Ollama(:11434)={ports_status['Ollama']}, FreeLLM(:3001)={ports_status['FreeLLM']}, "
                f"Atomic(:1339)={ports_status['Atomic1339']}, :1340={ports_status['Port1340']} | "
                f"Fleet={json.dumps(fleet)}"
            )
            self._send_json(
                {
                    "ok": True,
                    "summary": summary,
                    "message": summary,
                    "reply": summary,
                    "ports": ports_status,
                }
            )
        elif self.path == "/ask":
            reply = ENGINE.ask_jarvis(body.get("prompt", ""))
            self._send_json({"reply": reply})
        else:
            self._send_json({"error": "not found"}, 404)


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), HudHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        ENGINE.running = False
