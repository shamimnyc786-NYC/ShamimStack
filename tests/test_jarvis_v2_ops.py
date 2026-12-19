"""Regression tests for JARVIS v2: /ask timeout, /projects-audit, /projects-optimize, /email-report.

The real brain (OpenCode ACP / FreeLLMAPI) is replaced by a fake, and port probes are stubbed,
so these run offline on any OS.
"""

import hashlib
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "jarvis_v2"))
os.environ.setdefault("JARVIS_LOG_DIR", tempfile.mkdtemp(prefix="jarvis_v2_test_logs_"))

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


class FakeBrain:
    delay = 0.0

    def __init__(self):
        self.acp = types.SimpleNamespace(status=lambda: {}, list_approvals=lambda: [])

    def ask(self, prompt, reset_session=False, model=None, mode=None):
        time.sleep(self.delay)
        return {"ok": True, "backend": "fake", "reply": f"echo: {prompt}", "tools_used": []}


fake_brain_mod = types.ModuleType("jarvis_core.brain")
fake_brain_mod.JarvisBrain = FakeBrain
sys.modules["jarvis_core.brain"] = fake_brain_mod

from jarvis_core import ops_reports, server  # noqa: E402

TEST_RECIPIENT = "reports@example.com"
PORTS_UP = {"active:jarvis": True, "active:freellmapi": True, "active:telemetry": True,
            "active:magnitude": True, "absent:openclaw": False}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(ops_reports, "probe_ports", lambda ports: {k: PORTS_UP.get(k, False) for k in ports})
    FakeBrain.delay = 0.0
    return TestClient(server.app)


@pytest.fixture
def workspaces(tmp_path, monkeypatch):
    (tmp_path / "Alpha" / ".git").mkdir(parents=True)
    (tmp_path / "Beta").mkdir()
    (tmp_path / "Beta" / ".git").write_text("gitdir: elsewhere\n")
    (tmp_path / "NotARepo").mkdir()
    (tmp_path / "Alpha" / "server.py.20261219-101500.bak").write_text("old")
    (tmp_path / "Alpha" / "keep.py").write_text("new")
    try:
        (tmp_path / "AlphaLink").symlink_to(tmp_path / "Alpha", target_is_directory=True)
    except OSError:
        pass  # symlinks need privileges on some Windows setups; dedupe is still covered by resolve()
    monkeypatch.setenv("JARVIS_WORKSPACES_ROOT", str(tmp_path))
    return tmp_path


# --- 1. /ask timeout -------------------------------------------------------------

def test_server_does_not_use_sigalrm():
    assert "signal.alarm" not in (ROOT / "jarvis_v2" / "jarvis_core" / "server.py").read_text(encoding="utf-8")


def test_ask_returns_brain_reply(client):
    r = client.post("/ask", json={"prompt": "hi"})
    assert r.status_code == 200
    assert r.json()["reply"] == "echo: hi"


def test_ask_timeout_returns_clean_json(client, monkeypatch):
    monkeypatch.setattr(server, "ASK_TIMEOUT_S", 0.2)
    FakeBrain.delay = 1.0
    r = client.post("/ask", json={"prompt": "slow"})
    assert r.status_code == 504
    body = r.json()
    assert body["ok"] is False and body["error"] == "timeout" and body["backend"] == "timeout"


# --- 2. /projects-audit ----------------------------------------------------------

def test_projects_audit_is_registered_and_deduped(client, workspaces):
    r = client.get("/projects-audit")
    assert r.status_code == 200
    data = r.json()
    names = [repo["name"] for repo in data["git_repos"]]
    assert names == ["Alpha", "Beta"]
    assert data["repo_count"] == 2
    zc = data["zero_c_compliance"]
    assert zc["magnitude_active"] is True
    assert zc["openclaw_uninstalled"] is True
    assert zc["retired_ports_all_closed"] is True
    assert "retired_ports_closed" not in zc  # the old always-True duplicate is gone
    assert zc["active_ports"]["magnitude"] is True


def test_magnitude_active_and_openclaw_absent_in_config():
    from jarvis_core import config
    assert config.ACTIVE_PORTS["magnitude"] == 10100
    assert 10100 not in config.RETIRED_PORTS.values()
    assert config.ABSENT_PORTS == {"openclaw": 18789}


# --- 4. /projects-optimize -------------------------------------------------------

@pytest.mark.parametrize("raw", [b"", b"not json", b"[1,2]", b'"bak_report"', b"{}",
                                 b'{"action": "sync_all"}', b'{"action": "bak_report", "delete": true}',
                                 b'{"action": "bak_report", "repos": "Alpha"}',
                                 b'{"action": "bak_report", "repos": ["Nope"]}'])
def test_projects_optimize_rejects_bad_input(client, workspaces, raw):
    r = client.post("/projects-optimize", content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert r.json()["ok"] is False


def test_projects_optimize_rejects_oversized_body(client, workspaces):
    raw = json.dumps({"action": "bak_report", "repos": ["x" * 20000]}).encode()
    r = client.post("/projects-optimize", content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_projects_optimize_bak_report_never_deletes(client, workspaces):
    bak = workspaces / "Alpha" / "server.py.20261219-101500.bak"
    r = client.post("/projects-optimize", json={"action": "bak_report", "repos": ["Alpha"]})
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "report-only" and data["deleted"] == 0
    assert data["bak_report"]["total_files"] == 1
    assert data["bak_report"]["largest"][0]["path"].endswith(bak.name)
    assert bak.exists()


def test_projects_optimize_digest_labels(client, workspaces):
    r = client.post("/projects-optimize", json={"action": "digest_labels"})
    assert r.status_code == 200
    labels = r.json()["digest_watchdog"]["labels"]
    assert labels == {"magnitude_10100": "ACTIVE", "openclaw_18789": "absent"}


def test_digest_label_issues():
    assert ops_reports.digest_label_issues("Magnitude :10100 ACTIVE. All clear.") == []
    assert ops_reports.digest_label_issues("## Gold-Standard Action Plan")
    assert ops_reports.digest_label_issues("OpenClaw :18789 OPEN")
    assert ops_reports.digest_label_issues("Magnitude :10100 is retired")


# --- 3. /email-report ------------------------------------------------------------

@pytest.fixture
def email_env(monkeypatch):
    monkeypatch.setattr(ops_reports, "_ALLOWED_RECIPIENT_SHA256",
                        hashlib.sha256(TEST_RECIPIENT.encode()).hexdigest())
    monkeypatch.setenv("JARVIS_REPORT_EMAIL", TEST_RECIPIENT)
    monkeypatch.setenv("JARVIS_SMTP_USER", "sender@example.com")
    monkeypatch.setenv("JARVIS_SMTP_PASSWORD", "app-password")
    monkeypatch.setenv("JARVIS_SMTP_PORT", "587")


REPORT = {"source": "FLEET", "subject": "Fleet status", "body": "Magnitude :10100 ACTIVE"}
KEYS = {"ok", "sent", "message_id", "error"}


def test_email_dry_run_never_sends(client, email_env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("SMTP must not be contacted on dry-run")
    monkeypatch.setattr(ops_reports.smtplib, "SMTP", boom)
    r = client.post("/email-report", json={**REPORT, "dry_run": True})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "sent": False, "message_id": None, "error": None}


def test_email_missing_recipient_is_not_sent(client, monkeypatch):
    monkeypatch.delenv("JARVIS_REPORT_EMAIL", raising=False)
    monkeypatch.setattr(ops_reports.config, "get_env_or_user_reg",
                        lambda name, default="": os.environ.get(name, default))
    r = client.post("/email-report", json={**REPORT, "dry_run": True})
    body = r.json()
    assert set(body) == KEYS and body["sent"] is False and body["ok"] is False and body["error"]


def test_email_wrong_recipient_refused(client, email_env, monkeypatch):
    monkeypatch.setenv("JARVIS_REPORT_EMAIL", "someone-else@example.com")
    body = client.post("/email-report", json=REPORT).json()
    assert body["sent"] is False and "authorized" in body["error"]


def test_email_caller_cannot_pick_recipient(client, email_env):
    r = client.post("/email-report", json={**REPORT, "to": "attacker@example.com"})
    assert r.status_code == 400
    body = r.json()
    assert set(body) == KEYS and body["sent"] is False


def test_email_rejects_unknown_source_and_label_violations(client, email_env):
    assert client.post("/email-report", json={**REPORT, "source": "SPAM"}).status_code == 400
    bad = {**REPORT, "body": "## Gold-Standard Action Plan\n1. do x"}
    assert client.post("/email-report", json=bad).status_code == 400


class FakeSMTP:
    fail = False
    sent = []

    def __init__(self, host, port, timeout=None):
        if self.fail:
            raise OSError("connection refused")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg, from_addr=None, to_addrs=None):
        FakeSMTP.sent.append((msg, to_addrs))
        return {}


def test_email_send_success_reports_message_id(client, email_env, monkeypatch):
    FakeSMTP.fail, FakeSMTP.sent = False, []
    monkeypatch.setattr(ops_reports.smtplib, "SMTP", FakeSMTP)
    body = client.post("/email-report", json=REPORT).json()
    assert body["ok"] is True and body["sent"] is True and body["error"] is None
    assert body["message_id"] and body["message_id"].startswith("<")
    msg, to_addrs = FakeSMTP.sent[0]
    assert to_addrs == [TEST_RECIPIENT] and msg["To"] == TEST_RECIPIENT


def test_email_send_failure_is_not_faked(client, email_env, monkeypatch):
    FakeSMTP.fail = True
    monkeypatch.setattr(ops_reports.smtplib, "SMTP", FakeSMTP)
    body = client.post("/email-report", json=REPORT).json()
    FakeSMTP.fail = False
    assert body["ok"] is False and body["sent"] is False and body["message_id"] is None
    assert "connection refused" in body["error"]


def test_openclaw_absent_wording_is_allowed():
    assert ops_reports.digest_label_issues("OpenClaw :18789 absent") == []
    assert ops_reports.digest_label_issues("OpenClaw (:18789) is uninstalled.") == []


def test_gold_standard_variants_flagged_and_status_dict_allowed():
    assert ops_reports.digest_label_issues("Gold-Standard Safe Action Plan")
    assert ops_reports.digest_label_issues('MAGNITUDE_STATUS = {"retired": False}') == []


def test_stack_sources_have_no_digest_label_conflicts():
    assert ops_reports.scan_label_conflicts(ROOT) == []
