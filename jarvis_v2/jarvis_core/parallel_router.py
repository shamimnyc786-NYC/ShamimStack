from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config

_brain = None  # set by server.py (avoids circular import / double-instantiation)
router = APIRouter(prefix="/dispatch", tags=["dispatch"])

DISPATCHER_PS1 = Path(r"E:\Tools\Invoke-JarvisParallel.ps1")
RUNS_DIR = config.LOG_DIR / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)


class ParallelDispatchRequest(BaseModel):
    openclaw_task: str = ""
    magnitude_task: str = ""
    magnitude_url: str = "about:blank"
    magnitude_extract: str = ""
    vision_model_override: str = ""
    soft_timeout_sec: int = 90
    hard_timeout_sec: int = 150
    headed: bool = False
    dry_run: bool = False


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _safe_run_dir(run_id: str) -> Path:
    if not run_id or any(ch in run_id for ch in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid run_id")
    return RUNS_DIR / run_id


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


@router.get("/topology")
def dispatch_topology() -> dict[str, Any]:
    return {
        "ok": True,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "services": {
            "jarvis_8771": _port_open(8771),
            "telemetry_8772": _port_open(8772),
            "freellmapi_3001": _port_open(3001),
            "magnitude_10100": _port_open(10100),
            "vulkan_1339_optional": _port_open(1339),
        },
        "retired_ports_closed": {
            "port_11434": not _port_open(11434),
            "port_8773": not _port_open(8773),
            "port_31415": not _port_open(31415),
            "port_2375": not _port_open(2375),
        },
        "workers": {
            "dispatcher_ready": DISPATCHER_PS1.is_file(),
            "openclaw_ready": Path(r"E:\DevCaches\npm-global\openclaw.ps1").is_file(),
            "magnitude_browser_ready": Path(r"E:\Apps\magnitude-browser\run-agent.mjs").is_file(),
            "runs_dir": str(RUNS_DIR),
        },
    }


def _launch_dispatch(req: ParallelDispatchRequest, run_id: str) -> dict[str, Any]:
    if not DISPATCHER_PS1.is_file():
        raise HTTPException(status_code=500, detail=f"Dispatcher missing: {DISPATCHER_PS1}")
    if not req.openclaw_task.strip() and not req.magnitude_task.strip() and not req.dry_run:
        raise HTTPException(status_code=400, detail="Provide magnitude_task or dry_run=true.")

    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    pwsh = shutil.which("pwsh") or r"C:\Program Files\PowerShell\7\pwsh.exe"
    cmd = [
        pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(DISPATCHER_PS1),
        "-RunId", run_id,
        "-SoftTimeoutSec", str(max(15, min(req.soft_timeout_sec, 600))),
        "-HardTimeoutSec", str(max(30, min(req.hard_timeout_sec, 900))),
    ]
    if req.openclaw_task.strip():
        cmd += ["-OpenClawTask", req.openclaw_task.strip()]
    if req.magnitude_task.strip():
        cmd += ["-MagnitudeTask", req.magnitude_task.strip(), "-MagnitudeUrl", req.magnitude_url.strip() or "about:blank"]
    if req.magnitude_extract.strip():
        cmd += ["-MagnitudeExtract", req.magnitude_extract.strip()]
    if req.vision_model_override.strip():
        cmd += ["-VisionModelOverride", req.vision_model_override.strip()]
    if req.headed:
        cmd.append("-Headed")
    if req.dry_run:
        cmd.append("-DryRun")

    env = os.environ.copy()
    env["TEMP"] = r"D:\Temp"
    env["TMP"] = r"D:\Temp"
    env["PLAYWRIGHT_BROWSERS_PATH"] = r"E:\DevCaches\playwright"

    log_path = run_dir / "dispatcher.log"
    with log_path.open("a", encoding="utf-8") as fh:
        proc = subprocess.Popen(
            cmd, cwd=r"E:\Tools", env=env, stdout=fh, stderr=fh,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    return {
        "ok": True,
        "run_id": run_id,
        "pid": proc.pid,
        "status": "dispatched",
        "state_dir": str(run_dir),
        "status_url": f"http://127.0.0.1:8771/dispatch/runs/{run_id}",
        "stream_url": f"http://127.0.0.1:8771/dispatch/stream/{run_id}",
    }


@router.get("/runs")
def list_dispatch_runs(limit: int = 20) -> dict[str, Any]:
    dirs = sorted((p for p in RUNS_DIR.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    items = []
    for d in dirs[: max(1, min(limit, 100))]:
        s = _read_json(d / "summary.json") or {}
        items.append({
            "run_id": d.name,
            "status": s.get("status", "initializing"),
            "duration_ms": s.get("durationMs"),
            "openclaw_endpoint": s.get("openClawEndpoint"),
            "browser_endpoint": s.get("browserEndpoint"),
            "browser_vision_ready": s.get("browserVisionReady"),
        })
    return {"ok": True, "runs": items}


@router.get("/runs/{run_id}")
def get_dispatch_run(run_id: str) -> dict[str, Any]:
    run_dir = _safe_run_dir(run_id)
    if not run_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    events = []
    ev_path = run_dir / "events.jsonl"
    if ev_path.is_file():
        for line in ev_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip():
                try:
                    events.append(json.loads(line))
                except Exception:
                    pass
    return {
        "ok": True,
        "run_id": run_id,
        "summary": _read_json(run_dir / "summary.json"),
        "openclaw": _read_json(run_dir / "openclaw.json"),
        "magnitude_browser": _read_json(run_dir / "magnitude_browser.json"),
        "events": events,
    }


@router.get("/stream/{run_id}")
async def stream_dispatch_run(run_id: str):
    run_dir = _safe_run_dir(run_id)
    if not run_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    ev_path = run_dir / "events.jsonl"
    sum_path = run_dir / "summary.json"

    async def event_gen():
        sent = 0
        deadline = time.time() + 240
        while time.time() < deadline:
            if ev_path.is_file():
                lines = ev_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                while sent < len(lines):
                    yield f"data: {lines[sent]}\n\n"
                    sent += 1
            summary = _read_json(sum_path)
            if isinstance(summary, dict) and summary.get("status") not in (None, "running"):
                yield f"event: summary\ndata: {json.dumps(summary)}\n\n"
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.post("/parallel")
def start_parallel_dispatch(req: ParallelDispatchRequest) -> dict[str, Any]:
    if _brain is None:
        raise HTTPException(status_code=503, detail="Brain not attached.")
    brain = _brain
    if not DISPATCHER_PS1.is_file():
        raise HTTPException(status_code=500, detail=f"Dispatcher missing: {DISPATCHER_PS1}")
    if not req.openclaw_task.strip() and not req.magnitude_task.strip() and not req.dry_run:
        raise HTTPException(status_code=400, detail="Provide magnitude_task or dry_run=true.")
    if req.openclaw_task.strip() and not shutil.which("openclaw"):
        raise HTTPException(status_code=400, detail="OpenClaw is not installed; use magnitude_task.")
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    res = brain.acp.request_approval(
        "Parallel dispatch (Magnitude)", "dispatch",
        {"run_id": run_id, "openclaw_task": req.openclaw_task, "magnitude_task": req.magnitude_task,
         "magnitude_url": req.magnitude_url, "dry_run": req.dry_run},
        lambda: _launch_dispatch(req, run_id),
    )
    return {"ok": True, "run_id": run_id, **res,
            "status_url": f"http://127.0.0.1:8771/dispatch/runs/{run_id}",
            "stream_url": f"http://127.0.0.1:8771/dispatch/stream/{run_id}"}
