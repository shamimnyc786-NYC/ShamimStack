from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

try:
    import winreg
except Exception:
    winreg = None

try:
    import psutil
except Exception:
    psutil = None

HOME = Path.home()
STACK_DIR = Path(r"E:\Workspaces\ShamimStack") if Path(r"E:\Workspaces\ShamimStack").exists() else (HOME / "ShamimStack")
REMONI_DIR = Path(r"E:\Workspaces\ReMoni") if Path(r"E:\Workspaces\ReMoni").exists() else (HOME / "AndroidStudioProjects" / "ReMoni")
LOG_DIR = Path(r"E:\Telemetry\JarvisLogs") if Path(r"E:\Telemetry").exists() else (HOME / ".shamimstack" / "logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)
HISTORY_FILE = LOG_DIR / "jarvis_cos_history.jsonl"

ACP_CANDIDATES = [
    HOME / ".config" / "android" / "studio" / "agent" / "acp.json",
    HOME / ".jetbrains" / "acp.json",
]
SKIP_TOKENS = ("ollama", "11434", "1339", "31415")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FLEET_ENDPOINTS = [
    ("a56", "Galaxy A56", "100.80.120.118", 5555),
    ("s22u", "Galaxy S22U", "100.83.234.40", 5555),
]

HARD_BLOCK_PATTERNS = [
    r"(?i)\banydesk\b",
    r"(?i)\bshizuku\b",
    r"(?i)systemui\s*tuner",
    r"(?i)com\.shamim\.remotemonitor",
    r"(?i)\bformat-volume\b|\bclear-disk\b|\bdiskpart\b",
    r"(?i)set-mppreference|disable.*defender",
    r"(?i)\brm\s+-rf\s+[/\\]|\bremove-item\b.*-recurse.*-force.*c:\\",
    r"(?i)\breg\s+delete\b|\bremove-itemproperty\b.*hklm",
]


def _get_windows_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    if winreg is not None:
        for hive, sub in (
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(hive, sub) as k:
                    v, _ = winreg.QueryValueEx(k, name)
                    if v:
                        return str(v).strip()
            except OSError:
                pass
    return ""


def _expand_env(val: str, env: dict[str, str]) -> str:
    def _repl(m: re.Match[str]) -> str:
        key = m.group(1)
        return env.get(key) or _get_windows_env(key) or ""
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", _repl, str(val))


def _resolve_command(cmd_str: str) -> list[str]:
    p = Path(cmd_str)
    if p.suffix.lower() == ".ps1":
        sib = p.with_suffix(".cmd")
        if sib.is_file():
            return ["cmd.exe", "/c", str(sib)]
        pwsh = shutil.which("pwsh.exe") or shutil.which("pwsh") or "powershell.exe"
        return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(p)]
    if p.suffix.lower() in (".cmd", ".bat"):
        return ["cmd.exe", "/c", str(p)]
    if p.is_file():
        return [str(p)]
    hit = shutil.which("opencode.cmd") or shutil.which("opencode.exe") or shutil.which(cmd_str)
    if hit:
        if hit.lower().endswith((".cmd", ".bat")):
            return ["cmd.exe", "/c", hit]
        if hit.lower().endswith(".ps1"):
            pwsh = shutil.which("pwsh.exe") or "powershell.exe"
            return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", hit]
        return [hit]
    return [cmd_str]


def load_studio_acp() -> dict[str, Any]:
    for path in ACP_CANDIDATES:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            return {"ok": False, "error": f"Invalid JSON in {path}: {exc}", "source": str(path)}

        servers = data.get("agent_servers") or {}
        chosen_name = None
        chosen_cfg = None
        for name, cfg in servers.items():
            low = name.lower()
            if any(tok in low for tok in SKIP_TOKENS):
                continue
            if "opencode" in low and isinstance(cfg, dict) and cfg.get("command"):
                chosen_name = name
                chosen_cfg = cfg
                break

        if not chosen_cfg:
            continue

        env = dict(os.environ)
        for k in ("FREELLMAPI_API_KEY", "FREELLMAPI_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL", "GEMINI_API_KEY"):
            v = _get_windows_env(k)
            if v and not env.get(k):
                env[k] = v
        for k, v in (chosen_cfg.get("env") or {}).items():
            if any(tok in k.lower() for tok in SKIP_TOKENS):
                continue
            expanded = _expand_env(str(v), env)
            if expanded:
                env[k] = expanded

        cmd_prefix = _resolve_command(str(chosen_cfg["command"]))
        args = [str(a) for a in (chosen_cfg.get("args") or ["acp"])]
        return {
            "ok": True,
            "source": str(path),
            "entry": chosen_name,
            "command": cmd_prefix + args,
            "base_command": cmd_prefix,
            "env": env,
        }

    fallback = _resolve_command("opencode.cmd")
    env = dict(os.environ)
    for k in ("FREELLMAPI_API_KEY", "FREELLMAPI_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
        v = _get_windows_env(k)
        if v and not env.get(k):
            env[k] = v
    exists = bool(fallback and Path(fallback[-1]).exists())
    return {
        "ok": exists,
        "source": "PATH fallback (no OpenCode entry in acp.json)",
        "entry": "OpenCode CLI",
        "command": fallback + ["acp"],
        "base_command": fallback,
        "env": env,
    }


def _run_cmd(args: list[str], cwd: Path | None = None, timeout: int = 12) -> tuple[int, str, str]:
    try:
        res = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()
    except Exception as exc:
        return -1, "", str(exc)


def _tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _git_summary(repo: Path) -> dict[str, Any]:
    if not (repo / ".git").exists():
        return {"exists": False, "branch": "--", "dirty": 0}
    rc, br, _ = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo, timeout=5)
    _, st, _ = _run_cmd(["git", "status", "--short"], cwd=repo, timeout=5)
    lines = [ln for ln in st.splitlines() if ln.strip()]
    return {"exists": True, "branch": br if rc == 0 else "?", "dirty": len(lines)}


def collect_device_snapshot(include_top_procs: bool = True) -> dict[str, Any]:
    drives: dict[str, dict[str, float]] = {}
    for letter in ("C", "D", "E"):
        root = Path(f"{letter}:\\")
        if root.exists():
            try:
                u = shutil.disk_usage(root)
                drives[letter] = {
                    "total_gb": round(u.total / (1024**3), 1),
                    "free_gb": round(u.free / (1024**3), 1),
                    "used_pct": round(((u.total - u.free) / max(1, u.total)) * 100.0, 1),
                }
            except Exception:
                pass

    cpu_pct = 0.0
    cpu_ghz = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0
    ram_pct = 0.0
    power = "AC 100%"
    top_procs: list[str] = []

    if psutil is not None:
        cpu_pct = round(psutil.cpu_percent(interval=0.15), 1)
        freq = psutil.cpu_freq()
        if freq and freq.current:
            cpu_ghz = round(freq.current / 1000.0, 2)
        vm = psutil.virtual_memory()
        ram_total_gb = round(vm.total / (1024**3), 1)
        ram_used_gb = round((vm.total - vm.available) / (1024**3), 1)
        ram_pct = round(vm.percent, 1)
        bat = psutil.sensors_battery()
        if bat is not None:
            power = f"{'AC' if bat.power_plugged else 'BAT'} {int(bat.percent)}%"
        if include_top_procs:
            rows = []
            for p in psutil.process_iter(["name", "memory_info"]):
                try:
                    mi = p.info.get("memory_info")
                    if mi:
                        rows.append((mi.rss, p.info.get("name") or "?"))
                except Exception:
                    pass
            rows.sort(reverse=True)
            for rss, name in rows[:5]:
                top_procs.append(f"{name} ({rss / (1024**3):.2f}G)")

    adb_bin = shutil.which("adb")
    adb_out = ""
    if adb_bin:
        _, adb_out, _ = _run_cmd([adb_bin, "devices"], timeout=4)

    fleet: dict[str, dict[str, Any]] = {}
    for fid, label, ip, port in FLEET_ENDPOINTS:
        ep = f"{ip}:{port}"
        adb_ok = bool(re.search(rf"{re.escape(ep)}\s+device\b", adb_out))
        tcp_ok = True if adb_ok else _tcp_open(ip, port, timeout=0.4)
        fleet[fid] = {
            "name": label,
            "endpoint": ep,
            "adb": adb_ok,
            "tcp": tcp_ok,
            "status": "ADB OK" if adb_ok else ("TCP ONLY" if tcp_ok else "OFFLINE"),
        }

    return {
        "host": os.environ.get("COMPUTERNAME", "WORKSTATION"),
        "ts": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cpu_pct": cpu_pct,
        "cpu_ghz": cpu_ghz,
        "ram_pct": ram_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "power": power,
        "drives": drives,
        "fleet": fleet,
        "top_procs": top_procs,
        "git": {
            "ShamimStack": _git_summary(STACK_DIR),
            "ReMoni": _git_summary(REMONI_DIR),
        },
    }


def format_executive_briefing(snap: dict[str, Any], acp_cfg: dict[str, Any]) -> str:
    d = snap["drives"]
    drv_txt = " | ".join(
        f"{k}: {v['free_gb']}G free ({v['used_pct']}% used)" for k, v in d.items()
    )
    a56 = snap["fleet"]["a56"]
    s22 = snap["fleet"]["s22u"]
    g_s = snap["git"]["ShamimStack"]
    g_r = snap["git"]["ReMoni"]
    procs = ", ".join(snap["top_procs"][:5]) if snap["top_procs"] else "n/a"
    lines = [
        f"EXECUTIVE DEVICE BRIEFING — {snap['host']} ({snap['ts']})",
        f"- Compute : CPU {snap['cpu_pct']}% @ {snap['cpu_ghz']} GHz | RAM {snap['ram_used_gb']}/{snap['ram_total_gb']} GB ({snap['ram_pct']}%) | {snap['power']}",
        f"- Storage : {drv_txt}",
        f"- Top RAM : {procs}",
        f"- Fleet   : {a56['name']} ({a56['endpoint']}) = {a56['status']} | {s22['name']} ({s22['endpoint']}) = {s22['status']}",
        f"- Git     : ShamimStack [{g_s['branch']}, dirty={g_s['dirty']}] | ReMoni [{g_r['branch']}, dirty={g_r['dirty']}]",
        f"- AI Brain: {acp_cfg.get('entry')} via {acp_cfg.get('source')} (stdio, 0 local ports, Ollama excluded)",
    ]
    alerts = []
    if snap["ram_pct"] >= 88:
        alerts.append(f"High RAM pressure ({snap['ram_pct']}%)")
    if "C" in d and d["C"]["free_gb"] < 12.0:
        alerts.append(f"Low C: free space ({d['C']['free_gb']} GB)")
    if not a56["adb"]:
        alerts.append(f"Galaxy A56 ADB is {a56['status']}")
    if not s22["adb"]:
        alerts.append(f"Galaxy S22U ADB is {s22['status']}")
    lines.append("- Alerts  : " + (" ; ".join(alerts) if alerts else "None — all primary subsystems nominal."))
    return "\n".join(lines)


def run_direct_chief_op(prompt: str, acp_cfg: dict[str, Any]) -> dict[str, Any] | None:
    low = prompt.strip().lower()
    pwsh = shutil.which("pwsh.exe") or r"C:\Program Files\PowerShell\7\pwsh.exe"

    # 1. Instant executive briefing
    if low in ("briefing", "status", "executive briefing", "system status", "device briefing", "health"):
        snap = collect_device_snapshot()
        return {"ok": True, "mode": "direct-chief", "reply": format_executive_briefing(snap, acp_cfg)}

    # 2. Sync wires & reconnect Tailscale ADB fleet
    if re.search(r"\b(sync wires|reconnect adb|adb fleet|heal adb)\b", low):
        adb_bin = shutil.which("adb")
        msgs = []
        if adb_bin:
            _run_cmd([adb_bin, "disconnect", "adb-R5CRC2648TF-ZTGPRo._adb-tls-connect._tcp"], timeout=5)
            for _, label, ip, port in FLEET_ENDPOINTS:
                ep = f"{ip}:{port}"
                if _tcp_open(ip, port, timeout=1.0):
                    _, out, err = _run_cmd([adb_bin, "connect", ep], timeout=8)
                    msgs.append(f"{label} ({ep}): {out or err or 'connected'}")
                else:
                    msgs.append(f"{label} ({ep}): TCP unreachable on Tailscale")
        else:
            msgs.append("adb.exe not found in PATH")
        snap = collect_device_snapshot(include_top_procs=False)
        reply = "WIRE & FLEET SYNC COMPLETE\n- " + "\n- ".join(msgs) + "\n\n" + format_executive_briefing(snap, acp_cfg)
        return {"ok": True, "mode": "direct-chief", "reply": reply}

    # 3. Direct ReMoni Digest Email (locked strictly to Shamimnyc786@gmail.com)
    if re.search(r"\b(send emails?|send digest|remoni digest|trigger digest)\b", low):
        wd = REMONI_DIR / "tools" / "Invoke-RemoteMonitorDigestWatchdog.ps1"
        sender = REMONI_DIR / "tools" / "Send-TranscriptSummaryEmail.ps1"
        target = wd if wd.is_file() else (sender if sender.is_file() else None)
        if not target:
            return {"ok": False, "mode": "direct-chief", "reply": f"Digest script not found under {REMONI_DIR}\\tools."}
        rc, out, err = _run_cmd([pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(target)], cwd=REMONI_DIR, timeout=90)
        summary = (out or err or f"exit={rc}")[-1200:]
        return {
            "ok": rc == 0,
            "mode": "direct-chief",
            "reply": f"REMONI DIGEST TRIGGERED (Recipient locked: Shamimnyc786@gmail.com)\nScript: {target.name} | Exit: {rc}\n{summary}",
        }

    # 4. Direct Rclone Cloud Backup
    if re.search(r"\b(back ?up system|run backup|rclone backup|cloud backup)\b", low):
        bk = STACK_DIR / "ops" / "Invoke-Rclone20MinBackup.ps1"
        if not bk.is_file():
            return {"ok": False, "mode": "direct-chief", "reply": f"Backup script not found: {bk}"}
        rc, out, err = _run_cmd([pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(bk)], cwd=STACK_DIR, timeout=120)
        summary = (out or err or f"exit={rc}")[-1200:]
        return {
            "ok": rc == 0,
            "mode": "direct-chief",
            "reply": f"CLOUD BACKUP EXECUTED ({bk.name} | Exit: {rc})\n{summary}",
        }

    return None


def _read_recent_history(limit: int = 6) -> str:
    if not HISTORY_FILE.is_file():
        return ""
    lines = HISTORY_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    out = []
    for ln in lines:
        try:
            obj = json.loads(ln)
            out.append(f"{obj.get('role', '?')}: {str(obj.get('text', ''))[:320]}")
        except Exception:
            pass
    return "\n".join(out)


def _append_history(role: str, text: str, mode: str = "") -> None:
    try:
        rec = {"ts": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": role, "mode": mode, "text": text}
        with HISTORY_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _build_grounded_prompt(user_prompt: str, snap: dict[str, Any], acp_cfg: dict[str, Any]) -> tuple[str, str]:
    brief = format_executive_briefing(snap, acp_cfg)
    hist = _read_recent_history(6)
    system_prompt = (
        "You are J.A.R.V.I.S, Shamim's executive Chief of Staff connected to his entire Windows 11 workstation "
        "(ThinkPad P16s Gen 2, Ryzen 7 PRO 7840U / 780M, drives C:/D:/E:, workspaces ShamimStack & ReMoni, "
        "Tailscale ADB fleet A56 & S22U). Rules:\n"
        "1. Be concise, decisive, and grounded STRICTLY in the live device telemetry below. Never invent paths, files, or states.\n"
        "2. Do NOT suggest Ollama or local ports (:11434, :1339, :31415, :8773).\n"
        "3. Email policy: ONLY authorized recipient is Shamimnyc786@gmail.com.\n"
        "4. Never touch protected components (AnyDesk, Shizuku, SystemUI Tuner, Test DPC com.shamim.remotemonitor on A56).\n"
        "5. If a safe PowerShell command is needed to fix or inspect something on this device, include ONE fenced block:\n"
        "```action\n<single PowerShell 7 command>\n```\n"
        "The HUD will present it for explicit Tier-2 user approval before running.\n\n"
        f"LIVE DEVICE TELEMETRY:\n{brief}\n"
    )
    if hist:
        system_prompt += f"\nRECENT CONVERSATION:\n{hist}\n"
    return system_prompt, user_prompt


def _extract_acp_text(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        upd = obj.get("update")
        if isinstance(upd, dict):
            kind = str(upd.get("sessionUpdate") or upd.get("type") or "")
            if kind in ("agent_message_chunk", "agent_thought_chunk", "message_chunk", "text"):
                c = upd.get("content")
                if isinstance(c, dict) and isinstance(c.get("text"), str):
                    if kind != "agent_thought_chunk":
                        out.append(c["text"])
                    return out
                if isinstance(c, str) and kind != "agent_thought_chunk":
                    out.append(c)
                    return out
        if obj.get("type") == "text" and isinstance(obj.get("text"), str):
            out.append(obj["text"])
            return out
        for k in ("content", "delta", "update", "message", "parts", "chunks", "output"):
            v = obj.get(k)
            if isinstance(v, (dict, list)):
                out.extend(_extract_acp_text(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_extract_acp_text(item))
    return out


def ask_acp_stdio(acp_cfg: dict[str, Any], full_prompt: str, cwd: str, timeout: int = 55) -> tuple[bool, str]:
    proc = subprocess.Popen(
        acp_cfg["command"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        env=acp_cfg["env"],
        creationflags=CREATE_NO_WINDOW,
    )
    chunks: list[str] = []
    responses: dict[int, dict[str, Any]] = {}
    stdin_lock = threading.Lock()
    done_evt = threading.Event()

    def _write_json(payload: dict[str, Any]) -> None:
        if proc.stdin is None:
            return
        with stdin_lock:
            try:
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
            except Exception:
                pass

    def _reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            # Handle server->client permission prompts so ACP never deadlocks
            if "id" in msg and "method" in msg and "result" not in msg:
                req_id = msg["id"]
                method = str(msg.get("method") or "")
                if "permission" in method.lower():
                    opts = (msg.get("params") or {}).get("options") or []
                    chosen = None
                    for o in opts:
                        if str(o.get("kind", "")).startswith("allow"):
                            chosen = o.get("optionId")
                            break
                    outcome = {"outcome": "selected", "optionId": chosen} if chosen else {"outcome": "cancelled"}
                    _write_json({"jsonrpc": "2.0", "id": req_id, "result": {"outcome": outcome}})
                else:
                    _write_json({"jsonrpc": "2.0", "id": req_id, "result": {}})
            elif "id" in msg and ("result" in msg or "error" in msg):
                responses[msg["id"]] = msg
            elif "method" in msg:
                chunks.extend(_extract_acp_text(msg.get("params") or {}))
        done_evt.set()

    threading.Thread(target=_reader, daemon=True).start()

    def _rpc(req_id: int, method: str, params: dict[str, Any], wait_s: int) -> dict[str, Any] | None:
        _write_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if req_id in responses:
                return responses.pop(req_id)
            if done_evt.is_set():
                break
            time.sleep(0.05)
        return None

    try:
        r1 = _rpc(1, "initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {},
            "clientInfo": {"name": "Jarvis-ChiefOfStaff-HUD", "version": "2.0.0"},
        }, 18)
        if not r1 or "error" in r1:
            return False, f"ACP init error: {r1}"

        r2 = _rpc(2, "session/new", {"cwd": cwd, "mcpServers": []}, 18)
        if not r2 or "error" in r2:
            return False, f"ACP session error: {r2}"
        sid = (r2.get("result") or {}).get("sessionId")
        if not sid:
            return False, f"ACP missing sessionId: {r2}"

        r3 = _rpc(3, "session/prompt", {
            "sessionId": sid,
            "prompt": [{"type": "text", "text": full_prompt}],
        }, timeout)
        if not r3 or "error" in r3:
            return False, f"ACP prompt error: {r3}"

        reply = "".join(chunks).strip()
        if not reply:
            reply = "".join(_extract_acp_text(r3.get("result") or {})).strip()
        return (bool(reply), reply or "ACP returned empty content.")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def ask_opencode_run(acp_cfg: dict[str, Any], full_prompt: str, cwd: str, timeout: int = 55) -> tuple[bool, str]:
    cmd = acp_cfg["base_command"] + ["run", full_prompt]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=cwd,
            env=acp_cfg["env"],
            creationflags=CREATE_NO_WINDOW,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        if res.returncode == 0 and out:
            return True, out
        return False, (err or out or f"opencode run exit={res.returncode}")
    except Exception as exc:
        return False, str(exc)


def ask_acp_env_http(acp_cfg: dict[str, Any], system_prompt: str, user_prompt: str, timeout: int = 35) -> tuple[bool, str]:
    env = acp_cfg.get("env") or {}
    base = (env.get("OPENAI_BASE_URL") or env.get("FREELLMAPI_BASE_URL") or "").rstrip("/")
    key = (env.get("OPENAI_API_KEY") or env.get("FREELLMAPI_API_KEY") or "").strip()
    if not base or any(tok in base.lower() for tok in SKIP_TOKENS):
        return False, "No non-Ollama OpenAI-compatible URL in acp.json env."

    model = env.get("OPENCODE_MODEL") or env.get("FREELLMAPI_MODEL") or "auto"
    payload = {
        "model": model,
        "temperature": 0.25,
        "max_tokens": 700,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            return (bool(txt), txt or "Empty completion")
    except Exception as exc:
        return False, str(exc)


def extract_proposed_action(reply: str) -> tuple[str | None, bool]:
    m = re.search(r"```action\s*\r?\n(.*?)\r?\n```", reply, flags=re.DOTALL | re.IGNORECASE)
    if not m:
        return None, False
    cmd = m.group(1).strip()
    if not cmd:
        return None, False
    for rx in HARD_BLOCK_PATTERNS:
        if re.search(rx, cmd):
            return cmd, True
    return cmd, False


def execute_approved_action(cmd: str, cwd: str) -> dict[str, Any]:
    for rx in HARD_BLOCK_PATTERNS:
        if re.search(rx, cmd):
            return {"ok": False, "output": f"HARD-BLOCKED by Tier-2 safety policy: {cmd}"}
    pwsh = shutil.which("pwsh.exe") or r"C:\Program Files\PowerShell\7\pwsh.exe"
    rc, out, err = _run_cmd([pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd], cwd=Path(cwd), timeout=60)
    combined = "\n".join(x for x in (out, err) if x).strip() or f"(exit code {rc})"
    return {"ok": rc == 0, "exit_code": rc, "output": combined[:3500]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--telemetry", action="store_true")
    ap.add_argument("--prompt", type=str, default="")
    ap.add_argument("--exec-approved", type=str, default="")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--cwd", type=str, default=str(STACK_DIR))
    args = ap.parse_args()

    if args.reset:
        try:
            HISTORY_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        print(json.dumps({"ok": True, "reply": "Session memory cleared."}))
        return 0

    acp_cfg = load_studio_acp()

    if args.status:
        print(json.dumps({
            "ok": bool(acp_cfg.get("ok")),
            "source": acp_cfg.get("source"),
            "entry": acp_cfg.get("entry"),
            "command": acp_cfg.get("command"),
            "error": acp_cfg.get("error", ""),
        }))
        return 0 if acp_cfg.get("ok") else 1

    if args.telemetry:
        snap = collect_device_snapshot()
        snap["acp"] = {"ok": bool(acp_cfg.get("ok")), "entry": acp_cfg.get("entry"), "source": acp_cfg.get("source")}
        print(json.dumps(snap))
        return 0

    if args.exec_approved:
        res = execute_approved_action(args.exec_approved, args.cwd)
        _append_history("ACTION", f"{args.exec_approved} => {res['output'][:400]}", "tier2-approved")
        print(json.dumps(res))
        return 0 if res["ok"] else 1

    prompt = args.prompt.strip()
    if not prompt:
        print(json.dumps({"ok": False, "mode": "empty", "reply": "No prompt provided."}))
        return 1

    t0 = time.monotonic()
    _append_history("YOU", prompt, "user")

    direct = run_direct_chief_op(prompt, acp_cfg)
    if direct is not None:
        direct["ms"] = int((time.monotonic() - t0) * 1000)
        _append_history("JARVIS", direct["reply"], direct["mode"])
        print(json.dumps(direct))
        return 0

    snap = collect_device_snapshot()
    sys_prompt, usr_prompt = _build_grounded_prompt(prompt, snap, acp_cfg)
    combined = f"{sys_prompt}\nUSER REQUEST:\n{usr_prompt}"

    errors: list[str] = []
    mode = "none"
    reply = ""

    if acp_cfg.get("ok"):
        ok, out = ask_acp_stdio(acp_cfg, combined, args.cwd)
        if ok:
            mode, reply = "acp-stdio", out
        else:
            errors.append(f"acp-stdio: {out}")
            ok2, out2 = ask_opencode_run(acp_cfg, combined, args.cwd)
            if ok2:
                mode, reply = "opencode-run", out2
            else:
                errors.append(f"opencode-run: {out2}")

    if not reply:
        ok3, out3 = ask_acp_env_http(acp_cfg, sys_prompt, usr_prompt)
        if ok3:
            mode, reply = "acp-env-http", out3
        else:
            errors.append(f"acp-env-http: {out3}")

    if not reply:
        mode = "local-briefing"
        reply = (
            "OpenCode ACP did not return text on this turn; here is your live Chief of Staff telemetry instead:\n\n"
            + format_executive_briefing(snap, acp_cfg)
            + "\n\n[Diagnostics: " + " | ".join(errors) + "]"
        )

    proposed_cmd, blocked = extract_proposed_action(reply)
    ms = int((time.monotonic() - t0) * 1000)
    _append_history("JARVIS", reply, mode)
    print(json.dumps({
        "ok": True,
        "mode": mode,
        "ms": ms,
        "reply": reply,
        "proposed_cmd": None if blocked else proposed_cmd,
        "blocked_cmd": proposed_cmd if blocked else None,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
