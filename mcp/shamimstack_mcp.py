import json
import socket
import urllib.request
import urllib.error
from pathlib import Path

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("shamimstack")


def _tcp(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


@mcp.tool()
def freellmapi_health() -> str:
    """Return FreeLLMAPI (:3001) status."""
    return json.dumps({
        "base_url": "http://127.0.0.1:3001/v1",
        "port_3001_open": _tcp("127.0.0.1", 3001),
    }, indent=2)


@mcp.tool()
def heretic_lab_status() -> str:
    """Inspect HereticLab directory, Python .venv, and local GGUF models."""
    lab = Path.home() / "HereticLab"
    ggufs = sorted([p.name for p in (lab / "gguf").glob("*.gguf")]) if (lab / "gguf").exists() else []
    return json.dumps({
        "lab_dir": str(lab),
        "venv_python_exists": (lab / ".venv" / "Scripts" / "python.exe").exists(),
        "gguf_files": ggufs,
        "ollama_11434_open": _tcp("127.0.0.1", 11434),
        "vulkan_1339_open": _tcp("127.0.0.1", 1339),
    }, indent=2)


@mcp.tool()
def jarvis_telemetry() -> str:
    """Fetch live telemetry snapshot from Jarvis ML Daemon (127.0.0.1:8771)."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8771/telemetry", timeout=2) as r:
            return r.read().decode("utf-8")
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


@mcp.tool()
def jarvis_delegate(task: str, context: str = "", token_budget: int = 16384, idempotency_key: str = "") -> str:
    """Delegate analysis to local models. Tasks allow 4000 characters. Long context retains both ends."""
    payload = json.dumps({"task": task, "context": context, "token_budget": token_budget, "idempotency_key": idempotency_key}, ensure_ascii=False).encode()
    req = urllib.request.Request("http://127.0.0.1:8771/delegate", data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        response = urllib.request.urlopen(req, timeout=90)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.read().decode("utf-8")


if __name__ == "__main__":
    mcp.run(transport="stdio")