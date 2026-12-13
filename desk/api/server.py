"""Stdlib JSON API + static UI.

Identity comes from the X-Actor header ("name:role"). That is demo-grade and is not authentication.
"""

import json
import logging
import threading
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .. import __version__
from ..app import demos
from ..app.service import Desk
from ..config import ROOT, Settings
from ..domain.models import Actor, DeskError
from ..infra import llm

log = logging.getLogger("desk.api")
MAX_BODY = 64 * 1024
STREAM_POLL_S = 0.5
KEEPALIVE_S = 15.0

ACTIONS = {
    "answer": lambda d, rid, a, b: d.answer(rid, b.get("text"), a, b.get("key")),
    "investigate": lambda d, rid, a, b: d.investigate(rid, a),
    "approve": lambda d, rid, a, b: d.approve(rid, a),
    "execute": lambda d, rid, a, b: d.execute(rid, a, bool(b.get("fault"))),
    "validate": lambda d, rid, a, b: d.validate(rid, a, bool(b.get("accepted")), b.get("note", "")),
    "retry": lambda d, rid, a, b: d.retry(rid, a),
    "prd": lambda d, rid, a, b: d.generate_prd(rid, a),
    "conflict": lambda d, rid, a, b: d.raise_conflict(rid, a, b.get("a"), b.get("b")),
    "resolve": lambda d, rid, a, b: d.resolve_conflict(rid, a, b.get("decision")),
    "review": lambda d, rid, a, b: d.review(rid, a, bool(b.get("approved")), b.get("note", "")),
    "merge": lambda d, rid, a, b: d.merge(rid, a, b.get("into")),
}


class ApiError(DeskError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def make_handler(desk, stopping=None):
    stopping = stopping or threading.Event()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(ROOT / "web"), **kw)

        def log_message(self, fmt, *args):
            log.info("%s %s", self.address_string(), fmt % args)

        def end_headers(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            super().end_headers()

        def _json(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _api(self, fn):
            try:
                self._json(200, fn())
            except DeskError as e:
                self._json(e.status, {"error": str(e)})
            except Exception:
                log.exception("Unhandled error on %s %s", self.command, self.path)
                self._json(500, {"error": "Internal server error."})

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body too large.")
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                raise ApiError(400, "Body must be valid JSON.") from None
            if not isinstance(body, dict):
                raise ApiError(400, "Body must be a JSON object.")
            return body

        def _stream(self, rid):
            """Server-Sent Events: full view on connect and on every new event; keepalive comments."""
            try:
                view = desk.view(rid)
            except DeskError as e:
                return self._json(e.status, {"error": str(e)})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            version, last_write = view["version"], time.monotonic()
            try:
                self._sse(view)
                while not stopping.is_set():
                    stopping.wait(STREAM_POLL_S)
                    current = desk.store.version(rid)
                    if current != version:
                        view = desk.view(rid)
                        version = view["version"]
                        self._sse(view)
                        last_write = time.monotonic()
                    elif time.monotonic() - last_write >= KEEPALIVE_S:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        last_write = time.monotonic()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass  # client went away

        def _sse(self, view):
            self.wfile.write(b"event: update\ndata: " + json.dumps(view).encode() + b"\n\n")
            self.wfile.flush()

        def do_GET(self):
            parts = urlparse(self.path).path.strip("/").split("/")
            if parts[0] != "api":
                return super().do_GET()
            if len(parts) == 4 and parts[1] == "requests" and parts[3] == "stream":
                return self._stream(parts[2])

            def route():
                if parts == ["api", "health"]:
                    return {
                        "status": "ok",
                        "production_access": False,
                        "llm": "on" if llm.enabled() else "off",
                        "version": __version__,
                    }
                if parts == ["api", "metrics"]:
                    return desk.metrics()
                if parts == ["api", "verify"]:
                    return desk.verify()
                if parts == ["api", "scenarios"]:
                    return {"scenarios": demos.NAMES, "actors": [str(a) for a in demos.ACTORS.values()]}
                if parts == ["api", "requests"]:
                    return desk.list()
                if len(parts) == 3 and parts[1] == "requests":
                    return desk.view(parts[2])
                raise ApiError(404, "Unknown route.")

            self._api(route)

        def do_POST(self):
            parts = urlparse(self.path).path.strip("/").split("/")

            def route():
                body = self._body()
                if len(parts) == 3 and parts[:2] == ["api", "demo"]:
                    if parts[2] not in demos.NAMES:
                        raise ApiError(404, "Unknown scenario.")
                    return demos.run(desk, parts[2])
                actor = Actor.parse(self.headers.get("X-Actor"))
                if parts == ["api", "requests"]:
                    return desk.create(body.get("text"), actor)
                if len(parts) == 4 and parts[:2] == ["api", "requests"]:
                    if parts[3] not in ACTIONS:
                        raise ApiError(404, "Unknown action.")
                    return ACTIONS[parts[3]](desk, parts[2], actor, body)
                raise ApiError(404, "Unknown route.")

            self._api(route)

    return Handler


def create_server(settings=None, desk=None):
    settings = settings or Settings.from_env()
    desk = desk or Desk(settings.db_path, settings.target)
    stopping = threading.Event()
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(desk, stopping))
    server.daemon_threads = True
    original = server.shutdown

    def shutdown():
        stopping.set()  # end open SSE streams so shutdown never hangs on them
        original()

    server.shutdown = shutdown
    return server
