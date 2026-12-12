import json
import os
import hmac
import math
import tempfile
from local_delegate import ROOT, provider_config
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
REMONI_DIR = Path(os.environ.get("SHAMIMSTACK_REMONI_DIR", str(HOME / "AndroidStudioProjects" / "ReMoni")))
DB_PATH = BASE_DIR / "telemetry.db"
ML_STATE_PATH = BASE_DIR / "ml_persistent_state.json"
AUDIT_LOG = BASE_DIR / "heal_audit.jsonl"
CHAT_LOG = BASE_DIR / "jarvis_chat_history.jsonl"
HOST = os.getenv("HOST") or "127.0.0.1"
PORT = int(os.environ.get("PORT", "8771"))
_providers = provider_config({})
OLLAMA_URL = _providers["ollama11434Url"].removesuffix("/api/chat")
LLAMA_HOST = urlsplit(_providers["uncensored1339Url"]).hostname
FREE_HOST = urlsplit(_providers["freeLlm3001Url"]).hostname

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
        try:
            bat = psutil.sensors_battery()
        except (OSError, AttributeError, NotImplementedError):
            bat = None
        power_str = f"{bat.percent:.0f}% {'AC' if bat.power_plugged else 'BAT'}" if bat else "UNKNOWN"

        ollama_up, ollama_model, ollama_gpu = self._check_ollama()
        gate_3001 = tcp_open(FREE_HOST, 3001, 0.35)
        port_1339 = tcp_open(LLAMA_HOST, 1339, 0.35)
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

        if self.auto_heal_enabled and os.name == "nt":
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
                "gate_3001": gate_3001, "port_1339": port_1339,
                "fleet": fleet_state, "ml_health": ml_health, "ml_status": ml_status,
                "ml_samples": len(self.window), "auto_heal": self.auto_heal_enabled,
                "pending_approval": self.pending_approval,
            }

    def sync_wires(self) -> str:
        o_up, _, _ = self._check_ollama()
        parts = [
            f"Ollama(:11434)={'UP' if o_up else 'DOWN'}",
            f"FreeLLM(:3001)={'UP' if tcp_open(FREE_HOST, 3001, 0.4) else 'DOWN'}",
            f":1339={'ACTIVE' if tcp_open(LLAMA_HOST, 1339, 0.35) else 'FREE'}",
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
        reply = ensure_non_empty_jarvis_reply(ask_jarvis(prompt, system_prompt=sys_ctx))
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
        # Browser origins and forwarded peers must authenticate, even on Docker Desktop.
        local = (self.client_address[0] == "127.0.0.1" and not self.headers.get("Origin")
                 and self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost"))
        token = os.getenv("SHAMIMSTACK_API_TOKEN", "")
        if not local and not (token and hmac.compare_digest(
                self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode())):
            return self._send(403, {"ok": False, "error": "authorization required"})
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            return self._send(400, {"ok": False})
        if n < 0 or n > 524288:
            return self._send(413, {"ok": False})
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}
        except Exception:
            body = {}
        if self.path == "/sync-wires":
            self._send(200, {"ok": True, "summary": engine.sync_wires()})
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
            except Exception:
                return self._send(503, {"ok": False, "error": "delegation state unavailable"})
            return self._send(status, result)
        elif self.path == "/ask":
            prompt = body.get("prompt") if isinstance(body, dict) else None
            if not isinstance(prompt, str) or not prompt.strip():
                return self._send(400, {"ok": False})
            if len(prompt.strip()) > 24000:
                return self._send(413, ask_jarvis_gold(prompt))
            self._send(200, {"ok": True, "reply": engine.ask_ai(prompt)})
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


# === SHAMIMSTACK_BLANK_REPLY_FALLBACK_GUARD ===
def ensure_non_empty_jarvis_reply(reply_text, endpoint="127.0.0.1:1339"):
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
    entry = st.get(name) or {"fails": 0}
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
    ports = cfg.get("ports") or [8771, 3001, 11434, 1339]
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

def _jg_post_json(url, payload, headers=None, timeout=25):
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

def ask_jarvis_gold(prompt, system_prompt="You are JARVIS, Shamim's gold-standard engineering assistant for ShamimStack and ReMoni. Be accurate, concise, and grounded in real tool/telemetry outputs; never fabricate logs, files, or states."):
    t0 = _jg_time.time()
    cfg = provider_config(_jg_load_cfg())
    cooldown = int(cfg.get("circuitCooldownSec", 45) or 45)
    p_str = "" if prompt is None else str(prompt).strip()
    if not p_str:
        return {"ok": False, "backend": "input_guard", "reply": "[JARVIS Guard] Empty prompt received."}

    mode = _jg_classify_prompt(p_str)
    limit = max(64, min(600, int(cfg.get("replyTokenLimit", 384))))
    external = cfg.get("allowExternalFallback") is True and mode == "hybrid_standard"
    meta = {"input_chars": len(p_str), "reply_limit": limit, "external_allowed": external}
    if len(p_str) > 24000:
        _jg_audit_event(dict(meta, ts=int(t0), ok=False, backend="budget_guard"))
        return {"ok": False, "backend": "budget_guard", "reply": "Split this request into parts under 24,000 characters."}
    grounding_ctx = ""
    if mode == "telemetry_grounded":
        snap = _jg_live_telemetry_snapshot(cfg)
        grounding_ctx = "\n[LIVE_TELEMETRY]\n" + _jg_json.dumps(snap)

    eff_sys = system_prompt + grounding_ctx
    messages = [
        {"role": "system", "content": eff_sys},
        {"role": "user", "content": p_str},
    ]
    errors = []

    def try_1339():
        if _jg_is_open("local_1339"):
            errors.append("local_1339:circuit_open")
            return None
        try:
            d = _jg_post_json(
                cfg.get("uncensored1339Url", "http://127.0.0.1:1339/v1/chat/completions"),
                {"model": cfg.get("uncensored1339Model", "default"), "messages": messages, "max_tokens": limit, "temperature": 0.25},
                timeout=30,
            )
            txt = _jg_extract_text(d)
            if txt:
                _jg_reset_circuit("local_1339")
                return ("local_1339_uncensored", txt)
            _jg_trip_circuit("local_1339", cooldown, "empty_reply")
            errors.append("local_1339:empty_reply")
        except Exception as exc:
            _jg_trip_circuit("local_1339", cooldown, type(exc).__name__)
            errors.append(f"local_1339:{type(exc).__name__}")
        return None

    def try_gemini_api():
        api_key = (_jg_os.environ.get("GEMINI_API_KEY") or "").strip()
        if not api_key:
            return None
        if _jg_is_open("gemini_api"):
            errors.append("gemini_api:circuit_open")
            return None
        ep = cfg.get("geminiApiUrl", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        for m_id in (cfg.get("geminiApiModels") or ["gemini-2.5-flash", "gemini-2.5-pro"]):
            try:
                d = _jg_post_json(
                    ep,
                    {"model": m_id, "messages": messages, "max_tokens": limit, "temperature": 0.25},
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=20,
                )
                txt = _jg_extract_text(d)
                if txt:
                    _jg_reset_circuit("gemini_api")
                    return (f"gemini_api:{m_id}", txt)
                errors.append(f"gemini_api({m_id}):empty_reply")
            except Exception as exc:
                errors.append(f"gemini_api({m_id}):{type(exc).__name__}")
        _jg_trip_circuit("gemini_api", cooldown, "; ".join(errors[-2:]))
        return None

    def try_3001():
        if _jg_is_open("freellmapi_3001"):
            errors.append("freellmapi_3001:circuit_open")
            return None
        try:
            fkey = _jg_os.environ.get("FREELLMAPI_KEY", "").strip()
            if not fkey:
                errors.append("freellmapi_3001:missing_key")
                return None
            d = _jg_post_json(
                cfg.get("freeLlm3001Url", "http://127.0.0.1:3001/v1/chat/completions"),
                {"model": cfg.get("freeLlm3001Model", "default"), "messages": messages, "max_tokens": limit, "temperature": 0.25},
                headers={"Authorization": f"Bearer {fkey}"},
                timeout=25,
            )
            txt = _jg_extract_text(d)
            if txt:
                _jg_reset_circuit("freellmapi_3001")
                return ("freellmapi_3001", txt)
            _jg_trip_circuit("freellmapi_3001", cooldown, "empty_reply")
            errors.append("freellmapi_3001:empty_reply")
        except Exception as exc:
            _jg_trip_circuit("freellmapi_3001", cooldown, type(exc).__name__)
            errors.append(f"freellmapi_3001:{type(exc).__name__}")
        return None

    def try_11434():
        if _jg_is_open("ollama_11434"):
            errors.append("ollama_11434:circuit_open")
            return None
        try:
            d = _jg_post_json(
                cfg.get("ollama11434Url", "http://127.0.0.1:11434/api/chat"),
                {"model": cfg.get("ollama11434Model", "qwen3.5:4b"), "messages": messages, "stream": False, "options": {"num_predict": limit}},
                timeout=55,
            )
            txt = _jg_extract_text(d)
            if txt:
                _jg_reset_circuit("ollama_11434")
                return ("ollama_11434", txt)
            _jg_trip_circuit("ollama_11434", cooldown, "empty_reply")
            errors.append("ollama_11434:empty_reply")
        except Exception as exc:
            _jg_trip_circuit("ollama_11434", cooldown, type(exc).__name__)
            errors.append(f"ollama_11434:{type(exc).__name__}")
        return None

    candidates = [try_1339, try_11434]
    if external:
        candidates.extend([try_3001, try_gemini_api])

    chosen = None
    meta["attempts"] = []
    for fn in candidates:
        meta["attempts"].append(fn.__name__)
        res = fn()
        if res is not None:
            chosen = res
            break

    elapsed_ms = int((_jg_time.time() - t0) * 1000)
    if chosen is not None:
        backend_name, reply_text = chosen
        _jg_audit_event({**meta, "ts": int(_jg_time.time()), "ok": True, "mode": mode, "backend": backend_name, "output_chars": len(reply_text), "ms": elapsed_ms})
        return {"ok": True, "backend": backend_name, "mode": mode, "latency_ms": elapsed_ms, "reply": reply_text}

    err_summary = "; ".join(errors[-4:]) if errors else "all tiers unavailable"
    fallback_msg = f"[JARVIS Gold Fallback] No tier returned content ({err_summary})."
    _jg_audit_event({**meta, "ts": int(_jg_time.time()), "ok": False, "mode": mode, "backend": "fallback_guard", "ms": elapsed_ms, "err": err_summary})
    return {"ok": False, "backend": "fallback_guard", "mode": mode, "latency_ms": elapsed_ms, "reply": fallback_msg}

def ask_jarvis_hybrid_router(prompt, system_prompt="You are JARVIS, Shamim's gold-standard engineering assistant for ShamimStack and ReMoni. Be accurate, concise, and grounded in real tool/telemetry outputs; never fabricate logs, files, or states."):
    return ask_jarvis_gold(prompt, system_prompt=system_prompt)

def ask_jarvis(prompt, *args, **kwargs):
    sys_p = kwargs.get("system_prompt") or "You are JARVIS, Shamim's gold-standard engineering assistant for ShamimStack and ReMoni. Be accurate, concise, and grounded in real tool/telemetry outputs; never fabricate logs, files, or states."
    return str(ask_jarvis_gold(prompt, system_prompt=sys_p).get("reply") or "")
# === SHAMIMSTACK_GOLD_JARVIS_END ===

# === NEON_CARBON_ORCHESTRATOR_HOOK_BEGIN ===
import os as _nc_os

_NC_FALLBACK_PROMPT = (
    "You are JARVIS running the Unified Neon-Carbon Orchestrator (V1.0) on ShamimStack. "
    "Be deterministic, grounded in live telemetry, concise, and deliver complete runnable outputs without placeholders."
)

def _nc_load_orchestrator_prompt():
    p = _nc_os.path.join(_nc_os.path.expanduser("~"), ".shamimstack", "NEON_CARBON_ORCHESTRATOR.md")
    if _nc_os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                txt = fh.read().strip()
                if txt:
                    return txt
        except Exception:
            pass
    return _NC_FALLBACK_PROMPT

def _nc_bind_orchestrator():
    base_fn = globals().get("ask_jarvis_gold") or globals().get("ask_jarvis_hybrid_router")
    if not callable(base_fn) or getattr(base_fn, "_nc_bound", False):
        return

    def _nc_ask_jarvis(prompt, system_prompt=None):
        base_prompt = _nc_load_orchestrator_prompt()
        if isinstance(system_prompt, str) and system_prompt.strip():
            if "Neon-Carbon" in system_prompt:
                eff_prompt = system_prompt.strip()
            else:
                eff_prompt = base_prompt + "\n\n[CALLER_CONTEXT]\n" + system_prompt.strip()
        else:
            eff_prompt = base_prompt
        return base_fn(prompt, system_prompt=eff_prompt)

    _nc_ask_jarvis._nc_bound = True
    globals()["ask_jarvis_gold"] = _nc_ask_jarvis
    globals()["ask_jarvis_hybrid_router"] = _nc_ask_jarvis

    def _nc_ask_jarvis_text(prompt, *args, **kwargs):
        sp = kwargs.get("system_prompt")
        res = _nc_ask_jarvis(prompt, system_prompt=sp)
        if isinstance(res, dict):
            return str(res.get("reply") or "")
        return str(res or "")

    globals()["ask_jarvis"] = _nc_ask_jarvis_text

_nc_bind_orchestrator()
# === NEON_CARBON_ORCHESTRATOR_HOOK_END ===

if __name__ == "__main__":
    class HudServer(ThreadingHTTPServer):
        allow_reuse_address = False
        def server_bind(self):
            import socket
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()
    server = HudServer((HOST, PORT), Handler)
    threading.Thread(target=loop_poller, daemon=True).start()
    server.serve_forever()
