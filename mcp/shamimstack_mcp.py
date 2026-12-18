"""ShamimStack local MCP bridge (stdio).

Read-only status tools for the local stack. Nothing machine-specific is
assumed: folders and remotes are user config, read from environment variables.
A tool whose setting is missing reports what to set instead of guessing a path.

Environment variables (all optional):
  OLLAMA_URL                      Ollama base URL, default http://127.0.0.1:11434
  FREELLMAPI_BASE_URL             default http://127.0.0.1:3001/v1
  SHAMIMSTACK_ANDROID_PROJECT_DIR Android project to inspect (android_project_status)
  SHAMIMSTACK_LAB_DIR             Heretic lab folder (heretic_lab_status)
  SHAMIMSTACK_BACKUPS_DIR         local folder to dry-run back up (rclone_backups_dry_run)
  SHAMIMSTACK_RCLONE_REMOTE       rclone destination, for example remote:folder
"""

from __future__ import annotations

import asyncio
import inspect
import os
import socket
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

mcp = MCPServer("ShamimStack-Local-Bridge")

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
FREELLMAPI_BASE_URL = os.environ.get(
    "FREELLMAPI_BASE_URL", "http://127.0.0.1:3001/v1"
).rstrip("/")

_SECRET_KEY_HINTS = ("key", "token", "secret", "password", "auth")


def _env_dir(name: str) -> Path | None:
    """A configured directory from the environment, or None if unset."""
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else None


def _not_configured(env_var: str, what: str) -> dict[str, Any]:
    return {
        "configured": False,
        "error": f"{what} is not configured. Set the {env_var} environment variable.",
    }


def _list_names(directory: Path, limit: int = 30) -> list[str]:
    try:
        return sorted(p.name for p in directory.iterdir())[:limit]
    except OSError:
        return []


def _port_of(url: str, default: int) -> int:
    return urlparse(url).port or default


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
def android_project_status() -> dict[str, Any]:
    """Inspect the configured Android project: layout, git branch, redacted local.properties."""
    project = _env_dir("SHAMIMSTACK_ANDROID_PROJECT_DIR")
    if project is None:
        return _not_configured("SHAMIMSTACK_ANDROID_PROJECT_DIR", "The Android project")
    if not project.is_dir():
        return {"configured": True, "path": str(project), "exists": False}

    redacted_props: list[str] = []
    try:
        lines = (
            (project / "local.properties")
            .read_text(encoding="utf-8", errors="ignore")
            .splitlines()
        )
    except OSError:
        lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key = stripped.split("=", 1)[0].strip()
        if any(hint in key.lower() for hint in _SECRET_KEY_HINTS):
            redacted_props.append(f"{key}=<REDACTED>")
        else:
            redacted_props.append(stripped)

    branch = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=project)
    return {
        "configured": True,
        "path": str(project),
        "exists": True,
        "git_branch": branch.get("stdout", ""),
        "top_entries": _list_names(project, 40),
        "local_properties_safe": redacted_props,
        "freellmapi_base_url": FREELLMAPI_BASE_URL,
    }


@mcp.tool()
def heretic_lab_status() -> dict[str, Any]:
    """Inspect the configured Heretic lab: virtual environment, models, GGUF files, latest benchmark."""
    lab = _env_dir("SHAMIMSTACK_LAB_DIR")
    if lab is None:
        return _not_configured("SHAMIMSTACK_LAB_DIR", "The Heretic lab folder")
    if not lab.is_dir():
        return {"configured": True, "lab_dir": str(lab), "exists": False}

    # Windows venvs use Scripts/python.exe, POSIX venvs use bin/python.
    venv_py = next(
        (
            c
            for c in (
                lab / ".venv" / "Scripts" / "python.exe",
                lab / ".venv" / "bin" / "python",
            )
            if c.exists()
        ),
        None,
    )
    py_ver = (
        _run_cmd([str(venv_py), "--version"])
        if venv_py
        else {"exit_code": 1, "stdout": "missing"}
    )
    try:
        runs = sorted((lab / "runs").glob("*.json"))
    except OSError:
        runs = []
    return {
        "configured": True,
        "lab_dir": str(lab),
        "exists": True,
        "venv_python_exists": venv_py is not None,
        "venv_python_version": py_ver.get("stdout", ""),
        "models": _list_names(lab / "models"),
        "gguf_files": _list_names(lab / "gguf"),
        "latest_benchmark_run": runs[-1].name if runs else None,
    }


@mcp.tool()
def ollama_models() -> dict[str, Any]:
    """Check local Ollama installed tags and active GPU/VRAM runtime status."""
    try:
        with httpx.Client(timeout=5.0) as client:
            tags = client.get(f"{OLLAMA_URL}/api/tags")
            tags.raise_for_status()
            ps = client.get(f"{OLLAMA_URL}/api/ps")
            ps.raise_for_status()
            tags_json, ps_json = tags.json(), ps.json()
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "ollama_url": OLLAMA_URL,
            "reachable": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
    return {
        "ollama_url": OLLAMA_URL,
        "reachable": True,
        "installed_models": [m.get("name") for m in (tags_json.get("models") or [])],
        "running_models": ps_json.get("models") or [],
    }


@mcp.tool()
def freellmapi_health() -> dict[str, Any]:
    """Verify FreeLLMAPI container/port status and confirm legacy port 31415 stays closed."""
    host = urlparse(FREELLMAPI_BASE_URL).hostname or "127.0.0.1"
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
    port = _port_of(FREELLMAPI_BASE_URL, 3001)
    return {
        "base_url": FREELLMAPI_BASE_URL,
        "port": port,
        "port_open": _tcp_open(host, port),
        "retired_port_31415_open": _tcp_open(host, 31415),
        "docker_status": docker_ps.get("stdout", "") or docker_ps.get("stderr", ""),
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
    """List rclone remotes and dry-run a copy of the configured backups folder to the configured remote."""
    backups = _env_dir("SHAMIMSTACK_BACKUPS_DIR")
    remote = os.environ.get("SHAMIMSTACK_RCLONE_REMOTE", "").strip()
    remotes = _run_cmd(["rclone", "listremotes"])
    if backups is None or not remote:
        missing = [
            n
            for n, v in (
                ("SHAMIMSTACK_BACKUPS_DIR", backups),
                ("SHAMIMSTACK_RCLONE_REMOTE", remote),
            )
            if not v
        ]
        return {
            "configured": False,
            "error": "Set " + " and ".join(missing) + " to enable the dry run.",
            "remotes": remotes,
        }
    if not backups.is_dir():
        return {
            "configured": True,
            "remotes": remotes,
            "dry_run": {
                "exit_code": 0,
                "stdout": "Local backups folder not found",
                "stderr": "",
            },
        }
    return {
        "configured": True,
        "remotes": remotes,
        "dry_run": _run_cmd(
            ["rclone", "copy", str(backups), remote, "--dry-run"], timeout=30
        ),
    }


if __name__ == "__main__":
    sig = inspect.signature(mcp.run)
    kwargs = {"transport": "stdio"} if "transport" in sig.parameters else {}
    if inspect.iscoroutinefunction(mcp.run):
        asyncio.run(mcp.run(**kwargs))
    else:
        mcp.run(**kwargs)
