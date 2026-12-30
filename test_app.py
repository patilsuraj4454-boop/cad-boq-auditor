"""Endpoint tests for app.py, using a real local HTTP server."""

import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app import create_server

BASE = Path(__file__).resolve().parent


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8")

    def test_dashboard_health_and_sample(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("Live audit", body)
        status, body = self.request("/api/sample")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIn("Kitchen", data["plan_text"])
        self.assertTrue(data["audit"]["mismatch_flags"])

    def test_audit_with_real_input(self):
        status, body = self.request(
            "/api/audit",
            {
                "dxf_text": (BASE / "sample.dxf").read_text(),
                "plan_dimensions": [
                    {"name": "Kitchen", "width": 10, "height": 11, "unit": "ft"},
                    {"name": "Bedroom", "width": 12, "height": 10, "unit": "ft"},
                ],
            },
        )
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIn("LINE", data["entity_counts"])
        self.assertTrue(data["mismatch_flags"])
        self.assertIn("Kitchen", data["rooms"])

    def test_audit_validation(self):
        status, _ = self.request("/api/audit", {"dxf_text": "", "plan_text": ""})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
