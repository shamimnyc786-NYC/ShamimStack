from __future__ import annotations
import json
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any
import psutil

from . import config

def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

def _run_cmd(cmd: list[str], cwd: Path | None = None, timeout: int = 15) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd and cwd.exists() else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return {
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "").strip()[:4000],
            "stderr": (proc.stderr or "").strip()[:2000],
        }
    except Exception as exc:
        return {"returncode": -1, "stdout": "", "stderr": str(exc)}

def get_system_briefing() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disks = {}
    for drive in ("C:\\", "D:\\", "E:\\"):
        if Path(drive).exists():
            u = psutil.disk_usage(drive)
            disks[drive] = {"free_gb": round(u.free / (1024**3), 1), "used_pct": u.percent}

    active = {name: _port_open(port) for name, port in config.ACTIVE_PORTS.items()}
    retired = {name: _port_open(port) for name, port in config.RETIRED_PORTS.items()}
    retired_violations = [k for k, is_open in retired.items() if is_open]

    adb_bin = shutil.which("adb")
    adb_out = _run_cmd([adb_bin, "devices"])["stdout"] if adb_bin else "adb not found"

    return {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cpu_pct": psutil.cpu_percent(interval=0.2),
        "ram_total_gb": round(vm.total / (1024**3), 1),
        "ram_available_gb": round(vm.available / (1024**3), 1),
        "ram_used_pct": vm.percent,
        "disks": disks,
        "active_ports": active,
        "retired_ports_all_closed": len(retired_violations) == 0,
        "retired_port_violations": retired_violations,
        "adb_devices": adb_out,
    }

def inspect_workspace(repo: str = "ShamimStack") -> dict[str, Any]:
    root = config.REMONI_DIR if repo.lower() == "remoni" else config.STACK_DIR
    if not root.exists():
        return {"ok": False, "error": f"Workspace not found: {root}"}
    status = _run_cmd(["git", "-C", str(root), "status", "--short"])
    log = _run_cmd(["git", "-C", str(root), "log", "-n", "5", "--oneline"])
    return {
        "ok": True,
        "repo": str(root),
        "git_status": status["stdout"] or "(clean)",
        "recent_commits": log["stdout"],
    }

def read_workspace_file(repo: str, relative_path: str, max_lines: int = 120) -> dict[str, Any]:
    root = (config.REMONI_DIR if repo.lower() == "remoni" else config.STACK_DIR).resolve()
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return {"ok": False, "error": "Path escapes workspace root."}
    if not target.is_file():
        return {"ok": False, "error": f"File not found: {target}"}
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    return {
        "ok": True,
        "path": str(target),
        "total_lines": len(lines),
        "content": "\n".join(lines[:max_lines]),
    }

def reconnect_adb_fleet() -> dict[str, Any]:
    adb_bin = shutil.which("adb")
    if not adb_bin:
        return {"ok": False, "error": "adb not found on PATH"}
    results = {}
    for label, addr in config.ADB_FLEET.items():
        results[label] = _run_cmd([adb_bin, "connect", addr], timeout=10)["stdout"]
    devices = _run_cmd([adb_bin, "devices"], timeout=8)["stdout"]
    return {"ok": True, "connect_results": results, "devices": devices}

def load_approvals() -> dict[str, Any]:
    if not config.APPROVALS_FILE.exists():
        return {}
    try:
        return json.loads(config.APPROVALS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}

def save_approvals(data: dict[str, Any]) -> None:
    config.APPROVALS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

def queue_shell_command(command: str, reason: str) -> dict[str, Any]:
    approvals = load_approvals()
    ticket_id = uuid.uuid4().hex[:8]
    approvals[ticket_id] = {
        "id": ticket_id,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "command": command,
        "reason": reason,
        "status": "pending",
    }
    save_approvals(approvals)
    return {
        "ok": True,
        "queued": True,
        "ticket_id": ticket_id,
        "message": f"Queued Tier 2 command for explicit approval (id={ticket_id}).",
    }

def execute_approved_ticket(ticket_id: str) -> dict[str, Any]:
    approvals = load_approvals()
    ticket = approvals.get(ticket_id)
    if not ticket:
        return {"ok": False, "error": f"Ticket {ticket_id} not found"}
    if ticket["status"] != "pending":
        return {"ok": False, "error": f"Ticket {ticket_id} already {ticket['status']}"}
    pwsh_bin = shutil.which("pwsh") or "pwsh"
    res = _run_cmd([pwsh_bin, "-NoProfile", "-Command", ticket["command"]], cwd=config.STACK_DIR, timeout=60)
    ticket["status"] = "executed" if res["returncode"] == 0 else "failed"
    ticket["result"] = res
    save_approvals(approvals)
    return {"ok": res["returncode"] == 0, "ticket": ticket}

OPENAI_TOOLS = [
    {
        "type": "function",
        "name": "get_system_briefing",
        "description": "Get live workstation telemetry: CPU, RAM headroom, C/D/E disk space, active ports (:8771/:3001/:8772), retired port compliance, and ADB fleet.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "type": "function",
        "name": "inspect_workspace",
        "description": "Inspect git status and recent commits for ShamimStack or ReMoni.",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "enum": ["ShamimStack", "ReMoni"]}
            },
            "required": ["repo"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "read_workspace_file",
        "description": "Read a file inside ShamimStack or ReMoni (read-only).",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "enum": ["ShamimStack", "ReMoni"]},
                "relative_path": {"type": "string"},
                "max_lines": {"type": "integer", "default": 120},
            },
            "required": ["repo", "relative_path"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "reconnect_adb_fleet",
        "description": "Reconnect Tailscale ADB fleet (Galaxy A56 and Galaxy S22 Ultra on :5555).",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "type": "function",
        "name": "queue_shell_command",
        "description": "Queue a PowerShell command for explicit user approval (Tier 2). Use whenever a task requires modifying files, restarting services, or running builds.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["command", "reason"],
            "additionalProperties": False,
        },
    },
]

TOOL_DISPATCH = {
    "get_system_briefing": get_system_briefing,
    "inspect_workspace": inspect_workspace,
    "read_workspace_file": read_workspace_file,
    "reconnect_adb_fleet": reconnect_adb_fleet,
    "queue_shell_command": queue_shell_command,
}
