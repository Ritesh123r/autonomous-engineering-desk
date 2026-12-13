import http.client
import json
import threading
import urllib.error
import urllib.request
from dataclasses import replace

from desk.api.server import create_server
from desk.config import Settings

from .helpers import DeskCase


class ApiTests(DeskCase):
    def setUp(self):
        super().setUp()
        settings = replace(Settings.from_env(), host="127.0.0.1", port=0)
        self.server = create_server(settings, self.desk)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None, actor="alex:requester", raw=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json", "X-Actor": actor}
        )
        try:
            with urllib.request.urlopen(req) as res:
                return res.status, json.loads(res.read()), res.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), e.headers

    def test_health_and_security_headers(self):
        status, body, headers = self.call("/api/health")
        self.assertEqual((status, body["production_access"]), (200, False))
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])

    def test_create_and_errors(self):
        status, body, _ = self.call("/api/requests", {"text": "The dashboard is showing wrong numbers"})
        self.assertEqual((status, body["state"]), (200, "clarifying"))
        rid = body["id"]
        self.assertEqual(self.call(f"/api/requests/{rid}/approve", {}, actor="sam:engineer")[0], 403)
        self.assertEqual(self.call(f"/api/requests/{rid}/approve", {}, actor="jordan:approver")[0], 409)
        self.assertEqual(self.call("/api/requests", {"text": "x"}, actor="nobody")[0], 403)
        self.assertEqual(self.call("/api/requests/REQ-NOPE")[0], 404)
        self.assertEqual(self.call("/api/nope")[0], 404)
        self.assertEqual(self.call(f"/api/requests/{rid}/frobnicate", {})[0], 404)
        self.assertEqual(self.call("/api/requests", raw=b"{not json")[0], 400)
        self.assertEqual(self.call("/api/requests", raw=b"[]")[0], 400)

    def test_body_limit(self):
        self.assertEqual(self.call("/api/requests", raw=b"x" * (65 * 1024))[0], 413)

    def test_demo_and_static(self):
        status, body, _ = self.call("/api/demo/calling_policy", {})
        self.assertEqual(body["state"], "resolved_no_change")
        with urllib.request.urlopen(self.base + "/") as res:
            self.assertIn(b"<html", res.read().lower())

    def test_health_reports_llm_and_version(self):
        _, body, _ = self.call("/api/health")
        self.assertEqual((body["llm"], body["status"]), ("off", "ok"))
        self.assertTrue(body["version"])

    def test_list_metrics_verify_and_merge(self):
        a = self.call("/api/requests", {"text": "The collection dashboard is showing incorrect numbers."})[1]["id"]
        b = self.call("/api/requests", {"text": "Collection dashboard showing incorrect numbers"})[1]["id"]
        _, rows, _ = self.call("/api/requests")
        self.assertEqual(rows[0]["needs"], ["requester"])
        self.assertEqual(rows[0]["priority"], "P3")
        _, view, _ = self.call(f"/api/requests/{b}")
        self.assertEqual(view["similar"][0]["id"], a)
        self.assertEqual(view["next_action"]["action"], "answer")
        self.assertEqual(self.call(f"/api/requests/{b}/merge", {}, actor="sam:engineer")[0], 409)
        self.assertEqual(self.call(f"/api/requests/{b}/merge", {"into": a}, actor="jordan:approver")[0], 403)
        status, merged, _ = self.call(f"/api/requests/{b}/merge", {"into": a}, actor="sam:engineer")
        self.assertEqual((status, merged["state"], merged["duplicate_of"]), (200, "closed", a))
        _, m, _ = self.call("/api/metrics")
        self.assertEqual(m["total"], 2)
        _, v, _ = self.call("/api/verify")
        self.assertEqual((v["ok"], v["broken_at"]), (True, None))

    def test_seed_demo(self):
        status, body, _ = self.call("/api/demo/seed", {})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(body["seeded"]), 12)
        _, rows, _ = self.call("/api/requests")
        self.assertGreaterEqual(len({r["state"] for r in rows}), 8)
        self.assertGreaterEqual(len({r["priority"] for r in rows}), 3)
        self.assertIn("seed", self.call("/api/scenarios")[1]["scenarios"])

    def test_stream_sends_updates(self):
        rid = self.call("/api/requests", {"text": "The collection dashboard is showing incorrect numbers."})[1]["id"]
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", f"/api/requests/{rid}/stream")
        res = conn.getresponse()
        self.assertEqual(res.status, 200)
        self.assertIn("text/event-stream", res.getheader("Content-Type"))

        def next_event():
            lines = []
            while True:
                line = res.fp.readline().decode()
                if line in ("\n", ""):
                    if lines:
                        return lines
                    continue
                lines.append(line.rstrip("\n"))

        first = next_event()
        self.assertEqual(first[0], "event: update")
        self.assertEqual(json.loads(first[1][len("data: ") :])["state"], "clarifying")
        # other requests are served while the stream is open
        self.assertEqual(self.call(f"/api/requests/{rid}/answer", {"text": "1,000"})[0], 200)
        second = next_event()
        self.assertEqual(json.loads(second[1][len("data: ") :])["facts"], {"expected": "1,000"})
        self.assertEqual(self.call("/api/requests/REQ-NOPE/stream")[0], 404)
