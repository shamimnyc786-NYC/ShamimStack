"""Local OpenAI-compatible proxy: forwards :1339 requests to an Ollama server.

Every chat request is rewritten to use one configured model, so clients that
ask for any model name get the fast local one.

Configuration (all optional, environment variables):
  SHAMIMSTACK_PROXY_HOST     bind address, default 127.0.0.1
  SHAMIMSTACK_PROXY_PORT     listen port, default 1339
  SHAMIMSTACK_PROXY_MODEL    model name sent upstream, default qwen3.5:4b
  OLLAMA_URL                 Ollama base URL, default http://127.0.0.1:11434
  SHAMIMSTACK_PROXY_TIMEOUT  upstream timeout in seconds, default 90
"""

from __future__ import annotations

import http.server
import json
import os
import socket
import urllib.error
import urllib.request

MAX_BODY_BYTES = 8 * 1024 * 1024
CHUNK_BYTES = 8192


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


HOST = os.environ.get("SHAMIMSTACK_PROXY_HOST", "127.0.0.1")
PORT = _env_int("SHAMIMSTACK_PROXY_PORT", 1339)
MODEL = os.environ.get("SHAMIMSTACK_PROXY_MODEL", "qwen3.5:4b")
UPSTREAM_BASE = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
TIMEOUT = float(_env_int("SHAMIMSTACK_PROXY_TIMEOUT", 90))


def rewrite_chat_body(raw: bytes, model: str) -> bytes:
    """Return the request body with its model replaced. Raises ValueError."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Request body is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object.")
    data["model"] = model
    return json.dumps(data).encode("utf-8")


class ProxyHandler(http.server.BaseHTTPRequestHandler):
    # Needed so streamed (chunked) replies are framed correctly.
    protocol_version = "HTTP/1.1"

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _upstream(self, path: str, body: bytes | None) -> None:
        req = urllib.request.Request(
            UPSTREAM_BASE + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST" if body is not None else "GET",
        )
        try:
            resp = urllib.request.urlopen(req, timeout=TIMEOUT)  # noqa: S310
        except urllib.error.HTTPError as exc:
            # Pass the upstream error through with its real status code.
            detail = exc.read().decode("utf-8", errors="replace")[:2000]
            self._send_json(exc.code, {"error": detail or exc.reason})
            return
        except (socket.timeout, TimeoutError):
            self._send_json(504, {"error": "Upstream timed out."})
            return
        except (urllib.error.URLError, OSError) as exc:
            self._send_json(502, {"error": f"Upstream unreachable: {exc}"})
            return

        with resp:
            self.send_response(resp.status)
            self.send_header(
                "Content-Type", resp.headers.get("Content-Type", "application/json")
            )
            # Relay as chunked so server-sent events stream through unbuffered.
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                while True:
                    chunk = resp.read1(CHUNK_BYTES)
                    if not chunk:
                        break
                    self.wfile.write(f"{len(chunk):x}\r\n".encode())
                    self.wfile.write(chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                # Client went away or upstream stalled mid-stream.
                self.close_connection = True

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            # The body is left unread, so the connection cannot be reused.
            self.close_connection = True
            self._send_json(404, {"error": "Not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            self.close_connection = True
            self._send_json(400, {"error": "Invalid Content-Length."})
            return
        if length <= 0:
            self._send_json(400, {"error": "Empty request body."})
            return
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            self._send_json(413, {"error": "Request body too large."})
            return
        try:
            body = rewrite_chat_body(self.rfile.read(length), MODEL)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._upstream("/v1/chat/completions", body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(
                200, {"status": "ok", "model": MODEL, "upstream": UPSTREAM_BASE}
            )
        elif self.path == "/v1/models":
            self._upstream("/v1/models", None)
        else:
            self._send_json(404, {"error": "Not found."})

    def log_message(self, format, *args) -> None:
        return


def make_server(host: str = HOST, port: int = PORT) -> http.server.ThreadingHTTPServer:
    server = http.server.ThreadingHTTPServer((host, port), ProxyHandler)
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    server = make_server()
    print(f"Proxying {HOST}:{PORT} to {UPSTREAM_BASE} (model {MODEL})...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
