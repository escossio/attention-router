"""Offline characterization for the terminal distributed-CI recovery proposal."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "ops/provisioning/github-app-control-plane"
CONTROL = ROOT / "ops/provisioning/distributed-ci-lab/control-plane"
sys.path.insert(0, str(APP))

import ci_job_lifecycle as lifecycle  # noqa: E402
import merged_main_evidence as evidence  # noqa: E402

REGISTRY_SPEC = spec_from_file_location("ci_host_registry", CONTROL / "host-registry.py")
registry = module_from_spec(REGISTRY_SPEC)
REGISTRY_SPEC.loader.exec_module(registry)

REPO, SHA, SUITE, NAME = "escossio/attention-router", "a" * 40, "python", "distributed-python"
TABLE = "distributed_shadow_jobs"


class TerminalRecoveryBaseline(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "queue.sqlite3"
        self.job = dict(repository=REPO, pr_number=17, head_sha=SHA, suite=SUITE)
        self.request = Mock()
        self.manager = lifecycle.Lifecycle(self.path, TABLE, self.request, priority_prs=[])
        self.check = {
            "id": 42, "head_sha": SHA, "name": NAME,
            "external_id": self.manager.external_id(self.job),
            "app": {"id": evidence.APP_ID}, "status": "completed", "conclusion": "failure",
        }

    def test_missing_suite_config_is_rejected_before_admission_or_ssh(self):
        args = SimpleNamespace(
            host_id="ci04", repository=REPO, sha=SHA, suite=SUITE, config="",
            remote_command=f"/srv/andy-ci/bin/andy-ci-run {REPO} {SHA} {SUITE}",
        )
        output = StringIO()
        with sqlite3.connect(":memory:") as db, redirect_stdout(output):
            with patch.object(registry, "acquire_group") as admit, patch.object(registry, "ssh_command") as ssh:
                self.assertEqual(registry.dispatch_suite(db, args), 70)
        admit.assert_not_called()
        ssh.assert_not_called()
        self.assertEqual(output.getvalue().strip(), "CI_CAPABILITY_PREFLIGHT_FAILED")

    def test_exact_terminal_read_keeps_check_and_claim(self):
        self.manager.manual_claim(REPO, SHA, SUITE)
        self.request.return_value = (200, {"total_count": 1, "check_runs": [self.check]})
        with patch.object(self.manager, "explicit_policy", return_value=True):
            self.assertEqual(self.manager.find_check(self.job, NAME, "synthetic"), self.check)
        with self.assertRaisesRegex(lifecycle.Uncertain, "MANUAL_CERTIFICATION_ALREADY_CLAIMED"):
            self.manager.manual_claim(REPO, SHA, SUITE)
        self.assertTrue(self.manager.manual_claimed(REPO, SHA, SUITE))

    def test_replayed_claim_does_not_create_a_second_row(self):
        self.manager.manual_claim(REPO, SHA, SUITE)
        with self.assertRaises(lifecycle.Uncertain):
            self.manager.manual_claim(REPO, SHA, SUITE)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT repository,sha,suite FROM ci_manual_claims").fetchall(),
                             [(REPO, SHA, SUITE)])

    def test_concurrent_claim_has_one_winner(self):
        barrier = Barrier(2)

        def claim():
            barrier.wait(timeout=5)
            try:
                self.manager.manual_claim(REPO, SHA, SUITE)
            except lifecycle.Uncertain as error:
                return str(error)
            return "claimed"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: claim(), range(2)))
        self.assertCountEqual(outcomes, ["claimed", "MANUAL_CERTIFICATION_ALREADY_CLAIMED"])

    def test_exact_lock_spans_publisher_tables(self):
        postgres = lifecycle.Lifecycle(self.path, "distributed_postgres_jobs", self.request, priority_prs=[])
        with self.manager.exact_lock(REPO, SHA, SUITE) as first:
            with postgres.exact_lock(REPO, SHA, SUITE) as second:
                self.assertTrue(first)
                self.assertFalse(second)

    def test_duplicate_official_check_is_refused(self):
        duplicate = dict(self.check, id=43)
        self.request.return_value = (200, {"total_count": 2, "check_runs": [self.check, duplicate]})
        with patch.object(self.manager, "explicit_policy", return_value=True):
            with self.assertRaisesRegex(lifecycle.Uncertain, "CHECK_DUPLICATE"):
                self.manager.find_check(self.job, NAME, "synthetic")

    def test_mismatched_external_id_is_refused(self):
        self.request.return_value = (200, {"total_count": 1, "check_runs": [
            dict(self.check, external_id="different-attempt"),
        ]})
        with patch.object(self.manager, "explicit_policy", return_value=True):
            with self.assertRaisesRegex(lifecycle.Uncertain, "CHECK_ALREADY_EXISTS_FOR_SHA_SUITE"):
                self.manager.find_check(self.job, NAME, "synthetic")

    def test_ambiguous_completion_does_not_rewrite_disagreeing_terminal_check(self):
        session = Mock()
        session.read.return_value = self.check
        publish = Mock(side_effect=TimeoutError)
        with self.assertRaises(evidence.PublicationUncertain):
            evidence.finalize(session, 42, SHA, NAME, "success", publish)
        publish.assert_called_once_with()
        session.read.assert_called_once_with("check-runs/42", "completion")
        self.assertEqual(self.check["conclusion"], "failure")


if __name__ == "__main__":
    main()

