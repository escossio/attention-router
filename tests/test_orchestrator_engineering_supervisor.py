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
        self.progress_receipt = None

    def prepare(self, spec, fence):
        return {**spec["envelope"], "cpu": 99} if self.drift else dict(spec["envelope"])

    def start(self, spec, fence, lease, guard):
        guard()
        self.launches.append(fence)
        if self.fail_start:
            raise RuntimeError("fake lost start")
        return {
            "fence": fence,
            "unit": "synthetic-" + fence,
            "host": "synthetic",
            "boot": "fake-boot",
            "invocation": fence,
            "kernel": [1, 2],
        }

    def inspect(self, identity, fence):
        return dict(identity)

    def poll(self, identity, fence):
        if self.complete:
            return dict(
                fence=fence,
                identity=identity,
                outcome="ok",
                usage=FULL,
                session="s-" + fence,
                thread="t-" + fence,
                turn="u-" + fence,
                thread_started=True,
                turn_started=True,
                turn_completed=True,
            )

    def renew(self, identity, fence, deadline):
        self.renewals.append((fence, deadline))
        return True

    def progress(self, identity, fence):
        return self.progress_receipt

    def cleanup(self, identity, fence):
        return self.cleanup_ok and identity["fence"] == fence


class TestSupervisor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.now = NOW
        self.gh = GH()
        self.gh.rows = {}
        self.gh.comments = {}
        self.runner = FakeRunner()
        self.p = policy()
        self.specs = {}
        self.wire = result()
        self.checks = lambda sha: self.inventory(sha)
        self.restart()
        self.addCleanup(lambda: self.j.close())

    @staticmethod
    def inventory(sha):
        runs = [
            dict(
                name=n.lower(),
                id=i + 1,
                head_sha=sha,
                app={"id": app},
                status="completed",
                conclusion="success",
            )
            for i, (n, app) in enumerate(m.NATIVE_CHECKS.items())
        ]
        return {"total_count": len(runs), "check_runs": runs}

    def restart(self):
        if hasattr(self, "j"):
            self.j.close()
        self.j = m.Journal(self.root / "control")
        self.budget = b.Budget(self.root / "budget", m.Journal, self.p, lambda: self.now)
        self.ctl = m.Controller(
            self.gh,
            self.j,
            {"repo": "escossio/attention-router", "authority": OWNER},
            None,
            mode="engineering_offline",
            budget=self.budget,
            quota_reader=lambda: b.limits(
                self.wire, "synthetic", "codex", self.now, 20, contract=self.p["quota_contract"]
            ),
        )
        self.sup = self.ctl.engineering_supervisor(
            self.runner,
            clock=lambda: self.now,
            approvals=self.specs,
            checks=lambda sha: self.checks(sha),
        )

    def add(self, n, **updates):
        body = dict(
            version=1,
            decision="authorized",
            operation="engineering",
            issue=n,
            repo="escossio/attention-router",
            sha=SHA,
            dependencies=[],
            branch=f"b{n}",
            resources=[f"r{n}"],
            expires=NOW + 100,
            task_class="documentary",
            model=b.MODEL,
            effort=b.EFFORT,
            budget_binding=b.envelope_binding(self.p),
            envelope=dict(
                cpu=1,
                memory_bytes=1024,
                pids=8,
                seconds=30,
                tools=["synthetic"],
                workspace_only=True,
                network_denied=True,
                auth_read_denied=True,
                docker_denied=True,
            ),
        )
        body.update(updates)
        raw = json.dumps(body)
        self.specs[str(n)] = {**body, "approval_id": n, "approval_digest": m.digest(raw)}
        self.gh.rows[n] = (f"id{n}", m.QUEUE)
        self.gh.comments[n] = [
            dict(id=n, user={"login": OWNER}, created_at="same", updated_at="same", body=raw)
        ]

    def test_slots_1_2_6(self):
        for slots in (1, 2, 6):
            with self.subTest(slots=slots):
                self.j.close()
                self.j = None
                self.root = Path(self.tmp.name) / str(slots)
                self.p = policy(slots=slots)
                self.specs = {}
                self.gh.rows = {}
                self.gh.comments = {}
                self.runner = FakeRunner()
                del self.j
                for n in range(600, 607):
                    self.add(n)
                self.restart()
                self.sup.tick()
                self.assertEqual(len(self.runner.launches), slots)
                self.assertEqual(len({r["slot"] for r in self.j.data.values()
                                      if r.get("kind") == "engineering"}), slots)
                self.runner.complete = True
                self.sup.tick()
                self.assertEqual(sum(v[1] == m.AUDIT for v in self.gh.rows.values()), slots)
                self.assertEqual(len(set(self.runner.launches)), len(self.runner.launches))

    def test_dependency_and_conflict(self):
        self.add(600, dependencies=[999])
        self.add(601, branch="shared")
        self.add(602, branch="shared")
        self.restart()
        self.sup.tick()
        self.assertEqual(len(self.runner.launches), 1)
        self.assertEqual(self.gh.rows[600][1], m.QUEUE)
        self.assertEqual(self.gh.rows[602][1], m.QUEUE)

    def test_waiting_is_durable_bounded_and_does_not_occupy_slot(self):
        self.p = policy(slots=2)
        self.add(600, dependencies=[999])
        self.add(601)
        self.restart()
        self.sup.tick()
        observation = self.j.data["engineering-observation/600/600"]
        self.assertEqual(observation["phase"], "waiting")
        self.assertEqual(observation["reason"], "engineering_dependency")
        self.assertEqual(observation["responsible"], "audit")
        self.assertEqual(observation["next_action"], "resolve_dependency")
        self.assertEqual(len(self.runner.launches), 1)
        self.assertEqual(self.gh.rows[600][1], m.QUEUE)
        history = len(observation["history"])
        self.restart()
        self.sup.tick()
        self.assertEqual(len(self.j.data["engineering-observation/600/600"]["history"]), history)
        self.assertEqual(len(self.runner.launches), 1)
        self.runner.complete = True
        self.sup.tick()
        self.gh.rows[999] = ("id999", m.STATES[-1])
        self.sup.tick()
        self.assertEqual(self.j.data["engineering-observation/600/600"]["phase"], "acquired", self.j.data)
        self.assertEqual(self.gh.rows[600][1], m.RUN)
        self.assertEqual(len(self.runner.launches), 2)

    def test_waiting_observation_blocks_legacy_without_claim(self):
        self.add(600, dependencies=[999])
        self.restart()
        self.sup.tick()
        self.assertFalse(self.runner.launches)
        self.assertFalse(self.gh.writes)
        with self.assertRaises(m.Blocked):
            self.ctl.tick(True)

    def test_unknown_no_claim(self):
        self.add(600)
        self.wire["accountId"] = None
        self.restart()
        self.sup.tick()
        self.assertFalse(self.gh.writes)
        self.assertFalse(self.runner.launches)

    def test_observed_gross_limit_must_equal_approved_class_reserve(self):
        self.add(600)
        spec = self.specs["600"]
        spec["envelope"]["max_gross_tokens"] = 101
        with self.assertRaisesRegex(m.Blocked, "engineering_envelope_invalid"):
            self.sup.validate(spec)
        spec["envelope"]["max_gross_tokens"] = 100
        self.sup.validate(spec)

    def test_real_github_pilot_seam_requires_explicit_runner_and_policy(self):
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ops/github-orchestrator"))
        from engineering_containment import EngineeringCodexRunner
        gh=m.GitHub({"repo":"escossio/attention-router","project_owner":OWNER,
                     "project":1})
        ctl=m.Controller(gh,self.j,{"repo":"escossio/attention-router",
                         "authority":OWNER},None,mode="engineering_pilot",
                         budget=self.budget,quota_reader=lambda:None)
        with self.assertRaises(m.Blocked):
            ctl.engineering_supervisor(self.runner,clock=lambda:self.now,
                                       approvals={},live_authorized=True)
        runner=EngineeringCodexRunner(self.root,self.root,self.root,self.root/"prompt",
                                      backend=object())
        with self.assertRaises(m.Blocked):
            ctl.engineering_supervisor(runner,clock=lambda:self.now,approvals={})
        self.assertIsInstance(ctl.engineering_supervisor(runner,clock=lambda:self.now,
                              approvals={},live_authorized=True),m.EngineeringSupervisor)

    def test_drift_no_launch(self):
        self.add(600)
        self.runner.drift = True
        self.restart()
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertFalse(self.gh.writes)
        self.assertFalse(self.runner.launches)
        self.restart()
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 1)

    def test_success_and_return_readback(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.runner.complete = True
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.restart()
        self.sup.tick()
        self.assertEqual(len(self.runner.launches), 1)
        self.assertEqual(len(self.gh.comments[600]), 3)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 0)

    def test_completed_unit_can_be_polled_after_process_exits(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.runner.complete = True
        self.runner.inspect = lambda identity, fence: None
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.assertEqual(len(self.runner.launches), 1)

    def test_progress_binds_thread_and_cumulative_usage_before_terminal(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        fence=self.runner.launches[0]
        self.runner.progress_receipt={"session":"s-"+fence,"thread":"t-"+fence,
                                      "turn":"u-"+fence,"progress_count":1,"usage":FULL}
        self.sup.tick()
        row=self.j.data["engineering/600/600"]
        self.assertEqual(row["progress_count"],1)
        self.assertEqual(row["thread"],"t-"+fence)
        self.runner.complete=True
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1],m.AUDIT)

    def test_terminal_cannot_change_bound_session_or_turn(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        fence=self.runner.launches[0]
        self.runner.progress_receipt={"session":"s-"+fence,"thread":"t-"+fence,
                                      "turn":"u-"+fence,"progress_count":1,"usage":FULL}
        self.sup.tick()
        self.runner.complete=True
        original=self.runner.poll
        def wrong(identity, attempt):
            receipt=original(identity,attempt)
            receipt["session"]="different-session"
            receipt["turn"]="different-turn"
            return receipt
        self.runner.poll=wrong
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1],m.AUDIT)
        self.assertEqual(self.j.data["engineering/600/600"]["outcome"],"blocked_or_failed")
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"],1)

    def test_return_post_crash_no_replay(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.runner.complete = True
        self.gh.failure = "return"
        with self.assertRaises(RuntimeError):
            self.sup.tick()
        self.gh.failure = None
        self.restart()
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.assertEqual(len(self.gh.comments[600]), 3)
        self.assertEqual(len(self.runner.launches), 1)

    def test_restart_running_holds_and_returns(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.restart()
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.assertEqual(len(self.runner.launches), 1)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 1)

    def test_uncertain_launch_never_repeats(self):
        self.add(600)
        self.runner.fail_start = True
        self.restart()
        with self.assertRaises(RuntimeError):
            self.sup.tick()
        self.restart()
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(len(self.runner.launches), 1)

    def test_lease_loss_and_cleanup_uncertain(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.now += 6
        self.runner.cleanup_ok = False
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.RUN)
        self.assertEqual(len(self.runner.launches), 1)

    def test_revocation(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.gh.comments[600].append(dict(id=9000, user={"login": OWNER}, body="REVOGADO"))
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(len(self.runner.launches), 1)

    def test_orphan_budget_blocks(self):
        self.add(600)
        self.restart()
        self.assertEqual(
            self.budget.admit(999, "a", "1", "documentary", self.ctl.read_quota()), "admitted"
        )
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertFalse(self.gh.writes)

    def test_returned_uncertain_usage_keeps_budget_but_not_independent_queue(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        first = self.runner.launches[0]
        identity = next(iter(self.j.data.values()))["identity"]
        self.runner.poll = lambda _identity, fence: dict(
            fence=fence, identity=identity, outcome="ok", usage={},
            session="s-" + fence,
            thread="t-" + fence, turn="u-" + fence,
            thread_started=True, turn_started=True, turn_completed=True,
        )
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 1)
        self.add(601)
        self.restart()
        self.runner.poll = lambda *_: None
        self.sup.tick()
        self.assertEqual(self.gh.rows[601][1], m.RUN)
        self.assertEqual(len(self.runner.launches), 2)
        self.assertEqual(self.runner.launches[0], first)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 2)

    def test_no_activation_by_legacy(self):
        self.ctl.mode = "dry_run"
        with self.assertRaises(m.Blocked):
            self.ctl.engineering_supervisor(
                self.runner, clock=lambda: self.now, approvals={}, checks=self.checks
            )

    def test_checks_wrong_sha_and_missing(self):
        self.add(600)
        self.restart()
        valid = self.checks
        self.checks = lambda sha: valid("b" * 40)
        self.sup.tick()
        self.assertFalse(self.gh.writes)
        self.checks = lambda sha: []
        self.sup.tick()
        self.assertFalse(self.runner.launches)

    def test_legacy_refuses_engineering_journal(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        with self.assertRaises(m.Blocked):
            self.ctl.tick(True)

    def test_github_loss_no_new_claim(self):
        self.add(600)
        self.add(601)
        self.restart()
        self.sup.tick()
        self.gh.failure = "read"
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(len(self.runner.launches), 2)

    def test_journal_lock_excludes_second_supervisor(self):
        self.add(600)
        self.restart()
        with self.assertRaises(BlockingIOError):
            m.Journal(self.root / "control")

    def test_heartbeat_renewal_and_identity_loss(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.now += 2
        self.sup.tick()
        rec = next(iter(self.j.data.values()))
        self.assertEqual(rec["heartbeat"], self.now)
        self.assertEqual(rec["lease"], self.now + 6)
        self.runner.inspect = lambda identity, fence: {**identity, "boot": "different"}
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(len(self.runner.launches), 1)

    def test_one_slot_failure_does_not_skip_other_renewal(self):
        self.add(600)
        self.add(601)
        self.restart()
        self.sup.tick()
        victim = self.runner.launches[0]
        inspect = self.runner.inspect
        self.runner.inspect = (
            lambda identity, fence: None if fence == victim else inspect(identity, fence)
        )
        self.now += 1
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(self.runner.renewals[-1][0], self.runner.launches[1])
        self.assertEqual(len(self.runner.launches), 2)

    def test_orphan_does_not_skip_existing_slot(self):
        self.add(600)
        self.restart()
        self.sup.tick()
        self.assertEqual(
            self.budget.admit(999, "a", "1", "documentary", self.ctl.read_quota()), "admitted"
        )
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        self.assertEqual(self.runner.renewals[-1][0], self.runner.launches[0])

    def test_move_crash_exact_claim_readback_returns_without_launch(self):
        self.add(600)
        self.restart()
        self.gh.failure = "move"
        with self.assertRaises(RuntimeError):
            self.sup.tick()
        self.assertFalse(self.runner.launches)
        self.gh.failure = None
        self.restart()
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.assertEqual(len(self.gh.comments[600]), 3)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 1)
        self.assertFalse(self.runner.launches)

    def test_reserve_wal_crash_retains_positive_no_claim_boundary(self):
        self.add(600)
        self.restart()
        admit = self.budget.admit

        def crash(*a, **kw):
            self.assertEqual(admit(*a, **kw), "admitted")
            raise RuntimeError("lost commit acknowledgement")

        self.budget.admit = crash
        with self.assertRaises(RuntimeError):
            self.sup.tick()
        self.restart()
        with self.assertRaises(m.Blocked):
            self.sup.tick()
        rec = next(iter(self.j.data.values()))
        self.assertEqual(rec["phase"], "unclaimed_hold")
        self.assertEqual(rec["boundary_proof"], "no_claim_or_launch_intent")
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 1)
        self.assertFalse(self.gh.writes)

    def test_complete_paginated_inventory_and_case_ambiguity(self):
        data = self.inventory(SHA)
        data["check_runs"].extend(
            dict(
                name="aux",
                id=i,
                head_sha=SHA,
                app={"id": 999},
                status="completed",
                conclusion="skipped",
            )
            for i in range(100, 205)
        )
        data["total_count"] = len(data["check_runs"])
        calls = []

        def get(path):
            calls.append(path)
            if "check-suites" in path:
                return {"total_count": 2, "check_suites": [{"id": 1}]}
            page = int(path.rsplit("=", 1)[-1])
            return {
                "total_count": data["total_count"],
                "check_runs": data["check_runs"][(page - 1) * 100 : page * 100],
            }

        inv = m.GitHub._native_check_inventory(None, SHA, get)
        selected = m.engineering_check_receipts(SHA, inv)
        self.assertIn("analyze (python)", selected)
        self.assertEqual(sum("check-runs" in p for p in calls), 4)
        inv["check_runs"].append(
            dict(
                name="Analyze (Python)",
                id=999,
                head_sha=SHA,
                app={"id": 15368},
                status="completed",
                conclusion="success",
            )
        )
        inv["total_count"] += 1
        with self.assertRaises(m.Blocked):
            m.engineering_check_receipts(SHA, inv)

    def test_uncertain_start_positive_cleanup_proof_returns_held(self):
        self.add(600)
        self.runner.fail_start = True
        self.restart()
        with self.assertRaises(RuntimeError):
            self.sup.tick()
        self.restart()
        self.runner.recover = lambda fence: dict(
            fence=fence,
            cleanup_confirmed=True,
            unit="fixture",
            boot="fake",
            invocation="fake",
            kernel=[1, 2],
        )
        self.sup.tick()
        self.assertEqual(self.gh.rows[600][1], m.AUDIT)
        self.assertEqual(self.budget.projection(self.ctl.read_quota())["active_reservations"], 1)
        self.assertEqual(len(self.runner.launches), 1)
