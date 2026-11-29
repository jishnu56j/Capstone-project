import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection

from server import BackendServer


class BackendServerTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = os.path.join(self.temp_dir.name, "test.db")
        self.server = self._start_server()

    def _start_server(self, ready=True):
        srv = BackendServer(("127.0.0.1", 0), "test-sha", ready=ready, db_path=self.db_path)
        worker = threading.Thread(target=srv.serve_forever)
        worker.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(srv.shutdown)
        return srv

    def request(self, method, path, body=None, server=None, headers=None):
        target = server or self.server
        conn = HTTPConnection(*target.server_address, timeout=2)
        try:
            request_headers = dict(headers or {})
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                request_headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=request_headers)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type"), resp.read().decode("utf-8")
        finally:
            conn.close()

    def test_health_and_readiness(self):
        code, kind, body = self.request("GET", "/health")
        self.assertEqual((code, kind), (200, "application/json"))
        data = json.loads(body)
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["service"], "backend")
        self.assertEqual(data["revision"], "test-sha")
        self.assertEqual(data["database"], "connected")

        self.server.ready = False
        code, _, body = self.request("GET", "/health")
        self.assertEqual(code, 503)
        self.assertEqual(json.loads(body)["status"], "unready")

    def test_api_token_protects_backend_routes(self):
        self.server.api_token = "test-token"

        code, _, body = self.request("GET", "/api/status")
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(body)["error"], "unauthorized")

        code, _, body = self.request("POST", "/api/events", {"title": "Blocked"})
        self.assertEqual(code, 401)
        self.assertEqual(json.loads(body)["error"], "unauthorized")

        code, _, body = self.request("GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"], "ready")

        code, _, body = self.request(
            "POST",
            "/api/events",
            {"title": "Allowed"},
            headers={"Authorization": "Bearer test-token"},
        )
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(body)["event"]["title"], "Allowed")

    def test_events_crud_and_persistence(self):
        code, _, body = self.request(
            "POST",
            "/api/events",
            {"title": "Staging rollout", "source": "ci", "severity": "info", "message": "ok"},
        )
        self.assertEqual(code, 201)
        created = json.loads(body)["event"]
        self.assertEqual(created["status"], "open")
        event_id = created["id"]

        code, _, body = self.request("GET", "/api/events?severity=info")
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(body)["events"]), 1)

        code, _, body = self.request("POST", f"/api/events/{event_id}/resolve")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["event"]["status"], "resolved")

        # Verify SQLite persistence across a server restart on the same DB file.
        self.server.shutdown()
        self.server.server_close()
        restarted = self._start_server()
        code, _, body = self.request("GET", "/api/events", server=restarted)
        self.assertEqual(code, 200)
        events = json.loads(body)["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "resolved")

        code, _, _ = self.request("DELETE", f"/api/events/{event_id}", server=restarted)
        self.assertEqual(code, 200)
        code, _, body = self.request("GET", "/api/events", server=restarted)
        self.assertEqual(json.loads(body)["events"], [])

    def test_validation_and_telemetry_metrics(self):
        code, _, _ = self.request("POST", "/api/events", {"title": ""})
        self.assertEqual(code, 400)

        code, _, _ = self.request("POST", "/internal/telemetry", {"route": "/", "code": 200})
        self.assertEqual(code, 202)
        code, _, _ = self.request("GET", "/missing")
        self.assertEqual(code, 404)

        code, kind, body = self.request("GET", "/metrics")
        self.assertEqual(code, 200)
        self.assertTrue(kind.startswith("application/openmetrics-text"))
        self.assertIn('http_requests_total{route="/",code="200"} 1', body)
        self.assertIn('http_requests_total{route="unmatched",code="404"} 1', body)
        self.assertTrue(body.endswith("# EOF\n"))
