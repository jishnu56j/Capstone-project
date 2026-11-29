import json
import sys
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from server import BackendServer  # noqa: E402
from service import Server  # noqa: E402


class FrontendProxyTest(unittest.TestCase):
    def setUp(self):
        self.backend = BackendServer(("127.0.0.1", 0), "test-sha", db_path=":memory:")
        self.backend_thread = threading.Thread(target=self.backend.serve_forever)
        self.backend_thread.start()
        self.addCleanup(self.backend.server_close)
        self.addCleanup(self.backend_thread.join)
        self.addCleanup(self.backend.shutdown)

        backend_port = self.backend.server_address[1]
        self.frontend = Server(("127.0.0.1", 0), backend_url=f"http://127.0.0.1:{backend_port}")
        self.frontend_thread = threading.Thread(target=self.frontend.serve_forever)
        self.frontend_thread.start()
        self.addCleanup(self.frontend.server_close)
        self.addCleanup(self.frontend_thread.join)
        self.addCleanup(self.frontend.shutdown)

    def request(self, method, path, body=None):
        conn = HTTPConnection(*self.frontend.server_address, timeout=3)
        try:
            headers = {}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type"), resp.read().decode("utf-8")
        finally:
            conn.close()

    def test_frontend_html_and_favicon(self):
        code, kind, body = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertTrue(kind.startswith("text/html"))
        self.assertIn("Health status", body)
        self.assertIn("Service metrics", body)

        fav_code, _, _ = self.request("GET", "/favicon.ico")
        self.assertEqual(fav_code, 204)

    def test_proxied_health_and_events(self):
        code, kind, body = self.request("GET", "/health")
        self.assertEqual((code, kind), (200, "application/json"))
        self.assertEqual(json.loads(body)["status"], "ready")
        self.assertEqual(json.loads(body)["revision"], "test-sha")

        code, _, body = self.request(
            "POST", "/api/events", {"title": "Build passed", "source": "ci", "severity": "info"}
        )
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(body)["event"]["title"], "Build passed")

        code, _, body = self.request("GET", "/api/events")
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(body)["events"]), 1)

    def test_telemetry_forwarded_to_backend_metrics(self):
        self.assertEqual(self.request("GET", "/")[0], 200)
        self.assertEqual(self.request("GET", "/example?token=private")[0], 404)
        self.frontend._telemetry_queue.join()

        code, kind, body = self.request("GET", "/metrics")
        self.assertEqual(code, 200)
        self.assertTrue(kind.startswith("application/openmetrics-text"))
        self.assertIn('http_requests_total{route="/",code="200"} 1', body)
        self.assertIn('http_requests_total{route="unmatched",code="404"} 1', body)
        self.assertNotIn("private", body)

    def test_backend_unreachable_returns_503(self):
        self.backend.shutdown()
        self.backend.server_close()
        code, _, body = self.request("GET", "/health")
        self.assertEqual(code, 503)
        self.assertEqual(json.loads(body)["status"], "unready")
