"""Tests for proxy_1339.py using a fake in-process upstream server."""

import http.client
import http.server
import importlib.util
import json
import threading
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "proxy_1339", Path(__file__).resolve().parent.parent / "proxy_1339.py"
)
proxy = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(proxy)


class FakeUpstream(http.server.BaseHTTPRequestHandler):
    seen_bodies: list = []
    mode = "ok"

    def log_message(self, *args):
        return

    def do_GET(self):
        body = json.dumps({"data": [{"id": "fake"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        FakeUpstream.seen_bodies.append(json.loads(raw))
        if FakeUpstream.mode == "error":
            body = b'{"error": "model not found"}'
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b"data: one\n\n")
        self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.close_connection = True


class ProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        proxy.UPSTREAM_BASE = f"http://127.0.0.1:{cls.upstream.server_port}"
        proxy.MODEL = "test-model"
        cls.server = proxy.make_server("127.0.0.1", 0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for srv in (cls.server, cls.upstream):
            srv.shutdown()
            srv.server_close()

    def setUp(self):
        FakeUpstream.seen_bodies = []
        FakeUpstream.mode = "ok"

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=5
        )
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data

    def test_health(self):
        status, data = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["status"], "ok")

    def test_models_passthrough(self):
        status, data = self.request("GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["data"][0]["id"], "fake")

    def test_chat_rewrites_model_and_streams(self):
        payload = json.dumps({"model": "anything", "stream": True}).encode()
        status, data = self.request("POST", "/v1/chat/completions", payload)
        self.assertEqual(status, 200)
        self.assertIn(b"[DONE]", data)
        self.assertEqual(FakeUpstream.seen_bodies[0]["model"], "test-model")

    def test_invalid_json_is_400(self):
        status, _ = self.request("POST", "/v1/chat/completions", b"{nope")
        self.assertEqual(status, 400)

    def test_non_object_json_is_400(self):
        status, _ = self.request("POST", "/v1/chat/completions", b"[1, 2]")
        self.assertEqual(status, 400)

    def test_empty_body_is_400(self):
        status, _ = self.request("POST", "/v1/chat/completions")
        self.assertEqual(status, 400)

    def test_oversized_body_is_413(self):
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=5
        )
        conn.putrequest("POST", "/v1/chat/completions")
        conn.putheader("Content-Length", str(proxy.MAX_BODY_BYTES + 1))
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 413)
        conn.close()

    def test_upstream_error_status_is_preserved(self):
        FakeUpstream.mode = "error"
        status, data = self.request("POST", "/v1/chat/completions", b'{"a": 1}')
        self.assertEqual(status, 404)
        self.assertIn("model not found", json.loads(data)["error"])

    def test_unknown_path_is_404(self):
        self.assertEqual(self.request("GET", "/nope")[0], 404)
        self.assertEqual(self.request("POST", "/nope", b"{}")[0], 404)

    def test_unreachable_upstream_is_502(self):
        saved = proxy.UPSTREAM_BASE
        proxy.UPSTREAM_BASE = "http://127.0.0.1:1"
        try:
            status, _ = self.request("POST", "/v1/chat/completions", b'{"a": 1}')
        finally:
            proxy.UPSTREAM_BASE = saved
        self.assertEqual(status, 502)

    def test_rewrite_chat_body(self):
        out = json.loads(proxy.rewrite_chat_body(b'{"model": "x", "n": 1}', "m"))
        self.assertEqual(out, {"model": "m", "n": 1})
        with self.assertRaises(ValueError):
            proxy.rewrite_chat_body(b"\xff", "m")


if __name__ == "__main__":
    unittest.main()
