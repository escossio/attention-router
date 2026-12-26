"""#554 incremental integration; all effects are in disposable synthetic fixtures."""

import copy
import sys
import time
import importlib.util
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from test_github_orchestrator import GH, Runner, OWNER, approval, m
from test_orchestrator_token_budget import b, contract, policy, result, NOW, FULL

spec = importlib.util.spec_from_file_location(
    "engineering_preparation",
    Path(__file__).parents[1] / "ops/github-orchestrator/fixtures/engineering_preparation.py",
)
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)


class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.gh, self.runner = GH(), Runner()
        self.runner.result.update(usage=FULL, cleanup_confirmed=True)
        self.p = policy()
        self.now = NOW
        self.wire = result()
        self.c = {
            "repo": "escossio/attention-router",
            "authority": OWNER,
            "pilots": {
                str(n): {
                    "repo": "escossio/attention-router",
                    "comment_id": n,
                    "body_sha256": m.digest(approval(n)["body"]),
                    "max_seconds": 30,
                    "synthetic_id": "ANDY-PILOTO-TEST-" + str(n),
                }
                for n in self.gh.rows
            },
        }
        self.restart()
        self.addCleanup(lambda: self.j.close())

    def restart(self):
        if hasattr(self, "j"):
            self.j.close()
        self.j = m.Journal(self.root / "control")
        self.ledger = b.Budget(self.root / "budget", m.Journal, self.p, lambda: self.now)
        self.reader = f.FrozenReader(b, self.p, lambda: self.wire, lambda: self.now)
        self.ctl = m.Controller(
            self.gh, self.j, self.c, self.runner, budget=self.ledger, quota_reader=self.reader
        )

    def test_two_windows_full_chain(self):
        self.assertEqual(self.ctl.tick(True), "ok")
        self.assertEqual(self.gh.rows[536][1], m.AUDIT)
        self.assertEqual(self.runner.calls, 1)
        self.assertEqual(self.ledger.projection(self.reader())["measured_tokens"], 40)
        self.restart()
        self.gh.rows[536] = ("id536", m.QUEUE)
        self.assertEqual(self.ctl.tick(True), "ok")
        self.assertEqual(self.runner.calls, 2)
        self.assertEqual(self.gh.rows[537][1], m.AUDIT)

    def test_one_window_full_chain(self):
        self.p["quota_contract"] = contract(["primary"])
        self.wire["rateLimits"]["secondary"] = None
        self.restart()
        self.assertEqual(self.ctl.tick(True), "ok")
        self.assertEqual(self.gh.rows[536][1], m.AUDIT)

    def test_observed_unknown_blocks_before_claim(self):
        self.wire["rateLimits"]["secondary"] = None
        self.wire["accountId"] = None
        self.p.pop("quota_contract")
        self.restart()
        self.assertEqual(self.ctl.tick(True), "quota_unknown_or_blocked")
        self.assertFalse(self.gh.writes)
        self.assertEqual(self.runner.calls, 0)

    def test_policy_drift_blocks(self):
        self.p["global_tokens"] += 1
        self.assertIsNone(self.reader())
        self.assertEqual(self.ctl.tick(True), "quota_unknown_or_blocked")
        self.assertFalse(self.gh.writes)

    def test_positive_topology_drift_blocks(self):
        self.p["quota_contract"] = contract(["primary"])
        self.wire["rateLimits"]["secondary"] = None
        self.restart()
        first = self.reader()
        self.assertEqual(self.ledger.admit(600, "a", "1", "documentary", first), "admitted")
        self.now += 1
        self.wire = result(now=self.now)
        self.assertEqual(
            self.ledger.revalidate(600, "a", "1", self.reader()), "quota_unknown_or_blocked"
        )
        self.now += 1
        self.wire = result(now=self.now)
        self.wire["rateLimits"]["secondary"] = None
        self.restart()
        self.assertEqual(self.ctl.tick(True), "quota_unknown_or_blocked")
        self.assertEqual(self.ledger.projection(self.reader())["active_reservations"], 1)
        self.assertFalse(self.gh.writes)

    def test_revalidation_and_recovery_no_launch(self):
        reads = iter([result(), result(95)])
        self.reader.read_fixture = lambda: next(reads)
        with self.assertRaisesRegex(m.Blocked, "quota_margin"):
            self.ctl.tick(True)
        self.assertEqual(self.runner.calls, 0)
        self.assertEqual(self.gh.rows[536][1], m.RUN)
        self.restart()
        self.assertEqual(self.ctl.tick(True), "reconciled")
        self.assertEqual(self.gh.rows[536][1], m.AUDIT)
        self.assertEqual(self.runner.calls, 0)
        self.assertEqual(self.ledger.projection(self.reader())["active_reservations"], 1)

    def test_crash_and_uncertain_receipt(self):
        self.runner.failure = "crash"
        with self.assertRaises(RuntimeError):
            self.ctl.tick(True)
        self.restart()
        self.runner.failure = None
        self.assertEqual(self.ctl.tick(True), "reconciled")
        self.assertEqual(self.runner.calls, 1)
        self.assertEqual(len(self.runner.aborted), 1)
        self.assertEqual(self.gh.rows[536][1], m.AUDIT)
        self.assertEqual(self.ctl.tick(True), "budget_reconciliation_required")

    def test_uncertain_return_idempotent(self):
        self.gh.failure = "return"
        with self.assertRaises(RuntimeError):
            self.ctl.tick(True)
        self.restart()
        self.gh.failure = None
        self.assertEqual(self.ctl.tick(True), "reconciled")
        self.assertEqual(self.gh.rows[536][1], m.AUDIT)
        self.assertEqual(len(self.gh.comments[536]), 3)
        self.assertEqual(self.runner.calls, 1)

    def test_slot_1_2_6_and_global(self):
        for slots in (1, 2, 6):
            p = policy(slots)
            ledger = b.Budget(self.root / str(slots), m.Journal, p, lambda: self.now)
            reader = f.FrozenReader(b, p, lambda: result(), lambda: self.now)
            with ThreadPoolExecutor(max_workers=8) as pool:
                responses = list(
                    pool.map(
                        lambda i: ledger.admit(600 + i, str(i), "1", "documentary", reader()),
                        range(8),
                    )
                )
            self.assertEqual(responses.count("admitted"), slots)
        p = policy(6)
        p["global_tokens"] = 150
        p["task_tokens"] = 150
        ledger = b.Budget(self.root / "global", m.Journal, p, lambda: self.now)
        self.assertEqual(ledger.admit(600, "a", "1", "documentary", self.reader()), "admitted")
        self.assertEqual(ledger.admit(601, "b", "1", "documentary", self.reader()), "global_budget")

    def test_canonical_rpc_reader_fixture(self):
        # Executable is a generated local protocol stub, never the Codex CLI.
        # Reject any unexpected method; no network, environment or credentials.
        stub = self.root / "fake-reader"
        wire = result(now=int(time.time()))
        stub.write_text(
            "#!" + sys.executable + "\n" + "import json,sys\n"
            "a=json.loads(sys.stdin.readline()); assert a['method']=='initialize'\n"
            "print(json.dumps({'id':a['id'],'result':{'codexHome':'/fixture','platformFamily':'unix','platformOs':'linux','userAgent':'fixture'}}),flush=True)\n"
            "a=json.loads(sys.stdin.readline()); assert a['method']=='initialized'\n"
            "a=json.loads(sys.stdin.readline()); assert a['method']=='account/read'\n"
            "account={'account':{'type':'chatgpt'},'requiresOpenaiAuth':True,'workspaceRouting':{'chatgptAccountId':'synthetic'}}\n"
            "print(json.dumps({'id':a['id'],'result':account}),flush=True)\n"
            "a=json.loads(sys.stdin.readline()); assert a['method']=='account/rateLimits/read'\n"
            "print(json.dumps({'id':a['id'],'result':" + repr(wire) + "}),flush=True)\n"
            "a=json.loads(sys.stdin.readline()); assert a['method']=='account/read'\n"
            "print(json.dumps({'id':a['id'],'result':account}),flush=True)\n"
            "sys.stdin.read()\n"
        )
        stub.chmod(0o700)
        q = b.read_limits(str(stub), "synthetic", "codex", contract=contract())
        self.assertEqual(q["status"], "known")
        self.assertTrue(q["ordinary_allowed"])
        self.assertEqual(q["_binding"], b.contract_binding(contract()))
        raw = stub.read_text()
        stub.write_text(
            raw.replace("'id':a['id'],'result':{'codexHome'", "'id':True,'result':{'codexHome'")
        )
        denied = b.read_limits(str(stub), "synthetic", "codex", timeout=1, contract=contract())
        self.assertEqual(denied["status"], "unknown")

    def test_unattested_envelope_blocks(self):
        self.p.pop("envelope_evidence_sha256")
        self.restart()
        self.assertIsNone(self.reader())
        self.assertEqual(self.ctl.tick(True), "quota_unknown_or_blocked")
        self.assertFalse(self.gh.writes)

    def test_envelope_and_resource_conflict(self):
        e = dict(
            version=1,
            attempt="fake",
            sha="a" * 40,
            model=b.MODEL,
            effort=b.EFFORT,
            tools=["synthetic"],
            cpu=1,
            memory_bytes=2**31,
            pids=96,
            seconds=120,
            workspace_only=True,
            network_denied=True,
            auth_read_denied=True,
            docker_denied=True,
        )
        self.assertTrue(f.envelope_valid(e, copy.deepcopy(e)))
        self.assertFalse(f.envelope_valid(e, {**e, "docker_denied": False}))
        self.assertFalse(f.envelope_valid(e, {**e, "pids": 97}))
        a = dict(issue=1, branch="a", resources=["r"], dependencies=[])
        candidate = dict(issue=2, branch="b", resources=["s"], dependencies=[3])
        self.assertTrue(f.conflicts(candidate, [a], set()))
        self.assertFalse(f.conflicts(candidate, [a], {3}))
        self.assertTrue(f.conflicts({**candidate, "branch": "a"}, [a], {3}))
        self.assertTrue(f.conflicts({**candidate, "resources": ["r"]}, [a], {3}))

    def test_revocation_inside_guard_blocks_success(self):
        original = self.runner.run

        def revoked(name, context, seconds, guard):
            self.gh.comments[536].append({"id": 9999, "user": {"login": OWNER}, "body": "REVOGADO"})
            return original(name, context, seconds, guard)

        self.runner.run = revoked
        with self.assertRaises(m.Blocked):
            self.ctl.tick(True)
        self.assertEqual(self.runner.calls, 1)
        self.assertEqual(len(self.runner.aborted), 1)
        self.assertEqual(self.gh.rows[536][1], m.RUN)
        self.assertEqual(self.j.data[next(iter(self.j.data))]["outcome"], "blocked_or_failed")
        self.assertEqual(self.ledger.projection(self.reader())["active_reservations"], 1)

    def test_mismatched_independent_reference(self):
        self.wire["accountId"] = "different-fixture"
        self.assertEqual(self.ctl.tick(True), "quota_unknown_or_blocked")
        self.assertFalse(self.gh.writes)
        self.assertEqual(self.runner.calls, 0)

    def test_github_loss_and_timeout(self):
        self.gh.failure = "read"
        with self.assertRaises(m.Blocked):
            self.ctl.tick(True)
        self.assertEqual(self.runner.calls, 0)
        self.gh.failure = None
        self.runner.result = dict(outcome="timeout", exit=1, cleanup_confirmed=False)
        self.assertEqual(self.ctl.tick(True), "budget_reconciliation_required")
        self.assertEqual(self.gh.rows[536][1], m.AUDIT)
        self.assertEqual(self.ledger.projection(self.reader())["active_reservations"], 1)


if __name__ == "__main__":
    unittest.main()
