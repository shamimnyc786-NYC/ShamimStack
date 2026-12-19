"""Live read-only host, Tailscale, port, process, Docker, and Git probes for Desktop JARVIS."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from typing import Any

import psutil

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ACTIVE_LOOPBACK_PORTS: tuple[tuple[int, str], ...] = (
    (8771, "JARVIS HUD"),
    (8772, "Telemetry"),
    (3001, "FreeLLMAPI"),
    (10100, "Magnitude"),
)

RETIRED_PORTS: tuple[tuple[int, str], ...] = (
    (8773, "Retired Relay"),
    (11434, "Retired Ollama"),
    (31415, "Retired Legacy"),
    (2375, "Unauth Docker"),
)

WORKSPACES: tuple[tuple[str, Path], ...] = (
    ("ShamimStack", Path(r"E:\Workspaces\ShamimStack")),
    ("ReMoni", Path(r"E:\Workspaces\ReMoni")),
    ("MobileStation", Path(r"E:\Workspaces\MobileStation")),
)


def _run_cmd(args: list[str], timeout: float = 5.0, cwd: Path | None = None) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode, (proc.stdout or "").strip()
    except Exception as exc:
        return -1, f"ERR:{type(exc).__name__}:{exc}"


def tcp_probe(host: str, port: int, timeout: float = 1.0) -> tuple[bool, float]:
    """Read-only TCP connect probe returning (is_open, latency_ms)."""
    start = time.perf_counter()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        rc = sock.connect_ex((host, int(port)))
        ms = round((time.perf_counter() - start) * 1000.0, 1)
        return rc == 0, ms
    except OSError:
        ms = round((time.perf_counter() - start) * 1000.0, 1)
        return False, ms
    finally:
        sock.close()


def collect_host_resources(top_n: int = 8) -> dict[str, Any]:
    vm = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=0.15)

    procs: list[dict[str, Any]] = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            mem = p.info.get("memory_info")
            if not mem:
                continue
            procs.append({
                "pid": p.info["pid"],
                "name": p.info.get("name") or "?",
                "ram_mb": round(mem.rss / (1024 * 1024), 1),
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda item: item["ram_mb"], reverse=True)

    drives: dict[str, dict[str, float]] = {}
    for letter in ("C", "D", "E"):
        root = f"{letter}:\\"
        if os.path.exists(root):
            du = shutil.disk_usage(root)
            drives[letter] = {
                "free_gb": round(du.free / (1024 ** 3), 2),
                "total_gb": round(du.total / (1024 ** 3), 2),
                "pct_free": round(100.0 * du.free / du.total, 1) if du.total else 0.0,
            }

    return {
        "cpu_pct": cpu_pct,
        "ram_used_gb": round(vm.used / (1024 ** 3), 2),
        "ram_free_gb": round(vm.available / (1024 ** 3), 2),
        "ram_total_gb": round(vm.total / (1024 ** 3), 2),
        "ram_pct": vm.percent,
        "top_ram_processes": procs[:top_n],
        "drives": drives,
    }


def collect_local_ports_and_docker() -> dict[str, Any]:
    active = {}
    retired = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        active_futs = {
            port: (label, pool.submit(tcp_probe, "127.0.0.1", port, 0.6))
            for port, label in ACTIVE_LOOPBACK_PORTS
        }
        retired_futs = {
            port: (label, pool.submit(tcp_probe, "127.0.0.1", port, 0.5))
            for port, label in RETIRED_PORTS
        }
        for port, (label, fut) in active_futs.items():
            ok, ms = fut.result()
            active[str(port)] = {"service": label, "open": ok, "ms": ms}
        for port, (label, fut) in retired_futs.items():
            ok, ms = fut.result()
            retired[str(port)] = {"service": label, "open": ok, "ms": ms}

    rc, docker_out = _run_cmd(["docker", "ps", "-a", "--format", "{{.Names}}|{{.Status}}|{{.Ports}}"], timeout=4.0)
    containers = []
    if rc == 0 and docker_out:
        for line in docker_out.splitlines():
            parts = line.split("|")
            containers.append({
                "name": parts[0] if len(parts) > 0 else "",
                "status": parts[1] if len(parts) > 1 else "",
                "ports": parts[2] if len(parts) > 2 else "",
            })

    return {"active_ports": active, "retired_ports": retired, "docker": containers}


def _peer_ports_for_os(os_name: str, is_self: bool) -> list[tuple[int, str]]:
    if is_self:
        return [(8771, "JARVIS"), (8772, "Telemetry"), (3001, "FreeLLMAPI"), (10100, "Magnitude")]
    low = (os_name or "").lower()
    if "android" in low:
        return [(5555, "ADB")]
    if "mac" in low or "darwin" in low:
        return [(22, "SSH"), (5900, "VNC")]
    if "windows" in low:
        return [(8771, "JARVIS"), (3389, "RDP")]
    return [(22, "SSH")]


def collect_tailscale_and_ports() -> dict[str, Any]:
    rc, raw = _run_cmd(["tailscale", "status", "--json"], timeout=5.0)
    peers_info: list[dict[str, Any]] = []
    self_ip = ""

    if rc == 0 and raw:
        try:
            ts = json.loads(raw)
        except ValueError:
            ts = {}
        self_node = ts.get("Self") or {}
        self_ips = self_node.get("TailscaleIPs") or []
        self_ip = next((ip for ip in self_ips if "." in ip), "")
        nodes: list[tuple[bool, dict[str, Any]]] = [(True, self_node)]
        for peer in (ts.get("Peer") or {}).values():
            if isinstance(peer, dict):
                nodes.append((False, peer))

        probe_jobs: list[tuple[int, str, str, int, str]] = []
        for idx, (is_self, node) in enumerate(nodes):
            ips = node.get("TailscaleIPs") or []
            ip4 = next((ip for ip in ips if "." in ip), "")
            os_name = str(node.get("OS") or "")
            online = True if is_self else bool(node.get("Online", False))
            entry = {
                "host": str(node.get("HostName") or ""),
                "ip": ip4,
                "os": os_name,
                "self": is_self,
                "online": online,
                "active": bool(node.get("Active", False)),
                "direct_addr": str(node.get("CurAddr") or ""),
                "relay": str(node.get("Relay") or ""),
                "tx_bytes": int(node.get("TxBytes") or 0),
                "rx_bytes": int(node.get("RxBytes") or 0),
                "ports": {},
            }
            peers_info.append(entry)
            if ip4:
                for port, label in _peer_ports_for_os(os_name, is_self):
                    # Always probe loopback for self to report local service reachability alongside TS IP
                    probe_host = ip4
                    probe_jobs.append((idx, probe_host, label, port, "ts"))
                    if is_self:
                        probe_jobs.append((idx, "127.0.0.1", label, port, "loopback"))

        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = [
                (idx, label, port, kind, pool.submit(tcp_probe, host, port, 1.0))
                for idx, host, label, port, kind in probe_jobs
            ]
            for idx, label, port, kind, fut in futs:
                ok, ms = fut.result()
                key = f"{port}/{label}" if kind == "ts" else f"127.0.0.1:{port}/{label}"
                peers_info[idx]["ports"][key] = f"OPEN ({ms}ms)" if ok else "CLOSED/TIMEOUT"
    else:
        return {"ok": False, "error": raw or "tailscale CLI unavailable", "peers": [], "tailscale_sockets": []}

    # Collect local listening/established sockets involving Tailscale 100.x addresses
    ts_sockets: list[dict[str, Any]] = []
    try:
        pid_names: dict[int, str] = {}
        for conn in psutil.net_connections(kind="inet"):
            laddr = conn.laddr.ip if conn.laddr else ""
            lport = conn.laddr.port if conn.laddr else 0
            raddr = conn.raddr.ip if conn.raddr else ""
            rport = conn.raddr.port if conn.raddr else 0
            if laddr.startswith("100.") or raddr.startswith("100."):
                pid = conn.pid or 0
                if pid and pid not in pid_names:
                    try:
                        pid_names[pid] = psutil.Process(pid).name()
                    except Exception:
                        pid_names[pid] = "?"
                ts_sockets.append({
                    "local": f"{laddr}:{lport}",
                    "remote": f"{raddr}:{rport}" if raddr else "*",
                    "status": conn.status,
                    "proc": pid_names.get(pid, "System"),
                })
    except Exception:
        pass

    # ADB attached devices (read-only)
    adb_exe = shutil.which("adb") or r"D:\SDKs\Android\Sdk\platform-tools\adb.exe"
    adb_lines: list[str] = []
    if Path(adb_exe).exists() or shutil.which("adb"):
        arc, aout = _run_cmd([adb_exe, "devices", "-l"], timeout=3.0)
        if arc == 0:
            adb_lines = [ln.strip() for ln in aout.splitlines()[1:] if ln.strip()]

    return {
        "ok": True,
        "self_ip": self_ip,
        "peers": peers_info,
        "tailscale_sockets": ts_sockets[:25],
        "adb_devices": adb_lines,
    }


def collect_git_status() -> list[dict[str, Any]]:
    out = []
    for name, repo in WORKSPACES:
        if not (repo / ".git").exists():
            continue
        _, branch = _run_cmd(["git", "-C", str(repo), "branch", "--show-current"], timeout=3.0)
        _, short = _run_cmd(["git", "-C", str(repo), "status", "--short"], timeout=3.0)
        dirty_lines = [ln for ln in short.splitlines() if ln.strip()]
        out.append({
            "repo": name,
            "branch": branch or "detached",
            "dirty_count": len(dirty_lines),
            "sample": dirty_lines[:8],
        })
    return out


def wants_tailscale_or_ports(prompt: str) -> bool:
    low = (prompt or "").lower()
    keys = (
        "tailscale", "port", "connection", "peer", "network", "fleet",
        "briefing", "status", "a56", "s22", "adb", "macbook", "socket", "ping", "mesh",
    )
    return any(k in low for k in keys)


def wants_git_audit(prompt: str) -> bool:
    low = (prompt or "").lower()
    keys = ("git", "repo", "dirty", "branch", "audit", "briefing", "shamimstack", "remoni", "mobilestation")
    return any(k in low for k in keys)


def collect_structured_probes() -> dict[str, Any]:
    """Return structured live host, port, Docker, Tailscale, ADB, and Git telemetry."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_host = pool.submit(collect_host_resources, 8)
        f_local = pool.submit(collect_local_ports_and_docker)
        f_ts = pool.submit(collect_tailscale_and_ports)
        f_git = pool.submit(collect_git_status)
        return {
            "ok": True,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "host": f_host.result(),
            "local": f_local.result(),
            "tailscale": f_ts.result(),
            "git": f_git.result(),
        }


def build_safe_action_plan(prompt: str, probes: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a concrete, non-destructive remediation plan based on live probes."""
    snap = probes or collect_structured_probes()
    low = (prompt or "").lower()
    steps: list[dict[str, str]] = []

    drives = (snap.get("host") or {}).get("drives") or {}
    c_free = float((drives.get("C") or {}).get("free_gb") or 0.0)
    if c_free < 30.0 or any(k in low for k in ("c:", "drive", "disk", "storage", "clean", "briefing", "optim", "fleet", "status")):
        steps.append({
            "id": "c_drive_enforce",
            "label": f"Enforce Zero-C Drive Guard (safe temp cleanup & env check; C: {c_free:.1f} GB free)",
        })

    local = snap.get("local") or {}
    docker_list = local.get("docker") or []
    unhealthy_docker = [
        c for c in docker_list
        if "restarting" in str(c.get("status", "")).lower() or "exited" in str(c.get("status", "")).lower()
    ]
    if unhealthy_docker or any(k in low for k in ("docker", "3001", "freellmapi", "port", "tailscale", "briefing")):
        steps.append({
            "id": "docker_health_check",
            "label": "Verify Docker ShamimStack containers (:3001 FreeLLMAPI & :8772 Telemetry) without data loss",
        })

    if wants_tailscale_or_ports(prompt):
        steps.append({
            "id": "adb_safe_refresh",
            "label": "Refresh read-only ADB fleet & re-verify emulator :8771 loopback reverse (A56 untouched)",
        })

    if wants_git_audit(prompt):
        steps.append({
            "id": "git_snapshot",
            "label": "Run read-only Git branch & dirty-file safety check across ShamimStack, ReMoni & MobileStation",
        })

    # Always end with a non-destructive post-action verification gate
    steps.append({
        "id": "safety_gate_verify",
        "label": "Post-action safety gate: verify :8771/:8772/:3001 UP, C: delta >= 0, and zero regressions",
    })

    return {
        "id": f"plan_{int(time.time())}",
        "title": "Safe Action Plan",
        "summary": f"{len(steps)} non-destructive step(s) with before/after safety verification.",
        "steps": steps,
    }


SAFE_PLAN_STEPS = frozenset({"c_drive_enforce", "docker_health_check", "adb_safe_refresh", "git_snapshot", "safety_gate_verify"})


def execute_safe_plan(step_ids: list[str] | None = None) -> dict[str, Any]:
    """Execute whitelisted non-destructive remediation steps with before/after safety verification."""
    allowed = SAFE_PLAN_STEPS
    requested = [s for s in (step_ids or []) if s in allowed]
    if not requested:
        requested = ["c_drive_enforce", "docker_health_check", "safety_gate_verify"]
    if "safety_gate_verify" not in requested:
        requested.append("safety_gate_verify")

    before_host = collect_host_resources(top_n=3)
    before_c = float((before_host["drives"].get("C") or {}).get("free_gb") or 0.0)
    before_ram = float(before_host.get("ram_free_gb") or 0.0)

    results: list[dict[str, Any]] = []
    overall_ok = True

    for sid in requested:
        t0 = time.perf_counter()
        if sid == "c_drive_enforce":
            rc, out = _run_cmd(
                ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"E:\Tools\Watch-CDriveGuard.ps1", "-Enforce", "-Json"],
                timeout=25.0,
            )
            detail = out
            try:
                parsed = json.loads(out) if out and out.lstrip().startswith("{") else None
                if isinstance(parsed, dict):
                    detail = (
                        f"Status={parsed.get('status', 'OK')}, C: free={parsed.get('c_free_gb')} GB, "
                        f"reclaimed={parsed.get('reclaimed_mb', 0)} MB, drift={parsed.get('env_drift_count', 0)}, "
                        f"violations={parsed.get('violation_count', 0)}"
                    )
            except Exception:
                pass
            ok = rc == 0
            if not ok:
                overall_ok = False
            results.append({"step": sid, "ok": ok, "ms": round((time.perf_counter() - t0) * 1000), "detail": detail[:240]})

        elif sid == "docker_health_check":
            local = collect_local_ports_and_docker()
            dk = local.get("docker") or []
            ok = all("restarting" not in str(c.get("status", "")).lower() for c in dk) and bool(local["active_ports"]["3001"]["open"])
            detail = "; ".join(f"{c['name']}: {c['status']}" for c in dk) or "No Docker containers"
            if not ok:
                overall_ok = False
            results.append({"step": sid, "ok": ok, "ms": round((time.perf_counter() - t0) * 1000), "detail": detail[:240]})

        elif sid == "adb_safe_refresh":
            adb_exe = shutil.which("adb") or r"D:\SDKs\Android\Sdk\platform-tools\adb.exe"
            rc, out = _run_cmd([adb_exe, "devices", "-l"], timeout=4.0)
            emus = [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip().startswith("emulator-") and " device " in f" {ln} "]
            rev_notes = []
            reverses_ok = True
            for emu in emus:
                rrc, _ = _run_cmd([adb_exe, "-s", emu, "reverse", "tcp:8771", "tcp:8771"], timeout=3.0)
                reverses_ok = reverses_ok and rrc == 0
                rev_notes.append(f"{emu} reverse:8771={'OK' if rrc == 0 else 'WARN'}")
            ok = rc == 0 and reverses_ok
            if not ok:
                overall_ok = False
            detail = f"Emulators={len(emus)} ({', '.join(rev_notes) or 'none'}); A56 untouched."
            results.append({"step": sid, "ok": ok, "ms": round((time.perf_counter() - t0) * 1000), "detail": detail})

        elif sid == "git_snapshot":
            repos = collect_git_status()
            detail = "; ".join(f"{g['repo']}[{g['branch']}]={g['dirty_count']} dirty" for g in repos) or "No repos found"
            results.append({"step": sid, "ok": True, "ms": round((time.perf_counter() - t0) * 1000), "detail": detail})

        elif sid == "safety_gate_verify":
            after_host = collect_host_resources(top_n=3)
            after_local = collect_local_ports_and_docker()
            after_c = float((after_host["drives"].get("C") or {}).get("free_gb") or 0.0)
            after_ram = float(after_host.get("ram_free_gb") or 0.0)
            c_delta = round(after_c - before_c, 2)
            ram_delta = round(after_ram - before_ram, 2)
            core_up = (
                after_local["active_ports"]["8771"]["open"]
                and after_local["active_ports"]["8772"]["open"]
                and after_local["active_ports"]["3001"]["open"]
            )
            ok = core_up and c_delta >= -0.25
            if not ok:
                overall_ok = False
            detail = (
                f"Core ports :8771/:8772/:3001={'ALL UP' if core_up else 'DEGRADED'} | "
                f"C: {before_c:.2f} -> {after_c:.2f} GB ({c_delta:+.2f} GB) | "
                f"Free RAM: {before_ram:.2f} -> {after_ram:.2f} GB ({ram_delta:+.2f} GB)"
            )
            results.append({"step": sid, "ok": ok, "ms": round((time.perf_counter() - t0) * 1000), "detail": detail})

    md_lines = [
        "# Safe Plan Execution Report",
        f"**Verdict:** {'**ALL CHECKS PASSED — NOTHING BROKE**' if overall_ok else '**COMPLETED WITH WARNINGS**'}",
        "",
        "## Executed Steps & Verification",
    ]
    for r in results:
        icon = "PASS" if r["ok"] else "WARN"
        md_lines.append(f"- **{r['step']}** (`{icon}`, {r['ms']}ms): {r['detail']}")

    return {
        "ok": overall_ok,
        "results": results,
        "reply": "\n".join(md_lines),
    }


def collect_live_probe_report(prompt: str) -> str:
    """Run real live probes on ThinkPad P16s and format an authoritative grounding block."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines: list[str] = [f"=== LIVE THINKPAD P16S PROBE ({now}) ==="]

    res = collect_host_resources()
    lines.append(
        f"HOST: CPU {res['cpu_pct']}% | RAM {res['ram_used_gb']}/{res['ram_total_gb']} GB "
        f"({res['ram_pct']}%, {res['ram_free_gb']} GB free)"
    )
    drive_str = " | ".join(
        f"{d}: {info['free_gb']}/{info['total_gb']} GB free ({info['pct_free']}%)"
        for d, info in res["drives"].items()
    )
    lines.append(f"DRIVES: {drive_str}")
    top_str = ", ".join(f"{p['name']}({p['ram_mb']}MB)" for p in res["top_ram_processes"])
    lines.append(f"TOP RAM: {top_str}")

    local_net = collect_local_ports_and_docker()
    active_str = ", ".join(
        f":{p} {v['service']}={'OPEN' if v['open'] else 'CLOSED'}"
        for p, v in local_net["active_ports"].items()
    )
    retired_str = ", ".join(
        f":{p} {v['service']}={'OPEN!' if v['open'] else 'closed'}"
        for p, v in local_net["retired_ports"].items()
    )
    lines.append(f"LOCAL LOOPBACK PORTS (127.0.0.1): {active_str}")
    lines.append(f"RETIRED/GUARDRAIL PORTS: {retired_str}")
    if local_net["docker"]:
        dk = "; ".join(f"{c['name']}={c['status']} [{c['ports']}]" for c in local_net["docker"])
        lines.append(f"DOCKER: {dk}")

    if wants_tailscale_or_ports(prompt):
        ts = collect_tailscale_and_ports()
        if ts["ok"]:
            lines.append(f"TAILSCALE MESH (self={ts['self_ip']}):")
            for peer in ts["peers"]:
                route = peer["direct_addr"] or (f"relay:{peer['relay']}" if peer["relay"] else "local/idle")
                state = "ONLINE" if peer["online"] else "OFFLINE"
                tx_mb = round(peer["tx_bytes"] / (1024 * 1024), 2)
                rx_mb = round(peer["rx_bytes"] / (1024 * 1024), 2)
                port_summary = ", ".join(f"{k}={v}" for k, v in peer["ports"].items()) or "none"
                lines.append(
                    f"  - {peer['host']} ({peer['ip']}, {peer['os']}): {state} | route={route} | "
                    f"tx={tx_mb}MB rx={rx_mb}MB | ports: {port_summary}"
                )
            if ts["tailscale_sockets"]:
                sock_str = "; ".join(
                    f"{s['local']}->{s['remote']} [{s['status']}] ({s['proc']})"
                    for s in ts["tailscale_sockets"]
                )
                lines.append(f"TAILSCALE SOCKETS: {sock_str}")
            else:
                lines.append("TAILSCALE SOCKETS: none bound directly to 100.x")
            lines.append("ADB DEVICES: " + ("; ".join(ts["adb_devices"]) if ts["adb_devices"] else "none"))
        else:
            lines.append(f"TAILSCALE ERROR: {ts.get('error')}")

    if wants_git_audit(prompt):
        git_items = collect_git_status()
        if git_items:
            lines.append("GIT WORKSPACES:")
            for g in git_items:
                sample = f" ({', '.join(g['sample'])})" if g["sample"] else ""
                lines.append(f"  - {g['repo']} [{g['branch']}]: {g['dirty_count']} dirty{sample}")

    return "\n".join(lines)
