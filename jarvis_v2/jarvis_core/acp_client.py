from __future__ import annotations
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import config

READONLY_HINTS = (
    "read", "glob", "grep", "list", "search", "find", "ls", "stat",
    "status", "diff", "log", "inspect", "view", "fetch", "get_",
)
ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)\}")

def _expand_studio_env_value(val: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        var_name = match.group(1)
        return config.get_env_or_user_reg(var_name, "")
    return ENV_VAR_PATTERN.sub(_repl, str(val))

def _resolve_windows_command(command: str, args: list[str]) -> list[str] | None:
    cmd_str = (command or "").strip()
    if not cmd_str:
        return None

    # If command points directly to an existing file
    p = Path(cmd_str)
    if p.is_file():
        low = str(p).lower()
        if low.endswith((".cmd", ".bat")):
            return ["cmd.exe", "/d", "/c", str(p), *args]
        if low.endswith(".ps1"):
            pwsh = shutil.which("pwsh") or "pwsh"
            return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(p), *args]
        return [str(p), *args]

    # Prefer native opencode.exe over npm .ps1/.cmd shims for clean Windows ACP stdio
    if cmd_str.lower() in ("opencode", "opencode.exe", "opencode.cmd", "opencode.ps1"):
        direct_exe = shutil.which("opencode.exe")
        if direct_exe and Path(direct_exe).is_file():
            return [direct_exe, *args]

        appdata_npm = Path(os.environ.get("APPDATA", "")) / "npm"
        nm_root = appdata_npm / "node_modules"
        if nm_root.is_dir():
            for pattern in (
                "opencode-windows-x64/bin/opencode.exe",
                "opencode-ai/node_modules/opencode-windows-x64/bin/opencode.exe",
                "@opencode/*/bin/opencode.exe",
                "**/opencode.exe",
            ):
                for hit in nm_root.glob(pattern):
                    if hit.is_file():
                        return [str(hit), *args]

        for cand in (shutil.which("opencode.cmd"), str(appdata_npm / "opencode.cmd")):
            if cand and Path(cand).is_file():
                return ["cmd.exe", "/d", "/c", cand, *args]

    resolved = shutil.which(cmd_str)
    if resolved and Path(resolved).is_file():
        low = resolved.lower()
        if low.endswith((".cmd", ".bat")):
            return ["cmd.exe", "/d", "/c", resolved, *args]
        if low.endswith(".ps1"):
            pwsh = shutil.which("pwsh") or "pwsh"
            return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", resolved, *args]
        return [resolved, *args]

    return None

def load_studio_opencode_spec() -> dict[str, Any]:
    """Read Android Studio's exact acp.json and pick its OpenCode agent_servers entry."""
    override = config.ACP_SERVER_OVERRIDE.lower()
    candidates: list[tuple[int, dict[str, Any]]] = []

    for acp_path in config.STUDIO_ACP_PATHS:
        if not acp_path.is_file():
            continue
        try:
            data = json.loads(acp_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        servers = data.get("agent_servers")
        if not isinstance(servers, dict):
            continue

        for name, spec in servers.items():
            if not isinstance(spec, dict):
                continue
            cmd = str(spec.get("command") or "").strip()
            args = [str(a) for a in (spec.get("args") or [])]
            env_map = spec.get("env") or {}
            if not isinstance(env_map, dict):
                env_map = {}
            if "opencode" not in cmd.lower() and "opencode" not in name.lower():
                continue

            entry = {
                "source_file": str(acp_path),
                "server_name": name,
                "command": cmd or "opencode",
                "args": args or ["acp"],
                "raw_env": {str(k): str(v) for k, v in env_map.items()},
            }

            blob = (name + " " + json.dumps(env_map)).lower()
            if override and override == name.lower():
                score = 100
            elif "11434" in blob or "ollama" in blob:
                score = 10  # Deprioritize retired :11434 Ollama entry
            elif "3001" in blob or "freellmapi" in blob:
                score = 80
            else:
                score = 60
            candidates.append((score, entry))

        if candidates:
            break  # Respect primary Studio acp.json first

    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    return {
        "source_file": "(fallback: no OpenCode entry in Studio acp.json)",
        "server_name": "opencode acp (default)",
        "command": "opencode",
        "args": ["acp"],
        "raw_env": {},
    }

class OpenCodeACPClient:
    """Runs the exact same OpenCode ACP binary, args, and env defined in Android Studio's acp.json."""

    def __init__(self, cwd: Path | None = None) -> None:
        self.cwd = (cwd or config.STACK_DIR).resolve()
        self._proc: subprocess.Popen[str] | None = None
        self._write_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._next_id = 1
        self._pending_responses: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._active_turn_chunks: list[str] = []
        self._active_turn_tools: list[str] = []
        self._session_id: str | None = None
        self._initialized = False
        self._agent_info: dict[str, Any] = {}
        self._studio_spec: dict[str, Any] = {}
        self._cmd_used: list[str] = []
        self._last_error: str = ""
        self._session_primed = False

        # Model / mode catalog advertised by OpenCode for the live session.
        self._available_models: list[str] = []
        self._available_modes: list[str] = []
        self._current_model: str | None = None
        self._current_mode: str | None = None

        self._perm_lock = threading.Lock()
        self._perm_events: dict[str, threading.Event] = {}
        self._perm_decisions: dict[str, str] = {}
        self._perm_tickets: dict[str, dict[str, Any]] = {}

    def status(self) -> dict[str, Any]:
        alive = bool(self._proc and self._proc.poll() is None)
        return {
            "alive": alive,
            "initialized": self._initialized and alive,
            "session_id": self._session_id if alive else None,
            "cwd": str(self.cwd),
            "studio_acp_source": self._studio_spec.get("source_file"),
            "studio_acp_entry": self._studio_spec.get("server_name"),
            "cmd": self._cmd_used,
            "agent_info": self._agent_info,
            "permission_mode": config.ACP_PERMISSION_MODE,
            "pending_approvals": len([t for t in self._perm_tickets.values() if t.get("status") == "pending"]),
            "last_error": self._last_error,
            **self.catalog(),
        }

    def catalog(self) -> dict[str, Any]:
        """Models and modes (agents / reasoning presets) OpenCode offers, for runtime selection."""
        return {
            "available_models": list(self._available_models),
            "available_modes": list(self._available_modes),
            "current_model": self._current_model,
            "current_mode": self._current_mode,
        }

    def list_approvals(self) -> dict[str, Any]:
        with self._perm_lock:
            return dict(self._perm_tickets)

    def resolve_approval(self, ticket_id: str, approve: bool) -> dict[str, Any]:
        with self._perm_lock:
            ticket = self._perm_tickets.get(ticket_id)
            ev = self._perm_events.get(ticket_id)
            if not ticket:
                return {"ok": False, "error": f"Approval ticket '{ticket_id}' not found."}
            if ticket.get("status") != "pending":
                return {"ok": False, "error": f"Ticket '{ticket_id}' already {ticket.get('status')}."}
            self._perm_decisions[ticket_id] = "allow" if approve else "reject"
            ticket["status"] = "approved" if approve else "rejected"
            self._persist_approvals_unlocked()
            if ev:
                ev.set()
            return {"ok": True, "ticket": dict(ticket)}

    def _persist_approvals_unlocked(self) -> None:
        try:
            config.APPROVALS_FILE.write_text(json.dumps(self._perm_tickets, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _send_json(self, obj: dict[str, Any]) -> None:
        if not self._proc or not self._proc.stdin or self._proc.poll() is not None:
            raise RuntimeError("opencode acp process is not running")
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with self._write_lock:
            self._proc.stdin.write(line)
            self._proc.stdin.flush()

    def _call(self, method: str, params: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        self._pending_responses[req_id] = q
        try:
            self._send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
            msg = q.get(timeout=timeout)
        finally:
            self._pending_responses.pop(req_id, None)
        if "error" in msg and msg["error"] is not None:
            raise RuntimeError(f"ACP {method} error: {msg['error']}")
        return msg.get("result") or {}

    def _extract_chunk_text(self, update: dict[str, Any]) -> str:
        content = update.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, dict) and isinstance(content.get("text"), str):
            return content["text"]
        if isinstance(content, list):
            return "".join(item.get("text", "") for item in content if isinstance(item, dict) and isinstance(item.get("text"), str))
        return ""

    def _handle_update(self, params: dict[str, Any]) -> None:
        update = params.get("update") or {}
        kind = str(update.get("sessionUpdate") or update.get("kind") or "")
        if kind in ("agent_message_chunk", "agent_message", "message"):
            txt = self._extract_chunk_text(update)
            if txt:
                self._active_turn_chunks.append(txt)
        elif kind in ("tool_call", "tool_call_update"):
            title = str(update.get("title") or update.get("name") or update.get("toolCallId") or "tool")
            if title and title not in self._active_turn_tools:
                self._active_turn_tools.append(title)

    def _choose_option_id(self, options: list[dict[str, Any]], allow: bool) -> str | None:
        wanted = ("allow_once", "allow_always", "allow") if allow else ("reject_once", "reject_always", "reject", "deny")
        for pref in wanted:
            for opt in options:
                k = str(opt.get("kind") or opt.get("optionId") or "").lower()
                if pref in k:
                    return str(opt.get("optionId") or opt.get("id") or "")
        if allow and options:
            return str(options[0].get("optionId") or options[0].get("id") or "")
        return None

    def _is_readonly_tool(self, tool_call: dict[str, Any]) -> bool:
        blob = f"{tool_call.get('kind', '')} {tool_call.get('title', '')}".lower()
        return any(h in blob for h in READONLY_HINTS)

    def _handle_permission_request(self, req_id: Any, params: dict[str, Any]) -> None:
        options = params.get("options") or []
        tool_call = params.get("toolCall") or {}
        mode = config.ACP_PERMISSION_MODE
        auto_allow = mode == "auto_all" or (mode == "auto_readonly" and self._is_readonly_tool(tool_call))
        if auto_allow:
            opt_id = self._choose_option_id(options, allow=True)
            outcome = {"outcome": "selected", "optionId": opt_id} if opt_id else {"outcome": "cancelled"}
            self._send_json({"jsonrpc": "2.0", "id": req_id, "result": {"outcome": outcome}})
            return

        ticket_id = uuid.uuid4().hex[:8]
        ev = threading.Event()
        with self._perm_lock:
            self._perm_events[ticket_id] = ev
            self._perm_tickets[ticket_id] = {
                "id": ticket_id,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "title": tool_call.get("title") or "OpenCode Tool Action",
                "kind": tool_call.get("kind") or "unknown",
                "rawInput": tool_call.get("rawInput"),
                "status": "pending",
            }
            self._persist_approvals_unlocked()

        signaled = ev.wait(timeout=config.ACP_APPROVAL_WAIT)
        with self._perm_lock:
            decision = self._perm_decisions.pop(ticket_id, None)
            self._perm_events.pop(ticket_id, None)
            if not signaled and ticket_id in self._perm_tickets and self._perm_tickets[ticket_id]["status"] == "pending":
                self._perm_tickets[ticket_id]["status"] = "timed_out"
                self._persist_approvals_unlocked()

        if decision in ("allow", "reject"):
            opt_id = self._choose_option_id(options, allow=(decision == "allow"))
            outcome = {"outcome": "selected", "optionId": opt_id} if opt_id else {"outcome": "cancelled"}
        else:
            outcome = {"outcome": "cancelled"}
        self._send_json({"jsonrpc": "2.0", "id": req_id, "result": {"outcome": outcome}})

    def request_approval(self, title: str, kind: str, raw_input: Any, on_approved) -> dict[str, Any]:
        """Create an approval ticket; run on_approved() in a thread once approved. Non-blocking."""
        if config.ACP_PERMISSION_MODE == "auto_all":
            return {"approval": "auto", "result": on_approved()}
        ticket_id = uuid.uuid4().hex[:8]
        ev = threading.Event()
        with self._perm_lock:
            self._perm_events[ticket_id] = ev
            self._perm_tickets[ticket_id] = {
                "id": ticket_id, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "title": title, "kind": kind, "rawInput": raw_input, "status": "pending",
            }
            self._persist_approvals_unlocked()

        def _wait() -> None:
            signaled = ev.wait(timeout=config.ACP_APPROVAL_WAIT)
            with self._perm_lock:
                decision = self._perm_decisions.pop(ticket_id, None)
                self._perm_events.pop(ticket_id, None)
                t = self._perm_tickets.get(ticket_id)
                if not signaled and t and t["status"] == "pending":
                    t["status"] = "timed_out"
                    self._persist_approvals_unlocked()
            if decision == "allow":
                try:
                    on_approved()
                except Exception:
                    pass

        threading.Thread(target=_wait, daemon=True).start()
        return {"approval": "pending", "ticket_id": ticket_id}

    def _stdout_reader(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue

            if "id" in msg and ("result" in msg or "error" in msg) and "method" not in msg:
                q = self._pending_responses.get(msg.get("id"))
                if q is not None:
                    q.put(msg)
                continue

            method = msg.get("method")
            params = msg.get("params") or {}
            if method == "session/update":
                self._handle_update(params)
            elif method == "session/request_permission" and "id" in msg:
                threading.Thread(target=self._handle_permission_request, args=(msg["id"], params), daemon=True).start()
            elif "id" in msg and method:
                try:
                    self._send_json({
                        "jsonrpc": "2.0",
                        "id": msg["id"],
                        "error": {"code": -32601, "message": f"Method not supported by Jarvis ACP client: {method}"},
                    })
                except Exception:
                    pass

        for q in list(self._pending_responses.values()):
            try:
                q.put_nowait({"error": {"code": -32000, "message": "opencode acp stream closed"}})
            except Exception:
                pass

    def _stderr_drainer(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stderr is not None
        with config.ACP_STDERR_LOG.open("a", encoding="utf-8") as fh:
            for line in proc.stderr:
                fh.write(f"[{time.strftime('%H:%M:%S')}] {line}")
                fh.flush()

    def _build_child_env(self, raw_env: dict[str, str]) -> dict[str, str]:
        env = os.environ.copy()
        for k, v in raw_env.items():
            expanded = _expand_studio_env_value(v)
            if expanded:
                env[k] = expanded
        return env

    def ensure_started(self, reset_session: bool = False) -> None:
        if self._proc and self._proc.poll() is None and self._initialized:
            if reset_session or not self._session_id:
                res = self._call("session/new", {"cwd": str(self.cwd), "mcpServers": []}, timeout=30)
                self._session_id = res.get("sessionId")
                self._capture_session_catalog(res)
                self._session_primed = False
            return

        self.stop()
        spec = load_studio_opencode_spec()
        self._studio_spec = spec
        cmd = _resolve_windows_command(spec["command"], spec["args"])
        if not cmd:
            self._last_error = f"Could not resolve OpenCode command '{spec['command']}' from {spec['source_file']}"
            raise RuntimeError(self._last_error)

        self._cmd_used = cmd
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            cmd,
            cwd=str(self.cwd),
            env=self._build_child_env(spec.get("raw_env") or {}),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        threading.Thread(target=self._stdout_reader, args=(self._proc,), daemon=True).start()
        threading.Thread(target=self._stderr_drainer, args=(self._proc,), daemon=True).start()

        init_res = self._call(
            "initialize",
            {
                "protocolVersion": 1,
                "clientInfo": {"name": "jarvis-v2-studio-acp", "version": "2.2.0"},
                "clientCapabilities": {},
            },
            timeout=30,
        )
        self._agent_info = init_res.get("agentInfo") or init_res
        self._initialized = True

        sess_res = self._call("session/new", {"cwd": str(self.cwd), "mcpServers": []}, timeout=30)
        self._session_id = sess_res.get("sessionId")
        if not self._session_id:
            raise RuntimeError(f"session/new did not return sessionId: {sess_res}")
        self._capture_session_catalog(sess_res)
        self._session_primed = False
        self._last_error = ""

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        self._initialized = False
        self._session_id = None
        self._session_primed = False
        if proc and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.close()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _capture_session_catalog(self, sess_res: dict[str, Any]) -> None:
        """Record the models/modes OpenCode advertises for this session, however it names them.

        OpenCode has shuffled these fields across versions, so scan the likely shapes
        defensively; whatever is found is surfaced for runtime selection in the HUD.
        """
        def _names(val: Any) -> list[str]:
            out: list[str] = []
            if isinstance(val, dict):
                val = val.get("available") or val.get("options") or val.get("items") or list(val.values())
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        out.append(item)
                    elif isinstance(item, dict):
                        name = (item.get("id") or item.get("modelId") or item.get("modeId")
                                or item.get("name") or item.get("value"))
                        if name:
                            out.append(str(name))
            return out

        models: list[str] = []
        modes: list[str] = []
        for key in ("models", "availableModels", "modelOptions"):
            models = models or _names(sess_res.get(key))
        for key in ("modes", "availableModes", "modeOptions", "agents"):
            modes = modes or _names(sess_res.get(key))
        for container in (sess_res.get("configOptions"), sess_res.get("config"), sess_res.get("session")):
            if isinstance(container, dict):
                models = models or _names(container.get("model"))
                modes = modes or _names(container.get("mode")) or _names(container.get("agent"))
        if models:
            self._available_models = models
        if modes:
            self._available_modes = modes
        cur = sess_res.get("currentModel") or sess_res.get("model")
        if isinstance(cur, str):
            self._current_model = cur
        cur_mode = sess_res.get("currentMode") or sess_res.get("mode")
        if isinstance(cur_mode, str):
            self._current_mode = cur_mode

    def _set_config_option(self, config_id: str, value: str) -> bool:
        """Best-effort session/set_config_option. OpenCode exposes model & mode this way;
        an unsupported option raises JSON-RPC -32601, which we swallow so a turn never breaks."""
        try:
            self._call("session/set_config_option",
                       {"sessionId": self._session_id, "configId": config_id, "value": value},
                       timeout=15)
            return True
        except Exception as exc:
            self._last_error = f"set_config_option({config_id}={value}) not applied: {str(exc)[:200]}"
            return False

    def _set_mode(self, mode: str) -> bool:
        """Switch agent / mode (OpenCode modes carry their own model + reasoning preset).
        Prefer session/set_mode; fall back to the config-option path on older agents."""
        try:
            self._call("session/set_mode",
                       {"sessionId": self._session_id, "modeId": mode}, timeout=15)
            self._current_mode = mode
            return True
        except Exception:
            if self._set_config_option("mode", mode):
                self._current_mode = mode
                return True
            return False

    def _apply_selection(self, model: str | None, mode: str | None,
                         config_options: dict[str, Any] | None) -> dict[str, Any]:
        applied: dict[str, Any] = {}
        if config_options:
            for cid, val in config_options.items():
                applied[str(cid)] = self._set_config_option(str(cid), str(val))
        if model:
            ok = self._set_config_option("model", model)
            if ok:
                self._current_model = model
            applied["model"] = ok
        if mode:
            applied["mode"] = self._set_mode(mode)
        return applied

    def select(self, model: str | None = None, mode: str | None = None,
               config_options: dict[str, Any] | None = None, reset_session: bool = False) -> dict[str, Any]:
        """Set the default model/mode for subsequent turns without sending a prompt."""
        with self._turn_lock:
            self.ensure_started(reset_session=reset_session)
            applied = self._apply_selection(model, mode, config_options)
        return {"ok": True, "applied": applied, **self.catalog()}

    def prompt(self, text: str, telemetry_snapshot: dict[str, Any] | None = None, reset_session: bool = False,
               model: str | None = None, mode: str | None = None,
               config_options: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._turn_lock:
            self.ensure_started(reset_session=reset_session)
            assert self._session_id is not None

            selection = self._apply_selection(model, mode, config_options)

            self._active_turn_chunks = []
            self._active_turn_tools = []

            parts = []
            if not self._session_primed:
                parts.append(config.CHIEF_OF_STAFF_PREAMBLE)
                self._session_primed = True
            if telemetry_snapshot is not None:
                parts.append("Live Workstation Telemetry:\n" + json.dumps(telemetry_snapshot))
            parts.append("User Request:\n" + text)
            full_prompt = "\n\n".join(parts)

            res = self._call(
                "session/prompt",
                {
                    "sessionId": self._session_id,
                    "prompt": [{"type": "text", "text": full_prompt}],
                },
                timeout=config.ACP_TURN_TIMEOUT,
            )

            reply = "".join(self._active_turn_chunks).strip()
            if not reply and isinstance(res.get("content"), list):
                reply = "".join(b.get("text", "") for b in res["content"] if isinstance(b, dict)).strip()

            return {
                "ok": bool(reply),
                "backend": "opencode_acp_studio_source",
                "studio_acp_entry": self._studio_spec.get("server_name"),
                "session_id": self._session_id,
                "stop_reason": res.get("stopReason"),
                "tools_used": list(self._active_turn_tools),
                "model": self._current_model,
                "mode": self._current_mode,
                "selection_applied": selection,
                "reply": reply or "(OpenCode ACP finished turn with empty output.)",
            }
