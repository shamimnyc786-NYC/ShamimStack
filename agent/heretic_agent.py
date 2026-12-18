"""Heretic Agent: a small tool-using chat agent.

Default backend is the local Heretic model in Ollama (private, nothing leaves the machine).
Use --cloud to route through the FreeLLMAPI gateway on 127.0.0.1:3001 instead.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

LOCAL_URL = "http://127.0.0.1:11434/v1/chat/completions"
LOCAL_MODEL = "heretic-gemma4-26b"
CLOUD_URL = "http://127.0.0.1:3001/v1/chat/completions"
CLOUD_MODEL = "auto"

SYSTEM_PROMPT = (
    "You are Heretic Agent, a direct and capable assistant running on the user's Windows workstation. "
    "You can use tools to inspect files, write files and run PowerShell commands inside the workspace. "
    "Use a tool only when it is needed, then give a concise final answer. Workspace: {workspace}"
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List files and folders in a directory inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path, '.' for workspace root",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a UTF-8 text file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_powershell",
            "description": "Run a PowerShell 7 command in the workspace and return its output.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]


class Agent:
    def __init__(
        self, url, model, api_key, workspace, auto_approve, max_steps, timeout
    ):
        self.url = url
        self.model = model
        self.api_key = api_key
        self.workspace = Path(workspace).resolve()
        self.auto_approve = auto_approve
        self.max_steps = max_steps
        self.timeout = timeout
        self.messages = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT.format(workspace=self.workspace),
            }
        ]
        self.last_route = None

    def _resolve(self, rel):
        p = (self.workspace / rel).resolve()
        if p != self.workspace and self.workspace not in p.parents:
            raise PermissionError(f"path escapes workspace: {rel}")
        return p

    def _tool(self, name, args):
        if name == "list_dir":
            p = self._resolve(args.get("path", "."))
            return (
                "\n".join(
                    f"{'[dir] ' if c.is_dir() else ''}{c.name}"
                    for c in sorted(p.iterdir())
                )
                or "(empty)"
            )
        if name == "read_file":
            return self._resolve(args["path"]).read_text(
                encoding="utf-8", errors="replace"
            )[:20000]
        if name == "write_file":
            p = self._resolve(args["path"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args["content"], encoding="utf-8")
            return f"wrote {len(args['content'])} chars to {p}"
        if name == "run_powershell":
            cmd = args["command"]
            if not self.auto_approve:
                ans = (
                    input(f"\n  Agent wants to run: {cmd}\n  Allow? [y/N] ")
                    .strip()
                    .lower()
                )
                if ans != "y":
                    return "user denied the command"
            r = subprocess.run(
                ["pwsh", "-NoProfile", "-Command", cmd],
                cwd=self.workspace,
                capture_output=True,
                text=True,
                timeout=120,
            )
            return f"exit={r.returncode}\n{(r.stdout + r.stderr).strip()[:8000]}"
        return f"unknown tool {name}"

    def _call(self):
        body = json.dumps(
            {
                "model": self.model,
                "messages": self.messages,
                "tools": TOOLS,
                "stream": False,
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            self.url, data=body, headers=headers, method="POST"
        )
        delay = 2
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    self.last_route = resp.headers.get("X-Routed-Via")
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                if e.code in (429, 502, 503) and attempt < 2:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise RuntimeError(f"HTTP {e.code}: {detail}") from None

    def ask(self, prompt):
        self.messages.append({"role": "user", "content": prompt})
        for _ in range(self.max_steps):
            msg = self._call()["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            entry = {"role": "assistant", "content": msg.get("content") or ""}
            if calls:
                entry["tool_calls"] = calls
            self.messages.append(entry)
            if not calls:
                return msg.get("content") or ""
            for c in calls:
                name = c["function"]["name"]
                raw = c["function"].get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    print(f"  [tool] {name}({json.dumps(args)[:200]})", file=sys.stderr)
                    result = self._tool(name, args)
                except Exception as e:
                    result = f"error: {e}"
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": c.get("id", name),
                        "name": name,
                        "content": result,
                    }
                )
        return "(stopped: reached max tool steps)"


def main():
    ap = argparse.ArgumentParser(description="Heretic Agent")
    ap.add_argument("-p", "--prompt", help="run a single prompt and exit")
    ap.add_argument(
        "--cloud",
        action="store_true",
        help="route through the FreeLLMAPI gateway instead of local Ollama",
    )
    ap.add_argument("--model", help="override model id")
    ap.add_argument(
        "--workspace", default=str(Path(__file__).resolve().parent / "workspace")
    )
    ap.add_argument(
        "--yes", action="store_true", help="auto-approve PowerShell commands"
    )
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()

    Path(a.workspace).mkdir(parents=True, exist_ok=True)
    if a.cloud:
        key = os.environ.get("FREELLM_API_KEY")
        if not key:
            sys.exit("FREELLM_API_KEY is not set (use Start-HereticAgent.ps1 -Cloud)")
        agent = Agent(
            CLOUD_URL,
            a.model or CLOUD_MODEL,
            key,
            a.workspace,
            a.yes,
            a.max_steps,
            a.timeout,
        )
    else:
        agent = Agent(
            LOCAL_URL,
            a.model or LOCAL_MODEL,
            None,
            a.workspace,
            a.yes,
            a.max_steps,
            a.timeout,
        )

    backend = (
        f"cloud gateway ({agent.model})"
        if a.cloud
        else f"LOCAL Ollama ({agent.model}) - private"
    )
    if a.prompt:
        t = time.time()
        print(agent.ask(a.prompt))
        route = f" | route={agent.last_route}" if agent.last_route else ""
        print(f"\n[{backend}{route} | {time.time() - t:.1f}s]", file=sys.stderr)
        return

    print(
        f"Heretic Agent - {backend}\nWorkspace: {agent.workspace}\nType 'exit' to quit, '/reset' to clear history.\n"
    )
    while True:
        try:
            q = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q in ("exit", "quit"):
            break
        if q == "/reset":
            agent.messages = agent.messages[:1]
            continue
        if not q:
            continue
        try:
            print(f"\nheretic> {agent.ask(q)}\n")
        except Exception as e:
            print(f"[error] {e}\n")


if __name__ == "__main__":
    main()
