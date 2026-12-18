"""opencode as the JARVIS brain.

- Questions go to a read-only opencode agent.
- Code requests (`code: enhance transcriber`, `code: make ui enhancements`) run in a throwaway git
  worktree seeded with the project's current working state. Nothing touches the real
  checkout until the user types `apply`.
- The agents have no shell and no web access (see _AGENTS).
- `run: <powershell>` executes as typed. `do: <english>` has the model propose a command that
  only runs after the user types `go`. hud_engine requires the control token for all three.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
STATE_DIR = HOME / ".shamimstack" / "opencode_brain"
STATE_FILE = STATE_DIR / "state.json"
TASK_ROOT = Path(r"E:\Workspaces\.jarvis-tasks")
PROJECTS = {
    "remoni": Path(r"E:\Workspaces\ReMoni"),
    "shamimstack": Path(r"E:\Workspaces\ShamimStack"),
}
DEFAULT_MODEL = "freellmapi/auto"
# Magnitude (127.0.0.1:10100/inference/v1) is reached through opencode's own `magnitude` provider.
# Kept loaded in Magnitude; chat() asks it in parallel with the main brain.
LOCAL_MODEL = "magnitude/local:deepseek-v4-pro-qwen3.5-4b-uncensored-heretic-q8_0:823155fa9c9f"
BRAIN_PREFIXES = ("freellmapi/", "magnitude/")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def _agent(description, actions, system):
    rules = '  - { action: "*", resource: "*", effect: deny }\n' + "".join(
        f'  - {{ action: {a}, resource: "*", effect: allow }}\n' for a in actions)
    rules += '  - { action: read, resource: "*.env", effect: deny }\n'
    rules += '  - { action: read, resource: "*.env.*", effect: deny }\n'
    return f"---\ndescription: {description}\nmode: primary\npermissions:\n{rules}---\n{system}\n"

_AGENTS = {
    "jarvis-code": _agent("JARVIS unattended code editor (no shell, no web)", ("read", "glob", "grep", "edit"),
        "You are JARVIS's coding brain, running unattended. Nobody can answer questions, so never ask any. "
        "Search the project for the relevant files, read them, and implement the request by editing files. "
        "If the request is broad (e.g. 'enhance transcriber'), choose 2-4 concrete, high-value, low-risk improvements "
        "and implement them. Follow the existing style and keep the diff focused. You cannot run builds, so re-read "
        "your edits for compile errors and missing imports. End with a short bullet list of what you changed."),
    "jarvis-ask": _agent("JARVIS read-only assistant", ("read", "glob", "grep"),
        "You are JARVIS, a local engineering assistant. Answer directly and concisely. You may read the project to "
        "ground your answer. You cannot change anything or send anything; never claim that you did."),
}


_agents_lock = threading.Lock()


def _ensure_agents():
    # chat() runs two _run calls in parallel; without the lock both can rewrite the same file
    # while the other's opencode process is reading it.
    with _agents_lock:
        _write_agents()


def _write_agents():
    d = HOME / ".config" / "opencode" / "agents"
    d.mkdir(parents=True, exist_ok=True)
    for name, text in _AGENTS.items():
        p = d / f"{name}.md"
        if not p.exists() or p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8")


def _state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(**changes):
    s = _state()
    s.update(changes)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")


def _model():
    """Saved model (FreeLLMAPI or Magnitude); anything saved for another provider is ignored."""
    model = str(_state().get("model") or DEFAULT_MODEL)
    return model if model.startswith(BRAIN_PREFIXES) else DEFAULT_MODEL


def _exe():
    npm = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
    found = str(npm) if npm.is_file() else shutil.which("opencode.exe")
    if not found:
        raise RuntimeError("opencode.exe not found")
    return found


def _run(agent, prompt, cwd, timeout, model=None):
    _ensure_agents()
    model = model or _model()
    cmd = [_exe(), "run", "--standalone", "--format", "json", "--archived",
           "--agent", agent, "-m", model, "--", prompt]
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW,
                         env=dict(os.environ, PWD=str(cwd)))
    try:
        stdout, stderr = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        raise
    texts, errors = [], []
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "text":
            texts.append(e["part"]["text"].strip())
        elif e.get("type") == "error":
            errors.append(json.dumps(e.get("error", e))[:400])
    if p.returncode != 0 or errors or not texts:
        raise RuntimeError("; ".join(errors) or stderr.strip()[-400:] or "opencode returned no text")
    return texts[-1], model


def _kill_tree(p):
    """Stop a process and its children (Popen.kill alone leaves opencode's child processes running on Windows)."""
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=_NO_WINDOW)
    try:
        p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()


def _git(cwd, *args, env=None, input=None):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, input=input, timeout=120,
                       creationflags=_NO_WINDOW, env=env)
    if p.returncode != 0:
        raise RuntimeError(f"git {args[0]}: {p.stderr.decode('utf-8', 'replace').strip()[:500]}")
    return p.stdout


def _snapshot(repo):
    """Commit object of the working tree incl. uncommitted + untracked files; user's index untouched."""
    with tempfile.TemporaryDirectory() as td:
        idx = Path(td) / "index"
        real = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-path", "index").decode().strip())
        if real.exists():
            shutil.copy2(real, idx)
        env = dict(os.environ, GIT_INDEX_FILE=str(idx), GIT_AUTHOR_NAME="JARVIS", GIT_AUTHOR_EMAIL="jarvis@localhost",
                   GIT_COMMITTER_NAME="JARVIS", GIT_COMMITTER_EMAIL="jarvis@localhost")
        _git(repo, "add", "-A", env=env)
        tree = _git(repo, "write-tree", env=env).decode().strip()
        return _git(repo, "commit-tree", tree, "-p", "HEAD", "-m", "jarvis snapshot", env=env).decode().strip()


def _pick_project(prompt):
    low = prompt.lower()
    if re.search(r"\b(jarvis|hud|shamimstack)\b", low):
        return "shamimstack"
    return "remoni"


def _cleanup(task):
    try:
        _git(task["repo"], "worktree", "remove", "--force", task["dir"])
    except RuntimeError:
        shutil.rmtree(task["dir"], ignore_errors=True)
        _git(task["repo"], "worktree", "prune")
    Path(task["patch"]).unlink(missing_ok=True)
    _save(pending=None)


def _compile_errors(repo, wd, paths):
    """Kotlin compile of the affected modules in wd. Returns a set of error lines (empty = compiles)."""
    tops = {x.split("/")[0] for x in paths}
    mods = {"viewerApp", "androidApp"} if "shared" in tops else tops & {"viewerApp", "androidApp"}
    if not mods:
        return set()
    # Only sdk.dir: the real local.properties holds API keys and the agent can read this folder.
    sdk = [l for l in (repo / "local.properties").read_text(encoding="utf-8").splitlines() if l.startswith("sdk.dir=")]
    props = wd / "local.properties"
    props.write_text("\n".join(sdk) + "\n", encoding="utf-8")
    try:
        p = subprocess.run(["cmd.exe", "/c", str(wd / "gradlew.bat"), "--continue", "--console=plain",
                            *[f":{m}:compileDebugKotlin" for m in sorted(mods)]],
                           cwd=wd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                           timeout=600, creationflags=_NO_WINDOW)
    finally:
        props.unlink(missing_ok=True)
    if p.returncode == 0:
        return set()
    errs = set()
    for line in p.stderr.splitlines():
        if line.startswith("e: "):
            line = line.replace(wd.as_posix(), "").replace("file:///", "")
            errs.add(re.sub(r":\d+:\d+", "", line))  # line numbers shift with edits
    return errs or {"Gradle failed: " + p.stderr.strip()[-600:]}


_baseline_errors = {}  # (base commit, modules touched) -> compile errors without the change


def _verify(name, repo, wd, base):
    """(status, new_errors). status is a sentence for the user."""
    paths = _git(wd, "diff", "--cached", "--name-only", base).decode("utf-8", "replace").splitlines()
    if name != "remoni":
        return "Not compiled (no compile check for this project).", set()
    if not all(x.lower().endswith((".kt", ".java", ".xml")) for x in paths):
        return "Not compiled: it touches non-source files (possibly build scripts), so read the diff first.", set()
    try:
        errs = _compile_errors(repo, wd, paths)
        if not errs:
            return "Compile check: PASSED.", set()
        # The baseline only depends on the snapshot and the modules compiled, so the second
        # _verify after the fix pass reuses it instead of another cold Gradle build.
        key = (base, frozenset(x.split("/")[0] for x in paths))
        before = _baseline_errors.get(key)
        if before is None:
            clean = TASK_ROOT / (wd.name + "-baseline")
            _git(repo, "worktree", "add", "--detach", str(clean), base)
            try:
                before = _compile_errors(repo, clean, paths)
            finally:
                try:
                    _git(repo, "worktree", "remove", "--force", str(clean))
                except RuntimeError:
                    shutil.rmtree(clean, ignore_errors=True)
                    _git(repo, "worktree", "prune")
            _baseline_errors[key] = before
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return f"Compile check could not run ({type(exc).__name__}).", set()
    new = errs - before
    if new:
        return "Compile check: FAILED. New errors from this change:\n" + "\n".join(sorted(new)[:8]), new
    return (f"Compile check: inconclusive. Your project already fails to compile without this change "
            f"({len(before)} errors, e.g. {sorted(before)[0][:220]}). No new errors were seen."), set()


_task_lock = threading.Lock()


def _code_task(prompt):
    # The HUD serves requests on parallel threads. Without this, two code tasks could both pass the
    # pending check, and the second _save(pending=...) would orphan the first task's worktree and patch.
    if not _task_lock.acquire(blocking=False):
        return "A code task is already running. Wait for it to finish, then `apply` or `discard` it."
    try:
        return _code_task_locked(prompt)
    finally:
        _task_lock.release()


def _code_task_locked(prompt):
    pending = _state().get("pending")
    if pending:
        return f"There is already a change waiting for review ({pending['prompt']}).\nType `apply` or `discard` first."
    name = _pick_project(prompt)
    repo = PROJECTS[name]
    base = _snapshot(repo)
    tid = time.strftime("%Y%m%d-%H%M%S")
    wd = TASK_ROOT / f"{name}-{tid}"
    TASK_ROOT.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "--detach", str(wd), base)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    task = {"prompt": prompt, "repo": str(repo), "dir": str(wd), "patch": str(STATE_DIR / f"{tid}.patch")}
    try:
        summary, model = _run("jarvis-code", prompt, wd, timeout=1500)
        _git(wd, "add", "-A")
        status, new_errors = "", set()
        if _git(wd, "diff", "--cached", "--name-only", base):
            status, new_errors = _verify(name, repo, wd, base)
        if new_errors:
            try:
                fix, _ = _run("jarvis-code", f"You were asked: {prompt}\nYour edits are already in the files, but they cause these "
                              "compile errors. Fix them with minimal edits.\n" + "\n".join(sorted(new_errors)[:25]), wd, timeout=900)
                summary += "\n\nAfter a failed compile, a second pass:\n" + fix
            except Exception as exc:
                summary += f"\n\n(The automatic fix pass did not finish: {type(exc).__name__})"
            _git(wd, "add", "-A")
            status, new_errors = _verify(name, repo, wd, base)
        patch = _git(wd, "diff", "--cached", "--binary", base)
        stat = _git(wd, "diff", "--cached", "--stat", base).decode("utf-8", "replace").rstrip()
    except Exception as exc:
        _cleanup(task)
        return f"[opencode] The task did not finish, and nothing was changed: {type(exc).__name__}: {str(exc)[:500]}"
    if not patch:
        _cleanup(task)
        return f"[opencode | {model}] No files were changed.\n{summary}"
    Path(task["patch"]).write_bytes(patch)
    _save(pending=task)
    return (f"[opencode | {model} | {name}] Ready for review. Your project is untouched so far.\n\n{summary}\n\n{stat}\n\n"
            f"Full diff: {task['patch']}\n{status}\nType `apply` to put it in {repo}, or `discard`.")


def _apply():
    task = _state().get("pending")
    if not task:
        return "Nothing is waiting to be applied."
    try:
        _git(task["repo"], "apply", "--whitespace=nowarn", task["patch"])
    except RuntimeError as exc:
        return f"Could not apply cleanly (did those files change since the task started?). Nothing was changed.\n{exc}\nType `discard` and run the request again."
    _cleanup(task)
    return f"Applied to {task['repo']} as uncommitted changes. Build it in Android Studio and review before committing."


def _discard():
    task = _state().get("pending")
    if not task:
        return "Nothing is waiting to be discarded."
    _cleanup(task)
    return "Discarded. Your project was not changed."


# Code tasks need an explicit `code:` prefix, so everyday requests ("add a reminder") stay chat.
_CODE = re.compile(r"^(?:(?:hey|ok|okay|jarvis|please)[,\s]+)*code\s*:\s*(.+)", re.I | re.S)
_RESERVED = {"fix fleet"}


def _shell(cmd):
    exe = shutil.which("pwsh") or "powershell"
    env = {k: v for k, v in os.environ.items() if k not in ("SHAMIMSTACK_API_TOKEN", "SHAMIMSTACK_RELAY_TOKEN")}
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-Command", cmd], cwd=str(HOME), env=env,
                             stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, creationflags=_NO_WINDOW)
        try:
            status = f"exit {p.wait(timeout=80)}"
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=_NO_WINDOW)
            p.wait(timeout=10)
            status = "timed out after 80s, stopped"
        out.seek(0)
        text = re.sub(r"\x1b\[[0-9;]*m", "", out.read().decode("utf-8", "replace")).strip()
    return f"PS> {cmd}\n{text[-6000:] or '(no output)'}\n[{status}]"


def _propose(request):
    _save(pending_cmd=None)
    ask = ("Write ONE PowerShell 7 command line for this Windows 11 machine that does the request below. "
           "adb and tailscale are available. Reply with only the command in a ```powershell block. "
           "Do not read or search files.\n\nRequest: " + request)
    try:
        reply = _run("jarvis-ask", ask, HOME / ".shamimstack", timeout=75)[0]
    except Exception as exc:
        return f"Could not draft a command: {type(exc).__name__}: {str(exc)[:400]}"
    m = re.search(r"```(?:powershell|pwsh|ps1)?\s*\n(.+?)```", reply, re.S | re.I)
    cmd = (m[1] if m else reply).strip()
    if not cmd:
        return "The model returned no command. Try rephrasing."
    _save(pending_cmd={"cmd": cmd, "at": time.time()})
    return f"I would run:\n\n{cmd}\n\nType `go` to run it (expires in 10 min)."


def _go():
    pending = _state().get("pending_cmd")
    _save(pending_cmd=None)
    if not pending or time.time() - pending["at"] > 600:
        return "Nothing waiting to run. Start with `do: <what you want>`."
    return _shell(pending["cmd"])


def command(prompt):
    """Model switching, apply/discard and code tasks. Returns None if the prompt is none of those."""
    text = prompt.strip()
    norm = " ".join(text.lower().split()).strip(" .!?")
    if norm in _RESERVED:
        return None
    m = re.match(r"(run|do)\s*:\s*(.+)", text, re.I | re.S)
    if m:
        return _shell(m[2]) if m[1].lower() == "run" else _propose(m[2])
    if norm == "go":
        return _go()
    if norm == "apply":
        return _apply()
    if norm == "discard":
        return _discard()
    if norm in ("model", "models"):
        return (f"Current model: {_model()}\nuse auto  -> {DEFAULT_MODEL}\n"
                f"use local -> {LOCAL_MODEL}\n"
                "use freellmapi/<model> or magnitude/<model> -> any model listed by `opencode models`")
    m = re.fullmatch(r"use (auto|local|[\w.-]+/\S+)", text, re.I)
    if m:
        choice = {"auto": DEFAULT_MODEL, "local": LOCAL_MODEL}.get(m[1].lower(), m[1])
        if not choice.startswith(BRAIN_PREFIXES):
            return "Brains: FreeLLMAPI (:3001) or Magnitude (:10100). Use `use auto`, `use local`, or `use freellmapi/|magnitude/<model>`."
        _save(model=choice)
        return f"JARVIS brain is now {choice}"
    m = _CODE.match(text)
    if m:
        try:
            return _code_task(m[1].strip())
        except Exception as exc:
            return f"[opencode] Could not start the task: {type(exc).__name__}: {str(exc)[:500]}"
    return None


def chat(prompt, system_prompt=""):
    """Read-only answer: the main brain and the local Magnitude model run in parallel.
    Both answers are returned, labelled; if one fails the other stands alone. None if both fail."""
    text = f"{system_prompt}\n\nUser request:\n{prompt}" if system_prompt else prompt
    cwd = PROJECTS[_pick_project(prompt)]
    models = list(dict.fromkeys([_model(), LOCAL_MODEL]))  # one run if the brain is already the local model
    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        futures = [pool.submit(_run, "jarvis-ask", text, cwd, 180, m) for m in models]
        answers = []
        for f in futures:
            try:
                answers.append(f.result())
            except Exception:
                pass
    if not answers:
        return None
    if len(answers) == 1:
        return answers[0][0]
    return "\n\n".join(f"[{m.split('/', 1)[0]}] {t}" for t, m in answers)
