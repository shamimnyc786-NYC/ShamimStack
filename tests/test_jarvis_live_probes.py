"""Unit tests for jarvis_live_probes live host/Tailscale/port telemetry collector."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jarvis_live_probes as probes


def test_intent_detection_tailscale_and_ports():
    assert probes.wants_tailscale_or_ports("Give me the live connections status between all tailscale ports")
    assert probes.wants_tailscale_or_ports("Check A56 & S22U Fleet")
    assert probes.wants_tailscale_or_ports("Executive Device Briefing")
    assert not probes.wants_tailscale_or_ports("Confirm live desktop Jarvis reply in 5 words")


def test_intent_detection_git():
    assert probes.wants_git_audit("Audit ShamimStack Git")
    assert probes.wants_git_audit("Executive Device Briefing")
    assert not probes.wants_git_audit("What is eating RAM?")


def test_collect_live_probe_report_includes_real_metrics():
    report = probes.collect_live_probe_report("Give me the live connections status between all tailscale ports")
    assert "LIVE THINKPAD P16S PROBE" in report
    assert "HOST: CPU" in report
    assert "TOP RAM:" in report
    assert "LOCAL LOOPBACK PORTS" in report
    assert "TAILSCALE" in report


def test_collect_structured_probes_schema():
    data = probes.collect_structured_probes()
    assert data["ok"] is True
    assert "host" in data and "ram_used_gb" in data["host"]
    assert "local" in data and "active_ports" in data["local"]
    assert "tailscale" in data and "peers" in data["tailscale"]
    assert "git" in data and isinstance(data["git"], list)


def test_build_safe_action_plan_includes_safety_gate():
    plan = probes.build_safe_action_plan("Give me the live connections status between all tailscale ports")
    step_ids = [s["id"] for s in plan["steps"]]
    assert "adb_safe_refresh" in step_ids
    assert "safety_gate_verify" in step_ids
    assert step_ids[-1] == "safety_gate_verify"


def test_failed_adb_refresh_fails_the_plan(monkeypatch):
    host = {"drives": {"C": {"free_gb": 50.0}}, "ram_free_gb": 8.0}
    port = {"open": True}
    local = {"docker": [], "active_ports": {"8771": port, "8772": port, "3001": port}}
    monkeypatch.setattr(probes, "collect_host_resources", lambda top_n=3: host)
    monkeypatch.setattr(probes, "collect_local_ports_and_docker", lambda: local)

    def fake_run(args, timeout=5.0, cwd=None):
        if "devices" in args:
            return 0, "List of devices attached\nemulator-5554 device product:x\n"
        return 1, "error: reverse failed"

    monkeypatch.setattr(probes, "_run_cmd", fake_run)
    res = probes.execute_safe_plan(["adb_safe_refresh"])
    steps = {s["step"]: s for s in res["results"]}
    assert steps["adb_safe_refresh"]["ok"] is False
    assert res["ok"] is False
    assert "NOTHING BROKE" not in res.get("reply", "")
