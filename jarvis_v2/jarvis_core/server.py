from __future__ import annotations
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import uvicorn

from . import config, ops_reports, telemetry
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

# /ask runs the brain on a worker thread and waits at most ASK_TIMEOUT_S. Windows has no
# signal.SIGALRM, so a thread future is the portable way to bound the wait. A timed-out
# brain call keeps running in its worker until it returns; the client is answered now.
ASK_TIMEOUT_S = float(os.environ.get("JARVIS_ASK_TIMEOUT", "45"))
_ASK_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jarvis-ask")


@app.post("/ask")
def ask(req: AskRequest):
    q = (req.prompt or req.message or req.query or "").strip()
    if q:
        _append_history("YOU", q)
    future = _ASK_POOL.submit(brain.ask, q, reset_session=req.reset_session, model=req.model, mode=req.mode)
    try:
        res = future.result(timeout=ASK_TIMEOUT_S)
    except FutureTimeout:
        future.cancel()
        reply = f"Request timed out after {ASK_TIMEOUT_S:g} seconds. Please try again or shorten the prompt."
        _append_history("JARVIS", reply, {"backend": "timeout"})
        return JSONResponse(status_code=504, content={
            "ok": False, "backend": "timeout", "error": "timeout", "timeout_s": ASK_TIMEOUT_S,
            "reply": reply, "tools_used": [],
        })
    except Exception as exc:  # brain.ask normally catches its own errors; this is the backstop
        error = f"{type(exc).__name__}: {str(exc)[:200]}"
        _append_history("JARVIS", f"[error] {error}", {"backend": "error"})
        return JSONResponse(status_code=500, content={
            "ok": False, "backend": "error", "error": error, "reply": f"JARVIS error: {error}", "tools_used": [],
        })
    _append_history(
        "JARVIS",
        res.get("reply", ""),
        {"backend": res.get("backend"), "tools": res.get("tools_used", [])},
    )
    return res


@app.get("/projects-audit")
def projects_audit():
    return ops_reports.projects_audit()


MAX_JSON_BODY = 16 * 1024


def _bad_request(error: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=400, content={"ok": False, "error": error, **extra})


async def _read_json_object(request: Request, allowed: set[str]) -> tuple[dict | None, JSONResponse | None]:
    """Parse a small JSON object body. Anything malformed, oversized or unexpected is a 400."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_JSON_BODY:
                return None, _bad_request(f"Body too large (limit {MAX_JSON_BODY} bytes).")
        except ValueError:
            return None, _bad_request("Invalid Content-Length header.")
    raw = await request.body()
    if len(raw) > MAX_JSON_BODY:
        return None, _bad_request(f"Body too large (limit {MAX_JSON_BODY} bytes).")
    if not raw.strip():
        return None, _bad_request("Empty body; a JSON object is required.")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None, _bad_request("Body is not valid JSON.")
    if not isinstance(data, dict):
        return None, _bad_request("Body must be a JSON object.")
    unknown = sorted(set(data) - allowed)
    if unknown:
        return None, _bad_request(f"Unknown field(s): {', '.join(unknown)}.")
    return data, None


OPTIMIZE_ACTIONS = ("bak_report", "digest_labels", "full_report")


@app.post("/projects-optimize")
async def projects_optimize(request: Request):
    """Report-only optimizer. It never deletes *.bak files and never runs sync_all."""
    data, err = await _read_json_object(request, {"action", "repos"})
    if err:
        return err
    action = data.get("action")
    if action not in OPTIMIZE_ACTIONS:
        return _bad_request(f"'action' is required and must be one of: {', '.join(OPTIMIZE_ACTIONS)}.",
                            allowed_actions=list(OPTIMIZE_ACTIONS))
    repos = ops_reports.discover_git_repos()
    wanted = data.get("repos")
    if wanted is not None:
        if (not isinstance(wanted, list) or not 0 < len(wanted) <= 50
                or not all(isinstance(r, str) and 0 < len(r) <= 100 for r in wanted)):
            return _bad_request("'repos' must be a list of 1-50 repo names.")
        known = {r["name"].lower(): r for r in repos}
        missing = sorted({r for r in wanted if r.lower() not in known})
        if missing:
            return _bad_request(f"Unknown repo(s): {', '.join(missing)}.", known_repos=sorted(r["name"] for r in repos))
        repos = [known[r.lower()] for r in dict.fromkeys(wanted)]

    out: dict = {"ok": True, "action": action, "mode": "report-only", "deleted": 0,
                 "repos": [r["name"] for r in repos]}
    if action in ("bak_report", "full_report"):
        out["bak_report"] = await run_in_threadpool(ops_reports.bak_report, repos)
    if action in ("digest_labels", "full_report"):
        labels = await run_in_threadpool(ops_reports.digest_labels)
        conflicts = await run_in_threadpool(ops_reports.scan_label_conflicts)
        out["digest_watchdog"] = {"labels": labels, "label_conflicts": conflicts,
                                  "labels_clean": not conflicts}
    return out


@app.post("/email-report")
async def email_report(request: Request):
    """Send a FLEET/PROJ/CMD/OPS report to the single authorized recipient.

    Always returns {"ok", "sent", "message_id", "error"}. A recipient cannot be chosen by the
    caller; dry_run checks the configuration and never sends.
    """
    data, err = await _read_json_object(request, {"source", "subject", "body", "dry_run"})
    if err:
        return _email_error(err)
    source = str(data.get("source", "")).strip().upper()
    subject = data.get("subject", "")
    body = data.get("body", "")
    dry_run = data.get("dry_run", False)
    if source not in ops_reports.REPORT_SOURCES:
        return _email_error(_bad_request(f"'source' must be one of: {', '.join(sorted(ops_reports.REPORT_SOURCES))}."))
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 200:
        return _email_error(_bad_request("'subject' must be a non-empty string of at most 200 characters."))
    if not isinstance(body, str) or not body.strip():
        return _email_error(_bad_request("'body' must be a non-empty string."))
    if not isinstance(dry_run, bool):
        return _email_error(_bad_request("'dry_run' must be true or false."))
    subject = " ".join(subject.split())  # no header injection via CR/LF
    issues = ops_reports.digest_label_issues(subject + "\n" + body)
    if issues:
        return _email_error(_bad_request("Report violates the digest label policy: " + "; ".join(issues) + "."))
    return await run_in_threadpool(ops_reports.send_report, source, subject, body, dry_run)


def _email_error(resp: JSONResponse) -> JSONResponse:
    """Re-shape a 400 into the email contract: {"ok", "sent", "message_id", "error"}."""
    error = json.loads(resp.body).get("error")
    return JSONResponse(status_code=400, content={"ok": False, "sent": False, "message_id": None, "error": error})


def main():
    uvicorn.run(app, host=config.JARVIS_HOST, port=config.JARVIS_PORT, log_level="warning")


if __name__ == "__main__":
    main()
