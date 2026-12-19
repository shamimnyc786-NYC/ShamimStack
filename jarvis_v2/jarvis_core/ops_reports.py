"""Project audit, backup report, digest label check and locked email report for JARVIS v2.

Everything here is read-only except send_report(), which sends one email to the single
authorized recipient. Nothing in this module deletes, moves or rewrites files.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import smtplib
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any

import psutil

from . import config

# ---------------------------------------------------------------------------
# Ports
# ---------------------------------------------------------------------------

def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def probe_ports(ports: dict[str, int]) -> dict[str, bool]:
    """Probe several loopback ports in parallel (Windows can take ~0.4s per closed port)."""
    if not ports:
        return {}
    with ThreadPoolExecutor(max_workers=min(16, len(ports))) as pool:
        futures = {name: pool.submit(port_open, port) for name, port in ports.items()}
        return {name: fut.result() for name, fut in futures.items()}


def port_snapshot() -> dict[str, Any]:
    names: dict[str, int] = {}
    names.update({f"active:{k}": v for k, v in config.ACTIVE_PORTS.items()})
    names.update({f"retired:{k}": v for k, v in config.RETIRED_PORTS.items()})
    names.update({f"absent:{k}": v for k, v in config.ABSENT_PORTS.items()})
    up = probe_ports(names)
    active = {k: up[f"active:{k}"] for k in config.ACTIVE_PORTS}
    retired_open = sorted(k for k in config.RETIRED_PORTS if up[f"retired:{k}"])
    absent_open = sorted(k for k in config.ABSENT_PORTS if up[f"absent:{k}"])
    return {"active": active, "retired_open": retired_open, "absent_open": absent_open}


# ---------------------------------------------------------------------------
# Git repo discovery (depth 1 under the workspaces root)
# ---------------------------------------------------------------------------

def workspaces_root() -> Path:
    """JARVIS_WORKSPACES_ROOT if set, otherwise the folder that holds this stack's checkout."""
    raw = os.environ.get("JARVIS_WORKSPACES_ROOT", "").strip()
    return Path(raw) if raw else config.STACK_DIR.parent


def _norm_key(path: Path) -> str:
    try:
        path = path.resolve()
    except OSError:
        pass
    return os.path.normcase(os.path.abspath(str(path)))


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        return bool(isjunction and isjunction(path))
    except OSError:
        return False


def discover_git_repos(root: Path | None = None) -> list[dict[str, Any]]:
    """Each direct child of root that has a .git dir or file, once per real path, sorted by name."""
    root = Path(root) if root else workspaces_root()
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    repos: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in children:
        try:
            if not item.is_dir() or not (item / ".git").exists():
                continue
        except OSError:
            continue
        key = _norm_key(item)
        if key in seen:
            continue
        seen.add(key)
        try:
            junctions = sorted(str(c) for c in item.iterdir() if _is_link(c))
        except OSError:
            junctions = []
        repos.append({"name": item.name, "path": str(item), "has_git": True, "junctions": junctions})
    return repos


# ---------------------------------------------------------------------------
# Zero-C / audit
# ---------------------------------------------------------------------------

def _disk(drive: str) -> dict[str, Any] | None:
    try:
        usage = psutil.disk_usage(drive)
    except (OSError, ValueError):
        return None
    return {"free_gb": round(usage.free / (1024 ** 3), 1), "used_pct": usage.percent}


def projects_audit() -> dict[str, Any]:
    root = workspaces_root()
    repos = discover_git_repos(root)
    ports = port_snapshot()
    on_windows = os.name == "nt"
    zero_c = {
        "c_drive_usage": _disk("C:\\") if on_windows else None,  # hygiene-ok: drive probed, None if absent
        "e_drive_usage": _disk("E:\\") if on_windows else None,  # hygiene-ok: drive probed, None if absent
        "active_ports": ports["active"],
        "retired_ports_open": ports["retired_open"],
        "retired_ports_all_closed": not ports["retired_open"],
        "openclaw_uninstalled": "openclaw" not in ports["absent_open"],
        "magnitude_active": bool(ports["active"].get("magnitude")),
    }
    return {
        "ok": True,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "workspaces_root": str(root),
        "repo_count": len(repos),
        "git_repos": repos,
        "zero_c_compliance": zero_c,
        "message": f"Projects audit completed: {len(repos)} git repo(s) found.",
    }


# ---------------------------------------------------------------------------
# Backup report (report-only, never deletes)
# ---------------------------------------------------------------------------

_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".gradle", "build", ".idea", ".cxx"}


def is_backup_name(name: str) -> bool:
    low = name.lower()
    return low.endswith(".bak") or any(tag in low for tag in (".bak.", ".bak_", ".bak-"))


def bak_report(repos: list[dict[str, Any]], max_files: int = 5000, time_budget_s: float = 20.0,
               top_n: int = 25) -> dict[str, Any]:
    started = time.monotonic()
    found: list[dict[str, Any]] = []
    by_repo: dict[str, dict[str, int]] = {}
    truncated = False
    for repo in repos:
        stats = by_repo.setdefault(repo["name"], {"files": 0, "bytes": 0})
        for dirpath, dirnames, filenames in os.walk(repo["path"]):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fname in filenames:
                if not is_backup_name(fname):
                    continue
                full = os.path.join(dirpath, fname)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                stats["files"] += 1
                stats["bytes"] += st.st_size
                found.append({"repo": repo["name"], "path": full, "bytes": st.st_size,
                              "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))})
                if len(found) >= max_files:
                    truncated = True
                    break
            if truncated or time.monotonic() - started > time_budget_s:
                truncated = True
                break
        if truncated:
            break
    total = sum(f["bytes"] for f in found)
    largest = sorted(found, key=lambda f: f["bytes"], reverse=True)[:top_n]
    return {
        "mode": "report-only",
        "deleted": 0,
        "total_files": len(found),
        "total_bytes": total,
        "total_mb": round(total / (1024 ** 2), 2),
        "truncated": truncated,
        "by_repo": by_repo,
        "largest": largest,
    }


# ---------------------------------------------------------------------------
# DIGEST_WATCHDOG label policy
# ---------------------------------------------------------------------------
# Policy: Magnitude :10100 is ACTIVE, OpenClaw :18789 is uninstalled and must not be
# reported, and digests carry no "Gold-Standard Action Plan" section.

_LABEL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("uses the retired 'Gold-Standard Action Plan' section",
     re.compile(r"gold[\s-]*standard[\s\w-]{0,20}?action\s+plan", re.I)),
    ("mentions OpenClaw :18789, which is uninstalled",
     re.compile(r"openclaw|\b18789\b", re.I)),
    ("labels Magnitude :10100 as retired or closed, but it is ACTIVE",
     re.compile(r"magnitude[^\n]{0,40}\b(retired|must remain closed|closed|inactive)\b(?![\"']?\s*:\s*False)", re.I)),
)


# Saying OpenClaw is gone is the correct label; only positive mentions are flagged.
_OPENCLAW_ABSENT_OK = re.compile(r"uninstalled|not installed|absent|removed", re.I)


def digest_label_issues(text: str) -> list[str]:
    issues = []
    for line in (text or "").splitlines() or [""]:
        for label, pattern in _LABEL_RULES:
            if label in issues or not pattern.search(line):
                continue
            if "OpenClaw" in label and _OPENCLAW_ABSENT_OK.search(line):
                continue
            issues.append(label)
    return issues


def digest_labels(ports: dict[str, Any] | None = None) -> dict[str, str]:
    ports = ports or port_snapshot()
    return {
        "magnitude_10100": "ACTIVE" if ports["active"].get("magnitude") else "DOWN",
        "openclaw_18789": "PRESENT (unexpected)" if "openclaw" in ports["absent_open"] else "absent",
    }


_LABEL_SCAN_GLOBS = ("*.py", "*.ps1", "*.psm1", "jarvis_v2/jarvis_core/*.py", "assistant/*.ps1")
_LABEL_SCAN_SKIP = {"ops_reports.py"}


def scan_label_conflicts(base: Path | None = None, max_hits: int = 200) -> list[dict[str, Any]]:
    """Lines in this stack's own sources that contradict the digest label policy."""
    base = Path(base) if base else config.STACK_DIR
    hits: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for pattern in _LABEL_SCAN_GLOBS:
        for path in sorted(base.glob(pattern)):
            if path in seen or path.name in _LABEL_SCAN_SKIP or is_backup_name(path.name):
                continue
            seen.add(path)
            try:
                if path.stat().st_size > 4 * 1024 * 1024:
                    continue
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for lineno, line in enumerate(lines, 1):
                for issue in digest_label_issues(line):
                    if "OpenClaw" in issue and "18789" not in line:
                        continue  # code identifiers (e.g. openclaw_task guards) are not labels
                    hits.append({"file": str(path.relative_to(base)), "line": lineno, "issue": issue})
                    if len(hits) >= max_hits:
                        return hits
    return hits


# ---------------------------------------------------------------------------
# Email report, locked to one recipient
# ---------------------------------------------------------------------------

REPORT_SOURCES = frozenset({"FLEET", "PROJ", "CMD", "OPS"})

# SHA-256 of the one authorized recipient address (lower-cased). The address itself comes
# from the JARVIS_REPORT_EMAIL user environment variable, so it never appears in this
# public repository. Any other address is refused.
_ALLOWED_RECIPIENT_SHA256 = "50a47437b82377eb8aace352b41cb6ad863ea1f1eb175b79c4cbf8efd9c481c1"
EMAIL_AUDIT_FILE = config.LOG_DIR / "jarvis_v2_email_audit.jsonl"


def _setting(name: str, default: str = "") -> str:
    return config.get_env_or_user_reg(name, default).strip()


def locked_recipient() -> tuple[str | None, str | None]:
    addr = _setting("JARVIS_REPORT_EMAIL")
    if not addr:
        return None, "JARVIS_REPORT_EMAIL is not set; no recipient configured."
    if hashlib.sha256(addr.lower().encode("utf-8")).hexdigest() != _ALLOWED_RECIPIENT_SHA256:
        return None, "JARVIS_REPORT_EMAIL is not the authorized recipient; refusing to send."
    return addr, None


def _audit(entry: dict[str, Any]) -> None:
    entry = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
    try:
        with EMAIL_AUDIT_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def send_report(source: str, subject: str, body: str, dry_run: bool = False) -> dict[str, Any]:
    """Return {"ok", "sent", "message_id", "error"}. sent is True only after SMTP accepted it."""
    result: dict[str, Any] = {"ok": False, "sent": False, "message_id": None, "error": None}
    try:
        recipient, err = locked_recipient()
        if err is None:
            host = _setting("JARVIS_SMTP_HOST", "smtp.gmail.com")
            user = _setting("JARVIS_SMTP_USER")
            password = _setting("JARVIS_SMTP_PASSWORD")
            try:
                port = int(_setting("JARVIS_SMTP_PORT", "587"))
            except ValueError:
                port = 0
            if not user or not password:
                err = "SMTP credentials missing (set JARVIS_SMTP_USER and JARVIS_SMTP_PASSWORD)."
            elif not 0 < port < 65536:
                err = "JARVIS_SMTP_PORT is not a valid port number."
        if err is not None:
            result["error"] = err
            return result
        if dry_run:
            result["ok"] = True  # configuration is valid; nothing was sent
            return result

        msg = EmailMessage()
        msg["From"] = user
        msg["To"] = recipient
        msg["Subject"] = f"[JARVIS {source}] {subject}"
        msg["Date"] = formatdate(localtime=True)
        message_id = make_msgid(domain=user.rsplit("@", 1)[-1] or "jarvis.local")
        msg["Message-ID"] = message_id
        msg.set_content(body)
        try:
            if port == 465:
                smtp = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
            else:
                smtp = smtplib.SMTP(host, port, timeout=20)
            with smtp:
                if port != 465:
                    smtp.starttls(context=ssl.create_default_context())
                smtp.login(user, password)
                refused = smtp.send_message(msg, from_addr=user, to_addrs=[recipient])
        except (smtplib.SMTPException, OSError) as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"[:300]
            return result
        if refused:
            result["error"] = "SMTP server refused the recipient."
            return result
        result.update(ok=True, sent=True, message_id=message_id)
        return result
    finally:
        _audit({"source": source, "subject": subject[:120], "dry_run": dry_run,
                "sent": result["sent"], "message_id": result["message_id"], "error": result["error"]})
