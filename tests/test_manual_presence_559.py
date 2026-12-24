import datetime as dt
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/github-orchestrator"))
from manual_presence import correlate, collect  # noqa: E402
from controller import Blocked, COMMAND_DEADLINE, GitHub, observe_queue_once  # noqa: E402

spec = importlib.util.spec_from_file_location("mgmt559", ROOT / "ops/provisioning/andy-ops-panel/orchestrator_observability.py")
mgmt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mgmt)

NOW = dt.datetime(2030,1,1,12,0,0,tzinfo=dt.timezone.utc)
REPO = "escossio/attention-router"
OWNER = "escossio"
A, B = "a"*32, "b"*32


def comment(i, body, seconds):
    t = (NOW + dt.timedelta(seconds=seconds)).isoformat()
    return dict(id=i, body=body, created_at=t, updated_at=t, user={"login":OWNER})


def record(i, seconds, **kw):
    data = dict(repo=REPO,issue=559,attempt=A,decision=1,kind="claim",
        previous=None,phase="progress",dependency=None,pr=None,sha=None,
        observed_at=(NOW+dt.timedelta(seconds=seconds)).isoformat(),evidence_ref=f"{i:032x}")
    data.update(kw)
    return comment(i, "EXECUÇÃO\n\x60\x60\x60andy-manual-presence-v1\n"+json.dumps(data)+"\n\x60\x60\x60", seconds)


AUDIT = comment(1, "AUDITORIA — autorização", -300)

class Tests(unittest.TestCase):
    def row(self, *comments, now=NOW):
        return correlate(559, [AUDIT,*comments], REPO, OWNER, now, {554:"Planejado"})

    def test_recent_expiry_and_resume(self):
        self.assertEqual(self.row(record(2,-10))["activity"],"recent")
        self.assertEqual(self.row(record(2,-120))["reason"],"expired")
        r=self.row(record(2,-30), record(3,-10,kind="resume",previous=A,attempt=B))
        self.assertEqual(r["attempt"],B)
        self.assertEqual(self.row(record(2,-30),record(3,-10,kind="claim",attempt=B))["reason"],"conflict")

    def test_wait_and_dependency(self):
        r=self.row(record(2,-10,phase="waiting_dependency",dependency=554))
        self.assertEqual(r["dependency_state"],"Planejado")
        self.assertIsNone(self.row(record(2,-10,phase="waiting_dependency",dependency=555))["dependency_state"])
        self.assertEqual(r["ci"],"unknown")

    def test_invalid_history(self):
        self.assertEqual(self.row()["reason"],"unbound")
        self.assertEqual(self.row(record(2,-10,issue=550))["reason"],"invalid_event")
        self.assertEqual(self.row(record(2,1))["reason"],"invalid_event")
        e=record(2,-10)
        e["updated_at"]=NOW.isoformat()
        self.assertEqual(self.row(e)["reason"],"invalid_event")
        self.assertEqual(self.row(record(2,-30),record(3,-10,kind="checkpoint",evidence_ref=f"{2:032x}"))["reason"],"invalid_event")
        self.assertEqual(self.row(record(2,-30),record(3,-10,kind="checkpoint",attempt=B))["reason"],"conflict")
        self.assertEqual(self.row(record(2,-30),record(2,-10))["reason"],"incomplete")
        self.assertEqual(self.row(comment(2,"EXECUÇÃO antiga",-40),record(3,-10))["reason"],"conflict")
        self.assertEqual(self.row(record(2,-30),comment(3,"AUDITORIA — decisão nova",-10))["reason"],"unbound")

    def test_collection_boundaries_and_ci(self):
        class Fake:
            def __init__(self): self.calls=0
            def issue(self,n,*,max_comments):
                self.calls+=1
                assert max_comments==100
                return {"number":n,"state":"open"},[AUDIT,record(2,-10,pr=42,sha="c"*40)]
            def manual_ci(self,pr,sha):
                assert (pr,sha)==(42,"c"*40)
                return "pending"
        f=Fake()
        config={"repo":REPO,"authority":OWNER}
        result=collect(f,{559:("id","Em execução")},config,lambda:NOW)
        self.assertEqual(result["rows"][0]["ci"],"pending")
        self.assertNotIn("_sha",result["rows"][0])
        self.assertEqual(collect(f,None,config,lambda:NOW)["status"],"unavailable")
        self.assertEqual(collect(f,{i:("x","Em execução") for i in range(1,10)},config,lambda:NOW)["status"],"overflow")
        self.assertEqual(f.calls,1)
        with patch.object(f,"issue",side_effect=ValueError()):
            self.assertEqual(collect(f,{559:("id","Em execução")},config,lambda:NOW)["rows"][0]["reason"],"incomplete")
        # Native check status remains separate, even if all checks complete.
        with patch("controller.cmd",side_effect=[json.dumps({"id":42,"number":42,"state":"open","head":{"sha":"c"*40,"repo":{"full_name":REPO}}}),
                json.dumps({"total_count":2,"check_runs":[{"id":1,"status":"in_progress","head_sha":"c"*40}]})]):
            self.assertEqual(GitHub(dict(repo=REPO,project=1)).manual_ci(42,"c"*40),"unknown")

    def test_attempt_ids_never_recycled_across_decisions(self):
        first = record(2, -60)
        second = record(3, -40, kind="resume", previous=A, attempt=B)
        self.assertEqual(self.row(first, second, record(4, -20, kind="resume",
                                                     previous=B, attempt=A))["reason"], "conflict")
        decision = comment(4, "AUDITORIA — nova decisão", -30)
        self.assertEqual(self.row(first, second, decision, record(5, -10, decision=4))["reason"], "conflict")
        self.assertEqual(self.row(first, second, record(4, -10, kind="checkpoint",
                                                     attempt=A))["reason"], "conflict")
        self.assertEqual(self.row(first, second, record(4, -10, kind="checkpoint",
                                                     attempt=B))["attempt"], B)
        self.assertEqual(self.row(first, second, decision,
                                  record(5, -10, decision=4, attempt="c"*32))["activity"], "recent")

    def test_manual_ci_bounded_readback(self):
        gh = GitHub(dict(repo=REPO, project=1))
        sha = "c"*40
        pr = {"id": 123, "number": 42, "state": "open", "head": {"sha": sha, "repo": {"full_name": REPO}}}
        run = {"id": 1, "status": "completed", "head_sha": sha, "name": "check"}
        waiting = dict(run, id=2, status="queued")
        drift = dict(pr, head=dict(pr["head"], sha="d"*40))
        def observe(rows, total, after=pr):
            with patch("controller.cmd", side_effect=list(map(json.dumps, [
                    pr, {"total_count": total, "check_runs": rows}, after]))) as api:
                result = gh.manual_ci(42, sha)
                self.assertIn("filter=all", api.call_args_list[1].args[0][-1])
                return result, api.call_count
        self.assertEqual(observe([run, waiting], 2), ("pending", 3))
        self.assertEqual(observe([run], 1), ("completed", 3))
        self.assertEqual(observe([run], 1, drift), ("unknown", 3))
        self.assertEqual(observe([run], 1, dict(pr, state="closed")), ("unknown", 3))
        self.assertEqual(observe([run, run], 2), ("unknown", 2))
        self.assertEqual(observe([run], 101), ("unknown", 2))
        self.assertEqual(observe([run], 2), ("unknown", 2))
        self.assertEqual(observe([waiting, dict(run, status="future")], 2), ("unknown", 2))
        self.assertEqual(observe([dict(run, head_sha="d"*40)], 1), ("unknown", 2))
        self.assertEqual(observe([], 0), ("unknown", 2))
        with patch("controller.cmd") as api:
            self.assertEqual(gh.manual_ci(None, sha), "unknown")
            api.assert_not_called()

    def test_opt_in_observer_integrated_cost_and_deadline(self):
        numbers = list(range(559, 567))
        items = {n: (str(n), "Em execução") for n in numbers}
        cfg = dict(repo=REPO, authority=OWNER, project=1, poll_seconds=30, pilots={})
        gh = GitHub(cfg)
        sha = "c"*40
        elapsed = 0.0
        calls = []
        cost = 0.1

        def clock():
            return NOW + dt.timedelta(seconds=elapsed)

        def api(args):
            nonlocal elapsed
            deadline = COMMAND_DEADLINE.get()
            self.assertEqual(deadline, 12.0)
            if elapsed + cost > deadline:
                elapsed = deadline
                raise Blocked("control_plane_deadline")
            elapsed += cost
            path = args[-1]
            calls.append(path)
            if "/issues/" in path:
                n = int(path.split("/issues/")[1].split("/")[0])
                if "/comments?" in path:
                    if "page=2" in path:
                        return "[]"
                    rows = [AUDIT, record(2, -10, issue=n, pr=42, sha=sha, phase="waiting_ci")]
                    rows.extend(comment(i, "synthetic unrelated", -1) for i in range(3, 101))
                    return json.dumps(rows)
                return json.dumps(dict(id=n, number=n, state="open", comments=100,
                                       updated_at=NOW.isoformat(), assignees=[], body="synthetic"))
            if "/pulls/" in path:
                return json.dumps(dict(id=42, number=42, state="open",
                                       head=dict(sha=sha, repo=dict(full_name=REPO))))
            self.assertIn("filter=all", path)
            return json.dumps(dict(total_count=1, check_runs=[dict(id=1, head_sha=sha, status="queued")]))

        class Projection:
            def publish(self, snapshot):
                self.snapshot = snapshot

        projection = Projection()
        with patch.object(gh, "items", return_value=items), patch("controller.cmd", side_effect=api), patch(
                "controller.time.monotonic", side_effect=lambda: elapsed):
            self.assertEqual(observe_queue_once(gh, projection, cfg, clock), 0)
            self.assertEqual(calls, [])
            self.assertNotIn("manual_presence", projection.snapshot)
            self.assertEqual(observe_queue_once(gh, projection, dict(cfg, manual_presence=True), clock), 0)
            self.assertEqual(len(calls), 56)
            self.assertAlmostEqual(elapsed, 5.6)
            snapshot = projection.snapshot
            self.assertEqual(snapshot["valid_until"], (NOW + dt.timedelta(seconds=60)).isoformat())
            self.assertEqual(len(snapshot["manual_presence"]["rows"]), 8)
            self.assertTrue(all(r["ci"] == "pending" and r["phase"] == "waiting_ci"
                                for r in snapshot["manual_presence"]["rows"]))
            self.assertTrue(all(r["state"] == "unknown" for r in snapshot["execution_health"]))
            self.assertIsNone(snapshot["running"])
            self.assertEqual(snapshot["health"], "unknown")
            self.assertTrue(all("/issues/" in p or "/pulls/" in p or "/check-runs?" in p for p in calls))
            elapsed, cost = 0.0, 3.0
            calls.clear()
            self.assertEqual(observe_queue_once(gh, projection, dict(cfg, manual_presence=True), clock), 0)
            self.assertEqual(len(calls), 4)
            self.assertEqual(elapsed, 12.0)
            self.assertTrue(all(r["ci"] == "unknown" for r in projection.snapshot["manual_presence"]["rows"]))
        with patch.object(gh, "items", side_effect=Blocked("global_failure")), patch("controller.cmd") as api_mock:
            self.assertEqual(observe_queue_once(gh, projection, dict(cfg, manual_presence=True), clock), 2)
            api_mock.assert_not_called()
            self.assertEqual(projection.snapshot["manual_presence"], {"status": "unavailable", "rows": []})

    def test_sanitizer_and_independent_expiration(self):
        row=self.row(record(2,-30))
        row.pop("_pr")
        row.pop("_sha")
        row.update(ci="pending",ci_valid_until=(NOW+dt.timedelta(seconds=60)).isoformat(),private="secret")
        v={"status":"ok","rows":[row]}
        self.assertEqual(mgmt.manual_presence(v,NOW,NOW)["rows"][0]["activity"],"recent")
        self.assertNotIn("secret",json.dumps(mgmt.manual_presence(v,NOW,NOW)))
        expired=mgmt.manual_presence(v,NOW,NOW+dt.timedelta(seconds=60))["rows"][0]
        self.assertEqual(expired["ci"],"unknown")
        self.assertEqual(expired["activity"],"recent")
        expired=mgmt.manual_presence(v,NOW,NOW+dt.timedelta(seconds=90))["rows"][0]
        self.assertEqual(expired["activity"],"unknown")
        self.assertEqual(expired["phase"],"progress")
        self.assertEqual(mgmt.manual_presence({"status":"ok","rows":[row,row]},NOW,NOW)["status"],"unavailable")

    def test_existing_issue_reader_page_bounds(self):
        gh=GitHub(dict(repo=REPO,project=1))
        base={"id":1,"number":559,"state":"open","comments":100,
              "updated_at":NOW.isoformat(),"assignees":[],"body":"synthetic"}
        comments=[{"id":i} for i in range(1,101)]
        with patch("controller.cmd",side_effect=list(map(json.dumps,[base,comments,[],base]))) as call:
            _, result=gh.issue(559,max_comments=100)
            self.assertEqual(len(result),100)
            self.assertEqual(call.call_count,4)
        with patch("controller.cmd",return_value=json.dumps(dict(base,comments=101))) as call:
            with self.assertRaises(Exception):
                gh.issue(559,max_comments=100)
            self.assertEqual(call.call_count,1)
        with patch("controller.cmd",side_effect=[json.dumps(base),json.dumps(comments[:-1])]):
            with self.assertRaises(Exception):
                gh.issue(559,max_comments=100)
