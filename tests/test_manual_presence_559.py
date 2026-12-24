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
from controller import GitHub  # noqa: E402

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
        with patch("controller.cmd",side_effect=[json.dumps({"head":{"sha":"c"*40,"repo":{"full_name":REPO}}}),
                json.dumps({"total_count":2,"check_runs":[{"id":1,"status":"in_progress","head_sha":"c"*40}]})]):
            self.assertEqual(GitHub(dict(repo=REPO,project=1)).manual_ci(42,"c"*40),"unknown")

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
