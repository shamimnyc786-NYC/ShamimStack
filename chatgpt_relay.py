import datetime
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from local_delegate import load_routing
from stack_runtime import ROOT, Diagnostics, ObservedHandler, authorized, migrate_native_state

RELAY_HOST = "127.0.0.1"
RELAY_PORT = int(os.environ.get("CHATGPT_RELAY_PORT", "8773"))
AUDIT_PATH = ROOT / "chatgpt_relay_audit.jsonl"
CFG_PATH = ROOT / "ecosystem_sync.json"
MAX_BODY = 512 * 1024
DIAGNOSTICS = Diagnostics("relay", ("/health", "/metrics", "/delegate", "/v1/relay"))

def _load_cfg():
    if CFG_PATH.exists():
        try:
            return json.loads(CFG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            DIAGNOSTICS.error("config_read", error=type(exc).__name__)
    return {}

def _append_audit(record: dict):
    try:
        AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        record["timestamp"] = datetime.datetime.now().astimezone().isoformat()
        with AUDIT_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        DIAGNOSTICS.error("audit_write", error=type(exc).__name__)

def _call_openai_compat(base_url: str, api_key: str, model: str, payload: dict) -> dict:
    req_body = {
        "model": model,
        "temperature": 0.15,
        "messages": [
            {"role": "system", "content": "You are the ChatGPT Middleman Bridge for JARVIS. Return concise JSON with summary, severity, root_cause, and recommended_actions."},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    }
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(req_body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=35) as resp:
        raw = resp.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("provider response too large")
        parsed = json.loads(raw)
        content = (((parsed.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        if not content:
            raise RuntimeError("Empty completion returned")
        return {"ok": True, "status": 200, "route": base_url, "model": model, "reply": content}

def _forward_to_chatgpt(payload: dict) -> dict:
    cfg = _load_cfg().get("chatgpt_middleman", {})
    routes = []
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if openai_key:
        routes.append(((os.environ.get("OPENAI_BASE_URL") or cfg.get("upstream_base") or "https://api.openai.com/v1"), openai_key, (payload.get("model") or os.environ.get("CHATGPT_MODEL") or cfg.get("model") or "gpt-4.1-mini")))
    free_key = os.environ.get("FREELLMAPI_API_KEY", "").strip()
    if free_key:
        routes.append((os.environ.get("FREELLMAPI_BASE_URL", "http://127.0.0.1:3001/v1"), free_key, (payload.get("model") or "auto")))
    if 11434 in load_routing()["legacy_ports"]:
        routes.append(("http://127.0.0.1:11434/v1", "ollama", (payload.get("local_model") or "qwen35-9b-32k:latest")))

    errors = []
    for base_url, key, model in routes:
        try:
            return _call_openai_compat(base_url, key, model, payload)
        except urllib.error.HTTPError as he:
            errors.append(f"HTTP {he.code}")
            DIAGNOSTICS.error("upstream_http", status=he.code)
        except Exception as exc:
            errors.append(type(exc).__name__)
            DIAGNOSTICS.error("upstream_failure", error=type(exc).__name__)
    return {"ok": False, "status": 502, "route": "exhausted", "error": " | ".join(errors)}

class RelayServer(ThreadingHTTPServer):
    """Cap accepted workers before allocating handler threads, including slow readers."""
    def __init__(self, address, handler, workers=3):
        self.slots = threading.BoundedSemaphore(workers)
        super().__init__(address, handler)

    def process_request(self, request: socket.socket, client_address):  # type: ignore[override]
        request.settimeout(10)
        if not self.slots.acquire(blocking=False):
            try:
                DIAGNOSTICS.record("other", "admission", 503)
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nRetry-After: 1\r\n'
                                b'Content-Length: 0\r\nConnection: close\r\n\r\n')
                request.shutdown(socket.SHUT_WR)
                request.settimeout(0.05)
                drained = 0
                deadline = time.monotonic() + 0.1
                while drained < 8192 and time.monotonic() < deadline:
                    chunk = request.recv(min(4096, 8192 - drained))
                    if not chunk:
                        break
                    drained += len(chunk)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class RelayHandler(ObservedHandler):
    diagnostics = DIAGNOSTICS
    def log_message(self, format, *args):
        return
    def _send_json(self, code: int, body: dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path == "/metrics":
            if not authorized(self.headers, "SHAMIMSTACK_RELAY_TOKEN"):
                return self._send_json(403, {"ok": False, "error": "relay token required"})
            return self._send_json(200, DIAGNOSTICS.metrics())
        if self.path == "/health":
            self._send_json(200, {
                "ok": True,
                "service": "chatgpt-middleman-relay",
                "port": RELAY_PORT,
                "has_openai_key": bool(os.environ.get("OPENAI_API_KEY", "").strip()),
                "has_freellmapi_key": bool(os.environ.get("FREELLMAPI_API_KEY", "").strip()),
                "local_fallback": "http://127.0.0.1:11434/v1" if 11434 in load_routing()["legacy_ports"] else None,
            })
            return
        self._send_json(404, {"ok": False, "error": "Not found"})
    def do_POST(self):
        if self.path not in ("/v1/relay", "/delegate"):
            self._send_json(404, {"ok": False, "error": "Unknown endpoint"})
            return
        if not authorized(self.headers, "SHAMIMSTACK_RELAY_TOKEN"):
            return self._send_json(403, {"ok": False, "error": "relay token required"})
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            return self._send_json(400, {"ok": False, "error": "one decimal Content-Length required"})
        digits = lengths[0].lstrip("0") or "0"
        if len(digits) > len(str(MAX_BODY)) or int(digits) > MAX_BODY:
            return self._send_json(413, {"ok": False, "error": "body too large"})
        length = int(digits)
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("incomplete body")
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("expected object")
        except TimeoutError:
            return self._send_json(408, {"ok": False, "error": "body read timed out"})
        except (ValueError, RecursionError):
            self._send_json(400, {"ok": False, "error": "Malformed JSON"})
            return
        result = _forward_to_chatgpt(payload)
        _append_audit({"ok": result.get("ok", False), "status": result.get("status", 502)})
        self._send_json(200 if result.get("ok") else int(result.get("status", 502)), result)

if __name__ == "__main__":
    with RelayServer((RELAY_HOST, RELAY_PORT), RelayHandler) as server:
        migrate_native_state([Path(r"E:\Telemetry\JarvisLogs") / AUDIT_PATH.name])
        server.serve_forever()
