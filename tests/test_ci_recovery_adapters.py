"""No real GitHub, SSH, workers or productive ledgers are accessed."""
from dataclasses import asdict, replace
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
from ci_configuration import effective_preflight, bind_provisioned_config, profile_identity
from ci_job_lifecycle import Lifecycle, Uncertain
from recovery_evidence import GithubRecovery, LedgerProof
from recovery_native import NativeRecovery
from preexecution_receipt import PreexecutionJournal, prospective_attempt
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
                CREATE TABLE ci_main_intents(repository,suite,sha,owner_pid,owner_start,owner_boot);""")
        with sqlite3.connect(self.queue) as db:
            db.executescript("""CREATE TABLE distributed_shadow_jobs (
                id INTEGER PRIMARY KEY, repository, pr_number, head_sha, suite, state,
                not_before INTEGER DEFAULT 0, retry_count INTEGER DEFAULT 0, phase, check_run_id, publication, lease_until,
                created_at, updated_at, detail);
                CREATE TABLE distributed_postgres_jobs (repository,head_sha);""")
        (self.path / "config").write_text(json.dumps({"workers":{"ci01":{"runner_sha256":"b"*64}}}))

    def test_config_valid_no_writes(self):
        old = self.registry.read_bytes()
        effective_preflight(self.manager, REPO, "python")
        self.assertEqual(old, self.registry.read_bytes())

    def test_shared_context_and_contention_remain_distinct(self):
        profile = self.path / "config"
        with patch.dict(os.environ, {"ANDY_CI_SUITE_CONFIG": ""}):
            bind_provisioned_config(str(profile), source=lambda: profile_identity(profile))
            effective_preflight(self.manager, REPO, "python")
            (self.path / "other").write_bytes(profile.read_bytes())
            with self.assertRaisesRegex(Uncertain, "CI_CONFIG_CONTEXT_MISMATCH"):
                bind_provisioned_config(str(self.path / "other"), source=lambda: profile_identity(profile))
        with sqlite3.connect(self.registry) as db:
            db.execute("INSERT INTO ci_group_admissions VALUES(?,?,?)",
                       ("attention-router",self.sha,"python"))
        # Valid config does not claim capacity, clear reservations or mistake
        # contention for malformed configuration.
        effective_preflight(self.manager, REPO, "python")
        with sqlite3.connect(self.registry) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM ci_group_admissions").fetchone()[0],1)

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
        target = asdict(self.a)
        del target["decision_id"]
        record = {"version":1,"operation":"terminal_check_recovery","pr_number":17,
                  "authorization":target}
        comment = dict(id=1, user={"login":"escossio"}, author_association="OWNER",
                       issue_url=f"https://api.github.com/repos/{REPO}/issues/324",
                       created_at="t", updated_at="t",body=json.dumps(record))
        adapter = GithubRecovery(Mock(read=Mock(return_value=comment)),17)
        self.assertTrue(adapter.authority(self.a))
        comment["updated_at"]="changed"
        self.assertFalse(adapter.authority(self.a))
        comment["updated_at"]="t"
        record["authorization"]["decision_id"]=1
        comment["body"]=json.dumps(record)
        self.assertFalse(adapter.authority(self.a))

    def test_inventory_pages_and_duplicate(self):
        pg_check = dict(self.check,id=44,name="distributed-postgres")
        other = [dict(self.check,id=100+i,name=f"other-{i}") for i in range(100)]
        rows = other + [self.check, pg_check]
        session = Mock()
        rules = [{"type":"required_status_checks","parameters":{"required_status_checks":[
            {"context":"distributed-python","integration_id":APP},
            {"context":"distributed-postgres","integration_id":APP}]}}]
        def get(path, source):
            if path == "rules/branches/main":
                return rules
            if "/check-suites?" in path:
                return {"total_count":1,"check_suites":[{}]}
            if "/check-runs?" in path:
                return {"total_count":102,"check_runs":rows[:100] if path.endswith("page=1") else rows[100:]}
            return self.check
        session.read.side_effect = get
        with patch("recovery_evidence.validate",return_value=SimpleNamespace(commit=self.sha)):
            self.assertEqual(len(GithubRecovery(session,17).observe(self.a)["checks"]),102)
        rows[-1] = other[0]
        with patch("recovery_evidence.validate",return_value=SimpleNamespace(commit=self.sha)):
            with self.assertRaises(Uncertain):
                GithubRecovery(session,17).observe(self.a)

    def test_missing_explicit_registry_cannot_fallback(self):
        self.registry.unlink()
        with self.assertRaisesRegex(Uncertain, "CI_CONFIG_REGISTRY_UNAVAILABLE"):
            effective_preflight(self.manager, REPO, "python")

    def test_bounded_large_queue_preflight_outside_lock(self):
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.queue) as db:
            db.executemany("INSERT INTO distributed_shadow_jobs(repository,pr_number,head_sha,suite,state,created_at) "
                           "VALUES(?,?,?,?,?,?)", [(REPO,i,f"{i:040x}","python","PENDING",stamp)
                                                  for i in range(1000)])
        called=[]
        def preflight(repo,sha,suite):
            # A second writer can take the lock while preflight runs.
            with sqlite3.connect(self.queue, timeout=0) as db:
                db.execute("BEGIN IMMEDIATE")
            called.append(sha)
            raise Uncertain("CI_CONFIG_INVALID_OR_UNAVAILABLE")
        self.assertEqual(self.manager.claim(3, preflight=preflight),[])
        self.assertLessEqual(len(called),64)
        self.assertGreater(len(called),0)
        with sqlite3.connect(self.queue) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM distributed_shadow_jobs WHERE state='RUNNING'").fetchone()[0],0)

    def test_prospective_receipt_and_dispatch_fence(self):
        journal = PreexecutionJournal(self.manager)
        with journal.occurrence(REPO,self.sha,"python",lambda *_: True) as token:
            self.manager.manual_claim(REPO,self.sha,"python")
            check = dict(self.check,status="queued",conclusion=None)
            journal.bind(token,check)
            (self.path / "config").unlink()
            proof_digest = journal.refuse(token)
            with sqlite3.connect(self.queue) as db:
                proof=json.loads(db.execute("SELECT proof FROM ci_preexecution_receipts").fetchone()[0])
                self.assertEqual(digest(proof),proof_digest)
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM ci_preexecution_receipts")
            with self.assertRaises(Uncertain):
                journal.fence_dispatch(token)
        with self.assertRaises(Uncertain):
            with journal.occurrence(REPO,self.sha,"python",lambda *_: True):
                self.fail("historical enrollment")
        sha2="b"*40
        with journal.occurrence(REPO,sha2,"python",lambda *_: True) as token:
            self.manager.manual_claim(REPO,sha2,"python")
            journal.bind(token,dict(check,id=43,head_sha=sha2))
            journal.fence_dispatch(token)
            with self.assertRaises(Uncertain):
                journal.refuse(token)

    def test_no_receipt_no_proof(self):
        with self.assertRaises(Uncertain):
            LedgerProof(self.manager)(self.a)

    def test_positive_pinned_receipt_requires_no_admission(self):
        journal = PreexecutionJournal(self.manager)
        with journal.occurrence(REPO,self.sha,"python",lambda *_: True) as token:
            self.manager.manual_claim(REPO,self.sha,"python")
            journal.bind(token,dict(self.check,status="queued",conclusion=None))
            (self.path / "config").unlink()
            bound = replace(self.a,proof_digest=journal.refuse(token))
        self.assertEqual(digest(LedgerProof(self.manager)(bound)),bound.proof_digest)
        with sqlite3.connect(self.registry) as db:
            db.execute("INSERT INTO ci_group_admissions VALUES(?,?,?)",("attention-router",self.sha,"python"))
        with self.assertRaises(Uncertain):
            LedgerProof(self.manager)(bound)

    def test_bounded_queue_makes_progress_past_invalid_front(self):
        from datetime import datetime, timezone
        clock = [1000000]
        self.manager.clock = lambda: clock[0]
        stamp = datetime.fromtimestamp(clock[0]-1000, timezone.utc).isoformat()
        with sqlite3.connect(self.queue) as db:
            db.executemany("INSERT INTO distributed_shadow_jobs(repository,pr_number,head_sha,suite,state,created_at) "
                           "VALUES(?,?,?,?,?,?)",[(REPO,i,f"{i:040x}","python","PENDING",stamp)
                                                 for i in range(130)])
        good = f"{129:040x}"
        calls=[]
        def gate(repo,sha,suite):
            calls.append(sha)
            if sha != good:
                raise Uncertain("CI_CONFIG_INVALID_OR_UNAVAILABLE")
        self.assertEqual(self.manager.claim(1,preflight=gate),[])
        clock[0] += 31
        self.assertEqual(self.manager.claim(1,preflight=gate),[])
        clock[0] += 31
        job, = self.manager.claim(1,preflight=gate)
        self.assertEqual(job["head_sha"],good)
        self.assertLessEqual(len(calls),192)

    def test_daemon_profile_identity_and_drift(self):
        profile = self.path / "config"
        official = profile_identity(profile)
        other = self.path / "other"
        other.write_bytes(profile.read_bytes())
        with patch.dict(os.environ, {"ANDY_CI_SUITE_CONFIG": ""}):
            with self.assertRaisesRegex(Uncertain, "CI_CONFIG_CONTEXT_MISMATCH"):
                bind_provisioned_config(str(other), source=lambda: official)
            bind_provisioned_config(None, source=lambda: official)
            effective_preflight(self.manager, REPO, "python")
            profile.write_text(json.dumps({"workers":{"ci01":{"runner_sha256":"c"*64}}}))
            with self.assertRaisesRegex(Uncertain, "CI_CONFIG_CONTEXT_MISMATCH"):
                effective_preflight(self.manager, REPO, "python")

    def test_publication_reconciliation_when_registry_missing(self):
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(dict(state="PASS", conclusion="success", title="fixture",
                                  detail="receipt", deadline=int(self.manager.clock())+300))
        with sqlite3.connect(self.queue) as db:
            db.execute("INSERT INTO distributed_shadow_jobs(repository,pr_number,head_sha,suite,state,created_at,phase,check_run_id,publication) "
                       "VALUES(?,?,?,?,?,?,?,?,?)",(REPO,1,self.sha,"python","FINALIZING",stamp,"publication",42,payload))
            db.execute("INSERT INTO distributed_shadow_jobs(repository,pr_number,head_sha,suite,state,created_at) "
                       "VALUES(?,?,?,?,?,?)",(REPO,2,"c"*40,"python","PENDING",stamp))
        self.registry.unlink()
        job, = self.manager.claim(2, preflight=Mock(side_effect=AssertionError("new admission")))
        remote = dict(self.check,status="completed",conclusion="success",
                      external_id=self.manager.external_id(job))
        self.manager.request.return_value = (200,remote)
        create, complete, execute = Mock(), Mock(), Mock()
        with self.manager.exact_lock(REPO,self.sha,"python") as acquired:
            self.assertTrue(acquired)
            self.manager.run(job,name="distributed-python",authenticate=lambda:"fixture",current=lambda _:True,
                             create=create,complete=complete,execute=execute)
            self.manager.request.assert_not_called()
        self.manager.clock = lambda: 10**10
        job, = self.manager.claim(2)
        self.manager.run(job,name="distributed-python",authenticate=lambda:"fixture",current=lambda _:True,
                         create=create,complete=complete,execute=execute)
        for effect in (create,complete,execute):
            effect.assert_not_called()
        with sqlite3.connect(self.queue) as db:
            rows = db.execute("SELECT state,publication FROM distributed_shadow_jobs ORDER BY id").fetchall()
        self.assertEqual(rows,[("PASS",None),("PENDING",None)])

    def test_prospective_integrated_refusal_and_no_alternate_dispatch(self):
        def read(path, source):
            if "/check-suites?" in path:
                return {"total_count":0,"check_suites":[]}
            if "/check-runs?" in path:
                return {"total_count":0,"check_runs":[]}
            return dict(self.check,status="queued",conclusion=None)
        session=Mock(read=Mock(side_effect=read))
        outside=Lifecycle(self.queue,"distributed_shadow_jobs",Mock(),priority_prs=[])
        def create():
            with self.assertRaisesRegex(Uncertain, "PROSPECTIVE_OCCURRENCE_GUARD"):
                outside.manual_claim(REPO,self.sha,"python")
            with self.assertRaisesRegex(Uncertain, "PROSPECTIVE_OCCURRENCE_GUARD"):
                with outside.main_intent(REPO,self.sha,"python"):
                    self.fail("alternate intent")
            (self.path / "config").unlink()
            return 42
        dispatch=Mock()
        result=prospective_attempt(self.manager,session,REPO,self.sha,"python",create,dispatch)
        self.assertEqual(result[0],"REFUSED")
        dispatch.assert_not_called()
        with self.assertRaisesRegex(Uncertain, "PROSPECTIVE_OCCURRENCE_GUARD"):
            with self.manager.main_intent(REPO,self.sha,"python"):
                self.fail("restart intent")

    def test_prospective_integrated_fence_precedes_admission(self):
        def read(path, source):
            if "/check-suites?" in path:
                return {"total_count":0,"check_suites":[]}
            if "/check-runs?" in path:
                return {"total_count":0,"check_runs":[]}
            return dict(self.check,status="queued",conclusion=None)
        session=Mock(read=Mock(side_effect=read))
        def dispatch(check_id):
            with sqlite3.connect(self.queue) as db:
                self.assertEqual(db.execute("SELECT state FROM ci_preexecution_occurrences").fetchone(),
                                 ("DISPATCH_FENCED",))
            with sqlite3.connect(self.registry) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM ci_main_intents").fetchone(),(1,))
            self.assertEqual(check_id,42)
            return "fixture"
        self.assertEqual(prospective_attempt(self.manager,session,REPO,self.sha,"python",lambda:42,dispatch),
                         ("DISPATCHED","fixture"))
        with self.assertRaisesRegex(Uncertain,"PROSPECTIVE_OCCURRENCE_GUARD"):
            self.manager.prospective_guard(REPO,self.sha,"python")

    def test_api_owned_output_fields(self):
        result={"output":{"title":"pass","summary":"receipt"}}
        actual={"output":{"title":"pass","summary":"receipt","text":None,
                          "annotations_count":0,"annotations_url":"fixture"}}
        self.assertTrue(verified_output(result,actual))
        actual["output"]["summary"]="other"
        self.assertFalse(verified_output(result,actual))


if __name__ == "__main__":
    main()
