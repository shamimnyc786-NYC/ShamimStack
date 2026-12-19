"""Offline regression tests. Run directly, or pipe into the telemetry image."""
import http.client
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch


class TelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        env = patch.dict(os.environ, SHAMIMSTACK_DATA_DIR=str(Path(tmp.name) / "state"),
                         SHAMIMSTACK_API_TOKEN=os.urandom(24).hex())
        env.start()
        cls.addClassCleanup(env.stop)
        import hud_engine as hud
        import local_delegate
        # Stub the delegate's provider probes. HTTP clients still use real loopback
        # sockets to exercise the handlers on the test server's ephemeral port.
        provider_network = patch.object(local_delegate, "socket", create=True)
        provider_network.start()
        cls.addClassCleanup(provider_network.stop)
        if hud.BASE_DIR != Path(tmp.name) / "state" or local_delegate.ROOT != hud.BASE_DIR:
            raise RuntimeError("test data is not isolated")
        cls.hud = hud
        import chatgpt_relay as relay
        cls.relay = relay
        def close_logs():
            for diag in (relay.DIAGNOSTICS, hud.DIAGNOSTICS, local_delegate.DIAGNOSTICS):
                for handler in diag.logger.handlers[:]:
                    diag.logger.removeHandler(handler)
                    handler.close()
        cls.addClassCleanup(close_logs)
        def drain_ask_jobs():
            with hud._ASK_JOBS_LOCK:
                futures = [item["future"] for item in hud._ASK_JOBS.values()]
            for future in futures:
                try:
                    future.result(timeout=5)
                except Exception:
                    pass
        cls.addClassCleanup(drain_ask_jobs)
        cls.server = hud.ThreadingHTTPServer(("127.0.0.1", 0), hud.Handler)
        cls.addClassCleanup(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def request(self, path, body=None, **headers):
        conn = http.client.HTTPConnection(str(self.server.server_address[0]), int(self.server.server_address[1]), timeout=5)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_readiness(self):
        with patch.object(self.hud.engine, "last_sample", None):
            self.assertEqual(self.request("/health")[0], 200)
            self.assertEqual(self.request("/ready")[0], 503)
            self.hud.engine.last_sample = time.monotonic()
            self.assertEqual(self.request("/ready")[0], 200)
            self.hud.engine.last_sample -= 31
            self.assertEqual(self.request("/ready")[0], 503)

    def test_ask_async_uses_bounded_queue_and_ask_stays_sync(self):
        hud = self.hud
        self.assertIsNot(hud._ASK_JOBS, hud._ASK_SYNC_JOBS)
        # Owner decision: plain /ask answers synchronously; the queued contract lives on /ask-async.
        status, reply = self.request("/ask", json.dumps({"prompt": "sync test"}))
        self.assertEqual(status, 200)
        self.assertEqual(reply.get("status"), "done")
        self.assertIn("reply", reply)
        with patch.object(hud.engine, "ask_ai", return_value="async test reply"):
            status, accepted = self.request("/ask-async", json.dumps({"prompt": "async test"}))
            self.assertEqual(status, 202)
            self.assertEqual(accepted["status"], "queued")
            self.assertEqual(self.request("/ask/status?job_id=" + accepted["job_id"])[0], 404)
            deadline = time.monotonic() + 3
            result = {}
            while time.monotonic() < deadline:
                status, result = self.request("/ask-status/" + accepted["job_id"])
                if result.get("status") == "complete":
                    break
                time.sleep(0.02)
            self.assertEqual(result.get("reply"), "async test reply")

    def test_execute_safe_plan_rejects_malformed_requests(self):
        import jarvis_live_probes
        auth = "Bearer " + os.environ["SHAMIMSTACK_API_TOKEN"]
        bad = ["", "not json", "[]", "{}", '{"steps": "c_drive_enforce"}', '{"steps": []}',
               '{"steps": [1]}', '{"steps": ["rm_rf_everything"]}']
        with patch.object(jarvis_live_probes, "execute_safe_plan") as executor:
            for body in bad:
                status, payload = self.request("/execute-safe-plan", body, Authorization=auth)
                self.assertEqual(status, 400, body)
                self.assertFalse(payload["ok"])
            executor.assert_not_called()
            executor.return_value = {"ok": True, "reply": "done"}
            status, _ = self.request("/execute-safe-plan", '{"steps": ["git_snapshot"]}', Authorization=auth)
            self.assertEqual(status, 200)
            executor.assert_called_once_with(["git_snapshot"])

    def test_qwen_router_falls_back_to_local_freellm(self):
        hud = self.hud
        calls = []

        def ollama(*args, **kwargs):
            calls.append("ollama")
            return ""

        def standalone(*args, **kwargs):
            calls.append("1339")
            raise TimeoutError()

        def freellm(*args, **kwargs):
            calls.append("3001")
            return "fallback reply"

        with patch.object(hud, "_uq_chat_ollama", side_effect=ollama), \
             patch.object(hud, "_uq_chat_openai_1339", side_effect=standalone), \
             patch.object(hud, "_uq_chat_freellm", side_effect=freellm):
            result = hud.ask_jarvis_qwen_uncensored("fallback test")

        self.assertTrue(result["ok"])
        self.assertEqual(result["backend"], "freellmapi_3001")
        self.assertEqual(result["reply"], "fallback reply")
        self.assertEqual(calls, ["3001"])

    def test_controls(self):
        initial = self.hud.engine.auto_heal_enabled
        for path in ("/approve", "/dismiss", "/toggle-heal", "/sync-wires", "/delegate", "/ask"):
            self.assertEqual(self.request(path, "{}", Origin="https://example.invalid")[0], 403)
        self.assertEqual(self.request("/ask/status?job_id=missing", Origin="https://example.invalid")[0], 403)
        for body in ("{", "null", "[]"):
            self.assertEqual(self.request("/toggle-heal", body)[0], 400)
        self.assertEqual(initial, self.hud.engine.auto_heal_enabled)
        auth = "Bearer " + os.environ["SHAMIMSTACK_API_TOKEN"]
        self.assertEqual(self.request("/ask", "{}", Origin="null", Authorization=auth)[0], 400)

    def test_control_boundaries(self):
        for path in ("/shutdown", "/digest-recovery", "/approve", "/toggle-heal", "/dismiss", "/sync-wires"):
            self.assertEqual(self.request(path, "{}")[0], 403)
        with patch.object(self.hud, "ask_jarvis_gold") as route:
            self.assertEqual(self.request("/ask-sync", json.dumps({"prompt":"x"*24001}))[0], 413)
            route.assert_not_called()

    def test_chat_uses_local_ledger(self):
        with patch.object(self.hud, "remonitor_digest_watchdog") as recovery, patch("local_delegate.infer", return_value={"message":{"content":"local"}}) as provider:
            result = self.hud.ask_jarvis_gold("explain digest")
            self.assertEqual(result["reply"], "local")
            self.assertTrue(result["task_id"])
            self.assertEqual(provider.call_count, 1)
            recovery.assert_not_called()
            self.assertFalse(self.hud.ask_jarvis_gold("x"*20000)["ok"])
            self.assertEqual(provider.call_count, 1)

    def test_approval_replay(self):
        import time
        auth = "Bearer " + os.environ["SHAMIMSTACK_API_TOKEN"]
        action = dict(id="restart_ollama", nonce="one", issued=time.monotonic())
        body = json.dumps(action)
        with patch.object(self.hud.engine, "pending_approval", action), patch.object(self.hud.engine, "approve_action", return_value="approved") as approve:
            self.assertEqual(self.request("/approve", "{}", Authorization=auth)[0], 409)
            self.assertEqual(self.request("/approve", body, Authorization=auth)[0], 200)
            self.assertEqual(self.request("/approve", body, Authorization=auth)[0], 409)
            approve.assert_called_once()

    def test_delegation(self):
        body = json.dumps({"task": "test", "context": "x" * 10000, "token_budget": 2048})
        answer = {"choices": [{"message": {"content": "ok"}}], "message": {"content": "ok"}}
        with patch("local_delegate.infer", return_value=answer) as infer:
            status, data = self.request("/delegate", body)
            self.assertEqual(status, 200)
            self.assertTrue(data["compacted"])
            self.assertEqual(data["backend"], "3001")
            self.assertTrue(infer.call_args.args[2]["model"])
            self.assertEqual(self.request("/delegate", body)[0], 409)
            self.assertEqual(infer.call_count, 1)
        self.assertTrue((self.hud.BASE_DIR / "orchestrator.sqlite3").exists())

    def test_full_window_retraining(self):
        hud = self.hud
        self.assertTrue(hud.HAS_SKLEARN, "install requirements.lock to run ML regressions")
        engine = hud.TelemetryEngine()
        engine.window.clear()
        row = [1, 2, 3, 4, 5]
        engine.window.extend([row] * (engine.window.maxlen or 0))
        with patch.object(engine, "_save_ml_state"):
            engine._score_sample(row)
            self.assertIsInstance(engine.model, hud.IsolationForest)
        engine.model = None
        with patch.object(hud, "IsolationForest") as forest, patch.object(engine, "_save_ml_state") as save:
            model = forest.return_value
            model.decision_function.return_value = [0.1]
            for _ in range(20):
                self.assertEqual(engine._score_sample(row), (97, "NOMINAL"))
            self.assertEqual(model.fit.call_count, 1)
            self.assertEqual(save.call_count, 1)
            engine._score_sample(row)
            self.assertEqual(model.fit.call_count, 2)
            self.assertEqual(model.decision_function.call_count, 21)
            self.assertEqual(save.call_count, 2)

    def test_state(self):
        p = self.hud.ML_STATE_PATH
        p.write_text('{"window":[[1,2,3,4,5]],"ewma_cpu":5}', encoding="utf-8")
        self.assertEqual(len(self.hud.TelemetryEngine().window), 1)
        p.write_text('{"window":[[1,2,3,4,5]],"ewma_cpu":NaN}', encoding="utf-8")
        self.assertEqual(len(self.hud.TelemetryEngine().window), 0)

    def test_local_reads_and_metrics(self):
        auth = "Bearer " + os.environ["SHAMIMSTACK_API_TOKEN"]
        for path in ("/history", "/telemetry", "/metrics"):
            self.assertEqual(self.request(path, Origin="null")[0], 403)
            self.assertEqual(self.request(path, Host="foreign.invalid")[0], 403)
            self.assertEqual(self.request(path, Origin="null", Authorization=auth)[0], 200)
            self.assertEqual(self.request(path)[0], 200)
        rows = self.request("/metrics")[1]["responses"]
        self.assertTrue(any(r["endpoint"] == "/history" and r["status"] == 403 for r in rows))

    def test_parallel_snapshots(self):
        from concurrent.futures import ThreadPoolExecutor
        import local_delegate
        barrier = threading.Barrier(2)
        def infer(*args):
            barrier.wait(timeout=5)
            return {"message": {"content": "done"}}
        def submit(n):
            return self.request("/delegate", json.dumps({"task": f"parallel {n}"}))
        with patch.object(local_delegate, "infer", side_effect=infer), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, range(2)))
        with closing(sqlite3.connect(self.hud.BASE_DIR / "orchestrator.sqlite3")) as db:
            for status, data in results:
                self.assertEqual(status, 200)
                row = db.execute("SELECT state,tokens,compacted FROM task_context WHERE task_id=?",
                                 (data["task_id"],)).fetchone()
                self.assertEqual(row, ("done", data["tokens"], 0))

    def test_relay_admission(self):
        from concurrent.futures import ThreadPoolExecutor
        relay = self.relay
        started, release = threading.Event(), threading.Event()
        def forward(payload):
            started.set()
            release.wait(5)
            return {"ok": True, "status": 200}
        with relay.RelayServer(("127.0.0.1", 0), relay.RelayHandler, workers=1) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            def post(body, headers):
                with closing(http.client.HTTPConnection(str(server.server_address[0]), int(server.server_address[1]), timeout=5)) as conn:
                    conn.request("POST", "/v1/relay", body.encode("utf-8") if isinstance(body, str) else body, headers)
                    response = conn.getresponse()
                    response.read()
                    return response.status
            try:
                with patch.dict(os.environ, SHAMIMSTACK_RELAY_TOKEN="unit-test"), patch.object(
                        relay, "_forward_to_chatgpt", side_effect=forward) as upstream:
                    auth = {"Authorization": "Bearer unit-test"}
                    # Wait for each rejected connection to release its one worker slot.
                    for body, headers, expected in [
                        ("{}", {}, 403), ("[]", auth, 400),
                        ("{}", dict(auth, **{"Content-Length":"invalid"}), 400),
                        ("", dict(auth, **{"Content-Length":str(relay.MAX_BODY + 1)}), 413)
                    ]:
                        self.assertEqual(post(body, headers), expected)
                        self.assertTrue(server.slots.acquire(timeout=2))
                        server.slots.release()
                    upstream.assert_not_called()
                    with ThreadPoolExecutor(1) as pool:
                        future = pool.submit(post, "{}", auth)
                        self.assertTrue(started.wait(2))
                        try:
                            self.assertEqual(post("{}", auth), 503)
                        finally:
                            release.set()
                        self.assertEqual(future.result(), 200)
                    upstream.assert_called_once()
            finally:
                release.set()
                server.shutdown()
                thread.join()

    def test_import_preserves_sqlite_and_existing_destinations(self):
        from stack_runtime import import_legacy_file
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "telemetry.db"
            new = Path(folder) / "new" / old.name
            with closing(sqlite3.connect(old)) as live:
                live.execute("PRAGMA journal_mode=WAL")
                live.execute("CREATE TABLE telemetry(n)")
                live.execute("INSERT INTO telemetry VALUES (42)")
                live.commit()
                import_legacy_file(old, new)
                live.execute("INSERT INTO telemetry VALUES (43)")
                live.commit()
                import_legacy_file(old, new)
            with closing(sqlite3.connect(new)) as migrated:
                self.assertEqual(migrated.execute("SELECT n FROM telemetry").fetchall(), [(42,)])

    def test_mcp_jarvis_ask_uses_sync_endpoint(self):
        import importlib.util
        import sys
        import types

        class _DummyMcp:
            def __init__(self, name):
                self.name = name

            def tool(self):
                return lambda fn: fn

        mcp_pkg = types.ModuleType("mcp")
        mcp_server = types.ModuleType("mcp.server")
        mcp_mcpserver = types.ModuleType("mcp.server.mcpserver")
        mcp_mcpserver.MCPServer = _DummyMcp

        mcp_path = Path(__file__).resolve().parent / "mcp" / "shamimstack_mcp.py"
        with patch.dict(sys.modules, {
            "mcp": mcp_pkg,
            "mcp.server": mcp_server,
            "mcp.server.mcpserver": mcp_mcpserver,
        }):
            spec = importlib.util.spec_from_file_location("shamimstack_mcp", mcp_path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

        base_url = f"http://{self.server.server_address[0]}:{self.server.server_address[1]}"
        with patch.object(mod, "BASE_URL", base_url), \
             patch.object(self.hud.engine, "ask_ai", return_value="sync mcp reply") as ask_ai:
            result = mod.jarvis_ask("mcp sync test")
        self.assertEqual(result, {"ok": True, "reply": "sync mcp reply"})
        ask_ai.assert_called_once_with("mcp sync test", None, None)


if __name__ == "__main__":
    unittest.main()
