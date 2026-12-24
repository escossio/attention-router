"""Native controller seam, exclusively disposable fakes."""
import json
import tempfile
import unittest
from pathlib import Path
from test_github_orchestrator import GH, OWNER, SHA, m
from test_orchestrator_token_budget import b, policy, result, NOW, FULL


class FakeRunner:
    def __init__(self):
        self.launches = []
        self.cleanup_ok = True
        self.complete = False
        self.fail_start = False
        self.drift = False
        self.renewals = []
    def prepare(self,spec,fence):
        return {**spec["envelope"],"cpu":99} if self.drift else dict(spec["envelope"])
    def start(self,spec,fence,lease,guard):
        guard()
        self.launches.append(fence)
        if self.fail_start:
            raise RuntimeError("fake lost start")
        return {"fence":fence,"unit":"synthetic-"+fence,"host":"synthetic",
                "boot":"fake-boot","invocation":fence,"kernel":[1,2]}
    def inspect(self,identity,fence):
        return dict(identity)
    def poll(self,identity,fence):
        if self.complete:
            return dict(fence=fence,identity=identity,outcome="ok",usage=FULL,
                        thread="t-"+fence,turn="u-"+fence,thread_started=True,
                        turn_started=True,turn_completed=True)
    def renew(self,identity,fence,deadline):
        self.renewals.append((fence,deadline))
        return True
    def cleanup(self,identity,fence):
        return self.cleanup_ok and identity["fence"] == fence


class TestSupervisor(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.now=NOW
        self.gh=GH()
        self.gh.rows={}
        self.gh.comments={}
        self.runner=FakeRunner()
        self.p=policy()
        self.specs={}
        self.wire=result()
        self.checks=lambda sha:[dict(name=n,id=i+1,sha=sha,app=app,status="completed",conclusion="success")
                               for i,(n,app) in enumerate(m.NATIVE_CHECKS.items())]
        self.restart()
        self.addCleanup(lambda:self.j.close())

    def restart(self):
        if hasattr(self,"j"): self.j.close()
        self.j=m.Journal(self.root/"control")
        self.budget=b.Budget(self.root/"budget",m.Journal,self.p,lambda:self.now)
        self.ctl=m.Controller(self.gh,self.j,{"repo":"escossio/attention-router","authority":OWNER},
            None,mode="engineering_offline",budget=self.budget,
            quota_reader=lambda:b.limits(self.wire,"synthetic","codex",self.now,20,
                                          contract=self.p["quota_contract"]))
        self.sup=self.ctl.engineering_supervisor(self.runner,clock=lambda:self.now,approvals=self.specs,checks=lambda sha:self.checks(sha))

    def add(self,n,**updates):
        body=dict(version=1,decision="authorized",operation="engineering",issue=n,
                  repo="escossio/attention-router",sha=SHA,dependencies=[],branch=f"b{n}",
                  resources=[f"r{n}"],expires=NOW+100,task_class="documentary",
                  model=b.MODEL,effort=b.EFFORT,budget_binding=b.envelope_binding(self.p),
                  envelope=dict(cpu=1,memory_bytes=1024,pids=8,seconds=30,tools=["synthetic"],
                                workspace_only=True,network_denied=True,auth_read_denied=True,docker_denied=True))
        body.update(updates)
        raw=json.dumps(body)
        self.specs[str(n)]={**body,"approval_id":n,"approval_digest":m.digest(raw)}
        self.gh.rows[n]=(f"id{n}",m.QUEUE)
        self.gh.comments[n]=[dict(id=n,user={"login":OWNER},created_at="same",updated_at="same",body=raw)]

    def test_slots_1_2_6(self):
        for slots in (1,2,6):
            with self.subTest(slots=slots):
                self.j.close()
                self.j=None
                self.root=Path(self.tmp.name)/str(slots)
                self.p=policy(slots=slots)
                self.specs={}; self.gh.rows={}; self.gh.comments={}; self.runner=FakeRunner()
                del self.j
                for n in range(600,607): self.add(n)
                self.restart()
                self.sup.tick()
                self.assertEqual(len(self.runner.launches),slots)
                self.assertEqual(len({r["slot"] for r in self.j.data.values()}),slots)
                self.runner.complete=True
                self.sup.tick()
                self.assertEqual(sum(v[1]==m.AUDIT for v in self.gh.rows.values()),slots)
                self.assertEqual(len(set(self.runner.launches)),len(self.runner.launches))

    def test_dependency_and_conflict(self):
        self.add(600,dependencies=[999])
        self.add(601,branch="shared")
        self.add(602,branch="shared")
        self.restart(); self.sup.tick()
        self.assertEqual(len(self.runner.launches),1)
        self.assertEqual(self.gh.rows[600][1],m.QUEUE)
        self.assertEqual(self.gh.rows[602][1],m.QUEUE)

    def test_unknown_no_claim(self):
        self.add(600); self.wire["accountId"]=None
        self.restart(); self.sup.tick()
        self.assertFalse(self.gh.writes); self.assertFalse(self.runner.launches)

    def test_drift_no_launch(self):
        self.add(600); self.runner.drift=True
        self.restart()
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertFalse(self.gh.writes); self.assertFalse(self.runner.launches)
        self.restart()
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"],1)

    def test_success_and_return_readback(self):
        self.add(600); self.restart(); self.sup.tick()
        self.runner.complete=True
        self.sup.tick(); self.assertEqual(self.gh.rows[600][1],m.AUDIT)
        self.restart(); self.sup.tick()
        self.assertEqual(len(self.runner.launches),1)
        self.assertEqual(len(self.gh.comments[600]),3)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"],0)

    def test_return_post_crash_no_replay(self):
        self.add(600); self.restart(); self.sup.tick(); self.runner.complete=True
        self.gh.failure="return"
        with self.assertRaises(RuntimeError): self.sup.tick()
        self.gh.failure=None
        self.restart(); self.sup.tick()
        self.assertEqual(self.gh.rows[600][1],m.AUDIT)
        self.assertEqual(len(self.gh.comments[600]),3)
        self.assertEqual(len(self.runner.launches),1)

    def test_restart_running_holds_and_returns(self):
        self.add(600); self.restart(); self.sup.tick()
        self.restart(); self.sup.tick()
        self.assertEqual(self.gh.rows[600][1],m.AUDIT)
        self.assertEqual(len(self.runner.launches),1)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"],1)

    def test_uncertain_launch_never_repeats(self):
        self.add(600); self.runner.fail_start=True; self.restart()
        with self.assertRaises(RuntimeError): self.sup.tick()
        self.restart()
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertEqual(len(self.runner.launches),1)

    def test_lease_loss_and_cleanup_uncertain(self):
        self.add(600); self.restart(); self.sup.tick()
        self.now+=6; self.runner.cleanup_ok=False
        with self.assertRaises(m.Blocked): self.sup.tick()
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertEqual(self.gh.rows[600][1],m.RUN)
        self.assertEqual(len(self.runner.launches),1)

    def test_revocation(self):
        self.add(600); self.restart(); self.sup.tick()
        self.gh.comments[600].append(dict(id=9000,user={"login":OWNER},body="REVOGADO"))
        with self.assertRaises(m.Blocked): self.sup.tick()
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertEqual(len(self.runner.launches),1)

    def test_orphan_budget_blocks(self):
        self.add(600); self.restart()
        self.assertEqual(self.budget.admit(999,"a","1","documentary",self.ctl.read_quota()),"admitted")
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertFalse(self.gh.writes)

    def test_no_activation_by_legacy(self):
        self.ctl.mode="dry_run"
        with self.assertRaises(m.Blocked):
            self.ctl.engineering_supervisor(self.runner,clock=lambda:self.now,approvals={},checks=self.checks)

    def test_checks_wrong_sha_and_missing(self):
        self.add(600); self.restart()
        valid=self.checks
        self.checks=lambda sha:valid("b"*40)
        self.sup.tick()
        self.assertFalse(self.gh.writes)
        self.checks=lambda sha:[]
        self.sup.tick()
        self.assertFalse(self.runner.launches)

    def test_legacy_refuses_engineering_journal(self):
        self.add(600); self.restart(); self.sup.tick()
        with self.assertRaises(m.Blocked): self.ctl.tick(True)

    def test_github_loss_no_new_claim(self):
        self.add(600); self.add(601); self.restart(); self.sup.tick()
        self.gh.failure="read"
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertEqual(len(self.runner.launches),2)

    def test_journal_lock_excludes_second_supervisor(self):
        self.add(600); self.restart()
        with self.assertRaises(BlockingIOError):
            m.Journal(self.root/"control")

    def test_heartbeat_renewal_and_identity_loss(self):
        self.add(600); self.restart(); self.sup.tick()
        self.now+=2
        self.sup.tick()
        rec=next(iter(self.j.data.values()))
        self.assertEqual(rec["heartbeat"],self.now)
        self.assertEqual(rec["lease"],self.now+6)
        self.runner.inspect=lambda identity,fence:{**identity,"boot":"different"}
        with self.assertRaises(m.Blocked): self.sup.tick()
        self.assertEqual(len(self.runner.launches),1)
