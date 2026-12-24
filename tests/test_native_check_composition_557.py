"""Offline composition: paginated native evidence, budget and health coexist."""
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_github_orchestrator as controller
import test_native_check_pagination as pagination
import test_orchestrator_token_budget as budget
import test_orchestrator_mgmt as mgmt


class TestNativeCheckComposition(unittest.TestCase):
    def exercise(self, *, duplicate, quota):
        # Reuse only deterministic fixtures; actual controller, NativeRelease,
        # native_checks and Budget participate in the admission path.
        fixture = controller.TestNativeRelease()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        pages = pagination.TestNativeCheckPagination()
        pages.setUp()
        if duplicate:
            pages.head.append({**pages.head[110], "id": 999, "name": "PYTHON-TESTS"})
        fixture.gh.native_checks = pages.gh.native_checks
        fixture.gate.begin_observation("id542", controller.m.STATES[0],
                                       controller.SHA, 900)
        runner = controller.Runner()
        runner.release = fixture.gate
        with tempfile.TemporaryDirectory() as tmp:
            journal = controller.m.Journal(Path(tmp) / "control")
            self.addCleanup(journal.close)
            ledger = budget.b.Budget(Path(tmp) / "budget", controller.m.Journal,
                                     budget.policy(), lambda: budget.NOW)
            config = {"repo": "escossio/attention-router", "authority": controller.OWNER,
                      "pilots": {"542": fixture.pilot}}
            ctl = controller.m.Controller(fixture.gh, journal, config, runner,
                                          budget=ledger, quota_reader=lambda: quota)
            with patch.object(controller.m, "cmd", pages.api):
                if duplicate:
                    with self.assertRaisesRegex(controller.m.Blocked, "native_check_missing_or_failed"):
                        ctl.tick(True)
                else:
                    self.assertEqual(ctl.tick(True), "quota_unknown_or_blocked")
            self.assertIn((pagination.HEAD, 2), pages.calls)
            self.assertFalse(fixture.gate.marker.exists())
            self.assertFalse(fixture.gate.pending.exists())
            self.assertFalse(fixture.gh.writes)
            self.assertEqual(runner.calls, 0)
            self.assertEqual(ledger.projection(budget.snapshot())["active_reservations"], 0)

    def test_later_page_duplicate_denies_before_healthy_budget_or_claim(self):
        self.exercise(duplicate=True, quota=budget.snapshot())

    def test_complete_inventory_does_not_override_unknown_budget(self):
        self.exercise(duplicate=False, quota=None)

    def test_complete_inventory_and_known_quota_return_only_to_audit(self):
        fixture = controller.TestNativeRelease()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        pages = pagination.TestNativeCheckPagination()
        pages.setUp()
        fixture.gh.native_checks = pages.gh.native_checks
        fixture.gh.rows[542] = ("id542", controller.m.STATES[0])
        runner = controller.Runner()
        runner.release = fixture.gate
        runner.result.update(cleanup_confirmed=True, usage=budget.FULL)
        journal = controller.m.Journal(fixture.root / "control")
        self.addCleanup(journal.close)
        ledger = budget.b.Budget(fixture.root / "budget", controller.m.Journal,
                                 budget.policy(), lambda: budget.NOW)
        config = {"repo": "escossio/attention-router", "authority": controller.OWNER,
                  "pilots": {"542": fixture.pilot}}
        ctl = controller.m.Controller(fixture.gh, journal, config, runner,
                                      budget=ledger, quota_reader=budget.snapshot)
        original = fixture.gh.comment

        def comment(n, body):
            self.assertTrue(fixture.gate.marker.exists())
            original(n, body)

        fixture.gh.comment = comment

        def advance(seconds):
            fixture.t += seconds
            fixture.gh.rows[542] = ("id542", controller.m.QUEUE)

        with patch.object(controller.m, "cmd", pages.api):
            self.assertEqual(controller.m.run_window(
                ctl, 300, 10, monotonic=lambda: fixture.t, sleep=advance), "ok")
        self.assertGreaterEqual(pages.calls[(pagination.HEAD, 2)], 2)
        self.assertEqual(runner.calls, 1)
        self.assertEqual(fixture.gh.rows[542][1], controller.m.AUDIT)
        self.assertTrue(fixture.gate.marker.exists())
        self.assertFalse(fixture.gate.pending.exists())
        self.assertEqual(ledger.projection(budget.snapshot())["active_reservations"], 0)
        self.assertEqual(ledger.projection(budget.snapshot())["measured_tokens"], 40)
        self.assertEqual(next(iter(journal.data.values()))["budget_status"], "settled")

    def test_health_and_budget_sanitized_and_expire_independently(self):
        fixture = mgmt.OrchestratorTests()
        fixture.setUp()
        raw = fixture.data
        now = dt.datetime.fromisoformat(raw["observed_at"])
        stamp = int(now.timestamp())
        raw["execution_health"] = [{
            "issue": 900001, "run": "a"*32, "attempt": "b"*32,
            "state": "active", "reason": "verified_checkpoint",
            "heartbeat_age_seconds": 0, "valid_for_seconds": 8,
            "progress_source": "codex_event", "progress_age_seconds": 3,
            "agent_phase": "turn_open", "private": "SECRET_HEALTH"}]
        raw["budget"] = {
            "version": 1, "active_reservations": 1, "reserved_tokens": 100,
            "measured_tokens": 40, "uncertain_attempts": 0,
            "private": "SECRET_BUDGET", "quota": {
                "source": "codex-app-server/account/rateLimits/read", "status": "known",
                "observed_at": stamp, "valid_until": stamp+20, "ordinary_allowed": True,
                "windows": [{"kind": k, "used_percent": 10, "reset_at": stamp+300,
                             "duration_minutes": 60} for k in ("primary", "secondary")]}}
        initial = fixture.sanitize(raw, now + dt.timedelta(seconds=1))
        self.assertEqual(initial["execution_health"][0]["state"], "active")
        self.assertEqual(initial["budget"]["quota"]["status"], "known")
        self.assertNotIn("SECRET_", json.dumps(initial))
        middle = fixture.sanitize(raw, now + dt.timedelta(seconds=9))
        self.assertEqual(middle["execution_health"][0]["state"], "unknown")
        self.assertEqual(middle["execution_health"][0]["agent_phase"], "turn_open")
        self.assertEqual(middle["budget"]["quota"]["status"], "known")
        later = fixture.sanitize(raw, now + dt.timedelta(seconds=21))
        self.assertEqual(later["execution_health"][0]["agent_phase"], "turn_open")
        self.assertEqual(later["budget"]["quota"]["status"], "unknown")
        expired = fixture.sanitize(raw, now + dt.timedelta(seconds=31))
        self.assertEqual(expired["execution_health"][0]["agent_phase"], "unknown")
        self.assertEqual(expired["budget"]["quota"]["status"], "unknown")
