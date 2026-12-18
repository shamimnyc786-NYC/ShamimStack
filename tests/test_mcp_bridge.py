"""Tests for mcp/shamimstack_mcp.py: configuration handling and failure modes."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import httpx

    import mcp  # noqa: F401
except ImportError:  # optional dependencies, not part of the project install
    httpx = None

_PATH = Path(__file__).resolve().parent.parent / "mcp" / "shamimstack_mcp.py"
bridge = None
if httpx is not None:
    _SPEC = importlib.util.spec_from_file_location("shamimstack_mcp", _PATH)
    bridge = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(bridge)

_VARS = (
    "SHAMIMSTACK_ANDROID_PROJECT_DIR",
    "SHAMIMSTACK_LAB_DIR",
    "SHAMIMSTACK_BACKUPS_DIR",
    "SHAMIMSTACK_RCLONE_REMOTE",
)


@unittest.skipIf(bridge is None, "mcp and httpx are not installed")
class BridgeTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in _VARS:
            os.environ.pop(name, None)

    def test_unconfigured_tools_report_the_variable_to_set(self):
        for fn, var in (
            (bridge.android_project_status, "SHAMIMSTACK_ANDROID_PROJECT_DIR"),
            (bridge.heretic_lab_status, "SHAMIMSTACK_LAB_DIR"),
        ):
            result = fn()
            self.assertFalse(result["configured"])
            self.assertIn(var, result["error"])

    def test_missing_directory_is_reported_not_raised(self):
        os.environ["SHAMIMSTACK_LAB_DIR"] = str(
            Path(tempfile.gettempdir()) / "nope-xyz"
        )
        result = bridge.heretic_lab_status()
        self.assertTrue(result["configured"])
        self.assertFalse(result["exists"])

    def test_local_properties_secrets_are_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "local.properties").write_text(
                "# c\nsdk.dir=somewhere\napi_key=abc123\nAUTH_TOKEN=zzz\n"
            )
            os.environ["SHAMIMSTACK_ANDROID_PROJECT_DIR"] = tmp
            with mock.patch.object(bridge, "_run_cmd", return_value={"stdout": "main"}):
                result = bridge.android_project_status()
        props = result["local_properties_safe"]
        self.assertIn("api_key=<REDACTED>", props)
        self.assertIn("AUTH_TOKEN=<REDACTED>", props)
        self.assertIn("sdk.dir=somewhere", props)
        self.assertNotIn("abc123", str(result))
        self.assertNotIn("zzz", str(result))

    def test_lab_status_lists_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "models").mkdir()
            Path(tmp, "models", "m1").mkdir()
            Path(tmp, "runs").mkdir()
            Path(tmp, "runs", "a.json").write_text("{}")
            os.environ["SHAMIMSTACK_LAB_DIR"] = tmp
            result = bridge.heretic_lab_status()
        self.assertEqual(result["models"], ["m1"])
        self.assertEqual(result["latest_benchmark_run"], "a.json")
        self.assertFalse(result["venv_python_exists"])

    def test_ollama_down_returns_error_dict(self):
        with mock.patch.object(bridge, "OLLAMA_URL", "http://127.0.0.1:1"):
            result = bridge.ollama_models()
        self.assertFalse(result["reachable"])
        self.assertIn("error", result)

    def test_rclone_needs_both_settings(self):
        with mock.patch.object(bridge, "_run_cmd", return_value={"stdout": ""}) as run:
            result = bridge.rclone_backups_dry_run()
            self.assertFalse(result["configured"])
            self.assertEqual(run.call_count, 1)  # only listremotes, no copy

    def test_run_cmd_handles_missing_binary(self):
        result = bridge._run_cmd(["definitely-not-a-real-binary-xyz"])
        self.assertEqual(result["exit_code"], 127)


if __name__ == "__main__":
    unittest.main()
