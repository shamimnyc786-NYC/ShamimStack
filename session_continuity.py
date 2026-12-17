"""Session checkpointing and the auto-reconnect heartbeat for hud_engine.

Only ever runs `adb connect` against fleet members and `docker start` against
shamim-freellmapi. It never issues package or shell commands to a device.
"""
import json
import os
import re
import subprocess
import threading
import time
import uuid
from datetime import datetime

from stack_runtime import ROOT

STATE_PATH = ROOT / "session_state.json"
MAX_RESUME_AGE_S = 1800
# Prompts that may have side effects are reported as interrupted, never replayed.
_UNSAFE = re.compile(r"(?i)\b(send|email|digest|deploy|install|backup|apply|discard|delete|remove|"
                     r"start|stop|restart|kill|push|commit|run|do|go|fix|reconnect|trigger)\b")
_lock = threading.Lock()


def _load() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data.get("inflight"), dict) else {"inflight": {}}
    except (OSError, ValueError, AttributeError):
        return {"inflight": {}}


def _save(data: dict):
    data["updated"] = datetime.now().isoformat(timespec="seconds")
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def _update(change, log):
    with _lock:
        try:
            data = _load()
            change(data)
            _save(data)
        except OSError as exc:
            log("session_checkpoint_failed", error=type(exc).__name__)


def install(engine, log, history):
    """Wrap engine.ask_ai with a checkpoint and resume what the last process left behind."""
    original = engine.ask_ai
    local = threading.local()

    def ask_ai(prompt):
        key = uuid.uuid4().hex
        entry = {"prompt": prompt, "started": time.time(), "resumed": getattr(local, "resumed", False)}
        _update(lambda d: d["inflight"].__setitem__(key, entry), log)
        try:
            return original(prompt)
        finally:
            _update(lambda d: d["inflight"].pop(key, None), log)

    with _lock:
        left = list(_load()["inflight"].values())
        try:
            _save({"inflight": {}})
        except OSError as exc:
            log("session_checkpoint_failed", error=type(exc).__name__)
            left = []
    engine.ask_ai = ask_ai

    def resume():
        for item in left:
            prompt = str(item.get("prompt", "")).strip()
            if not prompt:
                continue
            fresh = time.time() - float(item.get("started", 0)) < MAX_RESUME_AGE_S
            if item.get("resumed") or not fresh or _UNSAFE.search(prompt):
                history("Interrupted by a restart and not replayed (stale, already retried once, "
                        "or may have side effects): " + prompt[:300])
                continue
            history("Resuming after restart: " + prompt[:300])
            local.resumed = True
            try:
                engine.ask_ai(prompt)
            except Exception as exc:
                log("session_resume_failed", error=type(exc).__name__)

    if left:
        threading.Thread(target=resume, name="session-resume", daemon=True).start()


def _run(*args, timeout=10):
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def heartbeat(engine, fleet, find_adb, tcp_open, free_host, log, audit, interval=15):
    delay, due = {}, {}

    def attempt(key, healthy, action):
        now = time.monotonic()
        if healthy:
            delay.pop(key, None)
            due.pop(key, None)
        elif now >= due.get(key, 0):
            try:
                result = action()
            except (OSError, subprocess.SubprocessError) as exc:
                result = type(exc).__name__
            delay[key] = min(delay.get(key, interval / 2) * 2, 300)
            due[key] = now + delay[key]
            audit(0, key, "auto-resume heartbeat", f"{result[:200]} (next try in {int(delay[key])}s)")

    def reconnect(adb, serial, state):
        if state == "offline":
            _run(adb, "disconnect", serial)
        r = _run(adb, "connect", serial)
        return (r.stdout + r.stderr).strip()

    def docker_start():
        r = _run("docker", "start", "shamim-freellmapi", timeout=30)
        return (r.stdout + r.stderr).strip()

    last_wall = time.time()
    while engine.running:
        try:
            if time.time() - last_wall > interval * 4:  # woke from sleep: retry now
                delay.clear()
                due.clear()
            last_wall = time.time()
            if engine.auto_heal_enabled:
                adb = find_adb()
                if adb:
                    listed = dict(line.split()[:2] for line in _run(adb, "devices").stdout.splitlines()[1:]
                                  if len(line.split()) >= 2)
                    for dev in fleet():
                        serial = f"{dev['ip']}:{dev['port']}"
                        state = listed.get(serial)
                        attempt("adb:" + serial, state == "device",
                                lambda s=serial, st=state: reconnect(adb, s, st))
                attempt("docker:shamim-freellmapi", tcp_open(free_host, 3001, 1.0), docker_start)
        except Exception as exc:
            log("heartbeat_failed", error=type(exc).__name__)
        time.sleep(interval)
