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


def source_env(directory):
    return {"ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR": str(directory),
            "ANDY_OPS_ORCHESTRATOR_PRODUCER_UID": str(os.geteuid()),
            "ANDY_OPS_ORCHESTRATOR_PROJECTION_GID": str(os.getegid()),
            "ANDY_OPS_ORCHESTRATOR_READER_UID": str(os.geteuid())}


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

    def test_optional_budget_sanitizes_and_expires(self):
        now = int(NOW.timestamp())
        self.data["budget"] = {"version":1, "active_reservations":2, "reserved_tokens":100,
            "measured_tokens":40,"uncertain_attempts":2,"private":"not exposed",
            "quota":{"source":"codex-app-server/account/rateLimits/read","status":"known",
                     "observed_at": now-1,"valid_until":now+5,"ordinary_allowed":True,
                     "private":"not exposed","windows":[{"kind":k,"used_percent":15,"reset_at":now+50,
                        "duration_minutes":60,"private":"not exposed"} for k in ("primary","secondary")]}}
        view=self.sanitize(self.data,NOW)["budget"]
        self.assertEqual(view["quota"]["status"],"known")
        self.assertNotIn("not exposed",json.dumps(view))
        self.assertEqual(self.sanitize(self.data,NOW+dt.timedelta(seconds=6))["budget"]["quota"]["status"],"unknown")

    def test_typed_one_window_and_unknown_projection(self):
        now=int(NOW.timestamp())
        q={"source":"codex-app-server/account/rateLimits/read","status":"known",
           "observed_at":now-1,"valid_until":now+5,"ordinary_allowed":True,
           "topology":["primary"],"classification":{"identity":"verified","bucket":"coherent",
           "ordinary":"allowed","spend":"clear","reached":"clear","primary":"valid",
           "secondary":"non_applicable","private":"not exposed"},
           "windows":[{"kind":"primary","used_percent":15,"reset_at":now+10,"duration_minutes":60}],
           "_binding":"not exposed"}
        self.data["budget"]={"version":1,"active_reservations":1,"reserved_tokens":100,
                             "measured_tokens":40,"uncertain_attempts":1,"quota":q}
        view=self.sanitize(self.data,NOW)["budget"]
        self.assertEqual(view["quota"]["topology"],["primary"])
        self.assertTrue(view["quota"]["ordinary_allowed"])
        self.assertNotIn("not exposed",json.dumps(view))
        expired=self.sanitize(self.data,NOW+dt.timedelta(seconds=6))["budget"]
        self.assertEqual(expired["quota"]["status"],"unknown")
        self.assertEqual(expired["active_reservations"],1)
        q["classification"]["secondary"]="null"
        with self.assertRaises(ValueError):
            self.sanitize(self.data,NOW)
        q.update(status="unknown",windows=[])
        view=self.sanitize(self.data,NOW)["budget"]
        self.assertEqual(view["quota"]["classification"]["secondary"],"null")
        self.assertEqual(view["quota"]["windows"],[])

    def test_composed_health_and_budget_expire_independently(self):
        observed = dt.datetime.fromisoformat(self.data["observed_at"])
        stamp = int(observed.timestamp())
        self.data["execution_health"] = [{"issue":552,"run":"b"*32,"attempt":"a"*32,
            "state":"active","reason":"verified_checkpoint","heartbeat_age_seconds":1,
            "valid_for_seconds":8,"progress_source":"codex_event","progress_age_seconds":5,
            "agent_phase":"turn_open","private":"not exposed"}]
        self.data["budget"] = {"version":1,"active_reservations":1,"reserved_tokens":100,
            "measured_tokens":40,"uncertain_attempts":1,"private":"not exposed",
            "quota":{"source":"codex-app-server/account/rateLimits/read","status":"known",
                     "observed_at":stamp,"valid_until":stamp+3,"ordinary_allowed":True,
                     "windows":[{"kind":k,"used_percent":15,"reset_at":stamp+50,
                                 "duration_minutes":60} for k in ("primary","secondary")]}}
        fresh = self.sanitize(self.data,observed+dt.timedelta(seconds=1))
        self.assertEqual(fresh["execution_health"][0]["state"],"active")
        self.assertEqual(fresh["budget"]["quota"]["status"],"known")
        self.assertNotIn("not exposed",json.dumps(fresh))
        expired = self.sanitize(self.data,observed+dt.timedelta(seconds=4))
        self.assertEqual(expired["execution_health"][0]["state"],"active")
        self.assertEqual(expired["budget"]["quota"]["status"],"unknown")
        self.assertEqual(expired["budget"]["active_reservations"],1)
        self.data["budget"]["quota"]["valid_until"] = stamp+20
        expired = self.sanitize(self.data,observed+dt.timedelta(seconds=9))
        self.assertEqual(expired["execution_health"][0]["state"],"unknown")
        self.assertEqual(expired["budget"]["quota"]["status"],"known")
        self.assertEqual(expired["execution_health"][0]["agent_phase"],"turn_open")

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
            with patch.dict(os.environ, source_env(directory)):
                self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "unavailable")
                p.write_text(json.dumps(self.data))
                p.chmod(0o640)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"fresh")
                p.chmod(0o644)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                p.unlink()
                p.symlink_to("/etc/passwd")
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                p.unlink()
                os.mkfifo(p)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                p.unlink()
                p.write_bytes(b"x"*140000)
                p.chmod(0o640)
                self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"invalid")
                self.assertEqual(self.read_snapshot(Path(directory),NOW)["status"],"invalid")
        with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR":""}):
            self.assertEqual(self.read_snapshot(PANEL,NOW)["status"],"disabled")

    def test_validity_bound(self):
        observed = dt.datetime.fromisoformat(self.data["observed_at"])
        self.data["valid_until"] = (observed + dt.timedelta(hours=2)).isoformat()
        self.assertEqual(self.sanitize(self.data, NOW)["status"], "fresh")
        self.data["valid_until"] = (observed + dt.timedelta(hours=2, seconds=1)).isoformat()
        with self.assertRaises(ValueError):
            self.sanitize(self.data, NOW)

    def test_ancestor_and_identity_guards(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / "producer"
            private.mkdir(mode=0o700)
            f = private / "state-v1.json"
            f.write_text(json.dumps(self.data))
            f.chmod(0o640)
            with patch.dict(os.environ, source_env(private)):
                self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "fresh")
                with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_PRODUCER_UID":str(os.geteuid()+1)}):
                    self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "access_denied")
                with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_PROJECTION_GID":str(os.getegid()+1)}):
                    self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "access_denied")
                with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_READER_UID":str(os.geteuid()+1)}):
                    self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "access_denied")
                with patch.dict(os.environ, {"ANDY_OPS_ORCHESTRATOR_PRODUCER_UID":""}):
                    self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "invalid")
                root.chmod(0o777)
                try:
                    self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "access_denied")
                finally:
                    root.chmod(0o700)
                hardlink = root / "other"
                os.link(f, hardlink)
                self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "invalid")
                hardlink.unlink()
            alias = root / "alias"
            alias.symlink_to(root, target_is_directory=True)
            with patch.dict(os.environ, source_env(alias / "producer")):
                self.assertEqual(self.read_snapshot(PANEL, NOW)["status"], "invalid")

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
                http.shutdown()
                http.server_close()
                thread.join(timeout=2)

class QueueOnlyContractTests(unittest.TestCase):
    def test_unknown_runtime_and_historical_receipt(self):
        load_panel()
        from orchestrator_observability import sanitize
        raw = copy.deepcopy(FIXTURE)
        raw.update(observation_scope="queue_only", mode="inactive", health="unknown",
                   running=None,running_count=None,pending_reconciliation_count=None,last_return=None)
        historic = (NOW - dt.timedelta(days=1)).isoformat()
        raw["historical_return"] = dict(issue=900001,sha="a"*40,at=historic,
            source_observed_at=historic,outcome="ok",duration_seconds=12,
            tokens={"input_tokens":3, "private":55},private="secret")
        response = sanitize(raw,NOW)
        self.assertEqual(response["status"],"fresh")
        self.assertIsNone(response["running_count"])
        self.assertIsNone(response["pending_reconciliation_count"])
        self.assertEqual(response["historical_return"]["at"],historic)
        self.assertEqual(response["historical_return"]["tokens"], {"input_tokens":3})
        self.assertNotIn("secret",json.dumps(response))
        self.assertEqual(sanitize(raw,NOW+dt.timedelta(hours=3))["status"],"stale")
        for change in ({"running_count":0},{"pending_reconciliation_count":0},
                       {"health":"idle"},{"mode":"isolated_pilot"},
                       {"last_return":raw["historical_return"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                sanitize(dict(raw,**change),NOW)
        raw["historical_return"]["source_observed_at"] = raw["observed_at"]
        with self.assertRaises(ValueError):
            sanitize(raw,NOW)
