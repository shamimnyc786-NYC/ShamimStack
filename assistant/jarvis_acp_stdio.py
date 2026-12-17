from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

HOME = Path.home()
ACP_CANDIDATES = [
    HOME / ".config" / "android" / "studio" / "agent" / "acp.json",
    HOME / ".jetbrains" / "acp.json",
]
SKIP_TOKENS = ("ollama", "11434", "1339")


def _expand_env_value(val: str, base_env: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        return base_env.get(name, os.environ.get(name, ""))
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", repl, str(val))


def _resolve_command(cmd_str: str) -> list[str]:
    p = Path(cmd_str)
    if p.suffix.lower() == ".ps1":
        sibling_cmd = p.with_suffix(".cmd")
        if sibling_cmd.is_file():
            return ["cmd.exe", "/c", str(sibling_cmd)]
        pwsh = shutil.which("pwsh.exe") or shutil.which("pwsh") or "powershell.exe"
        return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(p)]
    if p.suffix.lower() in (".cmd", ".bat"):
        return ["cmd.exe", "/c", str(p)]
    if p.is_file():
        return [str(p)]
    which_cmd = shutil.which("opencode.cmd") or shutil.which("opencode.exe") or shutil.which(cmd_str)
    if which_cmd:
        if which_cmd.lower().endswith((".cmd", ".bat")):
            return ["cmd.exe", "/c", which_cmd]
        if which_cmd.lower().endswith(".ps1"):
            pwsh = shutil.which("pwsh.exe") or "powershell.exe"
            return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", which_cmd]
        return [which_cmd]
    return [cmd_str]


def load_studio_opencode_acp() -> dict[str, Any]:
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
        for k, v in (chosen_cfg.get("env") or {}).items():
            if any(tok in k.lower() for tok in SKIP_TOKENS):
                continue
            env[k] = _expand_env_value(str(v), env)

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
    return {
        "ok": Path(fallback[-1]).exists() if fallback else False,
        "source": "PATH fallback (acp.json OpenCode entry not found)",
        "entry": "OpenCode CLI",
        "command": fallback + ["acp"],
        "base_command": fallback,
        "env": dict(os.environ),
    }


def _extract_text(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        return out
    if isinstance(obj, dict):
        if obj.get("type") == "text" and isinstance(obj.get("text"), str):
            out.append(obj["text"])
        for key in ("content", "delta", "update", "message", "parts", "chunks", "text"):
            val = obj.get(key)
            if key == "text" and isinstance(val, str) and obj.get("type") != "text":
                out.append(val)
            elif isinstance(val, (dict, list)):
                out.extend(_extract_text(val))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_extract_text(item))
    return out


def ask_via_acp_stdio(cfg: dict[str, Any], prompt: str, cwd: str, timeout: int = 75) -> tuple[bool, str]:
    proc = subprocess.Popen(
        cfg["command"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        env=cfg["env"],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    chunks: list[str] = []
    responses: dict[int, dict[str, Any]] = {}
    read_done = threading.Event()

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
            if "id" in msg and ("result" in msg or "error" in msg):
                responses[msg["id"]] = msg
            elif msg.get("method") in ("session/update", "agent/update", "notifications/message"):
                chunks.extend(_extract_text(msg.get("params") or {}))
        read_done.set()

    t = threading.Thread(target=_reader, daemon=True)
    t.start()

    def _send(req_id: int, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        assert proc.stdin is not None
        payload = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        proc.stdin.write(payload + "\n")
        proc.stdin.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if req_id in responses:
                return responses.pop(req_id)
            if read_done.is_set():
                break
            time.sleep(0.05)
        return None

    try:
        init_res = _send(1, "initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {},
            "clientInfo": {"name": "ShamimStack-Jarvis-HUD", "version": "1.0.0"},
        })
        if not init_res or "error" in init_res:
            return False, f"ACP initialize failed: {init_res}"

        sess_res = _send(2, "session/new", {"cwd": cwd, "mcpServers": []})
        if not sess_res or "error" in sess_res:
            return False, f"ACP session/new failed: {sess_res}"
        session_id = (sess_res.get("result") or {}).get("sessionId")
        if not session_id:
            return False, f"ACP missing sessionId: {sess_res}"

        prompt_res = _send(3, "session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": prompt}],
        })
        if not prompt_res or "error" in prompt_res:
            return False, f"ACP session/prompt failed: {prompt_res}"

        reply = "".join(chunks).strip()
        if not reply:
            extra = _extract_text(prompt_res.get("result") or {})
            reply = "".join(extra).strip()
        return (bool(reply), reply or "ACP completed with empty text.")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def ask_via_opencode_run(cfg: dict[str, Any], prompt: str, cwd: str, timeout: int = 75) -> tuple[bool, str]:
    cmd = cfg["base_command"] + ["run", prompt]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=cwd,
        env=cfg["env"],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode == 0 and out:
        return True, out
    return False, (err or out or f"opencode run exited {proc.returncode}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--prompt", type=str, default="")
    parser.add_argument("--cwd", type=str, default=str(Path.cwd()))
    args = parser.parse_args()

    cfg = load_studio_opencode_acp()
    if args.status:
        safe = {
            "ok": bool(cfg.get("ok")),
            "source": cfg.get("source"),
            "entry": cfg.get("entry"),
            "command": cfg.get("command"),
            "error": cfg.get("error", ""),
        }
        print(json.dumps(safe))
        return 0 if safe["ok"] else 1

    if not cfg.get("ok"):
        print(json.dumps({"ok": False, "mode": "none", "reply": cfg.get("error", "OpenCode ACP not configured")}))
        return 1

    ok, reply = ask_via_acp_stdio(cfg, args.prompt, args.cwd)
    if ok:
        print(json.dumps({"ok": True, "mode": "acp-stdio", "entry": cfg.get("entry"), "reply": reply}))
        return 0

    ok2, reply2 = ask_via_opencode_run(cfg, args.prompt, args.cwd)
    print(json.dumps({
        "ok": ok2,
        "mode": "opencode-run" if ok2 else "error",
        "entry": cfg.get("entry"),
        "reply": reply2 if ok2 else f"ACP: {reply}\nFallback: {reply2}",
    }))
    return 0 if ok2 else 1


if __name__ == "__main__":
    raise SystemExit(main())
