"""Shared state location, first-start imports, and HTTP diagnostics."""
import collections
import hmac
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from logging.handlers import RotatingFileHandler
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".shamimstack"
ROOT = Path(os.getenv("SHAMIMSTACK_DATA_DIR") or DEFAULT_ROOT)


def import_legacy_file(source, destination):
    """Publish a complete copy once. Concurrent starts preserve the first import."""
    if destination.exists() or not source.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        if source.suffix == ".db":
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(staged)) as dest:
                    src.backup(dest)
        else:
            shutil.copyfile(source, staged)
        try:
            os.link(staged, destination)
        except FileExistsError:
            pass
    finally:
        staged.unlink(missing_ok=True)


def migrate_native_state(names):
    if os.name == "nt" and ROOT.resolve() == DEFAULT_ROOT.resolve():
        for source in names:
            import_legacy_file(source, ROOT / source.name)


def authorized(headers, variable="SHAMIMSTACK_API_TOKEN"):
    token = os.getenv(variable, "").strip()
    values = headers.get_all("Authorization", [])
    return bool(token and len(values) == 1 and hmac.compare_digest(
        values[0].encode(), ("Bearer " + token).encode()))


class Diagnostics:
    def __init__(self, service, routes):
        self.service = service
        self.routes = frozenset(routes)
        self.counts = collections.Counter()
        self.lock = threading.Lock()
        self.logger = logging.getLogger("shamimstack." + service)
        self.logger.propagate = False

    def error(self, event, **fields):
        try:
            with self.lock:
                if not self.logger.handlers:
                    ROOT.mkdir(parents=True, exist_ok=True)
                    self.logger.addHandler(RotatingFileHandler(
                        ROOT / (self.service + "-errors.jsonl"), maxBytes=2**20,
                        backupCount=3, encoding="utf-8"))
            self.logger.error(json.dumps(dict(ts=time.time(), service=self.service, event=event, **fields)))
        except OSError:
            # Keep serving if the state volume is temporarily unavailable.
            with self.lock:
                self.counts[("internal", "logging", 500)] += 1

    def record(self, method, path, status):
        route = "/ask-status/:id" if path.startswith("/ask-status/") else path
        route = route if route in self.routes else "other"
        method = method if method in ("GET", "POST") else "other"
        with self.lock:
            self.counts[(method, route, status)] += 1
        if status >= 400:
            self.error("http_failure", method=method, endpoint=route, status=status)

    def metrics(self):
        with self.lock:
            return {"responses": [dict(method=m, endpoint=p, status=s, count=n)
                                  for (m, p, s), n in sorted(self.counts.items())]}


class ObservedHandler(BaseHTTPRequestHandler):
    diagnostics: "Diagnostics"

    def send_response(self, code, message=None):
        self.diagnostics.record(getattr(self, "command", None), getattr(self, "path", ""), code)
        super().send_response(code, message)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:
            self.close_connection = True
            self.diagnostics.error("handler_error", error=type(exc).__name__)
            self.send_error(500)
