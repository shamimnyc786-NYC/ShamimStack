import json
import os
import pickle
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
BASE_DIR = Path(os.environ.get("SHAMIMSTACK_DATA_DIR", str(HOME / "ShamimStack")))
TOOLS_DIR = HOME / "Tools"
REMONI_DIR = HOME / "AndroidStudioProjects" / "ReMoni"
DB_PATH = BASE_DIR / "telemetry.db"
ML_STATE_PATH = BASE_DIR / "ml_persistent_state.pkl"
AUDIT_LOG = BASE_DIR / "heal_audit.jsonl"
CHAT_LOG = BASE_DIR / "jarvis_chat_history.jsonl"
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8771"))
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
FREELLMAPI_URL = os.environ.get("FREELLMAPI_URL", "http://127.0.0.1:1339").rstrip("/")
DEFAULT_OLLAMA_MODEL = "qwen35-9b-32k"
PROTECTED_TIER2 = ("anydesk", "shizuku", "systemui")
CREATE_NO_WINDOW = 0x08000000


def load_adb_fleet() -> list[dict]:
    defaults = [
        {"id": "a56", "name": "Galaxy A56", "ip": "100.80.120.118", "port": 5555},
        {"id": "s22u", "name": "Galaxy S22U", "ip": "100.83.234.40", "port": 5555},
    ]
    fp = TOOLS_DIR / "fleet-ips.json"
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


class TelemetryEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        self.auto_heal_enabled = True
        self.window = deque(maxlen=240)
        self.ewma_cpu = None
        self.model = None
        self.ml_status = "CALIBRATING"
        self.ml_health = 100
        self.pending_approval = None
        self.heal_attempts: dict[str, deque] = {}
        self.last_io = psutil.disk_io_counters()
        self.last_io_ts = time.time()
        self.snapshot: dict = {}
        self._init_db()
        self._load_ml_state()

    def _init_db(self):
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS telemetry (
                    ts REAL PRIMARY KEY, cpu REAL, ram REAL, gpu_est REAL,
                    io_mbs REAL, workers INTEGER, ml_health INTEGER, ml_status TEXT
                )"""
            )

    def _load_ml_state(self):
        if ML_STATE_PATH.exists():
            try:
                with ML_STATE_PATH.open("rb") as f:
                    st = pickle.load(f)
                self.window = deque(st.get("window", []), maxlen=240)
                self.model = st.get("model")
                self.ewma_cpu = st.get("ewma_cpu")
                if self.model is not None and len(self.window) >= 30:
                    self.ml_status = "NOMINAL"
            except Exception:
                pass

    def _save_ml_state(self):
        try:
            with ML_STATE_PATH.open("wb") as f:
                pickle.dump({"window": list(self.window), "model": self.model, "ewma_cpu": self.ewma_cpu}, f)
        except Exception:
            pass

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
            for addrs in psutil.net_if_addrs().values():
                for a in addrs:
                    if getattr(a, "family", None) == socket.AF_INET and str(a.address).startswith("169.254."):
                        return True
        except Exception:
            pass
        return False

    def _wsl_mem_gb(self) -> float:
        total = 0
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                if (p.info["name"] or "").lower() in ("vmmemwsl", "vmmem"):
                    total += p.info["memory_info"].rss
            except Exception:
                pass
        return round(total / (1024 ** 3), 2)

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

        wsl_gb = self._wsl_mem_gb()
        bat = psutil.sensors_battery()
        power_str = f"{bat.percent:.0f}% {'AC' if bat.power_plugged else 'BAT'}" if bat else "AC"

        ollama_up, ollama_model, ollama_gpu = self._check_ollama()
        gate_3001 = tcp_open("127.0.0.1", 3001, 0.35)
        port_31415 = tcp_open("127.0.0.1", 31415, 0.25)
        port_1339 = tcp_open("127.0.0.1", 1339, 0.35)
        apipa = self._check_apipa()

        fleet_state = {}
        for dev in load_adb_fleet():
            fleet_state[dev["id"]] = {
                "name": dev["name"],
                "target": f"{dev['ip']}:{dev['port']}",
                "up": tcp_open(dev["ip"], dev["port"], 0.4),
            }

        gpu_est = round(min(100.0, (cpu * 0.45) + (28.0 if (ollama_model != "IDLE" and ollama_up) or port_1339 else 4.0)), 1)
        vec = [cpu, ram, gpu_est, io_mbs, float(workers)]
        self.window.append(vec)
        ml_health = 100
        ml_status = "CALIBRATING"
        if HAS_SKLEARN and len(self.window) >= 30:
            arr = np.array(self.window, dtype=float)
            if self.model is None or len(self.window) % 20 == 0:
                self.model = IsolationForest(n_estimators=60, contamination=0.06, random_state=42)
                self.model.fit(arr)
                self._save_ml_state()
            score = float(self.model.decision_function([vec])[0])
            ml_health = int(max(10, min(100, round(85 + score * 120))))
            ml_status = "ANOMALY" if score < -0.05 else "NOMINAL"
        elif len(self.window) >= 15:
            ml_status = "NOMINAL"

        if self.auto_heal_enabled:
            if apipa and self._circuit_ok("wifi_apipa"):
                subprocess.Popen(["ipconfig", "/renew"], creationflags=CREATE_NO_WINDOW)
                self._log_heal(0, "wifi_apipa", "ipconfig /renew", "triggered")
            if not ollama_up and self.pending_approval is None:
                self.pending_approval = {
                    "id": "restart_ollama",
                    "title": "TIER 1 APPROVAL: Ollama Offline",
                    "desc": "Ollama (:11434) is offline. Approve safe Vulkan daemon start?",
                }
            elif wsl_gb > 9.5 and self.pending_approval is None:
                self.pending_approval = {
                    "id": "wsl_reclaim",
                    "title": "TIER 1 APPROVAL: High WSL Memory",
                    "desc": f"vmmemWSL is using {wsl_gb} GB unified RAM. Approve safe page-cache reclaim?",
                }

        try:
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?,?,?,?,?)",
                    (now, cpu, ram, gpu_est, io_mbs, workers, ml_health, ml_status),
                )
        except Exception:
            pass

        with self.lock:
            self.ml_health = ml_health
            self.ml_status = ml_status
            self.snapshot = {
                "ts": datetime.now().strftime("%H:%M:%S"),
                "cpu": cpu, "ewma_cpu": self.ewma_cpu, "gpu": gpu_est,
                "ram": ram, "ram_used_gb": round(vm.used / (1024 ** 3), 1), "ram_total_gb": round(vm.total / (1024 ** 3), 1),
                "io_mbs": io_mbs, "workers": workers, "wsl_gb": wsl_gb, "power": power_str,
                "wifi": "APIPA!" if apipa else "OK",
                "ollama_up": ollama_up, "ollama_model": ollama_model, "ollama_gpu": ollama_gpu,
                "gate_3001": gate_3001, "port_31415": port_31415, "port_1339": port_1339,
                "fleet": fleet_state, "ml_health": ml_health, "ml_status": ml_status,
                "ml_samples": len(self.window), "auto_heal": self.auto_heal_enabled,
                "pending_approval": self.pending_approval,
            }

    def sync_wires(self) -> str:
        o_up, _, _ = self._check_ollama()
        parts = [
            f"Ollama(:11434)={'UP' if o_up else 'DOWN'}",
            f"FreeLLM(:3001)={'UP' if tcp_open('127.0.0.1', 3001, 0.4) else 'DOWN'}",
            f":31415={'OPEN!' if tcp_open('127.0.0.1', 31415, 0.25) else 'CLOSED'}",
            f":1339={'ACTIVE' if tcp_open('127.0.0.1', 1339, 0.35) else 'FREE'}",
        ]
        adb_bin = find_adb()
        adb_notes = []
        for dev in load_adb_fleet():
            tgt = f"{dev['ip']}:{dev['port']}"
            if tcp_open(dev["ip"], dev["port"], 0.55):
                if adb_bin:
                    try:
                        out = subprocess.check_output(
                            [adb_bin, "connect", tgt], stderr=subprocess.STDOUT, timeout=4, creationflags=CREATE_NO_WINDOW
                        ).decode("utf-8", errors="ignore").strip()
                        adb_notes.append(f"{dev['name']}: {out}")
                    except Exception as e:
                        adb_notes.append(f"{dev['name']}: adb err ({e})")
                else:
                    adb_notes.append(f"{dev['name']}: tcp=UP")
            else:
                adb_notes.append(f"{dev['name']}: tcp=DOWN")

        summary = " | ".join(parts) + " | ADB -> " + "; ".join(adb_notes) + f" | ReMoni: {'PRESENT' if REMONI_DIR.exists() else 'NOT_FOUND'}"
        append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "SYNC", "text": summary})
        return summary

    def approve_action(self) -> str:
        act = self.pending_approval
        self.pending_approval = None
        if not act:
            return "No pending approval."
        if act["id"] == "restart_ollama":
            ob = shutil.which("ollama")
            if ob:
                subprocess.Popen([ob, "serve"], creationflags=CREATE_NO_WINDOW)
                self._log_heal(1, "ollama_down", "ollama serve", "approved")
                return "Started Ollama Vulkan daemon."
            return "ollama.exe not found."
        if act["id"] == "wsl_reclaim":
            subprocess.Popen(["wsl", "-e", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"], creationflags=CREATE_NO_WINDOW)
            self._log_heal(1, "wsl_mem", "drop_caches", "approved")
            return "Triggered WSL2 page-cache reclaim."
        return "Unknown action."

    def ask_ai(self, prompt: str) -> str:
        prompt = prompt.strip()
        if not prompt:
            return ""
        append_jsonl(CHAT_LOG, {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": "USER", "text": prompt})
        s = self.snapshot
        sys_ctx = (
            f"You are Jarvis, Shamim's local workstation agent on ThinkPad P16s (Ryzen 7840U/780M). "
            f"Live telemetry: CPU {s.get('cpu')}%, RAM {s.get('ram')}%, ML {s.get('ml_status')} ({s.get('ml_health')}), "
            f"Ollama {s.get('ollama_model')}, Port1339={'UP' if s.get('port_1339') else 'OFF'}. Be concise and direct."
        )
        reply = ""
        api_parts = urlsplit(FREELLMAPI_URL)
        api_port = api_parts.port or (443 if api_parts.scheme == "https" else 80)
        if tcp_open(api_parts.hostname or "127.0.0.1", api_port, 0.35):
            payload = json.dumps({"messages": [{"role": "system", "content": sys_ctx}, {"role": "user", "content": prompt}], "temperature": 0.6, "max_tokens": 512}).encode("utf-8")
            req = urllib.request.Request(f"{FREELLMAPI_URL}/v1/chat/completions", data=payload, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=90) as r:
                    reply = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
            except Exception as e:
                reply = f"[1339 Error] {e}"
        else:
            model_name = DEFAULT_OLLAMA_MODEL
            try:
                with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=2) as r:
                    tags = [m["name"] for m in (json.loads(r.read().decode("utf-8")).get("models") or [])]
                if model_name not in tags and tags:
                    hits = [t for t in tags if "qwen" in t.lower() or "heretic" in t.lower()]
                    model_name = hits[0] if hits else tags[0]
            except Exception:
                pass
            payload = json.dumps({"model": model_name, "messages": [{"role": "system", "content": sys_ctx}, {"role": "user", "content": prompt}], "stream": False}).encode("utf-8")
            req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=payload, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    reply = (json.loads(r.read().decode("utf-8")).get("message") or {}).get("content", "").strip()
            except Exception as e:
                reply = f"[Ollama Error] {e}"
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


engine = TelemetryEngine()


def loop_poller():
    psutil.cpu_percent(interval=None)
    while engine.running:
        try:
            engine.poll_once()
        except Exception:
            pass
        time.sleep(2.0)


class Handler(BaseHTTPRequestHandler):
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
        if self.path == "/health":
            self._send(200, {"ok": True, "ml_status": engine.ml_status, "ml_samples": len(engine.window), "ml_health": engine.ml_health})
        elif self.path == "/telemetry":
            with engine.lock:
                self._send(200, engine.snapshot or {"ok": True})
        elif self.path == "/history":
            self._send(200, {"items": engine.get_history(30)})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0") or 0)
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}
        except Exception:
            body = {}
        if self.path == "/sync-wires":
            self._send(200, {"ok": True, "summary": engine.sync_wires()})
        elif self.path == "/ask":
            self._send(200, {"ok": True, "reply": engine.ask_ai(str(body.get("prompt", "")))})
        elif self.path == "/approve":
            self._send(200, {"ok": True, "result": engine.approve_action()})
        elif self.path == "/dismiss":
            engine.pending_approval = None
            self._send(200, {"ok": True})
        elif self.path == "/toggle-heal":
            engine.auto_heal_enabled = not engine.auto_heal_enabled
            self._send(200, {"ok": True, "auto_heal": engine.auto_heal_enabled})
        else:
            self._send(404, {"error": "not found"})


if __name__ == "__main__":
    threading.Thread(target=loop_poller, daemon=True).start()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()