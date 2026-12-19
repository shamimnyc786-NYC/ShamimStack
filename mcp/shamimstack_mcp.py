"""ShamimStack JARVIS MCP Server (MCP SDK 2.x compatible, with 1.x fallback)."""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _McpClass  # pyright: ignore[reportMissingImports]
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP as _McpClass
    except ImportError:
        from mcp import FastMCP as _McpClass  # MCP 1.x fallback

mcp = _McpClass("shamimstack-jarvis")
BASE_URL = os.getenv("JARVIS_API_URL", "http://127.0.0.1:8771").rstrip("/")


def _call_jarvis(path: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    tok = os.getenv("SHAMIMSTACK_API_TOKEN", "").strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


@mcp.tool()
def jarvis_health() -> dict[str, Any]:
    """Return live JARVIS engine health and Tailscale S22 bridge readiness."""
    return _call_jarvis("/health")


@mcp.tool()
def jarvis_c_drive_guard(enforce: bool = False) -> dict[str, Any]:
    """Inspect C:/D:/E: free space and Zero-C: violations; set enforce=True to clean safe bloat."""
    return _call_jarvis("/c-guard", method="POST" if enforce else "GET", payload={} if enforce else None)


@mcp.tool()
def jarvis_avd_control(action: str = "status", sideload_konnected: bool = False) -> dict[str, Any]:
    """Control Pixel_8_Pro AVD (status, start, stop, restart, sideload, snapshot)."""
    if action.lower() == "status":
        return _call_jarvis("/avd", method="GET")
    return _call_jarvis("/avd", method="POST", payload={"action": action, "sideload_konnected": sideload_konnected})


@mcp.tool()
def jarvis_list_tools() -> dict[str, Any]:
    """List all registered JARVIS skills, MCP status, and Tailscale IP."""
    return _call_jarvis("/tools", method="GET")


@mcp.tool()
def jarvis_run_tool(tool_name: str) -> dict[str, Any]:
    """Execute a registered JARVIS skill tool by name (e.g. adb_fleet_devices, git_status, mcp_check)."""
    return _call_jarvis("/tools/run", method="POST", payload={"tool": tool_name}, timeout=60)


@mcp.tool()
def jarvis_ask(prompt: str) -> dict[str, Any]:
    """Send a Chief of Staff prompt to JARVIS on :8771."""
    return _call_jarvis("/ask-sync", method="POST", payload={"prompt": prompt}, timeout=90)


if __name__ == "__main__":
    mcp.run()
