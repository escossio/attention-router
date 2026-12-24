"""No real GitHub, SSH, workers or productive ledgers are accessed."""
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch
import json
import os
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/provisioning/github-app-control-plane"))
from ci_configuration import effective_preflight
from ci_job_lifecycle import Lifecycle, Uncertain
from recovery_evidence import GithubRecovery, LedgerProof
from recovery_native import NativeRecovery
from terminal_recovery import Authorization, APP, REPO, digest, verified_output
import distributed_shadow_checks as shadow
import distributed_postgres_check as pg


class Adapters(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.queue = self.path / "queue.sqlite"
        self.registry = self.path / "registry.sqlite"
        self.env = patch.dict(os.environ, {"ANDY_CI_HOST_REGISTRY_DB": str(self.registry),
                                           "ANDY_CI_SUITE_CONFIG": str(self.path / "config")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.manager = Lifecycle(self.queue, "distributed_shadow_jobs", Mock(), priority_prs=[])
        self.sha = "a"*40
        self.check = dict(id=42, head_sha=self.sha, name="distributed-python",
                          app={"id": APP}, status="completed", conclusion="failure", external_id="")
        self.proof = dict(classification="PRE_EXECUTION_REFUSED", verified=True, complete=True,
                          job="ABSENT_VERIFIED", intent="ABSENT_VERIFIED", admission="ABSENT_VERIFIED",
                          dispatch="NOT_STARTED_VERIFIED", effect="NONE_VERIFIED", receipt="fixture",
                          identity=[REPO,self.sha,"python",42,APP])
        self.a = Authorization(1, REPO, self.sha, "python", "distributed-python", 42, APP, 100,
                               digest(self.check), digest(self.proof))
        with sqlite3.connect(self.registry) as db:
            db.executescript("""CREATE TABLE registry_meta(key,value);
                INSERT INTO registry_meta VALUES('ci_selection_policy','explicit');
                CREATE TABLE hosts(host_id,enabled);
                INSERT INTO hosts VALUES('ci01',1);
                CREATE TABLE host_capabilities(host_id,capability);
                INSERT INTO host_capabilities VALUES('ci01','ci-attention-router-python');
                CREATE TABLE ci_group_admissions(repository,sha,suite);
                CREATE TABLE ci_main_intents(repository,sha,suite);""")
        with sqlite3.connect(self.queue) as db:
            db.executescript("""CREATE TABLE distributed_shadow_jobs (
                id INTEGER PRIMARY KEY, repository, pr_number, head_sha, suite, state,
                not_before INTEGER DEFAULT 0, phase, check_run_id, publication, lease_until,
                created_at, updated_at, detail);
                CREATE TABLE distributed_postgres_jobs (repository,head_sha);""")
        (self.path / "config").write_text(json.dumps({"workers":{"ci01":{"runner_sha256":"b"*64}}}))

    def test_config_valid_no_writes(self):
        old = self.registry.read_bytes()
        effective_preflight(self.manager, REPO, "python")
        self.assertEqual(old, self.registry.read_bytes())

    def test_manual_refusal_before_app_and_claim(self):
        (self.path / "config").unlink()
        for publisher, args in ((shadow,(REPO,1,self.sha,"python")), (pg,(REPO,1,self.sha))):
            with patch.object(publisher,"lifecycle",return_value=self.manager), \
                 patch.object(publisher,"installation_token") as token, \
                 patch.object(self.manager,"manual_claim") as claim:
                result = publisher.execute_exact_sha(*args)
                self.assertEqual(result[0], "REFUSED")
                token.assert_not_called()
                claim.assert_not_called()

    def test_queue_refusal_before_claim(self):
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.queue) as db:
            db.execute("INSERT INTO distributed_shadow_jobs(repository,pr_number,head_sha,suite,state,created_at) "
                       "VALUES(?,?,?,?,?,?)",(REPO,1,self.sha,"python","PENDING",stamp))
        (self.path / "config").unlink()
        rows = self.manager.claim(1, preflight=lambda repo, sha, suite: effective_preflight(self.manager,repo,suite))
        self.assertEqual(rows, [])
        with sqlite3.connect(self.queue) as db:
            self.assertEqual(db.execute("SELECT state,phase,check_run_id FROM distributed_shadow_jobs").fetchone(),
                             ("PENDING",None,None))

    def test_manual_cli_refuses_before_intent(self):
        (self.path / "config").unlink()
        for publisher, suite in ((shadow, ["--suite", "python"]), (pg, [])):
            argv = ["publisher", "run", "--pr", "17", "--sha", self.sha, "--merged-main", *suite]
            with patch.object(publisher, "lifecycle", return_value=self.manager), \
                 patch.object(self.manager, "main_priority") as intent, \
                 patch.object(sys, "argv", argv):
                with self.assertRaises(SystemExit):
                    publisher.main()
                intent.assert_not_called()

    def test_native_adapter_uses_exact_patch(self):
        session = Mock(token="fixture", transport=Mock(return_value=(200, {})))
        adapter = NativeRecovery(self.manager, session, 17, lambda: 10)
        result = {"conclusion":"success", "output":{"title":"fixture","summary":"receipt"}}
        adapter._patch(self.a, result)
        session.transport.assert_called_once_with(
            f"/repos/{REPO}/check-runs/42", "fixture", method="PATCH",
            body={"status":"completed", **result})

    def test_owner_authority_exact(self):
        record = {"version":1,"operation":"terminal_check_recovery","pr_number":17,
                  "authorization":asdict(self.a)}
        comment = dict(id=1, user={"login":"escossio"}, author_association="OWNER",
                       issue_url=f"https://api.github.com/repos/{REPO}/issues/324",
                       created_at="t", updated_at="t",body=json.dumps(record))
        adapter = GithubRecovery(Mock(read=Mock(return_value=comment)),17)
        self.assertTrue(adapter.authority(self.a))
        comment["updated_at"]="changed"
        self.assertFalse(adapter.authority(self.a))

    def test_inventory_pages_and_duplicate(self):
        other = [dict(self.check,id=100+i,name=f"other-{i}") for i in range(100)]
        session = Mock()
        session.read.side_effect = [
            {"total_count":101,"check_runs":other},
            {"total_count":101,"check_runs":[self.check]}, self.check]
        with patch("recovery_evidence.validate",return_value=SimpleNamespace(commit=self.sha)):
            self.assertEqual(len(GithubRecovery(session,17).observe(self.a)["checks"]),101)
        session.read.side_effect = [
            {"total_count":101,"check_runs":other},
            {"total_count":101,"check_runs":[other[0]]}]
        with patch("recovery_evidence.validate",return_value=SimpleNamespace(commit=self.sha)):
            with self.assertRaises(Uncertain):
                GithubRecovery(session,17).observe(self.a)

    def test_no_receipt_no_proof(self):
        with self.assertRaises(Uncertain):
            LedgerProof(self.manager)(self.a)

    def test_positive_pinned_receipt_requires_no_admission(self):
        with sqlite3.connect(self.queue) as db:
            db.execute("CREATE TABLE ci_preexecution_receipts(repository,sha,suite,check_id,app_id,proof)")
            db.execute("INSERT INTO ci_preexecution_receipts VALUES(?,?,?,?,?,?)",
                       (REPO,self.sha,"python",42,APP,json.dumps(self.proof)))
        self.assertEqual(LedgerProof(self.manager)(self.a),self.proof)
        with sqlite3.connect(self.registry) as db:
            db.execute("INSERT INTO ci_group_admissions VALUES(?,?,?)",("attention-router",self.sha,"python"))
        with self.assertRaises(Uncertain):
            LedgerProof(self.manager)(self.a)

    def test_api_owned_output_fields(self):
        result={"output":{"title":"pass","summary":"receipt"}}
        actual={"output":{"title":"pass","summary":"receipt","text":None,
                          "annotations_count":0,"annotations_url":"fixture"}}
        self.assertTrue(verified_output(result,actual))
        actual["output"]["summary"]="other"
        self.assertFalse(verified_output(result,actual))


if __name__ == "__main__":
    main()
