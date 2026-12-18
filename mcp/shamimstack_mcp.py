from __future__ import annotations

import asyncio
import inspect
import os
import socket
import subprocess
from pathlib import Path
from typing import Any

import httpx

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

mcp = MCPServer("ShamimStack-Local-Bridge")

HOME = Path.home()
REMONI_DIR = HOME / "AndroidStudioProjects" / "ReMoni"
HERETIC_DIR = HOME / "HereticLab"
STACK_DIR = HOME / "ShamimStack"
TOOLS_DIR = HOME / "Tools"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
FREELLMAPI_BASE_URL = os.environ.get(
    "FREELLMAPI_BASE_URL", "http://127.0.0.1:3001/v1"
).rstrip("/")


def _run_cmd(
    args: list[str], cwd: Path | None = None, timeout: int = 15
) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "exit_code": proc.returncode,
            "stdout": proc.stdout.strip()[:4000],
            "stderr": proc.stderr.strip()[:2000],
        }
    except FileNotFoundError:
        return {
            "exit_code": 127,
            "stdout": "",
            "stderr": f"Command not found: {args[0]}",
        }
    except Exception as exc:
        return {"exit_code": -1, "stdout": "", "stderr": str(exc)}


def _tcp_open(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


@mcp.tool()
def remoni_status() -> dict[str, Any]:
    """Inspect ReMoni repository structure, git state, and redacted local.properties."""
    exists = REMONI_DIR.exists()
    local_props = REMONI_DIR / "local.properties"
    redacted_props: list[str] = []
    if local_props.exists():
        for line in local_props.read_text(
            encoding="utf-8", errors="ignore"
        ).splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            key = stripped.split("=", 1)[0].strip()
            if any(
                token in key.lower()
                for token in ("key", "token", "secret", "password", "auth")
            ):
                redacted_props.append(f"{key}=<REDACTED>")
            else:
                redacted_props.append(stripped)

    top_entries = sorted([p.name for p in REMONI_DIR.iterdir()])[:40] if exists else []
    git_branch = (
        _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=REMONI_DIR)
        if exists
        else {}
    )
    return {
        "path": str(REMONI_DIR),
        "exists": exists,
        "git_branch": git_branch.get("stdout", ""),
        "top_entries": top_entries,
        "local_properties_safe": redacted_props,
        "freellmapi_base_url": FREELLMAPI_BASE_URL,
    }


@mcp.tool()
def heretic_lab_status() -> dict[str, Any]:
    """Inspect HereticLab virtual environment, model/GGUF artifacts, and latest benchmark."""
    venv_py = HERETIC_DIR / ".venv" / "Scripts" / "python.exe"
    models = (
        [p.name for p in (HERETIC_DIR / "models").iterdir()]
        if (HERETIC_DIR / "models").exists()
        else []
    )
    ggufs = (
        [p.name for p in (HERETIC_DIR / "gguf").iterdir()]
        if (HERETIC_DIR / "gguf").exists()
        else []
    )
    runs = (
        sorted((HERETIC_DIR / "runs").glob("*.json"))
        if (HERETIC_DIR / "runs").exists()
        else []
    )
    latest_run = runs[-1].name if runs else None
    py_ver = (
        _run_cmd([str(venv_py), "--version"])
        if venv_py.exists()
        else {"exit_code": 1, "stdout": "missing"}
    )
    return {
        "lab_dir": str(HERETIC_DIR),
        "venv_python_exists": venv_py.exists(),
        "venv_python_version": py_ver.get("stdout", ""),
        "models": models[:30],
        "gguf_files": ggufs[:30],
        "latest_benchmark_run": latest_run,
    }


@mcp.tool()
def ollama_models() -> dict[str, Any]:
    """Check local Ollama (:11434) installed tags and active GPU/VRAM runtime status."""
    with httpx.Client(timeout=5.0) as client:
        tags = client.get(f"{OLLAMA_URL}/api/tags").json()
        ps = client.get(f"{OLLAMA_URL}/api/ps").json()
    return {
        "ollama_url": OLLAMA_URL,
        "installed_models": [m.get("name") for m in (tags.get("models") or [])],
        "running_models": ps.get("models") or [],
    }


@mcp.tool()
def freellmapi_health() -> dict[str, Any]:
    """Verify FreeLLMAPI (:3001) container/port status and confirm legacy port 31415 stays closed."""
    docker_ps = _run_cmd(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            "name=shamim-freellmapi",
            "--format",
            "{{.Names}} | {{.Status}} | {{.Ports}}",
        ]
    )
    return {
        "base_url": FREELLMAPI_BASE_URL,
        "port_3001_open": _tcp_open("127.0.0.1", 3001),
        "retired_port_31415_open": _tcp_open("127.0.0.1", 31415),
        "docker_status": docker_ps.get("stdout", ""),
    }


@mcp.tool()
def adb_and_tailscale_check() -> dict[str, Any]:
    """Check connected ADB devices and Tailscale peer status."""
    return {
        "adb_devices": _run_cmd(["adb", "devices", "-l"]),
        "tailscale_status": _run_cmd(["tailscale", "status"]),
    }


@mcp.tool()
def rclone_backups_dry_run() -> dict[str, Any]:
    """List rclone remotes and run a safe dry-run check against gdrive:ShamimStack-Backups."""
    backups_dir = HOME / "Backups"
    remotes = _run_cmd(["rclone", "listremotes"])
    dry_run = (
        _run_cmd(
            [
                "rclone",
                "copy",
                str(backups_dir),
                "gdrive:ShamimStack-Backups",
                "--dry-run",
            ],
            timeout=30,
        )
        if backups_dir.exists()
        else {"exit_code": 0, "stdout": "Local Backups folder not found", "stderr": ""}
    )
    return {
        "remotes": remotes,
        "dry_run": dry_run,
    }


if __name__ == "__main__":
    sig = inspect.signature(mcp.run)
    kwargs = {"transport": "stdio"} if "transport" in sig.parameters else {}
    if inspect.iscoroutinefunction(mcp.run):
        asyncio.run(mcp.run(**kwargs))
    else:
        mcp.run(**kwargs)
