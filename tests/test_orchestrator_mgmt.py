"""Synthetic snapshot and actual HTTP handler tests; never invoke sampler/runner."""
import copy
import datetime as dt
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from test_tcpbrain_mgmt_http import load_panel, PANEL

FIXTURE = json.loads((Path(__file__).parent / "fixtures/orchestrator-mgmt-state-v1.json").read_text())
NOW = dt.datetime.fromisoformat("2030-01-01T12:01:00+00:00")


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.panel = load_panel()
        from orchestrator_observability import sanitize, read_snapshot
        self.sanitize, self.read_snapshot = sanitize, read_snapshot
        self.data = copy.deepcopy(FIXTURE)

    def test_shared_fixture_and_omission(self):
        self.data["private"] = "secret"
        self.data["running"]["prompt"] = "secret"
        actual = self.sanitize(self.data, NOW)
        self.assertEqual(actual["running_count"], 1)
        self.assertEqual(actual["queue"]["counts"]["Fila de auditoria"], 4)
        self.assertIsNone(actual["running"]["tokens"])
        self.assertNotIn("secret", json.dumps(actual))

    def test_empty_blocked_and_timeout_return(self):
        self.data.update(running=None, running_count=0, health="blocked",
                         pending_reconciliation_count=1, queue=None)
        self.data["last_poll"]["outcome"] = "error"
        self.data["last_return"] = dict(issue=900001, sha="a"*40, outcome="timeout",
            at=self.data["observed_at"], duration_seconds=12,
            tokens=dict(input_tokens=100, cached_input_tokens=20, output_tokens=5,
                        reasoning_output_tokens=2, private="secret"))
        result = self.sanitize(self.data, NOW)
        self.assertEqual(result["last_return"]["outcome"], "timeout")
        self.assertEqual(result["last_return"]["tokens"]["cached_input_tokens"], 20)
        self.assertNotIn("private", result["last_return"]["tokens"])
        self.assertIsNone(result["queue"])
        self.data["queue"] = {"counts": {k:0 for k in FIXTURE["queue"]["counts"]}, "pilots":[]}
        self.assertEqual(self.sanitize(self.data, NOW)["queue"]["pilots"], [])

    def test_stale_excludes_runtime(self):
        actual = self.sanitize(self.data, NOW + dt.timedelta(minutes=2))
        self.assertEqual(actual["status"], "stale")
        self.assertNotIn("running", actual)

    def test_hostile_fields(self):
        for key, value in (("issue","javascript:alert(1)"), ("sha","<script>")):
            bad = copy.deepcopy(self.data)
            bad["running"][key] = value
            with self.assertRaises(ValueError):
                self.sanitize(bad, NOW)

    def test_read_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "state-v1.json"
            with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR":directory}):
                self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "unavailable")
                p.write_text(json.dumps(self.data)); p.chmod(0o640)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"fresh")
                p.chmod(0o644)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                p.unlink(); p.symlink_to("/etc/passwd")
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                p.unlink(); os.mkfifo(p)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                p.unlink(); p.write_bytes(b"x"*140000); p.chmod(0o640)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                self.assertEqual(self.read_snapshot(Path(directory),NOW)["status"],"invalid")
        with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR":""}):
            self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"disabled")

    def test_actual_route_no_effects(self):
        with patch.object(self.panel, "read_snapshot", return_value={"status":"disabled"}) as reader:
            http = ThreadingHTTPServer(("127.0.0.1",0),self.panel.OpsHandler)
            thread = threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{http.server_port}"
            try:
                with urlopen(base+"/api/orchestrator/state?path=/etc/passwd",timeout=3) as r:
                    self.assertEqual(json.load(r),{"status":"disabled"})
                    self.assertIn("no-store",r.headers["Cache-Control"])
                    self.assertIn("script-src 'self'",r.headers["Content-Security-Policy"])
                for path in ("/api/orchestrator/state","/api/orchestrator/refresh"):
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(Request(base+path,data=b"{}"),timeout=3)
                    self.assertEqual(ctx.exception.code,501)
                reader.assert_called_once_with(PANEL)
                with urlopen(base+"/",timeout=3) as r:
                    raw=r.read()
                    for tab in ("compute","context-performance","ar1001","chat","investigator",
                                "transport","goaccess","dozzle","flow-e2e","live-message","network","orchestrator"):
                        self.assertIn(('data-tab="'+tab+'"').encode(), raw)
                        self.assertIn(('id="'+tab+'-view"').encode(),raw)
            finally:
                http.shutdown(); http.server_close(); thread.join(timeout=2)
