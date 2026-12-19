from __future__ import annotations
import os
import tomllib
try:
    import winreg
except ImportError:  # non-Windows (CI, tests)
    winreg = None
from pathlib import Path

HOME = Path.home()
# Default: the checkout this package lives in (jarvis_v2/jarvis_core -> repo root).
STACK_DIR = Path(os.environ.get("SHAMIMSTACK_DIR") or Path(__file__).resolve().parents[2])
REMONI_DIR = Path(os.environ.get("REMONI_DIR", r"E:\Workspaces\ReMoni"))
LOG_DIR = Path(os.environ.get("JARVIS_LOG_DIR", r"E:\Telemetry\JarvisLogs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)

HISTORY_FILE = LOG_DIR / "jarvis_v2_history.jsonl"
APPROVALS_FILE = LOG_DIR / "jarvis_v2_approvals.json"
ACP_STDERR_LOG = LOG_DIR / "opencode_acp_stderr.log"

# Exact Android Studio ACP config files (read-only single source of truth)
STUDIO_ACP_PATHS = [
    HOME / ".config" / "android" / "studio" / "agent" / "acp.json",
    HOME / ".jetbrains" / "acp.json",
]

JARVIS_HOST = "127.0.0.1"
JARVIS_PORT = 8771

ACP_SERVER_OVERRIDE = os.environ.get("JARVIS_ACP_SERVER_NAME", "").strip()
ACP_PERMISSION_MODE = os.environ.get("JARVIS_ACP_PERMISSION_MODE", "auto_readonly").strip().lower()
ACP_TURN_TIMEOUT = int(os.environ.get("JARVIS_ACP_TIMEOUT", "120"))
ACP_APPROVAL_WAIT = int(os.environ.get("JARVIS_ACP_APPROVAL_WAIT", "90"))

with open(STACK_DIR / "config" / "providers.toml", "rb") as _fh:
    _FREELLMAPI = tomllib.load(_fh)["providers"]["freellmapi"]
FREELLMAPI_BASE = str(_FREELLMAPI.get("base_url", "http://127.0.0.1:3001/v1")).rstrip("/")
FREELLMAPI_KEY_ENV = str(_FREELLMAPI.get("api_key_env", "FREELLMAPI_KEY"))
# providers.toml uses a flat `model = "..."` for freellmapi; an older draft nested it
# under tiers.auto.model. Accept either so this module always imports -- a KeyError
# here would break the entire OpenCode ACP brain, which depends on importing config.
_fm_tiers = _FREELLMAPI.get("tiers") or {}
FREELLMAPI_MODEL = str(
    (_fm_tiers.get("auto") or {}).get("model")
    or _FREELLMAPI.get("model")
    or "default"
)

ACTIVE_PORTS = {
    "jarvis": 8771,
    "freellmapi": 3001,
    "telemetry": 8772,
    "magnitude": 10100,
}
RETIRED_PORTS = {
    "ollama": 11434,
    "llama_cpp_1339": 1339,
    "legacy_31415": 31415,
    "legacy_relay_8773": 8773,
    "docker_tcp_2375": 2375,
}
# Uninstalled services: their ports must stay closed and they are never reported as active.
ABSENT_PORTS = {
    "openclaw": 18789,  # uninstalled
}
ADB_FLEET = {
    "galaxy_a56_host": "100.80.120.118:5555",
    "galaxy_s22u_viewer": "100.83.234.40:5555",
}

def get_env_or_user_reg(name: str, default: str = "") -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    if winreg is None:
        return default
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            reg_val, _ = winreg.QueryValueEx(key, name)
            if str(reg_val).strip():
                return str(reg_val).strip()
    except OSError:
        pass
    return default

CHIEF_OF_STAFF_PREAMBLE = """You are JARVIS, Shamim's Chief of Staff and local engineering assistant on Windows 11 (ThinkPad P16s Gen 2, Ryzen 7 PRO 7840U / Radeon 780M).
Operating Rules:
1. Ground every status claim in the live telemetry snapshot or real tool output. Never guess ports, RAM, git status, or ADB states.
2. Active stack ports: :8771 (Jarvis), :3001 (FreeLLMAPI), :8772 (Telemetry), :10100 (Magnitude, loopback).
3. Brain model: FreeLLMAPI (:3001), the sole inference backend.
4. Retired ports (:11434 Ollama, :1339, :31415, :8773, :2375) MUST remain closed; never suggest starting them. OpenClaw (:18789) is uninstalled.
5. Keep replies executive, direct, concise, and actionable.
6. Never expose raw API keys or secrets."""
