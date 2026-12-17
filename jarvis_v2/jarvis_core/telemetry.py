from __future__ import annotations
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any
import psutil

from . import config

def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

def run_cmd(cmd: list[str], cwd: Path | None = None, timeout: int = 12) -> dict[str, Any]:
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
            "stdout": (proc.stdout or "").strip()[:3000],
            "stderr": (proc.stderr or "").strip()[:1500],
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

    active = {name: port_open(p) for name, p in config.ACTIVE_PORTS.items()}
    retired = {name: port_open(p) for name, p in config.RETIRED_PORTS.items()}
    violations = [k for k, is_up in retired.items() if is_up]

    adb_bin = shutil.which("adb")
    adb_out = run_cmd([adb_bin, "devices"])["stdout"] if adb_bin else "adb not found"

    return {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cpu_pct": psutil.cpu_percent(interval=0.15),
        "ram_total_gb": round(vm.total / (1024**3), 1),
        "ram_available_gb": round(vm.available / (1024**3), 1),
        "ram_used_pct": vm.percent,
        "disks": disks,
        "active_ports": active,
        "gate_3001": active.get("freellmapi", False),
        "retired_ports_all_closed": len(violations) == 0,
        "retired_port_violations": violations,
        "adb_devices": adb_out,
    }

def reconnect_adb_fleet() -> dict[str, Any]:
    adb_bin = shutil.which("adb")
    if not adb_bin:
        return {"ok": False, "error": "adb not found on PATH"}
    results = {}
    for label, addr in config.ADB_FLEET.items():
        results[label] = run_cmd([adb_bin, "connect", addr], timeout=10)["stdout"]
    devices = run_cmd([adb_bin, "devices"], timeout=8)["stdout"]
    return {"ok": True, "connect_results": results, "devices": devices}
