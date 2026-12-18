from __future__ import annotations
import json
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel
import uvicorn

from . import config, telemetry
from .brain import JarvisBrain
from . import parallel_router
from .parallel_router import router as dispatch_router

brain = JarvisBrain()
parallel_router._brain = brain

@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield

app = FastAPI(title="JARVIS v2 Chief of Staff", version="2.2.0", lifespan=lifespan)
app.include_router(dispatch_router)
class AskRequest(BaseModel):
    prompt: str = ""
    message: str = ""
    query: str = ""
    reset_session: bool = False
    model: str | None = None
    mode: str | None = None

def _append_history(role: str, text: str, meta: dict | None = None) -> None:
    entry: dict = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "role": role, "text": text}
    if meta:
        entry["meta"] = meta
    with config.HISTORY_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

def _read_history(limit: int = 40) -> list[dict]:
    if not config.HISTORY_FILE.exists():
        return []
    out = []
    for line in config.HISTORY_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out

@app.get("/health")
def health():
    acp = brain.acp.status()
    return {
        "ok": True,
        "version": "2.2.0",
        "brain": "freellmapi_3001",
        "studio_acp_source": acp["studio_acp_source"],
        "studio_acp_entry": acp["studio_acp_entry"],
        "acp_alive": acp["alive"],
        "acp_session": acp["session_id"],
        "acp_error": acp["last_error"],
    }

@app.get("/acp/status")
def acp_status():
    return brain.acp.status()

@app.post("/acp/reconnect")
def acp_reconnect():
    try:
        brain.acp.ensure_started(reset_session=True)
        return {"ok": True, **brain.acp.status()}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}

@app.get("/acp/models")
def acp_models():
    """Models and modes (agents / reasoning presets) OpenCode offers for runtime selection."""
    try:
        brain.acp.ensure_started()
        return {"ok": True, **brain.acp.catalog()}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", **brain.acp.catalog()}

class SelectRequest(BaseModel):
    model: str | None = None
    mode: str | None = None

@app.post("/acp/select")
def acp_select(req: SelectRequest):
    try:
        return brain.acp.select(model=req.model, mode=req.mode)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}

@app.get("/state")
@app.get("/telemetry")
def state():
    s = telemetry.get_system_briefing()
    s["opencode_acp"] = brain.acp.status()
    return s

@app.get("/history")
def history(limit: int = 40):
    return {"entries": _read_history(limit)}

@app.post("/sync-wires")
def sync_wires():
    adb_res = telemetry.reconnect_adb_fleet()
    brief = telemetry.get_system_briefing()
    acp = brain.acp.status()
    summary = (
        f"Wires synced | Brain=FreeLLMAPI :3001 | "
        f"RAM free: {brief['ram_available_gb']} GB | Active: {brief['active_ports']} | "
        f"Retired clean: {brief['retired_ports_all_closed']}"
    )
    _append_history("WIRES", summary)
    return {"ok": True, "summary": summary, "adb": adb_res, "acp": acp, "state": brief}

@app.get("/approvals")
def list_approvals():
    return {"approvals": brain.acp.list_approvals()}

@app.post("/approve/{ticket_id}")
def approve_ticket(ticket_id: str):
    return brain.acp.resolve_approval(ticket_id, approve=True)

@app.post("/deny/{ticket_id}")
def deny_ticket(ticket_id: str):
    return brain.acp.resolve_approval(ticket_id, approve=False)

@app.post("/ask")
def ask(req: AskRequest):
    q = (req.prompt or req.message or req.query or "").strip()
    if q:
        _append_history("YOU", q)
    res = brain.ask(q, reset_session=req.reset_session, model=req.model, mode=req.mode)
    _append_history(
        "JARVIS",
        res.get("reply", ""),
        {"backend": res.get("backend"), "tools": res.get("tools_used", [])},
    )
    return res

def main():
    uvicorn.run(app, host=config.JARVIS_HOST, port=config.JARVIS_PORT, log_level="warning")

if __name__ == "__main__":
    main()

