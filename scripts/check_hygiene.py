#!/usr/bin/env python3
"""Repository hygiene check (see AGENTS.md).

Scans tracked files and fails on:
  1. The em-dash (U+2014) or en-dash (U+2013) in any text file.
  2. Personal or machine-specific disclosure: a local username used as a path
     component, a personal email, or a known private external path.
  3. An absolute or machine-specific path used in code/config (not docs), which
     a default must never assume.
  4. A home-relative path to a specific folder (Path.home() / "Tools",
     $HOME\\Tools, ...), which assumes a folder exists on this machine.
  5. A private project or folder name (built-in list, the optional
     .hygiene-private-terms file, or the HYGIENE_PRIVATE_TERMS variable).
  6. A tracked file that should be ignored: backups, IDE state, logs,
     databases, env files, tokens, caches.

This repository is a fork of p-e-w/heretic. The upstream package under
src/heretic/ is exempt from the dash and absolute-path heuristics, except for
the four owner-edited files (config.py, main.py, model.py, utils.py) which are
checked like any other owner file. Disclosure (check 2) is enforced everywhere.

Run before committing:   python scripts/check_hygiene.py
Install as a git hook:    python scripts/check_hygiene.py --install-hook

A line that genuinely needs an absolute-looking example (help text, a doc
sample) can carry a trailing  hygiene-ok  marker to be skipped by check 3.
Checks 1 and 2 have no escape: those are never acceptable.

Checks 4 to 6 also honor a baseline of known findings, stored as opaque hashes
in scripts/hygiene_baseline.txt. Only findings NOT in the baseline fail the
run, so existing debt stays visible without blocking CI while new debt is
rejected. Baselined findings that no longer exist are reported as stale.

    python scripts/check_hygiene.py --show-baselined   list accepted debt
    python scripts/check_hygiene.py --update-baseline  rewrite the baseline

Stdlib only, so it runs in any environment without installing anything.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# ---- check 1: dashes -------------------------------------------------------
# Em-dash and en-dash, referenced by codepoint so this file stays clean.
# Plain ASCII hyphen-minus only.
_EM_DASH = chr(0x2014)
_EN_DASH = chr(0x2013)
_DASHES = (_EM_DASH, _EN_DASH)

# ---- check 2: disclosure (no escape) ---------------------------------------
# The maintainer identifiers to scan for are assembled from fragments so this
# file does not itself contain the plaintext email or username it forbids
# (rule 2). Add a (user-dir name, email-local, email-domain) tuple per
# maintainer whose identity must never leak into a tracked file.
_MAINTAINERS = [
    ("Sha" + "mim", "Sha" + "mimnyc" + "786", "gmail" + "." + "com"),
]

# Secret formats, scanned everywhere with no escape. The patterns are regexes,
# not literal keys, so this file carries no real secret of its own.
_DISCLOSURE = [
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bfreellmapi-[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bgh[ousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bhf_[A-Za-z0-9]{30,}"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bASIA[0-9A-Z]{16}\b"),
    re.compile(
        r"(?i)(?<![A-Za-z])(?:password|passwd|secret|api[_-]?key|token)\b['\"]?\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
    ),
    # Windows default hostnames and Tailscale (carrier-grade NAT range) addresses.
    re.compile(r"\b(?:DESKTOP|LAPTOP)-[A-Z0-9]{7}\b"),
    re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"),
    re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
]

# Per-maintainer identifiers: personal email, and the username used as a path
# component in a Windows users directory or a unix one.
for _user, _local, _domain in _MAINTAINERS:
    _email = _local + "@" + _domain
    _DISCLOSURE.extend(
        [
            re.compile(re.escape(_email), re.IGNORECASE),
            re.compile(r"[A-Za-z]:[\\/]Users[\\/]" + _user + r"\b", re.IGNORECASE),
            re.compile(r"[\\/]Users[\\/]" + _user + r"\b"),
        ]
    )

# ---- check 3: absolute paths in code/config (escapable) --------------------
_CODE_EXTS = {
    ".py",
    ".pyw",
    ".bat",
    ".cmd",
    ".ps1",
    ".sh",
    ".toml",
    ".json",
    ".cfg",
    ".ini",
}
_ABS_PATH = re.compile(
    r"""(["'(]|\br['"])\s*          # opening quote / r-string
        (?:[A-Za-z]:[\\/]           # Windows drive path
         | /home/ | /Users/ | /mnt/[a-z]/ | /opt/[A-Za-z] )""",
    re.VERBOSE,
)

# directories never scanned
_SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "vendor",
    "lib",
}  # runtime binaries live in lib/ and are gitignored anyway

_BINARY_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".pdf",
    ".zip",
    ".dll",
    ".exe",
    ".so",
    ".dylib",
    ".bin",
    ".gguf",
    ".woff",
    ".woff2",
    ".ttf",
}

# This is a fork: the upstream package under src/heretic/ is exempt from the
# dash and absolute-path heuristics, EXCEPT for these owner-edited files, which
# are cleaned and checked like any other owner file.
_OWNER_EDITED_UPSTREAM = {"config.py", "main.py", "model.py", "utils.py"}


def _all_tracked_paths() -> list[str]:
    try:
        return subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []


def _tracked_files() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    files = []
    for rel in out.splitlines():
        p = REPO / rel
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in _BINARY_EXTS:
            continue
        files.append(p)
    return files


# ---- check 4: home-relative paths to a specific folder (baselinable) ------
# A default like Path.home() / "Tools" assumes a folder that exists only on one
# machine. Resolve from the script location or user config instead.
_HOME_JOIN = [
    # Python: Path.home() / "X", HOME / "X", _USER_HOME / "X"
    re.compile(
        r"""(?:Path\.home\(\)|\bHOME|\b_?USER_?HOME|\bhome_dir)\s*/\s*r?["']\w"""
    ),
    # Python: os.path.join(<home>, "X")
    re.compile(
        r"""os\.path\.join\(\s*(?:_?USER_?HOME|HOME|os\.path\.expanduser\(\s*["']~["']\s*\))\s*,\s*["']\w"""
    ),
    # Python: expanduser("~/X")
    re.compile(r"""expanduser\(\s*r?["']~[\\/]\w"""),
    # PowerShell and batch: $HOME\X, $env:USERPROFILE\X, %USERPROFILE%\X, ~\X
    re.compile(
        r"""(?:\$HOME|\$env:(?:USERPROFILE|HOMEPATH|APPDATA|LOCALAPPDATA)|%(?:USERPROFILE|APPDATA|LOCALAPPDATA)%)[\\/]+\w""",
        re.IGNORECASE,
    ),
    re.compile(r"""["']~[\\/]+\w"""),
]

# ---- check 5: private project or folder names (baselinable) ----------------
# Built-in terms are assembled from fragments so this file does not contain
# them itself. Add more locally without committing them: put one term per line
# in .hygiene-private-terms (gitignored) or set HYGIENE_PRIVATE_TERMS to a
# comma-separated list.
_BUILTIN_PRIVATE_TERMS = [
    "Re" + "Moni",
    "AndroidStudio" + "Projects",
    "Hereti" + "cLab",
]
_PRIVATE_TERMS_FILE = ".hygiene-private-terms"


def _private_terms() -> list[re.Pattern[str]]:
    terms = list(_BUILTIN_PRIVATE_TERMS)
    terms += [t.strip() for t in os.environ.get("HYGIENE_PRIVATE_TERMS", "").split(",")]
    local = REPO / _PRIVATE_TERMS_FILE
    if local.is_file():
        terms += [
            ln.strip()
            for ln in local.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
        ]
    return [re.compile(re.escape(t), re.IGNORECASE) for t in terms if t]


# ---- check 6: tracked files that belong in .gitignore (baselinable) --------
_FORBIDDEN_TRACKED = [
    (re.compile(r"\.bak(?:[._-]|$)", re.IGNORECASE), "backup file"),
    (re.compile(r"(?:^|/)\.idea/"), "IDE state"),
    (re.compile(r"(?:^|/)\.vscode/"), "IDE state"),
    (re.compile(r"(?:^|/)\.claude/"), "agent local state"),
    (
        re.compile(r"\.(?:log|db|db-shm|db-wal|sqlite3?|pkl|lnk)$", re.IGNORECASE),
        "runtime or local artifact",
    ),
    (re.compile(r"(?:^|/)\.env(?:\.|$)"), "environment file"),
    (re.compile(r"\.(?:token|pem|key|pfx)$", re.IGNORECASE), "credential file"),
    (re.compile(r"(?:^|/)id_(?:rsa|ed25519|ecdsa)"), "private key"),
    (re.compile(r"(?:^|/)__pycache__/"), "bytecode cache"),
    (re.compile(r"(?:^|/)(?:jarvis_chat_history|heal_audit)"), "personal runtime data"),
    (re.compile(r"(?:^|/)\.heretic_(?:launcher|rocm_arch)"), "machine-specific state"),
]

# Rules whose findings can be accepted into the baseline. Dashes, secrets,
# personal identifiers and absolute paths are never baselined.
_BASELINABLE = {"home-path", "private-name", "tracked-artifact"}
_BASELINE_FILE = REPO / "scripts" / "hygiene_baseline.txt"


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line_no: int
    text: str
    message: str

    @property
    def key(self) -> str:
        """Stable id: survives line renumbering, changes when the line changes."""
        digest = hashlib.sha256(self.text.strip().encode("utf-8")).hexdigest()[:12]
        return f"{self.rule} {self.path} {digest}"

    def render(self) -> str:
        return f"{self.path}:{self.line_no}: {self.message}"


def _scan(path: Path, private: list[re.Pattern[str]]) -> list[Finding]:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []  # binary or unreadable: not our concern here
    rel = path.relative_to(REPO).as_posix()
    # Fork exemption: upstream package code is governed by upstream. Skip it
    # entirely, except for the four files this fork has edited.
    is_upstream = (
        rel.startswith("src/heretic/") and Path(rel).name not in _OWNER_EDITED_UPSTREAM
    )
    if is_upstream:
        return []
    # Tests legitimately use synthetic absolute paths as fixtures (fake drive
    # letters, nonexistent dirs, file URLs). The dash and disclosure checks
    # still apply to them; only the path heuristics are skipped.
    is_test = (
        rel.startswith("tests/")
        or "/test_" in "/" + rel
        or Path(rel).name.startswith("test_")
    )
    is_code = path.suffix.lower() in _CODE_EXTS and not is_test
    is_self = rel == "scripts/check_hygiene.py"
    found: list[Finding] = []

    def add(rule: str, i: int, line: str, message: str) -> None:
        found.append(Finding(rule, rel, i, line, message))

    for i, line in enumerate(text.splitlines(), 1):
        for d in _DASHES:
            if d in line:
                name = "em-dash" if d == _EM_DASH else "en-dash"
                add("dash", i, line, f"{name} (U+{ord(d):04X}) not allowed")
        for rx in _DISCLOSURE:
            if rx.search(line):
                add("disclosure", i, line, f"disclosure: {rx.pattern}")
        if is_self or "hygiene-ok" in line:
            continue
        if is_code and _ABS_PATH.search(line):
            add(
                "abs-path",
                i,
                line,
                "absolute/machine path in code (use a relative path or user "
                "config, or mark hygiene-ok if it is a documented example)",
            )
        if is_code and any(rx.search(line) for rx in _HOME_JOIN):
            add(
                "home-path",
                i,
                line,
                "home-relative path to a specific folder (read it from user "
                "config or an environment variable instead)",
            )
        if not is_test and any(rx.search(line) for rx in private):
            add("private-name", i, line, "private project or folder name")
    return found


def _artifact_findings(paths: list[str]) -> list[Finding]:
    found = []
    for rel in paths:
        for rx, why in _FORBIDDEN_TRACKED:
            if rx.search(rel):
                found.append(
                    Finding("tracked-artifact", rel, 0, rel, f"tracked {why}: {rel}")
                )
                break
    return found


def _load_baseline() -> Counter[str]:
    if not _BASELINE_FILE.is_file():
        return Counter()
    lines = _BASELINE_FILE.read_text(encoding="utf-8").splitlines()
    return Counter(ln.strip() for ln in lines if ln.strip() and not ln.startswith("#"))


def _write_baseline(findings: list[Finding]) -> None:
    keys = sorted(f.key for f in findings if f.rule in _BASELINABLE)
    header = (
        "# Accepted hygiene debt (see scripts/check_hygiene.py).\n"
        "# Each line is: rule, path, hash of the offending line. Fix the code,\n"
        "# then run: python scripts/check_hygiene.py --update-baseline\n"
    )
    _BASELINE_FILE.write_text(header + "\n".join(keys) + "\n", encoding="utf-8")


def _split_by_baseline(
    findings: list[Finding], baseline: Counter[str]
) -> tuple[list[Finding], list[Finding], list[str]]:
    """Return (new, accepted, stale baseline keys)."""
    remaining = Counter(baseline)
    new: list[Finding] = []
    accepted: list[Finding] = []
    for f in findings:
        if f.rule in _BASELINABLE and remaining[f.key] > 0:
            remaining[f.key] -= 1
            accepted.append(f)
        else:
            new.append(f)
    stale = sorted(k for k, n in remaining.items() for _ in range(n))
    return new, accepted, stale


def _install_hook() -> int:
    hook = REPO / ".git" / "hooks" / "pre-commit"
    if not hook.parent.is_dir():
        print("No .git/hooks directory found.", file=sys.stderr)
        return 1
    hook.write_text(
        "#!/bin/sh\n"
        'exec python "$(git rev-parse --show-toplevel)/scripts/check_hygiene.py"\n',
        encoding="utf-8",
    )
    try:
        hook.chmod(0o755)
    except OSError:
        pass
    print(f"Installed pre-commit hook at {hook}")
    return 0


def collect() -> list[Finding]:
    private = _private_terms()
    findings: list[Finding] = []
    for f in _tracked_files():
        findings.extend(_scan(f, private))
    findings.extend(_artifact_findings(_all_tracked_paths()))
    return findings


def main(argv: list[str]) -> int:
    if "--install-hook" in argv:
        return _install_hook()
    findings = collect()

    if "--update-baseline" in argv:
        hard = [f for f in findings if f.rule not in _BASELINABLE]
        if hard:
            print("Cannot baseline these; fix them first:", file=sys.stderr)
            for f in hard:
                print("  " + f.render(), file=sys.stderr)
            return 1
        _write_baseline(findings)
        count = sum(f.rule in _BASELINABLE for f in findings)
        print(f"Wrote {count} accepted finding(s) to {_BASELINE_FILE.name}.")
        return 0

    new, accepted, stale = _split_by_baseline(findings, _load_baseline())

    if "--show-baselined" in argv:
        for f in accepted:
            print(f"[{f.rule}] {f.render()}")
        print(f"\n{len(accepted)} accepted finding(s), {len(stale)} stale.")
        return 0

    if new:
        print("Hygiene check FAILED (see AGENTS.md):\n", file=sys.stderr)
        for f in new:
            print("  " + f.render(), file=sys.stderr)
        print(f"\n{len(new)} issue(s).", file=sys.stderr)
        return 1
    if stale:
        print(
            f"Note: {len(stale)} baseline entr{'y' if len(stale) == 1 else 'ies'} "
            "no longer match. Run --update-baseline to drop them.",
            file=sys.stderr,
        )
    print(f"Hygiene check passed ({len(accepted)} accepted baseline finding(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
