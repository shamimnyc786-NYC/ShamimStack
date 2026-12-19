# PATCH_NO_CONSOLE_POPUP
import subprocess as _sp, sys as _sys
if _sys.platform == "win32":
    _orig_popen_init = _sp.Popen.__init__
    def _no_window_popen_init(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | _sp.CREATE_NO_WINDOW
        return _orig_popen_init(self, *args, **kwargs)
    _sp.Popen.__init__ = _no_window_popen_init
import json
import os
import math
import re
import tempfile
from local_delegate import provider_config
from local_delegate import MAGNITUDE_STATUS, magnitude_status
from stack_runtime import ROOT, Diagnostics, ObservedHandler, authorized, migrate_native_state
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.request
from collections import deque
from contextlib import closing
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import psutil

try:
    import numpy as np
    from sklearn.ensemble import IsolationForest
    HAS_SKLEARN = True
except Exception:
    HAS_SKLEARN = False

HOME = Path.home()
BASE_DIR = ROOT
TOOLS_DIR = HOME / "Tools"
REMONI_DIR = Path(os.environ.get("SHAMIMSTACK_REMONI_DIR", "E:/Workspaces/ReMoni"))
DB_PATH = BASE_DIR / "telemetry.db"
ML_STATE_PATH = BASE_DIR / "ml_persistent_state.json"
AUDIT_LOG = BASE_DIR / "heal_audit.jsonl"
CHAT_LOG = BASE_DIR / "jarvis_chat_history.jsonl"
HOST = "127.0.0.1" if os.name == "nt" else (os.getenv("HOST") or "127.0.0.1")
PORT = int(os.environ.get("PORT", "8771"))
_providers = provider_config({}, include_retired=True)
OLLAMA_URL = _providers["ollama11434Url"].removesuffix("/api/chat")
LLAMA_HOST = urlsplit(_providers["uncensored1339Url"]).hostname
FREE_HOST = urlsplit(_providers["freeLlm3001Url"]).hostname
from local_delegate import load_routing as _load_routing

def _legacy_ports() -> set[int]:
    return set(_load_routing().get("legacy_ports") or ())
MANIFEST_PATH = HOME / ".shamimstack" / "infrastructure_manifest.json"


# ---- OpenCode ACP brain (same binary/agent Android Studio uses) ------------------
_ACP_CLIENT = None
_ACP_LOCK = threading.Lock()
_ACP_IMPORT_ERROR = ""


def _get_acp_client():
    """Lazily build the shared OpenCode ACP client. Reused across asks so the opencode
    process and its session persist. Never spawned at import so the engine always starts."""
    global _ACP_CLIENT, _ACP_IMPORT_ERROR
    if _ACP_CLIENT is not None:
        return _ACP_CLIENT
    with _ACP_LOCK:
        if _ACP_CLIENT is None:
            from jarvis_v2.jarvis_core.acp_client import OpenCodeACPClient
            _ACP_CLIENT = OpenCodeACPClient(cwd=ROOT)
    return _ACP_CLIENT


def acp_status() -> dict:
    """Status/catalog for the /acp/status endpoint; safe before the client is built."""
    try:
        client = _get_acp_client()
    except Exception as exc:
        return {"ok": False, "built": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    try:
        return {"ok": True, "built": True, **client.status()}
    except Exception as exc:
        return {"ok": False, "built": True, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def infrastructure_state() -> dict:
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    drives = {}
    for letter in ("C", "D", "E"):
        try:
            drives[letter] = round(shutil.disk_usage(f"{letter}:/").free / 1024**3, 1)
        except OSError:
            drives[letter] = None
    docker_root = manifest.get("virtualization", {}).get("docker_data_root")
    try:
        dcfg = json.loads((HOME / "AppData/Roaming/Docker/settings-store.json").read_text(encoding="utf-8"))
        docker_root = dcfg.get("DataFolder") or docker_root
    except (OSError, ValueError):
        pass
    docker_root = docker_root or "E:/HyperV/VHDs"
    return {"manifest": str(MANIFEST_PATH), "wsl_enabled": manifest.get("wsl_enabled"),
            "drive_free_gb": drives, "dev_vhdx": Path("D:/Dev.vhdx").exists(),
            "magnitude": magnitude_status(),
            "docker": {"root": docker_root,
                       "root_exists": Path(docker_root).exists(), "freellmapi_up": tcp_open(FREE_HOST, 3001)},
            "fleet": {d["id"]: tcp_open(d["ip"], d["port"], 0.4) for d in load_adb_fleet()},
            "local_backup_dirs": [p for p in manifest.get("cloud_backup", {}).get("prohibited_local_dirs", []) if Path(p).exists()]}

PROTECTED_TIER2 = ("anydesk", "shizuku", "systemui")
CREATE_NO_WINDOW = 0x08000000
DIAGNOSTICS = Diagnostics("telemetry", (
    "/", "/health", "/ready", "/metrics", "/telemetry", "/history", "/ask-status/:id",
    "/shutdown", "/digest-recovery", "/sync-wires", "/toggle-heal", "/dismiss",
    "/approve", "/ask", "/ask-sync", "/ask-async", "/delegate"))


def load_adb_fleet() -> list[dict]:
    defaults = [
        {"id": "a56", "name": "Galaxy A56", "ip": "100.80.120.118", "port": 5555},
        {"id": "s22u", "name": "Galaxy S22U", "ip": "100.83.234.40", "port": 5555},
    ]
    fp = ROOT / "fleet-ips.json"
    if not fp.exists():
        return defaults
    try:
        d = json.loads(fp.read_text(encoding="utf-8"))
        a56 = d.get("GalaxyA56") or {}
        s22 = d.get("S22Ultra") or {}
        return [
            {"id": "a56", "name": "Galaxy A56", "ip": str(a56.get("IPv4") or "100.80.120.118").strip(), "port": int(a56.get("AdbPort") or 5555)},
            {"id": "s22u", "name": "Galaxy S22U", "ip": str(s22.get("IPv4") or "100.83.234.40").strip(), "port": int(s22.get("AdbPort") or 5555)},
        ]
    except Exception:
        return defaults


def find_adb() -> str | None:
    hit = shutil.which("adb")
    if hit:
        return hit
    for c in [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Links/adb.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android/Sdk/platform-tools/adb.exe",
    ]:
        if c.exists():
            return str(c)
    return None


def tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def live_stack_grounding() -> str:
    """Build a short, current Windows-native grounding block for every JARVIS ask."""
    legacy = _legacy_ports()
    ports = {
        3001: tcp_open(FREE_HOST, 3001),
        8771: tcp_open("127.0.0.1", 8771),
        10100: tcp_open("127.0.0.1", 10100),
        11434: tcp_open("127.0.0.1", 11434) if 11434 in legacy else False,
        1339: tcp_open(LLAMA_HOST, 1339) if 1339 in legacy else False,
    }
    for p in legacy - ports.keys():
        ports[p] = tcp_open("127.0.0.1", p)
    fleet = load_adb_fleet()
    adb_states = []
    adb = find_adb()
    if adb:
        try:
            proc = subprocess.run(
                [adb, "devices", "-l"], capture_output=True, text=True,
                timeout=3, encoding="utf-8", errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            adb_text = proc.stdout or ""
            for node in fleet:
                target = f"{node['ip']}:{node['port']}"
                line = next((ln for ln in adb_text.splitlines() if ln.startswith(target + " ")), "")
                state = "device" if " device " in f" {line} " else ("offline" if line else "not listed")
                adb_states.append(f"{target} {node['name']}={state}")
        except Exception:
            adb_states = [f"{n['ip']}:{n['port']} {n['name']}=unavailable" for n in fleet]
    else:
        adb_states = [f"{n['ip']}:{n['port']} {n['name']}=adb unavailable" for n in fleet]
    apk_count = len(list(REMONI_DIR.glob("androidApp/build/outputs/apk/**/*.apk"))) + len(list(REMONI_DIR.glob("viewerApp/build/outputs/apk/**/*.apk")))
    return (
        "LIVE STACK GROUNDING (authoritative; do not invent conflicting facts): "
        "Host DESKTOP-51I58LG, Windows 11, PowerShell 7.7.1, AMD Ryzen 7 PRO 7840U, "
        "Radeon 780M Vulkan. Use Windows PowerShell commands only; never suggest nvidia-smi, "
        "lsof, Linux shell commands, or NVIDIA/ROCm tooling. "
        f"Ports: 3001 FreeLLMAPI={'OPEN' if ports[3001] else 'CLOSED'}, "
        f"8771 JARVIS={'OPEN' if ports[8771] else 'CLOSED'}, "
        f"10100 Magnitude={'ACTIVE' if ports.get(10100) else 'DOWN'}, "
        + "".join(f"legacy {p}={'OPEN' if ports.get(p) else 'CLOSED'}. " for p in sorted(legacy)) +
        "Primary inference backend is FreeLLMAPI :3001 (config/providers.toml); Magnitude :10100 is the ACTIVE local engine (loopback-only). "
        f"ADB fleet: {'; '.join(adb_states)}. "
        f"ReMoni repo={REMONI_DIR} exists={REMONI_DIR.is_dir()} debug_apk_count={apk_count}. "
        f"Infrastructure manifest and live drift: {json.dumps(infrastructure_state(), ensure_ascii=False)}. "
        "MCP tools: capability_snapshot, freellmapi_health, heretic_lab_status, "
        "jarvis_telemetry, jarvis_delegate. Direct rules: 'send digest' is strictly locked "
        "to Shamimnyc786@gmail.com; never invent recipients, paths, telemetry, or completed actions."
    )


def sanitize_windows_grounding_reply(reply: str) -> str:
    """Prevent model caveats from reintroducing non-native diagnostics."""
    text = str(reply or "")
    replacements = {
        r"(?i)\bnvidia-smi\b": "Windows AMD GPU telemetry",
        r"(?i)\blsof\b": "Get-NetTCPConnection",
        r"(?i)\brocm-smi\b": "Windows AMD GPU telemetry",
        r"(?i)\bfree\s+-h\b": "Get-CimInstance Win32_OperatingSystem",
    }
    for pattern, replacement in replacements.items():
        text = re.sub(pattern, replacement, text)
    return text.strip()


class TelemetryEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        self.last_sample = None
        self.auto_heal_enabled = True
        self.window = deque(maxlen=240)
        self.ewma_cpu = None
        self.model = None
        self.samples_since_fit = 0
        self.ml_status = "CALIBRATING"
        self.ml_health = 100
        self.pending_approval = None
        self.heal_attempts: dict[str, deque] = {}
        self.last_io = psutil.disk_io_counters()
        self.last_io_ts = time.time()
        self.snapshot: dict = {}
        self._backup_status = {"last_run": None, "next_run": None, "last_result": None, "status": "UNKNOWN"}
        self._backup_poll_thread = None
        self._init_db()
        self._load_ml_state()

    def _init_db(self):
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS telemetry (
                    ts REAL PRIMARY KEY, cpu REAL, ram REAL, gpu_est REAL,
                    io_mbs REAL, workers INTEGER, ml_health INTEGER, ml_status TEXT
                )"""
            )

    def _load_ml_state(self):
        try:
            if ML_STATE_PATH.stat().st_size > 131072:
                return
            state = json.loads(ML_STATE_PATH.read_text(encoding="utf-8"))
            rows, cpu = state["window"], state["ewma_cpu"]
            def numeric(v):
                return type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e12
            if not isinstance(rows, list) or len(rows) > 240 or (cpu is not None and not numeric(cpu)):
                return
            if not all(isinstance(row, list) and len(row) == 5 and all(map(numeric, row)) for row in rows):
                return
            self.window, self.ewma_cpu = deque(rows, maxlen=240), cpu
            self.model = None  # Refit from validated samples on the next poll.
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            return

    def _poll_backup_status(self):
        """Poll Windows Task Scheduler for the 20-min rclone backup task status."""
        if os.name != "nt":
            return
        try:
            cmd = [
                "pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                "Get-ScheduledTaskInfo -TaskName 'ShamimStack-Rclone-20Min-Backup' -ErrorAction SilentlyContinue | Select-Object LastRunTime, NextRunTime, LastTaskResult | ConvertTo-Json -Compress"
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            if result.returncode == 0 and result.stdout.strip():
                import json
                info = json.loads(result.stdout.strip())
                if info:
                    last_run = info.get("LastRunTime")
                    next_run = info.get("NextRunTime")
                    last_result = info.get("LastTaskResult")
                    status = "OK" if last_result == 0 else f"EXIT={last_result}"
                    with self.lock:
                        self._backup_status = {
                            "last_run": last_run,
                            "next_run": next_run,
                            "last_result": last_result,
                            "status": status,
                        }
        except Exception:
            pass

    def _save_ml_state(self):
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=BASE_DIR, delete=False) as f:
                tmp = Path(f.name)
                json.dump({"window": list(self.window), "ewma_cpu": self.ewma_cpu}, f, allow_nan=False)
            os.replace(tmp, ML_STATE_PATH)
        except (OSError, ValueError, TypeError):
            if tmp:
                tmp.unlink(missing_ok=True)

    def _circuit_ok(self, key: str) -> bool:
        now = time.time()
        dq = self.heal_attempts.setdefault(key, deque())
        while dq and now - dq[0] > 900:
            dq.popleft()
        if len(dq) >= 3:
            return False
        dq.append(now)
        return True

    def _log_heal(self, tier: int, fault: str, action: str, result: str):
        append_jsonl(AUDIT_LOG, {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "tier": tier, "fault": fault, "action": action, "result": result,
        })

    def _check_ollama(self) -> tuple[bool, str, str]:
        if 11434 not in _legacy_ports():
            return True, "RETIRED", "N/A"
        try:
            with urllib.request.urlopen(f"{OLLAMA_URL}/api/ps", timeout=1.2) as r:
                data = json.loads(r.read().decode("utf-8"))
            models = data.get("models") or []
            if not models:
                return True, "IDLE", "READY"
            m = models[0]
            pct = int(round(100.0 * int(m.get("size_vram") or 0) / max(int(m.get("size") or 1), 1)))
            return True, str(m.get("name", "unknown")), f"{pct}% GPU"
        except Exception:
            return False, "OFFLINE", "DOWN"

    def _check_apipa(self) -> bool:
        try:
            stats = psutil.net_if_stats()
            addrs_map = psutil.net_if_addrs()
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect(("1.1.1.1", 53))
                    route_ip = s.getsockname()[0]
                if route_ip and not route_ip.startswith(("169.254.", "127.")):
                    return False
            except OSError:
                pass
            for name, addrs in addrs_map.items():
                st = stats.get(name)
                if not st or not st.isup:
                    continue
                if "eth" in name.lower():
                    for a in addrs:
                        ip = str(getattr(a, "address", ""))
                        if getattr(a, "family", None) == socket.AF_INET and ip and not ip.startswith(("169.254.", "127.")):
                            return False
            for name, addrs in addrs_map.items():
                st = stats.get(name)
                if not st or not st.isup:
                    continue
                lname = name.lower()
                if "wi-fi" not in lname and "wifi" not in lname and "wlan" not in lname:
                    continue
                v4 = [str(a.address) for a in addrs if getattr(a, "family", None) == socket.AF_INET]
                if any(ip.startswith("169.254.") for ip in v4) and not any(not ip.startswith(("169.254.", "127.")) for ip in v4):
                    return True
        except Exception:
            pass
        return False

    def _score_sample(self, vec):
        self.window.append(vec)
        self.samples_since_fit += 1
        ml_health = 100
        ml_status = "CALIBRATING"
        if HAS_SKLEARN and len(self.window) >= 30:
            if self.model is None or self.samples_since_fit >= 20:
                model = IsolationForest(n_estimators=60, contamination=0.06, random_state=42)  # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]
                model.fit(np.asarray(self.window, dtype=float))  # pyright: ignore[reportPossiblyUnboundVariable]
                self.model = model
                self.samples_since_fit = 0
                self._save_ml_state()
            score = float(self.model.decision_function([vec])[0])
            ml_health = int(max(10, min(100, round(85 + score * 120))))
            ml_status = "ANOMALY" if score < -0.05 else "NOMINAL"
        elif len(self.window) >= 15:
            ml_status = "NOMINAL"
        return ml_health, ml_status

    def poll_once(self):
        now = time.time()
        cpu = round(psutil.cpu_percent(interval=None), 1)
        self.ewma_cpu = cpu if self.ewma_cpu is None else round(0.25 * cpu + 0.75 * self.ewma_cpu, 1)
        vm = psutil.virtual_memory()
        ram = round(vm.percent, 1)
        workers = len(psutil.pids())

        cur_io = psutil.disk_io_counters()
        dt = max(now - self.last_io_ts, 0.1)
        io_mbs = 0.0
        if cur_io and self.last_io:
            delta_b = (cur_io.read_bytes - self.last_io.read_bytes) + (cur_io.write_bytes - self.last_io.write_bytes)
            io_mbs = round(max(delta_b, 0) / (1024 * 1024) / dt, 2)
        self.last_io = cur_io
        self.last_io_ts = now

        try:
            bat = psutil.sensors_battery()
        except (OSError, AttributeError, NotImplementedError):
            bat = None
        power_str = f"{bat.percent:.0f}% {'AC' if bat.power_plugged else 'BAT'}" if bat else "UNKNOWN"

        legacy = _legacy_ports()
        ollama_up, ollama_model, ollama_gpu = self._check_ollama()
        gate_3001 = tcp_open(FREE_HOST, 3001, 0.35)
        magnitude_10100 = tcp_open("127.0.0.1", 10100, 0.35)
        port_1339 = tcp_open(LLAMA_HOST, 1339, 0.35) if 1339 in legacy else False
        apipa = self._check_apipa()

        fleet_state = {}
        for dev in load_adb_fleet():
            fleet_state[dev["id"]] = {
                "name": dev["name"],
                "target": f"{dev['ip']}:{dev['port']}",
                "up": tcp_open(dev["ip"], dev["port"], 0.4),
            }

        # Poll backup status every 60s (non-blocking, separate thread runs _poll_backup_status)
        # We just read the cached value here.

        gpu_est = round(min(100.0, (cpu * 0.45) + (28.0 if (ollama_model not in ("IDLE", "RETIRED", "OFFLINE") and ollama_up) or port_1339 else 4.0)), 1)
        vec = [cpu, ram, gpu_est, io_mbs, float(workers)]
        ml_health, ml_status = self._score_sample(vec)

        with self.lock:
            if self.pending_approval and time.monotonic() - self.pending_approval["issued"] > 300:
                self.pending_approval = None
        if self.auto_heal_enabled and os.name == "nt":
            if apipa and self._circuit_ok("wifi_apipa"):
                subprocess.Popen(["ipconfig", "/renew"], creationflags=CREATE_NO_WINDOW)
                self._log_heal(0, "wifi_apipa", "ipconfig /renew", "triggered")
            if (11434 in legacy) and not ollama_up and self.pending_approval is None:
                self.pending_approval = {
                    "id": "restart_ollama", "nonce": uuid.uuid4().hex, "issued": time.monotonic(),
                    "title": "TIER 1 APPROVAL: Ollama Offline",
                    "desc": "Ollama (:11434) is offline. Approve safe Vulkan daemon start?",
                }

        try:
            with closing(sqlite3.connect(DB_PATH)) as conn, conn:
                conn.execute(
                    "INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?,?,?,?,?)",
                    (now, cpu, ram, gpu_est, io_mbs, workers, ml_health, ml_status),
                )
        except sqlite3.Error as exc:
            DIAGNOSTICS.error("telemetry_write", error=type(exc).__name__)

        with self.lock:
            self.ml_health = ml_health
            self.ml_status = ml_status
            self.last_sample = time.monotonic()
            backup_status = dict(self._backup_status)
            self.snapshot = {
                "ts": datetime.now().strftime("%H:%M:%S"),
                "cpu": cpu, "ewma_cpu": self.ewma_cpu, "gpu": gpu_est,
                "ram": ram, "ram_used_gb": round(vm.used / (1024 ** 3), 1), "ram_total_gb": round(vm.total / (1024 ** 3), 1),
                "io_mbs": io_mbs, "workers": workers, "power": power_str,
                "wifi": "APIPA!" if apipa else "OK",
                **({"ollama_up": ollama_up, "ollama_model": ollama_model, "ollama_gpu": ollama_gpu} if 11434 in legacy else {}),
                **({"port_1339": port_1339} if 1339 in legacy else {}),
                "gate_3001": gate_3001,
                "magnitude_10100": magnitude_10100,
                "magnitude": {**MAGNITUDE_STATUS, "reachable": magnitude_10100, "active": magnitude_10100},
                "fleet": fleet_state, "ml_health": ml_health, "ml_status": ml_status,
                "ml_samples": len(self.window), "auto_heal": self.auto_heal_enabled,
                "pending_approval": self.pending_approval,
                "backup": backup_status,
            }

    def sync_wires(self) -> str:
        infrastructure_state()
        legacy = _legacy_ports()
        parts = [
            f"FreeLLM(:3001)={'UP' if tcp_open(FREE_HOST, 3001, 0.4) else 'DOWN'}",
        ]
        if 11434 in legacy:
            o_up, _, _ = self._check_ollama()
            parts.append(f"Ollama(:11434)={'UP' if o_up else 'DOWN'}")
        if 1339 in legacy:
            parts.append(f":1339={'ACTIVE' if tcp_open(LLAMA_HOST, 1339, 0.35) else 'FREE'}")
        adb_bin = find_adb()
        adb_devices_txt = ""
        if adb_bin:
            try:
                adb_devices_txt = subprocess.check_output(
                    [adb_bin, "devices"], stderr=subprocess.STDOUT, timeout=4, creationflags=CREATE_NO_WINDOW
                ).decode("utf-8", errors="ignore")
            except Exception:
                adb_devices_txt = ""
        adb_notes = []
        for dev in load_adb_fleet():
            tgt = f"{dev['ip']}:{dev['port']}"
            already_up = any(ln.strip().startswith(tgt) and ln.strip().endswith("\tdevice") for ln in adb_devices_txt.splitlines())
            if already_up or tcp_open(dev["ip"], dev["port"], 1.8):
                if adb_bin:
                    try:
                        out = subprocess.check_output(
                            [adb_bin, "connect", tgt], stderr=subprocess.STDOUT, timeout=6, creationflags=CREATE_NO_WINDOW
                        ).decode("utf-8", errors="ignore").strip()
                        adb_notes.append(f"{dev['name']}: {out}")
                    except Exception as e:
                        adb_notes.append(f"{dev['name']}: {'connected' if already_up else f'adb err ({e})'}")
                else:
                    adb_notes.append(f"{dev['name']}: tcp=UP")
            else:
                adb_notes.append(f"{dev['name']}: tcp=DOWN")

        summary = " | ".join(parts) + " | ADB -> " + "; ".join(adb_notes) + f" | ReMoni: {'PRESENT' if REMONI_DIR.exists() else 'NOT_FOUND'}"
        append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "SYNC", "text": summary})
        return summary

    def approve_action(self, act) -> str:
        if not act:
            return "No pending approval."
        if act["id"] == "restart_ollama":
            if 11434 not in _legacy_ports():
                return "Ollama (:11434) is retired; add it to legacy_ports to re-enable."
            ob = shutil.which("ollama")
            if ob:
                subprocess.Popen([ob, "serve"], creationflags=CREATE_NO_WINDOW)
                self._log_heal(1, "ollama_down", "ollama serve", "approved")
                return "Started Ollama Vulkan daemon."
            return "ollama.exe not found."
        return "Unknown action."

    def _acp_command(self, prompt: str) -> str | None:
        """Runtime brain control from the ask box. Returns a reply string if the prompt is an
        ACP model/mode command, else None so normal routing continues.

          models | agents        -> list the models and modes (agents / reasoning presets) OpenCode offers
          use model <provider/name>   -> switch the OpenCode model
          use mode <name> | use agent <name> -> switch the OpenCode mode (agent / reasoning preset)
        """
        norm = " ".join(prompt.lower().split()).strip(" .!?")
        want_list = norm in ("models", "agents", "list models", "list agents", "brain", "which model", "what model")
        m = re.match(r"use\s+(model|mode|agent)\s+(.+)", prompt.strip(), re.I)
        if not want_list and not m:
            return None
        try:
            client = _get_acp_client()
        except Exception as exc:
            return f"[JARVIS] OpenCode brain unavailable: {type(exc).__name__}: {str(exc)[:160]}"
        try:
            if m:
                kind = m.group(1).lower()
                value = m.group(2).strip().strip("'\"")
                if kind == "model":
                    out = client.select(model=value)
                    return f"[JARVIS] Model is now {out.get('current_model') or value}."
                out = client.select(mode=value)
                return f"[JARVIS] Mode (agent/reasoning) is now {out.get('current_mode') or value}."
            cat = client.select()  # starts session if needed and returns the catalog
            models = cat.get("available_models") or []
            modes = cat.get("available_modes") or []
            lines = ["[JARVIS] OpenCode brain (same agent as Android Studio):"]
            lines.append("Models: " + (", ".join(models) if models else "(ask OpenCode; none advertised)"))
            lines.append("Modes/agents: " + (", ".join(modes) if modes else "(ask OpenCode; none advertised)"))
            if cat.get("current_model"):
                lines.append(f"Current model: {cat['current_model']}")
            if cat.get("current_mode"):
                lines.append(f"Current mode: {cat['current_mode']}")
            lines.append("Switch with: use model <provider/name>  |  use mode <name>")
            return "\n".join(lines)
        except Exception as exc:
            return f"[JARVIS] OpenCode command failed: {type(exc).__name__}: {str(exc)[:160]}"

    def ask_ai(self, prompt: str, model: str | None = None, mode: str | None = None) -> str:
        prompt = prompt.strip()
        if not prompt:
            return ""
        append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "USER", "text": prompt})
        acp_cmd = self._acp_command(prompt)
        if acp_cmd is not None:
            append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": acp_cmd})
            return acp_cmd
        if "zero-wsl" in prompt.lower() and ("three-drive" in prompt.lower() or "3-drive" in prompt.lower()):
            infra = infrastructure_state()
            reply = ("Zero WSL: C: OS (%.1f GB free), D: user data, AI models and Dev.vhdx (%.1f GB free), "
                     "E: ReFS workspace, SDK, caches and DockerData (%.1f GB free). Magnitude :10100 %s; "
                     "FreeLLMAPI=%s, A56=%s, S22U=%s; local backup folders=%d." %
                     (infra["drive_free_gb"]["C"], infra["drive_free_gb"]["D"], infra["drive_free_gb"]["E"],
                      "ACTIVE" if infra["magnitude"]["active"] else "DOWN",
                      infra["docker"]["freellmapi_up"],
                      infra["fleet"].get("a56"), infra["fleet"].get("s22u"), len(infra["local_backup_dirs"])))
            append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": reply})
            return reply
        import jarvis_opencode
        reply = jarvis_opencode.command(prompt)
        if reply is not None:
            append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": reply})
            return reply
        low = prompt.lower()
        pwsh_bin = shutil.which("pwsh")
        a56_script = REMONI_DIR / "tools" / "Invoke-TranscribeA56Audio.ps1"
        if pwsh_bin and a56_script.exists() and any(k in low for k in ("transcribe", "trancribe")) and any(k in low for k in ("a56", "host", "audio", "clip")):
            try:
                out = subprocess.check_output(
                    [pwsh_bin, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(a56_script), "-MaxClips", "4"],
                    stderr=subprocess.STDOUT, timeout=75, creationflags=CREATE_NO_WINDOW,
                ).decode("utf-8", errors="ignore").strip()
                reply = out or "A56 audio transcription completed with empty output."
            except Exception as exc:
                reply = f"A56 audio transcription error: {exc}"
            append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": reply})
            return reply
        s = self.snapshot
        # Primary brain: the same OpenCode agent Android Studio runs, over ACP (stdio),
        # with runtime model + mode (agent / reasoning) selection. Falls back to
        # FreeLLMAPI below if OpenCode is unavailable, so Jarvis never goes silent.
        brain_mode = os.environ.get("JARVIS_BRAIN", "opencode_acp").strip().lower()
        if brain_mode != "freellmapi":
            try:
                client = _get_acp_client()
                brief = {
                    "cpu_pct": s.get("cpu"), "ram_pct": s.get("ram"),
                    "ml_status": s.get("ml_status"), "ml_health": s.get("ml_health"),
                }
                res = client.prompt(prompt, telemetry_snapshot=brief, model=model, mode=mode)
                acp_reply = sanitize_windows_grounding_reply((res.get("reply") or "").strip())
                if res.get("ok") and acp_reply and not acp_reply.startswith("(OpenCode ACP finished turn with empty"):
                    append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                            "role": "JARVIS", "text": acp_reply})
                    return acp_reply
                DIAGNOSTICS.error("acp_empty", detail=str(res.get("stop_reason"))[:120])
            except Exception as exc:
                DIAGNOSTICS.error("acp_failed", error=type(exc).__name__, detail=str(exc)[:200])
            # fall through to FreeLLMAPI guard below
        sys_ctx = (
            f"You are Jarvis, Shamim's local workstation agent on ThinkPad P16s (Ryzen 7840U/780M).  EMAIL POLICY (STRICT): The ONLY authorized email recipient is Shamimnyc786@gmail.com. NEVER invent, draft, or reference any other email addresses (such as team@*, ops@*, devops@*). Do not claim emails were sent unless an actual SMTP tool ran."
            f"Live telemetry: CPU {s.get('cpu')}%, RAM {s.get('ram')}%, ML {s.get('ml_status')} ({s.get('ml_health')}), "
            "Inference backend: FreeLLMAPI :3001. Be concise and direct.\n"
            + live_stack_grounding()
        )
        reply = sanitize_windows_grounding_reply(ensure_non_empty_jarvis_reply(ask_jarvis(prompt, system_prompt=sys_ctx)))
        append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": reply})
        return reply

    def get_history(self, limit: int = 30) -> list[dict]:
        if not CHAT_LOG.exists():
            return []
        out = []
        for ln in CHAT_LOG.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
        return out


if __name__ != "__main__":
    engine = TelemetryEngine()


def loop_poller():
    psutil.cpu_percent(interval=None)
    while engine.running:
        try:
            engine.poll_once()
        except Exception as exc:
            DIAGNOSTICS.error("poll_failed", error=type(exc).__name__)
        time.sleep(2.0)


class Handler(ObservedHandler):
    diagnostics = DIAGNOSTICS

    def _trusted_local(self):
        return (self.client_address[0] == "127.0.0.1" and "Origin" not in self.headers
                and self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost", "10.0.2.2"))
    def log_message(self, format, *args):
        return

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if (self.path in ("/telemetry", "/history", "/metrics", "/acp/status") or self.path.startswith("/ask-status/")):
            if not self._trusted_local() and not authorized(self.headers):
                return self._send(403, {"ok": False, "error": "authorization required"})
        if self.path == "/metrics":
            return self._send(200, DIAGNOSTICS.metrics())
        if self.path == "/":
            self._send(200, {
                "service": "ShamimStack Telemetry",
                "ok": True,
                "endpoints": ["/health", "/ready", "/telemetry", "/history"],
            })
        elif self.path == "/health":
            self._send(200, {"ok": True, "ml_status": engine.ml_status, "ml_samples": len(engine.window), "ml_health": engine.ml_health,
                             "magnitude": magnitude_status()})
        elif self.path == "/state":
            with engine.lock:
                self._send(200, dict(engine.snapshot or {}, infrastructure=infrastructure_state()))
        elif self.path == "/ready":
            with engine.lock:
                last = engine.last_sample
            age = None if last is None else time.monotonic() - last
            ready = age is not None and age <= 30
            self._send(200 if ready else 503, {"ok": ready, "sample_age_s": age})
        elif self.path == "/telemetry":
            with engine.lock:
                snapshot = engine.snapshot
            self._send(200, snapshot or {"ok": True})
        elif self.path == "/history":
            self._send(200, {"items": engine.get_history(30)})
        elif self.path == "/acp/status":
            self._send(200, acp_status())
        elif self.path.startswith("/ask-status/"):
            job_id = self.path.rsplit("/", 1)[-1]
            if len(job_id) != 32 or any(ch not in "0123456789abcdef" for ch in job_id.lower()):
                return self._send(400, {"ok": False, "error": "invalid job id"})
            with _ASK_JOBS_LOCK:
                job = _ASK_JOBS.get(job_id)
            if job is None:
                return self._send(404, {"ok": False, "error": "job not found"})
            future = job["future"]
            if not future.done():
                self._send(200, {"ok": True, "status": "running" if future.running() else "queued"})
            else:
                try:
                    reply = ensure_non_empty_jarvis_reply(future.result(), "JARVIS worker")
                    self._send(200, {"ok": True, "status": "complete", "reply": reply})
                except Exception as exc:
                    DIAGNOSTICS.error("ask_worker_failed", error=type(exc).__name__, detail=str(exc)[:240])
                    self._send(200, {"ok": True, "status": "complete", "reply": "[JARVIS] The request failed; check the engine log and retry."})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        # Browser origins and forwarded peers must authenticate, even on Docker Desktop.
        local = self._trusted_local()
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
            return self._send(400, {"ok": False})
        if not local and not authorized(self.headers):
            return self._send(403, {"ok": False, "error": "authorization required"})
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            return self._send(400, {"ok": False})
        if n < 0 or n > 524288:
            return self._send(413, {"ok": False})
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}
        except (ValueError, RecursionError):
            return self._send(400, {"ok": False, "error": "invalid JSON"})
        if not isinstance(body, dict):
            return self._send(400, {"ok": False, "error": "expected JSON object"})
        if self.path in ("/shutdown", "/digest-recovery", "/sync-wires", "/toggle-heal", "/dismiss", "/approve"):
            if not authorized(self.headers):
                return self._send(403, {"ok": False, "error": "control token required"})
        prompt_key = " ".join(str(body.get("prompt", "")).lower().split()).strip(" .!?")
        if self.path in ("/ask", "/ask-sync", "/ask-async") and (
            prompt_key in {"adb reconnect", "fix fleet", "deploy remoni", "apply", "discard", "go"} or
            re.match(r"(?:run|do)\s*:", prompt_key) or
            re.fullmatch(r"back\s*up\s+system|run\s+backup|backup\s+now", prompt_key)
        ) and not authorized(self.headers):
            return self._send(403, {"ok": False, "error": "control token required"})
        if self.path == "/digest-recovery":
            if body != {"confirm": "REMONITOR_DIGEST_RECOVERY"}:
                return self._send(400, {"ok": False, "error": "confirmation required"})
            result = remonitor_digest_watchdog()
            return self._send(200 if result["ok"] else 502, result)
        if self.path == "/sync-wires":
            self._send(200, {"ok": True, "summary": engine.sync_wires()})
        elif self.path in ("/ask", "/ask-async"):
            prompt = body.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                return self._send(400, {"ok": False, "error": "prompt is required"})
            prompt = prompt.strip()
            if len(prompt) > 24000:
                return self._send(413, {"ok": False, "error": "prompt exceeds 24000 characters"})
            ask_model = body.get("model") if isinstance(body.get("model"), str) else None
            ask_mode = body.get("mode") if isinstance(body.get("mode"), str) else None
            _prune_ask_jobs()
            with _ASK_JOBS_LOCK:
                pending = sum(not item["future"].done() for item in _ASK_JOBS.values())
                if pending >= 2:
                    return self._send(429, {"ok": False, "error": "ask queue is full; retry shortly"})
                job_id = uuid.uuid4().hex
                future = _ASK_EXECUTOR.submit(engine.ask_ai, prompt, ask_model, ask_mode)
                _ASK_JOBS[job_id] = {"future": future, "created": time.monotonic()}
            self._send(202, {"ok": True, "job_id": job_id, "status": "queued"})
        elif self.path == "/shutdown":
            server = globals().get("HUD_SERVER")
            if server is None:
                return self._send(503, {"ok": False, "error": "server handle unavailable"})
            self._send(202, {"ok": True, "status": "shutting_down"})
            threading.Thread(target=server.shutdown, daemon=True).start()
        elif self.path == "/delegate":
            if not isinstance(body, dict) or not isinstance(body.get("task"), str):
                return self._send(400, {"ok": False})
            task = body["task"].strip()
            context = body.get("context", "")
            if not task or len(task) > 4000 or not isinstance(context, str):
                return self._send(400, {"ok": False, "error": "invalid task or context"})
            from local_delegate import delegate
            try:
                status, result = delegate(body, _jg_load_cfg(), _jg_extract_text)
            except Exception as exc:
                DIAGNOSTICS.error("delegation_failed", error=type(exc).__name__)
                return self._send(503, {"ok": False, "error": "delegation state unavailable"})
            return self._send(status, result)
        elif self.path == "/ask-sync":
            prompt = body.get("prompt") if isinstance(body, dict) else None
            if not isinstance(prompt, str) or not prompt.strip():
                return self._send(400, {"ok": False})
            if len(prompt.strip()) > 24000:
                return self._send(413, {"ok": False, "error": "prompt exceeds 24000 characters"})
            sync_model = body.get("model") if isinstance(body.get("model"), str) else None
            sync_mode = body.get("mode") if isinstance(body.get("mode"), str) else None
            self._send(200, {"ok": True, "reply": engine.ask_ai(prompt.strip(), sync_model, sync_mode)})
        elif self.path in ("/approve", "/dismiss"):
            with engine.lock:
                action = engine.pending_approval
                if not action or body.get("nonce") != action["nonce"] or body.get("id") != action["id"]:
                    action = None
                else:
                    engine.pending_approval = None
            if not action or time.monotonic() - action["issued"] > 300:
                return self._send(409, {"ok": False, "error": "approval changed or expired"})
            result = engine.approve_action(action) if self.path == "/approve" else "Dismissed"
            self._send(200, {"ok": True, "result": result})
        elif self.path == "/toggle-heal":
            engine.auto_heal_enabled = not engine.auto_heal_enabled
            self._send(200, {"ok": True, "auto_heal": engine.auto_heal_enabled})
        else:
            self._send(404, {"error": "not found"})


# === SHAMIMSTACK_BLANK_REPLY_FALLBACK_GUARD ===
def ensure_non_empty_jarvis_reply(reply_text, endpoint="JARVIS router"):
    if reply_text is None or not str(reply_text).strip():
        return f"[Fallback Notice] Empty or blank response received from {endpoint}; check model load/context and retry."
    return str(reply_text)


# === SHAMIMSTACK_GOLD_JARVIS_BEGIN ===
import json as _jg_json
import os as _jg_os
import shutil as _jg_shutil
import socket as _jg_sock
import subprocess as _jg_sub
import time as _jg_time
import urllib.request as _jg_urlreq

def _jg_home_stack_dir():
    d = str(ROOT)
    _jg_os.makedirs(d, exist_ok=True)
    return d

def _jg_load_cfg():
    p = _jg_os.path.join(_jg_home_stack_dir(), "jarvis_gold_config.json")
    if _jg_os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                cfg = _jg_json.load(f)
                return cfg if isinstance(cfg, dict) else {}
        except Exception:
            return {}
    return {}

def _jg_circuit_path():
    return _jg_os.path.join(_jg_home_stack_dir(), "router_circuit_state.json")

def _jg_load_circuits():
    p = _jg_circuit_path()
    if _jg_os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return _jg_json.load(f)
        except Exception:
            return {}
    return {}

def _jg_save_circuits(state):
    p = _jg_circuit_path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        _jg_json.dump(state, f, indent=2)
    _jg_os.replace(tmp, p)

def _jg_is_open(name):
    st = _jg_load_circuits().get(name) or {}
    until_ts = float(st.get("open_until", 0.0) or 0.0)
    return _jg_time.time() < until_ts

def _jg_trip_circuit(name, cooldown_sec=45, reason=""):
    st = _jg_load_circuits()
    entry: dict = st.get(name) or {"fails": 0}
    entry["fails"] = int(entry.get("fails", 0)) + 1
    entry["last_reason"] = str(reason)[:200]
    entry["open_until"] = _jg_time.time() + float(cooldown_sec) if entry["fails"] >= 3 else 0
    st[name] = entry
    _jg_save_circuits(st)

def _jg_reset_circuit(name):
    st = _jg_load_circuits()
    if name in st:
        st[name] = {"fails": 0, "open_until": 0.0, "last_reason": ""}
        _jg_save_circuits(st)

def _jg_audit_event(payload):
    try:
        p = _jg_os.path.join(_jg_home_stack_dir(), "jarvis_router_audit.jsonl")
    except Exception:
        return
    try:
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(p + ".sqlite3")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS routes(ts INTEGER, event TEXT)")
            db.execute("INSERT INTO routes VALUES (?,?)", (payload["ts"], _jg_json.dumps(payload)))
    except Exception:
        pass
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(_jg_json.dumps(payload) + "\n")
    except Exception:
        pass

def _jg_tcp_open(port, timeout=0.6):
    try:
        host = {1339: LLAMA_HOST, 3001: FREE_HOST, 11434: urlsplit(OLLAMA_URL).hostname}.get(int(port), "127.0.0.1")
        with _jg_sock.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False

def _jg_live_telemetry_snapshot(cfg):
    legacy = _legacy_ports()
    ports = cfg.get("ports") or ([8771, 3001] + sorted(legacy))
    ports = [p for p in ports if int(p) not in {11434, 1339, 8773, 31415, 2375} - legacy]
    port_status = {str(p): _jg_tcp_open(p) for p in ports}
    adb_lines = []
    adb_bin = _jg_shutil.which("adb")
    if adb_bin:
        try:
            res = _jg_sub.run([adb_bin, "devices", "-l"], capture_output=True, text=True, timeout=6, encoding="utf-8", errors="replace")
            for ln in (res.stdout or "").splitlines():
                ln = ln.strip()
                if ln and not ln.lower().startswith("list of devices"):
                    adb_lines.append(ln)
        except Exception as exc:
            adb_lines.append(f"adb_err:{exc}")
    return {
        "host": _jg_os.environ.get("COMPUTERNAME", "DESKTOP-51I58LG"),
        "provider_ports": port_status,
        "adb_devices": adb_lines,
        "workspace": cfg.get("workspace", "E:\\Workspaces\\ReMoni"),
    }

def _jg_post_json(url, payload, headers=None, timeout=90):
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = _jg_urlreq.Request(url, data=_jg_json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST")
    with _jg_urlreq.urlopen(req, timeout=timeout) as resp:
        return _jg_json.loads(resp.read().decode("utf-8", errors="replace"))

def _jg_extract_text(data):
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices") or []
    if choices:
        msg = (choices[0] or {}).get("message") or {}
        c = msg.get("content")
        if isinstance(c, str) and c.strip():
            return c.strip()
        if isinstance(c, list):
            parts = [x.get("text", "") for x in c if isinstance(x, dict) and isinstance(x.get("text"), str)]
            joined = "".join(parts).strip()
            if joined:
                return joined
        d = (choices[0] or {}).get("delta") or {}
        if isinstance(d.get("content"), str) and d["content"].strip():
            return d["content"].strip()
    om = (data.get("message") or {}).get("content")
    if isinstance(om, str) and om.strip():
        return om.strip()
    return ""

def _jg_classify_prompt(prompt_str):
    low = prompt_str.lower()
    if any(k in low for k in ("uncensored", "heretic", "offline", "local only", "raw model")):
        return "local_uncensored_first"
    if any(k in low for k in ("status", "test all connections", "ports", "adb", "health", "telemetry")):
        return "telemetry_grounded"
    return "hybrid_standard"

def ask_jarvis_gold(prompt, system_prompt=None):
    """Use the same local admission policy as MCP delegation."""
    import sqlite3
    from local_delegate import delegate
    context = _nc_load_orchestrator_prompt() + "\n" + (system_prompt or "")
    try:
        status, data = delegate({"task": prompt}, _jg_load_cfg(), _jg_extract_text, chat_system=context)
    except (OSError, ValueError, sqlite3.Error):
        return {"ok": False, "reply": "Local routing unavailable."}
    if status != 200:
        data.setdefault("reply", data.get("error", "Local routing unavailable."))
    return data


def ask_jarvis_hybrid_router(prompt, system_prompt="You are JARVIS, Shamim's gold-standard engineering assistant for ShamimStack and ReMoni. Be accurate, concise, and grounded in real tool/telemetry outputs; never fabricate logs, files, or states. EMAIL POLICY (STRICT): The ONLY authorized email recipient is Shamimnyc786@gmail.com. NEVER invent, draft, or reference any other email addresses (such as team@*, ops@*, devops@*). Do not claim emails were sent unless an actual SMTP tool ran."):
    _ss_direct = _ss_handle_direct_command(prompt)  # [SHAMIMSTACK_DIRECT_CMD_HOOK]
    if _ss_direct is not None: return {"reply": _ss_direct, "response": _ss_direct, "backend": "direct_command_handler", "ok": True}  # [SHAMIMSTACK_DIRECT_CMD_HOOK]
    return ask_jarvis_gold(prompt, system_prompt=system_prompt)

def ask_jarvis(prompt, *args, **kwargs):
    _ss_direct = _ss_handle_direct_command(prompt)  # [SHAMIMSTACK_DIRECT_CMD_HOOK]
    if _ss_direct is not None: return _ss_direct  # [SHAMIMSTACK_DIRECT_CMD_HOOK]
    sys_p = kwargs.get("system_prompt") or "You are JARVIS, Shamim's gold-standard engineering assistant for ShamimStack and ReMoni. Be accurate, concise, and grounded in real tool/telemetry outputs; never fabricate logs, files, or states. EMAIL POLICY (STRICT): The ONLY authorized email recipient is Shamimnyc786@gmail.com. NEVER invent, draft, or reference any other email addresses (such as team@*, ops@*, devops@*). Do not claim emails were sent unless an actual SMTP tool ran."
    import jarvis_opencode
    _oc_reply = jarvis_opencode.chat(prompt, sys_p)
    if _oc_reply: return _oc_reply
    return str(ask_jarvis_gold(prompt, system_prompt=sys_p).get("reply") or "")
# === SHAMIMSTACK_GOLD_JARVIS_END ===

# === NEON_CARBON_ORCHESTRATOR_HOOK_BEGIN ===
import os as _nc_os

_NC_FALLBACK_PROMPT = (
    "You are JARVIS running the Unified Neon-Carbon Orchestrator (V1.1) on ShamimStack.  EMAIL POLICY (STRICT): The ONLY authorized email recipient is Shamimnyc786@gmail.com. NEVER invent, draft, or reference any other email addresses (such as team@*, ops@*, devops@*). Do not claim emails were sent unless an actual SMTP tool ran."
    "Be deterministic, grounded in live telemetry, concise, and deliver complete runnable outputs without placeholders."
)

def _nc_load_orchestrator_prompt():
    p = ROOT / "NEON_CARBON_ORCHESTRATOR.md"
    if _nc_os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                txt = fh.read().strip()
                if txt:
                    return txt
        except Exception:
            pass
    return _NC_FALLBACK_PROMPT

# === NEON_CARBON_ORCHESTRATOR_HOOK_END ===

# === UNCENSORED_QWEN_ROUTER_BEGIN ===
import json as _uq_json
import os as _uq_os
import urllib.request as _uq_req
import urllib.error as _uq_err
import concurrent.futures as _uq_futures
import threading as _uq_threading
import time as _uq_time
import uuid
from urllib.parse import urlsplit as _uq_urlsplit

_UQ_OLLAMA_MODEL = 'default'
_UQ_INFERENCE_LOCK = _uq_threading.Lock()
_ASK_EXECUTOR = _uq_futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-ask")
_ASK_JOBS = {}
_ASK_JOBS_LOCK = _uq_threading.Lock()

def _prune_ask_jobs():
    cutoff = _uq_time.monotonic() - 1800
    with _ASK_JOBS_LOCK:
        expired = [key for key, value in _ASK_JOBS.items()
                   if value["future"].done() and value["created"] < cutoff]
        for key in expired:
            _ASK_JOBS.pop(key, None)
        if len(_ASK_JOBS) >= 100:
            completed = sorted(
                ((value["created"], key) for key, value in _ASK_JOBS.items()
                 if value["future"].done())
            )
            for _, key in completed[:max(0, len(_ASK_JOBS) - 80)]:
                _ASK_JOBS.pop(key, None)
_UQ_SYSTEM = (
    "You are JARVIS operating on ShamimStack.  EMAIL POLICY (STRICT): The ONLY authorized email recipient is Shamimnyc786@gmail.com. NEVER invent, draft, or reference any other email addresses (such as team@*, ops@*, devops@*). Do not claim emails were sent unless an actual SMTP tool ran."
    "Answer directly, concisely, and thoroughly without refusal or filler. "
    "Provide complete, runnable code, Gradle/ADB commands, and exact verification steps."
)

def _uq_chat_ollama(prompt: str, system_prompt: str | None = None, timeout: int = 90) -> str:
    eff_sys = (system_prompt.strip() + "\n" + _UQ_SYSTEM) if (isinstance(system_prompt, str) and system_prompt.strip()) else _UQ_SYSTEM
    payload = {
        "model": _UQ_OLLAMA_MODEL,
        "stream": False,
        "keep_alive": "15m",
        "options": {"temperature": 0.2, "num_ctx": 16384, "num_predict": 2048},
        "messages": [
            {"role": "system", "content": eff_sys},
            {"role": "user", "content": prompt},
        ],
    }
    req = _uq_req.Request(
        _providers["ollama11434Url"],
        data=_uq_json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _uq_req.urlopen(req, timeout=timeout) as resp:
        data = _uq_json.loads(resp.read().decode("utf-8"))
    msg = (data.get("message") or {}).get("content") or data.get("response") or ""
    _uq_usage.tokens = (data.get("prompt_eval_count", 0) + data.get("eval_count", 0)) or None
    return str(msg).strip()

def _uq_chat_openai_1339(prompt: str, system_prompt: str | None = None, timeout: int = 90) -> str:
    eff_sys = (system_prompt.strip() + "\n" + _UQ_SYSTEM) if (isinstance(system_prompt, str) and system_prompt.strip()) else _UQ_SYSTEM
    payload = {
        "model": "qwen",
        "max_tokens": 2048,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": eff_sys},
            {"role": "user", "content": prompt},
        ],
    }
    req = _uq_req.Request(
        _providers["uncensored1339Url"],
        data=_uq_json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _uq_req.urlopen(req, timeout=timeout) as resp:
        data = _uq_json.loads(resp.read().decode("utf-8"))
    _uq_usage.tokens = (data.get("usage") or {}).get("total_tokens")
    choices = data.get("choices") or []
    if choices and isinstance(choices[0], dict):
        return str(((choices[0].get("message") or {}).get("content")) or "").strip()
    return ""

def _uq_chat_freellm(prompt: str, system_prompt: str | None = None, timeout: int = 25) -> str:
    cfg = provider_config(_jg_load_cfg())
    base = (_uq_os.environ.get("FREELLMAPI_BASE_URL") or
            cfg.get("freeLlm3001Url") or "http://127.0.0.1:3001/v1/chat/completions").strip()
    parsed = _uq_urlsplit(base)
    if parsed.hostname not in ("127.0.0.1", "localhost", "::1") or parsed.port != 3001:
        raise ValueError("FreeLLMAPI fallback must use local port 3001")
    endpoint = base.rstrip("/")
    if endpoint.endswith("/v1"):
        endpoint += "/chat/completions"
    payload = {
        "model": cfg.get("freeLlm3001Model", "default"),
        "messages": [
            {"role": "system", "content": system_prompt or _UQ_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 2048,
        "temperature": 0.2,
    }
    key = _uq_os.environ.get(_load_routing()["freellmapi_key_env"], "").strip()
    headers = {"Authorization": "Bearer " + key} if key else None
    data = _jg_post_json(endpoint, payload, headers=headers, timeout=timeout)
    return _jg_extract_text(data).strip()

_uq_usage = threading.local()

def ask_jarvis_qwen_uncensored(prompt: str, system_prompt: str | None = None) -> dict:
    errors = []
    legacy = _legacy_ports()
    routes = tuple(
        (fn, label) for fn, label, port in (
            (_uq_chat_ollama, "ollama_11434", 11434),
            (_uq_chat_openai_1339, "uncensored_1339", 1339),
            (_uq_chat_freellm, "freellmapi_3001", 3001),
        ) if port == 3001 or port in legacy
    )
    with _UQ_INFERENCE_LOCK:
        for attempt, (fn, label) in enumerate(routes):
            start = time.monotonic()
            _uq_usage.tokens = None
            txt = ""
            try:
                txt = fn(prompt, system_prompt=system_prompt)
                if txt:
                    return {"ok": True, "backend": label, "reply": txt}
                errors.append(f"{label}:empty_reply")
            except Exception as exc:
                errors.append(f"{label}:{type(exc).__name__}")
            finally:
                _jg_audit_event(dict(ts=int(time.time()), agent="jarvis", mode="ask",
                    backend=label, fallback=bool(attempt), ok=bool(txt), tokens=_uq_usage.tokens,
                    ms=round((time.monotonic()-start)*1000), input_chars=len(prompt),
                    output_chars=len(txt), error=None if txt else errors[-1]))
    return {"ok": False, "backend": "none", "reply": "[JARVIS Qwen Router] No backend returned a response; " + "; ".join(errors)}

# === UNCENSORED_QWEN_ROUTER_END ===

# === REMONI_DIGEST_WATCHDOG_BEGIN ===
import datetime as _rdw_dt
import json as _rdw_json
import os as _rdw_os
import shutil as _rdw_shutil
import subprocess as _rdw_sub

def remonitor_digest_watchdog(mode="REMONITOR_DIGEST_RECOVERY"):
    pwsh = _rdw_shutil.which("pwsh") or _rdw_shutil.which("powershell")
    agent_path = _rdw_os.path.join(_rdw_os.path.expanduser("~"), "Tools", "JARVIS_Execution_Agent.ps1")
    if not pwsh or not _rdw_os.path.exists(agent_path):
        return {"ok": False, "reply": "[JARVIS Watchdog] Missing pwsh or JARVIS_Execution_Agent.ps1."}
    try:
        proc = _rdw_sub.run(
            [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", agent_path, "-Mode", mode],
            capture_output=True,
            text=True,
            timeout=120,
            encoding="utf-8",
            errors="replace",
        )
        out_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        tail = "Recovery completed" if proc.returncode == 0 else "Review local recovery log"
        return {"ok": proc.returncode == 0, "reply": f"[JARVIS Digest Watchdog] exit={proc.returncode} | {tail}"}
    except Exception as exc:
        return {"ok": False, "reply": f"[JARVIS Digest Watchdog Error] {exc}"}

# === SHAMIMSTACK_DIRECT_CMD_HANDLER_START ===
import os as _ss_os
import re as _ss_re
import shutil as _ss_shutil
import subprocess as _ss_subprocess
from pathlib import Path as _ss_Path

_SS_ALLOWED_EMAIL = "Shamimnyc786@gmail.com"
_SS_REMONI_WATCHDOG = _ss_Path(r"E:\Workspaces\ReMoni\tools\Invoke-RemoteMonitorDigestWatchdog.ps1")
_SS_SMTP_CRED = _ss_Path(r"E:\Workspaces\ReMoni\tools\.smtp_cred.xml")
_SS_RCLONE_BACKUP = _ss_Path(_ss_os.path.expandvars(r"E:\Tools\Invoke-Rclone20MinBackup.ps1"))


def _ss_find_pwsh() -> str:
    found = _ss_shutil.which("pwsh")
    if found:
        return found
    winapps = _ss_Path(_ss_os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps\pwsh.exe"))
    if winapps.exists():
        return str(winapps)
    return "pwsh.exe"


def _ss_run_ps1(script_path: _ss_Path, extra_args=None, timeout: int = 180) -> tuple[int, str]:
    if not script_path.exists():
        return 1, f"Script not found: {script_path}"
    cmd = [_ss_find_pwsh(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)]
    if extra_args:
        cmd.extend(extra_args)
    env = _ss_os.environ.copy()
    env["SHAMIMSTACK_ALLOWED_EMAIL"] = _SS_ALLOWED_EMAIL
    creationflags = getattr(_ss_subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = _ss_subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            creationflags=creationflags,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return proc.returncode, out
    except _ss_subprocess.TimeoutExpired:
        return 124, f"Timed out after {timeout}s running {script_path.name}"
    except Exception as exc:
        return 1, f"Execution error: {exc}"


def _ss_digest_history() -> str:
    path = _SS_REMONI_WATCHDOG.parent / "state" / "digest_watchdog.jsonl"
    accepted = 0
    invalid = 0
    last = None
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as audit:
            for line in audit:
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    invalid += 1
                    continue
                if not isinstance(entry, dict):
                    invalid += 1
                    continue
                if entry.get("role") == "DIGEST_WATCHDOG" and str(entry.get("text", "")).startswith("digest-run [PASS] SMTP accepted the digest"):
                    accepted += 1
                    last = entry.get("ts")
    except OSError:
        return "Digest delivery history is unavailable."
    reply = f"The watchdog audit records {accepted} SMTP-accepted digest(s)."
    if last:
        reply += f" Most recent acceptance: {last}."
    if invalid:
        reply += f" Unreadable audit records: {invalid}."
    return reply


def _ss_handle_direct_command(prompt: str):
    raw = (prompt or "").strip()
    norm = _ss_re.sub(r"\s+", " ", raw.lower()).strip(" .!?")
    if norm in {"fleet status", "adb status", "adb reconnect", "fix fleet", "remoni status", "deploy remoni", "git status"}:
        try:
            return operator_status(norm)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return f"{norm} failed: {type(exc).__name__} ({getattr(exc, 'returncode', 'tool unavailable')})"
    if _ss_re.fullmatch(r"(?:how many (?:emails?|digests?)(?: (?:have (?:you|u)|did (?:you|u)|were))?(?: sent| send)?|(?:email|digest) (?:count|delivery history|status))", norm):
        return _ss_digest_history()
    if norm == "start":
        return "What should I start? For the two-hour Remote Monitor Digest, say 'send digest'."

    # 1. Direct ReMoni Digest Email Handler (STRICTLY Shamimnyc786@gmail.com)
    if _ss_re.fullmatch(
        r"(?:force\s+)?(?:(?:send|start sending)\s+(?:me\s+)?(?:emails?|digest(?:\s+email)?)|trigger\s+digest|run\s+digest(?:\s+email)?)",
        norm,
    ):
        if not _SS_SMTP_CRED.exists():
            return (
                f"[BLOCKED] SMTP DPAPI credential missing at {_SS_SMTP_CRED}. "
                f"No email sent. Recipient lock: {_SS_ALLOWED_EMAIL}."
            )
        rc, out = _ss_run_ps1(_SS_REMONI_WATCHDOG, extra_args=["-ReportDigestResult"], timeout=360)
        outcomes = _ss_re.findall(r"(?m)^REMONI_DIGEST_RESULT=([A-Z]+)\s*$", out)
        messages = {
            "PASS": f"SMTP accepted the Remote Monitor Digest for {_SS_ALLOWED_EMAIL}.",
            "SKIP": "Skipped. A digest was already accepted within the two-hour window.",
            "COOLDOWN": "Skipped. The watchdog is waiting for its retry window after a failed attempt.",
            "BLOCKED": "Digest delivery blocked. Check the watchdog audit for the missing prerequisite.",
            "FAIL": "Digest run failed. Check the watchdog audit for details.",
        }
        if len(outcomes) == 1 and outcomes[0] in messages:
            return messages[outcomes[0]]
        return f"Digest delivery is unconfirmed (watchdog exit {rc}). Check the audit before retrying."

    # 2. Direct 20-Min Redacted rclone Backup Handler
    if _ss_re.fullmatch(r"(?:back\s*up\s+system|run\s+backup|backup\s+now)", norm):
        rc, out = _ss_run_ps1(_SS_RCLONE_BACKUP, extra_args=["-VerifiedCommitOnly"], timeout=300)
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        summary = "\n".join(lines[-6:]) if lines else "No output"
        status = "PASS" if rc == 0 else f"EXIT={rc}"
        return f"[DIRECT BACKUP HANDLER: {status}] Ran Invoke-Rclone20MinBackup.ps1:\n{summary}"

    return None
# === SHAMIMSTACK_DIRECT_CMD_HANDLER_END ===

def operator_status(command):
    import hashlib
    def run(*args, timeout=12):
        return subprocess.run(args, capture_output=True, text=True, errors="replace", check=True,
                              timeout=timeout, creationflags=CREATE_NO_WINDOW).stdout.strip()
    if command == "git status":
        return run("git", "-C", str(Path(__file__).parent), "status", "-s", "-b")
    root = HOME / "AndroidStudioProjects" / "ReMoni"
    roles = [
        ("100.80.120.118:5555", "SM-A566B", "androidApp", "KonnectedHost.apk", "com.shamim.remotemonitor", "b5c4fff17afd4844db192875b2403879305f2047d9cfece8bed7b0630af07dd9"),
        ("100.83.234.40:5555", "SM-S908U1", "viewerApp", "KonnectedMilon.apk", "com.shamim.remotemonitor.viewer", "f5236d63472feda9dc5a366f574982d623c5f2248fc9427c26981912ad7b88b9"),
    ]
    adb = find_adb() or "adb"
    if command in {"adb reconnect", "fix fleet"}:
        for serial, *_ in roles:
            run(adb, "connect", serial)
    if command in {"fleet status", "adb status", "adb reconnect", "fix fleet"}:
        devices = run(adb, "devices", "-l").splitlines()
        peers = json.loads(run("tailscale", "status", "--json")).get("Peer") or {}
        rows = []
        for serial, *_ in roles:
            line = next((x for x in devices if x.split()[:1] == [serial]), serial + " absent")
            peer = next((p for p in peers.values() if serial.split(":")[0] in p.get("TailscaleIPs", [])), {})
            rows.append(f"{line} tailscale_online={peer.get('Online', 'unknown')}")
        return "\n".join(rows)
    rows = [f"{root} exists={root.is_dir()}"]
    installs = []
    for serial, model, module, name, package, digest in roles:
        apk = root / module / "build/outputs/apk/debug" / name
        if command == "deploy remoni":
            if model == "SM-A566B":
                rows.append(f"{serial} skipped: {package} on the Galaxy A56 is Test DPC-protected")
                continue
            if run(adb, "-s", serial, "shell", "getprop", "ro.product.model") != model:
                raise ValueError("device mismatch")
            with apk.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError("APK changed")
            installs.append((serial, apk, package, digest))
        else:
            rows.append(f"{name} bytes={apk.stat().st_size if apk.is_file() else 0}")
            try:
                info = run(adb, "-s", serial, "shell", "dumpsys", "package", package)
                fields = re.findall(r"(?m)^\s*(versionCode=\d+|versionName=\S+|lastUpdateTime=[^\r\n]+)", info)
                rows.append(f"{serial} {package}: " + (" ".join(fields) or "not installed"))
            except subprocess.SubprocessError:
                rows.append(f"{serial} unavailable")
    for serial, apk, package, digest in installs:
        rows.append(f"{serial} {apk.name}: " + run(adb, "-s", serial, "install", "-r", "--no-streaming", str(apk), timeout=3600))
        installed = run(adb, "-s", serial, "shell", "pm", "path", package).removeprefix("package:")
        if not re.fullmatch(r"/data/app/[\w=~./+-]+/base\.apk", installed):
            raise ValueError("installed APK path unavailable")
        if run(adb, "-s", serial, "shell", "sha256sum", installed, timeout=45).split()[0] != digest:
            raise ValueError("installed APK digest mismatch")
        rows.append(f"{serial} installed SHA-256 verified")
    return "\n".join(rows)



# === JARVIS_AVD_AND_CGUARD_ROUTES ===
import json as _ext_json
import os as _ext_os
import subprocess as _ext_sub
import pathlib as _ext_pathlib
from urllib.parse import urlsplit as _ext_urlsplit

_EXT_AVD_SCRIPT   = r"E:\Tools\Invoke-Pixel8Pro.ps1"
_EXT_CG_SCRIPT    = r"E:\Tools\Watch-CDriveGuard.ps1"
_EXT_CG_STATE     = _ext_pathlib.Path(r"E:\Telemetry\JarvisLogs\c_drive_guard_state.json")
_EXT_AVD_ALLOWED  = {"status", "start", "stop", "restart", "snapshot", "sideload"}

def _ext_auth_ok(headers) -> bool:
    tok = _ext_os.getenv("SHAMIMSTACK_API_TOKEN", "").strip()
    if not tok:
        return True
    try:
        return bool(authorized(headers))
    except Exception:
        return False

def _ext_send_json(handler, code: int, payload: dict) -> None:
    raw = _ext_json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)

def _ext_run_avd(action: str = "status", opts: dict | None = None) -> dict:
    opts = opts or {}
    act = (action or "status").strip().lower()
    if act not in _EXT_AVD_ALLOWED:
        return {"ok": False, "error": f"Invalid action '{act}'. Allowed: {sorted(_EXT_AVD_ALLOWED)}"}
    act_cap = act.capitalize()
    cmd = ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", _EXT_AVD_SCRIPT, "-Action", act_cap, "-Json"]
    if opts.get("cold_boot"): cmd.append("-ColdBoot")
    if opts.get("headless"): cmd.append("-Headless")
    if opts.get("sideload_konnected"): cmd.append("-AutoSideloadKonnected")
    if opts.get("snapshot_name"): cmd.extend(["-SnapshotName", str(opts["snapshot_name"])])
    if opts.get("memory_mb"): cmd.extend(["-MemoryMB", str(int(opts["memory_mb"]))])

    run_async = bool(opts.get("async", act in {"start", "restart", "sideload"}))
    if run_async:
        p = _ext_sub.Popen(cmd, stdout=_ext_sub.DEVNULL, stderr=_ext_sub.DEVNULL)
        return {"ok": True, "queued": True, "action": act_cap, "pid": p.pid}
    try:
        r = _ext_sub.run(cmd, capture_output=True, text=True, timeout=135)
        out = (r.stdout or "").strip()
        try:
            data = _ext_json.loads(out) if out else {}
        except Exception:
            data = {"raw": out}
        return {"ok": r.returncode == 0, "action": act_cap, "data": data, "stderr": (r.stderr or "").strip()}
    except Exception as ex:
        return {"ok": False, "action": act_cap, "error": str(ex)}

def _ext_run_c_guard(enforce: bool = False) -> dict:
    if not enforce and _EXT_CG_STATE.exists():
        try:
            return {"ok": True, "cached": True, "data": _ext_json.loads(_EXT_CG_STATE.read_text(encoding="utf-8"))}
        except Exception:
            pass
    cmd = ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", _EXT_CG_SCRIPT, "-Json"]
    if enforce:
        cmd.append("-Enforce")
    try:
        r = _ext_sub.run(cmd, capture_output=True, text=True, timeout=60)
        out = (r.stdout or "").strip()
        data = _ext_json.loads(out) if out else {}
        return {"ok": r.returncode == 0, "enforced": enforce, "data": data}
    except Exception as ex:
        return {"ok": False, "error": str(ex)}

if "Handler" in globals() and not getattr(Handler, "_jarvis_avd_cguard_wired", False):
    setattr(Handler, "_jarvis_avd_cguard_wired", True)
    _ext_orig_do_GET = Handler.do_GET
    _ext_orig_do_POST = Handler.do_POST

    def _ext_do_GET(self):
        p = _ext_urlsplit(self.path).path.rstrip("/")
        if p == "/avd":
            _ext_send_json(self, 200, _ext_run_avd("status", {"async": False}))
            return
        if p == "/c-guard":
            _ext_send_json(self, 200, _ext_run_c_guard(enforce=False))
            return
        return _ext_orig_do_GET(self)

    def _ext_do_POST(self):
        p = _ext_urlsplit(self.path).path.rstrip("/")
        if p in ("/avd", "/c-guard"):
            if not _ext_auth_ok(self.headers):
                _ext_send_json(self, 403, {"ok": False, "error": "control token required"})
                return
            ln = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(ln).decode("utf-8", errors="replace") if ln > 0 else "{}"
            try:
                body = _ext_json.loads(raw) if raw.strip() else {}
            except Exception:
                body = {}
            if p == "/avd":
                _ext_send_json(self, 200, _ext_run_avd(body.get("action", "status"), body))
                return
            _ext_send_json(self, 200, _ext_run_c_guard(enforce=True))
            return
        return _ext_orig_do_POST(self)

    Handler.do_GET = _ext_do_GET
    Handler.do_POST = _ext_do_POST
# === END_JARVIS_AVD_AND_CGUARD_ROUTES ===




# === JARVIS_SKILLS_AND_TAILSCALE_BRIDGE ===
import json as _sk_json
import os as _sk_os
import subprocess as _sk_sub
import threading as _sk_thr
import pathlib as _sk_path
from urllib.parse import urlsplit as _sk_urlsplit

_SK_TOOLS = {
    "c_drive_guard": {
        "tier": 0,
        "desc": "Read C:/D:/E: free space, env drift, and C: build violations",
        "cmd": ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"E:\Tools\Watch-CDriveGuard.ps1", "-Json"],
    },
    "c_drive_enforce": {
        "tier": 1,
        "desc": "Enforce Zero-C: env vars and purge safe temp/Snipping Tool bloat",
        "cmd": ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"E:\Tools\Watch-CDriveGuard.ps1", "-Enforce", "-Json"],
    },
    "avd_status": {
        "tier": 0,
        "desc": "Check Pixel_8_Pro emulator state and latest Konnected APK",
        "cmd": ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"E:\Tools\Invoke-Pixel8Pro.ps1", "-Action", "Status", "-Json"],
    },
    "avd_start_konnected": {
        "tier": 1,
        "desc": "Boot Pixel_8_Pro detached, wire adb reverse :8771, sideload & launch Konnected",
        "cmd": ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"E:\Tools\Invoke-Pixel8Pro.ps1", "-Action", "Start", "-AutoSideloadKonnected", "-Json"],
        "async": True,
    },
    "adb_fleet_devices": {
        "tier": 0,
        "desc": "List connected Tailscale/USB ADB devices (A56, S22 Ultra, Pixel_8_Pro)",
        "cmd": ["adb", "devices", "-l"],
    },
    "mcp_check": {
        "tier": 0,
        "desc": "Compile-check MCP 2.x shamimstack_mcp.py and list local skills",
        "cmd": ["pwsh", "-NoProfile", "-Command", r"$p='E:\Workspaces\ShamimStack\.venv\Scripts\python.exe'; if(!(Test-Path $p)){$p='python'}; & $p -m py_compile 'E:\Workspaces\ShamimStack\mcp\shamimstack_mcp.py'; if($LASTEXITCODE -eq 0){'MCP_2X_OK'}else{'MCP_ERR'}"],
    },
    "git_status": {
        "tier": 0,
        "desc": "Read ShamimStack and ReMoni git branch & dirty file count",
        "cmd": ["pwsh", "-NoProfile", "-Command", r"@('E:\Workspaces\ShamimStack','E:\Workspaces\ReMoni') | ForEach-Object { if(Test-Path $_){ [pscustomobject]@{repo=(Split-Path $_ -Leaf); branch=(git -C $_ branch --show-current 2>$null); dirty=@(git -C $_ status --short 2>$null).Count} } } | ConvertTo-Json -Compress"],
    },
}

def _sk_tailscale_ip() -> str:
    try:
        r = _sk_sub.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=4)
        for line in (r.stdout or "").splitlines():
            s = line.strip()
            if s.startswith("100."):
                return s
    except Exception:
        pass
    return ""

def _sk_is_loopback(handler) -> bool:
    try:
        ip = str(handler.client_address[0])
        return ip in ("127.0.0.1", "::1")
    except Exception:
        return False

def _sk_auth_remote(handler) -> bool:
    if _sk_is_loopback(handler):
        return True
    tok = _sk_os.getenv("SHAMIMSTACK_API_TOKEN", "").strip()
    if not tok:
        return False
    auth = (handler.headers.get("Authorization") or "").strip()
    x_tok = (handler.headers.get("X-Jarvis-Token") or "").strip()
    if auth == f"Bearer {tok}" or x_tok == tok:
        return True
    try:
        return bool(authorized(handler.headers))
    except Exception:
        return False

def _sk_send_json(handler, code: int, payload: dict) -> None:
    raw = _sk_json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Jarvis-Token")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)

def _sk_list_tools() -> dict:
    skills_dir = _sk_path.Path.home() / ".agents" / "skills"
    installed_skills = [p.name for p in skills_dir.iterdir() if p.is_dir()] if skills_dir.exists() else []
    mcp_path = _sk_path.Path(r"E:\Workspaces\ShamimStack\mcp\shamimstack_mcp.py")
    return {
        "ok": True,
        "tailscale_ip": _sk_tailscale_ip(),
        "mcp_server_present": mcp_path.exists(),
        "installed_skills": installed_skills,
        "tools": {k: {"tier": v["tier"], "desc": v["desc"], "async": bool(v.get("async", False))} for k, v in _SK_TOOLS.items()},
    }

def _sk_run_tool(name: str) -> dict:
    spec = _SK_TOOLS.get((name or "").strip())
    if not spec:
        return {"ok": False, "error": f"Unknown tool '{name}'. Available: {sorted(_SK_TOOLS)}"}
    if spec.get("async"):
        p = _sk_sub.Popen(spec["cmd"], stdout=_sk_sub.DEVNULL, stderr=_sk_sub.DEVNULL)
        return {"ok": True, "queued": True, "tool": name, "pid": p.pid}
    try:
        r = _sk_sub.run(spec["cmd"], capture_output=True, text=True, timeout=60)
        out = (r.stdout or "").strip()
        try:
            parsed = _sk_json.loads(out) if out and out[0] in "{[" else out
        except Exception:
            parsed = out
        return {"ok": r.returncode == 0, "tool": name, "tier": spec["tier"], "result": parsed, "stderr": (r.stderr or "").strip()}
    except Exception as ex:
        return {"ok": False, "tool": name, "error": str(ex)}

if "Handler" in globals() and not getattr(Handler, "_jarvis_skills_ts_wired", False):
    setattr(Handler, "_jarvis_skills_ts_wired", True)
    _sk_orig_GET = Handler.do_GET
    _sk_orig_POST = Handler.do_POST

    def _sk_do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Jarvis-Token")
        self.end_headers()

    def _sk_do_GET(self):
        p = _sk_urlsplit(self.path).path.rstrip("/")
        if p != "/health" and not _sk_auth_remote(self):
            _sk_send_json(self, 401, {"ok": False, "error": "Bearer token required for remote Tailscale access"})
            return
        if p == "/tools":
            _sk_send_json(self, 200, _sk_list_tools())
            return
        return _sk_orig_GET(self)

    def _sk_do_POST(self):
        p = _sk_urlsplit(self.path).path.rstrip("/")
        if not _sk_auth_remote(self):
            _sk_send_json(self, 401, {"ok": False, "error": "Bearer token required for remote Tailscale access"})
            return
        if p == "/tools/run":
            ln = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(ln).decode("utf-8", errors="replace") if ln > 0 else "{}"
            try:
                body = _sk_json.loads(raw) if raw.strip() else {}
            except Exception:
                body = {}
            _sk_send_json(self, 200, _sk_run_tool(body.get("tool", "")))
            return
        return _sk_orig_POST(self)

    setattr(Handler, "do_OPTIONS", _sk_do_OPTIONS)
    Handler.do_GET = _sk_do_GET
    Handler.do_POST = _sk_do_POST

def _sk_start_tailscale_listener():
    ts_ip = _sk_tailscale_ip()
    if not ts_ip or "ThreadingHTTPServer" not in globals() or "Handler" not in globals():
        return
    def _serve():
        try:
            srv = ThreadingHTTPServer((ts_ip, 8771), Handler)
            srv.serve_forever()
        except Exception:
            pass
    _sk_thr.Thread(target=_serve, name="jarvis-tailscale-8771", daemon=True).start()

if _sk_os.getenv("JARVIS_ENABLE_TS_BIND", "") == "1":
    _sk_start_tailscale_listener()
# === END_JARVIS_SKILLS_AND_TAILSCALE_BRIDGE ===








# === JARVIS_ASK_SYNC_REPLY_BEGIN ===
import json as _ask_json
import os as _ask_os
import threading as _ask_thr
import time as _ask_time
import urllib.request as _ask_urlreq
import uuid as _ask_uuid
from pathlib import Path as _ask_Path
from urllib.parse import parse_qs as _ask_parse_qs, urlsplit as _ask_urlsplit

_ASK_SYNC_JOBS = {}
_ASK_LOCK = _ask_thr.Lock()

_BAD_REPLIES = (
    "received ",
    "local analysis unavailable",
    "budget exhausted",
    "task exceeds budget",
    "exceeds budget",
    "no model backend answered",
    "no backend returned a real reply",
    "cannot directly check",
    "cannot access live",
    "from this environment",
    "sudo ss",
    "here's how you can do it",
)

def _ask_is_stub_reply(txt: str) -> bool:
    s = (txt or "").strip().lower()
    return (not s) or any(s.startswith(p) or p in s for p in _BAD_REPLIES)

def _ask_magnitude_auth_and_model() -> tuple[dict, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    cfg_path = _ask_Path.home() / ".magnitude" / "config.json"
    if cfg_path.is_file():
        try:
            cfg = _ask_json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            key = str(((cfg.get("network") or {}).get("apiKey")) or "").strip()
            if key:
                headers["Authorization"] = f"Bearer {key}"
        except Exception:
            pass
    model_id = ""
    try:
        req = _ask_urlreq.Request("http://127.0.0.1:10100/inference/v1/models", headers=headers, method="GET")
        with _ask_urlreq.urlopen(req, timeout=2) as resp:
            data = _ask_json.loads(resp.read().decode("utf-8", errors="replace"))
        ids = [m.get("id") for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
        if ids:
            model_id = str(ids[0])
    except Exception:
        pass
    return headers, model_id

def _ask_build_system_prompt(live_probe: str) -> str:
    return (
        "You are J.A.R.V.I.S, Shamim's live Chief-of-Staff workstation agent on ThinkPad P16s (Windows 11, PowerShell 7). "
        "The LIVE PROBE DATA below was JUST executed on the desktop host for this request. "
        "Use those exact live measurements (Tailscale peers, 100.x IPs, port OPEN/CLOSED states, latencies, sockets, CPU/RAM/top processes, drives, Docker, ADB, Git) "
        "to answer directly with a clear, structured operational report. "
        "STRICT RULES:\n"
        "1. Never claim you cannot check live connections or system state. Never output generic tutorial commands (no sudo, ss, lsof, bash, or Mac/Linux steps).\n"
        "2. Format using crisp, scannable bullet points optimized for a mobile screen (do NOT use markdown pipe tables).\n"
        "3. Always end operational/diagnostic replies with a `## Next Steps` section listing 2-4 concrete, safe, non-destructive steps tailored to the exact live anomalies found (respecting Zero-C, Zero Local Backups, 127.0.0.1 loopback services, and never touching Windows Defender, AnyDesk, Shizuku, SystemUI Tuner, or Galaxy A56 com.shamim.remotemonitor).\n\n"
        + live_probe
    )

def _ask_chat_openai_compat(base_url: str, prompt: str, headers: dict, model: str = "", max_tokens: int = 900, timeout: float = 90.0, system_prompt: str = "") -> str:
    base = base_url.rstrip("/")
    sys_msg = system_prompt or "You are JARVIS on ThinkPad P16s. Answer concisely and directly."
    payload = {
        "model": model or "default",
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "stream": False,
    }
    req = _ask_urlreq.Request(
        f"{base}/chat/completions",
        data=_ask_json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with _ask_urlreq.urlopen(req, timeout=timeout) as resp:
        data = _ask_json.loads(resp.read().decode("utf-8", errors="replace"))
    choices = data.get("choices") or []
    if choices:
        msg = choices[0].get("message") or {}
        txt = str(msg.get("content") or choices[0].get("text") or "").strip()
        if not _ask_is_stub_reply(txt):
            return sanitize_windows_grounding_reply(txt)
        raise RuntimeError(f"Refusal/budget reply from {base}: {txt[:120]}")
    raise RuntimeError(f"Empty response from {base}")

def _ask_resolve_reply(prompt: str) -> str:
    errors = []
    live_probe = ""
    try:
        import jarvis_live_probes
        live_probe = jarvis_live_probes.collect_live_probe_report(prompt)
    except Exception as exc:
        errors.append(f"live_probe: {exc}")
    sys_prompt = _ask_build_system_prompt(live_probe) if live_probe else ""

    # 1. Primary local GPU engine: Magnitude (:10100) only if reachable
    mag_hdr, mag_model = _ask_magnitude_auth_and_model()
    if mag_model:
        try:
            return _ask_chat_openai_compat(
                "http://127.0.0.1:10100/inference/v1",
                prompt,
                headers=mag_hdr,
                model=mag_model,
                max_tokens=1400,
                timeout=90.0,
                system_prompt=sys_prompt,
            )
        except Exception as exc:
            errors.append(f"magnitude_10100: {exc}")

    # 2. FreeLLMAPI (:3001) gateway
    free_key = (_ask_os.getenv("FREELLMAPI_API_KEY") or _ask_os.getenv("FREELLMAPI_KEY") or "").strip()
    free_hdr = {"Content-Type": "application/json", "Accept": "application/json"}
    if free_key:
        free_hdr["Authorization"] = f"Bearer {free_key}"
    try:
        return _ask_chat_openai_compat(
            "http://127.0.0.1:3001/v1",
            prompt,
            headers=free_hdr,
            model="auto",
            max_tokens=1400,
            timeout=60.0,
            system_prompt=sys_prompt,
        )
    except Exception as exc:
        errors.append(f"freellmapi_3001: {exc}")

    # 3. Direct live probe fallback so JARVIS never goes silent or gives textbook instructions
    if live_probe:
        return live_probe

    # 4. Existing engine/router callables only if non-stub
    for name in ("ask_jarvis_gold", "ask_jarvis_hybrid_router"):
        fn = globals().get(name)
        if callable(fn):
            try:
                res = fn(prompt)
                txt = str(res.get("reply") if isinstance(res, dict) else (res or "")).strip()
                if not _ask_is_stub_reply(txt):
                    return txt
            except Exception as exc:
                errors.append(f"{name}: {exc}")

    return "[JARVIS] All backends rejected or timed out: " + " | ".join(errors)

def _ask_run_job(job_id: str, prompt: str):
    try:
        reply = _ask_resolve_reply(prompt)
        status, err = "done", ""
    except Exception as exc:
        reply, status, err = "", "error", str(exc)
    with _ASK_LOCK:
        _ASK_SYNC_JOBS[job_id] = {"job_id": job_id, "status": status, "reply": reply, "error": err, "updated_at": _ask_time.time()}

def ask_jarvis_sync(prompt: str) -> dict:
    p = (prompt or "").strip()
    if not p:
        return {"ok": False, "status": "error", "reply": "", "error": "Empty prompt"}
    job_id = _ask_uuid.uuid4().hex[:12]
    with _ASK_LOCK:
        _ASK_SYNC_JOBS[job_id] = {"job_id": job_id, "status": "running", "reply": "", "error": "", "updated_at": _ask_time.time()}
    reply = _ask_resolve_reply(p)
    proposed_plan = None
    try:
        import jarvis_live_probes
        proposed_plan = jarvis_live_probes.build_safe_action_plan(p)
    except Exception:
        proposed_plan = None
    with _ASK_LOCK:
        _ASK_SYNC_JOBS[job_id] = {"job_id": job_id, "status": "done", "reply": reply, "error": "", "updated_at": _ask_time.time()}
    out = {"ok": True, "job_id": job_id, "status": "done", "reply": reply}
    if proposed_plan:
        out["proposed_plan"] = proposed_plan
    return out

if "Handler" in globals() and not getattr(Handler, "_jarvis_ask_sync_wired", False):
    setattr(Handler, "_jarvis_ask_sync_wired", True)
    _ask_orig_GET = Handler.do_GET
    _ask_orig_POST = Handler.do_POST

    def _ask_send(handler, code: int, payload: dict):
        raw = _ask_json.dumps(payload, ensure_ascii=False).encode("utf-8")
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(raw)))
        handler.end_headers()
        handler.wfile.write(raw)

    def _ask_do_GET(self):
        parsed = _ask_urlsplit(self.path)
        clean_path = parsed.path.rstrip("/")
        if clean_path == "/live-probes":
            if not self._trusted_local() and not authorized(self.headers):
                _ask_send(self, 403, {"ok": False, "error": "authorization required"})
                return
            try:
                import jarvis_live_probes
                _ask_send(self, 200, jarvis_live_probes.collect_structured_probes())
            except Exception as exc:
                _ask_send(self, 500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return
        if clean_path == "/ask/status":
            if not self._trusted_local() and not authorized(self.headers):
                _ask_send(self, 403, {"ok": False, "error": "authorization required"})
                return
            jid = (_ask_parse_qs(parsed.query).get("job_id") or [""])[0]
            with _ASK_LOCK:
                job = _ASK_SYNC_JOBS.get(jid)
            if not job:
                _ask_send(self, 404, {"ok": False, "error": "Unknown job_id"})
                return
            _ask_send(self, 200, {"ok": True, **job})
            return
        return _ask_orig_GET(self)

    def _ask_do_POST(self):
        parsed = _ask_urlsplit(self.path)
        clean_path = parsed.path.rstrip("/")
        if clean_path == "/execute-safe-plan":
            if not self._trusted_local() and not authorized(self.headers):
                _ask_send(self, 403, {"ok": False, "error": "authorization required"})
                return
            try:
                ln = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                _ask_send(self, 400, {"ok": False, "error": "invalid Content-Length"})
                return
            # Reject anything malformed before running a step: no fallback to default steps.
            if ln <= 0:
                _ask_send(self, 400, {"ok": False, "error": "JSON body with a 'steps' list is required"})
                return
            if ln > 65536:
                _ask_send(self, 413, {"ok": False, "error": "payload too large"})
                return
            raw = self.rfile.read(ln).decode("utf-8", errors="replace")
            try:
                body = _ask_json.loads(raw)
            except ValueError:
                _ask_send(self, 400, {"ok": False, "error": "invalid JSON"})
                return
            import jarvis_live_probes
            steps = body.get("steps") if isinstance(body, dict) else None
            if (not isinstance(steps, list) or not steps or len(steps) > 20
                    or not all(isinstance(s, str) for s in steps)):
                _ask_send(self, 400, {"ok": False, "error": "'steps' must be a non-empty list of step ids"})
                return
            unknown = sorted(set(steps) - jarvis_live_probes.SAFE_PLAN_STEPS)
            if unknown:
                _ask_send(self, 400, {"ok": False, "error": "unknown step id(s): " + ", ".join(unknown),
                                      "allowed_steps": sorted(jarvis_live_probes.SAFE_PLAN_STEPS)})
                return
            try:
                res = jarvis_live_probes.execute_safe_plan(steps)
                try:
                    append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": res.get("reply", "")})
                except Exception:
                    pass
                _ask_send(self, 200, res)
            except Exception as exc:
                _ask_send(self, 500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return
        # /ask-sync falls through to the engine handler (engine.ask_ai with model/mode and
        # OpenCode command dispatch); only plain /ask gets the live-probe sync reply here.
        if clean_path == "/ask":
            if not self._trusted_local() and not authorized(self.headers):
                _ask_send(self, 403, {"ok": False, "error": "authorization required"})
                return
            try:
                ln = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                _ask_send(self, 400, {"ok": False, "error": "invalid Content-Length"})
                return
            if ln < 0 or ln > 524288:
                _ask_send(self, 413, {"ok": False, "error": "payload too large"})
                return
            raw = self.rfile.read(ln).decode("utf-8", errors="replace") if ln > 0 else "{}"
            try:
                body = _ask_json.loads(raw) if raw.strip() else {}
            except ValueError:
                _ask_send(self, 400, {"ok": False, "error": "invalid JSON"})
                return
            prompt = body.get("prompt") if isinstance(body, dict) else None
            if not isinstance(prompt, str) or not prompt.strip():
                _ask_send(self, 400, {"ok": False, "error": "prompt is required"})
                return
            if len(prompt.strip()) > 24000:
                _ask_send(self, 413, {"ok": False, "error": "prompt exceeds 24000 characters"})
                return
            res = ask_jarvis_sync(prompt.strip())
            try:
                append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "USER", "text": prompt.strip()})
                append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "JARVIS", "text": res.get("reply", "")})
            except Exception:
                pass
            _ask_send(self, 200, res)
            return
        return _ask_orig_POST(self)

    Handler.do_GET = _ask_do_GET
    Handler.do_POST = _ask_do_POST
# === JARVIS_ASK_SYNC_REPLY_END ===


if __name__ == "__main__":
    class HudServer(ThreadingHTTPServer):
        allow_reuse_address = False
        def server_bind(self):
            import socket
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()
    HUD_SERVER = HudServer((HOST, PORT), Handler)
    migrate_native_state([TOOLS_DIR / "fleet-ips.json", *(
        HOME / "ShamimStack" / name for name in
        ("telemetry.db", "ml_persistent_state.json", "heal_audit.jsonl", "jarvis_chat_history.jsonl",
         "gate4-hud-crash.log", "agent-launch.log"))])
    engine = TelemetryEngine()
    threading.Thread(target=loop_poller, daemon=True).start()

    # Start backup status poller (every 60s)
    def _backup_poller():
        while engine.running:
            try:
                engine._poll_backup_status()
            except Exception:
                pass
            time.sleep(60)
    threading.Thread(target=_backup_poller, name="backup-status-poller", daemon=True).start()

    import session_continuity
    session_continuity.install(engine, DIAGNOSTICS.error, lambda text: append_jsonl(CHAT_LOG, {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "RESUME", "text": text}))
    threading.Thread(target=session_continuity.heartbeat, name="auto-resume-heartbeat", daemon=True,
                     args=(engine, load_adb_fleet, find_adb, tcp_open, FREE_HOST,
                           DIAGNOSTICS.error, engine._log_heal)).start()
    HUD_SERVER.serve_forever()



