"""Offline only; all evidence, checks, dispatch and publication are fixtures."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock
import json
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/provisioning/github-app-control-plane"))
from ci_job_lifecycle import Lifecycle, Uncertain
from terminal_recovery import Authorization, Recovery, APP, REPO, digest, check_config


class Candidate(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.manager = Lifecycle(self.path, "distributed_shadow_jobs", Mock(), priority_prs=[])
        self.sha = "a"*40
        self.manager.manual_claim(REPO, self.sha, "python")
        self.check = dict(id=42, head_sha=self.sha, name="distributed-python", app={"id": APP},
                          status="completed", conclusion="failure", external_id=None,
                          output={"title":"preflight refused","summary":"fixture receipt"})
        self.proof = dict(classification="PRE_EXECUTION_REFUSED", verified=True, complete=True,
                          job="ABSENT_VERIFIED", intent="ABSENT_VERIFIED", admission="ABSENT_VERIFIED",
                          dispatch="NOT_STARTED_VERIFIED", effect="NONE_VERIFIED", receipt="fixture",
                          identity=[REPO,self.sha,"python",42,APP])
        self.a = Authorization(1,REPO,self.sha,"python","distributed-python",42,APP,100,
                               digest(self.check),digest(self.proof))
        self.authority = Mock(return_value=True)
        self.config = Mock(return_value=True)
        self.observe = Mock(side_effect=lambda a: dict(complete=True,provenance=True,checks=[self.check]))
        self.prove = Mock(side_effect=lambda a: self.proof)
        self.result = dict(conclusion="success",output={"title":"verified fixture","summary":"receipt B"})
        self.dispatch = Mock(return_value=(self.result, {"receipt":"B"}))
        self.verify = Mock(return_value=True)
        self.r = self.core()
    def core(self):
        return Recovery(self.manager,lambda: 10,self.authority,self.observe,self.prove,self.config)
    def ready(self):
        self.r.reserve(self.a)
        self.r.execute(self.a,self.dispatch,self.verify)
    def update(self,a,result):
        self.check.update(result)
    def test_success_and_history(self):
        prior = digest(self.check)
        self.ready()
        self.r.publish(self.a,self.update)
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT prior_digest,state,proof,receipt FROM ci_terminal_recovery").fetchone()
        self.assertEqual(row[:2],(prior,"RECONCILED"))
        self.assertEqual(json.loads(row[2]),self.proof)
        self.assertEqual(json.loads(row[3]),{"receipt":"B"})
        self.assertTrue(self.manager.manual_claimed(REPO,self.sha,"python"))
    def test_no_replay(self):
        self.r.reserve(self.a)
        with self.assertRaises(Uncertain):
            self.r.reserve(self.a)
    def test_expired(self):
        with self.assertRaises(Uncertain):
            self.r.reserve(replace(self.a,expires_at=10))
    def test_authority_and_config(self):
        self.authority.return_value=False
        with self.assertRaises(Uncertain):
            self.r.reserve(self.a)
        self.authority.return_value=True
        self.config.return_value=False
        with self.assertRaises(Uncertain):
            self.r.reserve(self.a)
    def test_success_ineligible(self):
        self.check["conclusion"]="success"
        with self.assertRaises(Uncertain):
            self.r.reserve(replace(self.a,prior_digest=digest(self.check)))
    def test_test_failure_ineligible(self):
        self.proof["classification"]="TEST_FAILURE"
        with self.assertRaises(Uncertain):
            self.r.reserve(replace(self.a,proof_digest=digest(self.proof)))
    def test_uncertain_dispatch_ineligible(self):
        self.proof["dispatch"]="UNKNOWN"
        with self.assertRaises(Uncertain):
            self.r.reserve(replace(self.a,proof_digest=digest(self.proof)))
    def test_incomplete_inventory(self):
        self.observe.side_effect=None
        self.observe.return_value=dict(complete=False,provenance=True,checks=[self.check])
        with self.assertRaises(Uncertain):
            self.r.reserve(self.a)
    def test_duplicate(self):
        self.observe.side_effect=None
        self.observe.return_value=dict(complete=True,provenance=True,checks=[self.check,dict(self.check,id=43)])
        with self.assertRaises(Uncertain):
            self.r.reserve(self.a)
    def test_drift(self):
        self.r.reserve(self.a)
        self.check["external_id"]="other"
        with self.assertRaises(Uncertain):
            self.r.execute(self.a,self.dispatch,self.verify)
        self.dispatch.assert_not_called()
    def test_dispatch_ack_lost_never_restarts(self):
        self.r.reserve(self.a)
        self.dispatch.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.r.execute(self.a,self.dispatch,self.verify)
        with self.assertRaises(Uncertain):
            self.core().execute(self.a,self.dispatch,self.verify)
        self.dispatch.assert_called_once()
    def test_publish_ack_lost_before_patch(self):
        self.ready()
        send=Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.r.publish(self.a,send)
        with self.assertRaises(Uncertain):
            self.core().reconcile(self.a)
        with self.assertRaises(Uncertain):
            self.core().publish(self.a,send)
        send.assert_called_once()
    def test_publish_ack_lost_after_patch(self):
        self.ready()
        def send(a,result):
            self.update(a,result)
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            self.r.publish(self.a,send)
        self.core().reconcile(self.a)
        with self.assertRaises(Uncertain):
            self.core().publish(self.a,Mock())
    def test_divergent_publication(self):
        self.ready()
        def send(a,result):
            self.update(a,result)
            self.check["output"]={"title":"wrong"}
        with self.assertRaises(Uncertain):
            self.r.publish(self.a,send)
        with self.assertRaises(Uncertain):
            self.core().reconcile(self.a)
    def test_concurrent_reservation(self):
        def reserve(_):
            try:
                self.core().reserve(self.a)
                return True
            except Uncertain:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(reserve,range(2)),[True,False])
    def test_immutable_evidence(self):
        self.ready()
        with sqlite3.connect(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE ci_terminal_recovery SET prior='changed'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM ci_terminal_recovery")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE ci_terminal_recovery SET receipt='changed'")
    def test_profile_budget(self):
        config=Path(self.path.parent)/"config.json"
        policy={"suites":{"attention-router:docker":{"memory_kib":10,"disk_kib":20}},
                "max_reserved_memory_kib":20,"max_reserved_disk_kib":30,
                "min_unreserved_memory_kib":1024**2}
        value={"workers":{"ci04":{"runner_sha256":"b"*64}},
               "notebook_capacity_host":"parent","notebook_budget":policy}
        config.write_text(json.dumps(value))
        check_config(config,"attention-router","docker",["ci04"])
        policy["max_reserved_disk_kib"]=10
        config.write_text(json.dumps(value))
        with self.assertRaises(Uncertain):
            check_config(config,"attention-router","docker",["ci04"])
    def test_config_missing(self):
        with self.assertRaises(Uncertain):
            check_config("", "attention-router","python",["ci01"])

if __name__ == "__main__":
    main()
