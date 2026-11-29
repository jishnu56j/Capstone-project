"""Standalone backend REST API, SQLite persistence, health, and OpenMetrics server."""
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from db import VALID_SEVERITIES, VALID_STATUSES, EventStore


class BackendServer(ThreadingHTTPServer):
    """HTTP backend server managing health, OpenMetrics telemetry, and SQLite events."""

    def __init__(self, address, revision="local", ready=True, db_path=":memory:"):
        self.revision = revision
        self.ready = ready
        self.api_token = os.getenv("API_TOKEN", "")
        self.started_at = time.monotonic()
        self.counts = {}
        self.metrics_lock = Lock()
        self.store = EventStore(db_path)
        super().__init__(address, BackendHandler)

    def server_close(self):
        try:
            self.store.close()
        finally:
            super().server_close()

    def record_request(self, route, code):
        key = (route, code)
        with self.metrics_lock:
            self.counts[key] = self.counts.get(key, 0) + 1


class BackendHandler(BaseHTTPRequestHandler):
    """REST API handler for health, status, events CRUD, telemetry, and OpenMetrics."""

    MAX_BODY_BYTES = 16384

    def log_message(self, *_args):
        # Avoid logging client IP addresses or query parameters.
        pass

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path != "/health" and not self._authorize_request():
            return

        if path == "/metrics":
            self._handle_metrics()
            return

        if path == "/health":
            db_ok = False
            try:
                db_ok = self.server.store.ping()
            except Exception:
                db_ok = False
            healthy = self.server.ready and db_ok
            code = 200 if healthy else 503
            self._send_tracked_json("/health", code, {
                "status": "ready" if healthy else "unready",
                "service": "backend",
                "revision": self.server.revision,
                "database": "connected" if db_ok else "error",
                "uptime_seconds": round(time.monotonic() - self.server.started_at, 2),
            })
            return

        if path == "/api/status":
            severity_counts = self.server.store.counts_by_severity()
            self._send_tracked_json("/api/status", 200, {
                "service": "backend",
                "status": "ready" if self.server.ready else "unready",
                "revision": self.server.revision,
                "uptime_seconds": round(time.monotonic() - self.server.started_at, 2),
                "events": {
                    "total": sum(severity_counts.values()),
                    "by_severity": severity_counts,
                },
            })
            return

        if path == "/api/events":
            severity = query.get("severity", [None])[0]
            status = query.get("status", [None])[0]
            limit_raw = query.get("limit", ["50"])[0]
            if severity and severity not in VALID_SEVERITIES:
                self._send_tracked_json("/api/events", 400, {"error": "invalid severity"})
                return
            if status and status not in VALID_STATUSES:
                self._send_tracked_json("/api/events", 400, {"error": "invalid status"})
                return
            try:
                limit = int(limit_raw)
            except ValueError:
                self._send_tracked_json("/api/events", 400, {"error": "limit must be an integer"})
                return
            events = self.server.store.list_events(severity=severity, status=status, limit=limit)
            self._send_tracked_json("/api/events", 200, {"events": events})
            return

        self._send_tracked_json("unmatched", 404, {"error": "not found"})

    def do_POST(self):
        path = urlsplit(self.path).path

        if not self._authorize_request():
            return

        if path == "/internal/telemetry":
            payload, err = self._read_json_body()
            if err:
                self._send_json(400, {"error": err})
                return
            route = str(payload.get("route", "/"))[:64]
            try:
                code = int(payload.get("code", 200))
            except (TypeError, ValueError):
                self._send_json(400, {"error": "code must be an integer"})
                return
            self.server.record_request(route, code)
            self._send_json(202, {"recorded": True})
            return

        if path == "/api/events":
            payload, err = self._read_json_body()
            if err:
                self._send_tracked_json("/api/events", 400, {"error": err})
                return
            title = str(payload.get("title", "")).strip()
            source = str(payload.get("source", "manual")).strip() or "manual"
            severity = str(payload.get("severity", "info")).strip().lower()
            message = str(payload.get("message", "")).strip()
            if not title:
                self._send_tracked_json("/api/events", 400, {"error": "title is required"})
                return
            if len(title) > 120 or len(source) > 60 or len(message) > 500:
                self._send_tracked_json("/api/events", 400, {"error": "field exceeds max length"})
                return
            if severity not in VALID_SEVERITIES:
                self._send_tracked_json(
                    "/api/events", 400, {"error": "severity must be info, warning, or critical"}
                )
                return
            event = self.server.store.create_event(
                title=title, source=source, severity=severity, message=message
            )
            self._send_tracked_json("/api/events", 201, {"event": event})
            return

        event_id = self._parse_event_action(path, suffix="/resolve")
        if event_id is not None:
            event = self.server.store.resolve_event(event_id)
            if event is None:
                self._send_tracked_json("/api/events", 404, {"error": "event not found"})
                return
            self._send_tracked_json("/api/events", 200, {"event": event})
            return

        self._send_tracked_json("unmatched", 404, {"error": "not found"})

    def do_PATCH(self):
        path = urlsplit(self.path).path
        if not self._authorize_request():
            return
        event_id = self._parse_event_action(path, suffix="")
        if event_id is not None:
            event = self.server.store.resolve_event(event_id)
            if event is None:
                self._send_tracked_json("/api/events", 404, {"error": "event not found"})
                return
            self._send_tracked_json("/api/events", 200, {"event": event})
            return
        self._send_tracked_json("unmatched", 404, {"error": "not found"})

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if not self._authorize_request():
            return
        event_id = self._parse_event_action(path, suffix="")
        if event_id is not None:
            deleted = self.server.store.delete_event(event_id)
            if not deleted:
                self._send_tracked_json("/api/events", 404, {"error": "event not found"})
                return
            self._send_tracked_json("/api/events", 200, {"deleted": event_id})
            return
        self._send_tracked_json("unmatched", 404, {"error": "not found"})

    def _authorize_request(self):
        token = self.server.api_token
        if not token:
            return True
        expected = f"Bearer {token}".encode("utf-8")
        supplied = self.headers.get("Authorization", "").encode("utf-8")
        if hmac.compare_digest(supplied, expected):
            return True
        self._send_json(401, {"error": "unauthorized"})
        return False

    def _parse_event_action(self, path, suffix):
        prefix = "/api/events/"
        if not path.startswith(prefix):
            return None
        rest = path[len(prefix):]
        if suffix:
            if not rest.endswith(suffix):
                return None
            rest = rest[: -len(suffix)]
        if not rest.isdigit():
            return None
        return int(rest)

    def _read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, "invalid Content-Length"
        if length <= 0:
            return {}, None
        if length > self.MAX_BODY_BYTES:
            return None, "request body too large"
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "invalid JSON payload"
        if not isinstance(data, dict):
            return None, "JSON payload must be an object"
        return data, None

    def _handle_metrics(self):
        with self.server.metrics_lock:
            request_samples = [
                f'http_requests_total{{route="{route}",code="{code}"}} {count}'
                for (route, code), count in sorted(self.server.counts.items())
            ]
        severity_counts = self.server.store.counts_by_severity()
        event_samples = [
            f'backend_events_total{{severity="{sev}"}} {count}'
            for sev, count in sorted(severity_counts.items())
        ]
        body = "\n".join([
            "# HELP http_requests HTTP requests excluding scrapes.",
            "# TYPE http_requests counter",
            *request_samples,
            "# HELP backend_events Stored pipeline events by severity.",
            "# TYPE backend_events gauge",
            *event_samples,
            "# EOF",
            "",
        ])
        self._respond(200, "application/openmetrics-text; version=1.0.0; charset=utf-8", body)

    def _send_tracked_json(self, route, code, payload):
        self.server.record_request(route, code)
        self._send_json(code, payload)

    def _send_json(self, code, payload):
        self._respond(code, "application/json", json.dumps(payload))

    def _respond(self, code, content_type, body):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def resolve_db_path():
    """Return configured SQLite path, falling back to in-memory if directory is read-only."""
    configured = os.getenv("DB_PATH", "/data/backend.db")
    if configured == ":memory:":
        return configured
    parent = os.path.dirname(configured) or "."
    try:
        os.makedirs(parent, exist_ok=True)
        probe = os.path.join(parent, ".write-probe")
        with open(probe, "w", encoding="utf-8"):
            pass
        os.remove(probe)
        return configured
    except OSError:
        return ":memory:"


if __name__ == "__main__":
    with BackendServer(
        ("0.0.0.0", int(os.getenv("PORT", "8081"))),
        os.getenv("REVISION", "local"),
        os.getenv("READINESS_FAIL", "0") != "1",
        resolve_db_path(),
    ) as server:
        server.serve_forever()
