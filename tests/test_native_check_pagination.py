"""Offline #557: real native gate against a deterministic paginated REST boundary."""
import copy
import json
import subprocess
import unittest
from unittest.mock import patch

from test_github_orchestrator import m, SHA, OWNER

HEAD = "b" * 40
FLOOR = {name: app for name, app in m.NATIVE_CHECKS.items()
         if name not in ("impact", "CodeQL", "Analyze (actions)")}


class TestNativeCheckPagination(unittest.TestCase):
    def setUp(self):
        self.gh = m.GitHub({"repo": "escossio/attention-router", "project": 1})
        self.pilot = {"pr": 544, "integrated_sha": SHA, "integrated_tree": "c" * 40}
        self.head = self.rows(HEAD, {**FLOOR, "impact": 15368, "CodeQL": 57789})
        self.main = self.rows(SHA, {**FLOOR, "impact": 15368})
        self.calls = {}
        self.mutate = lambda rev, page, visit, data: data
        self.suites = 120
        self.policy = dict(FLOOR)
        self.policy_reads = 0
        self.drift_policy = False

    def rows(self, rev, required):
        def row(i, name, app):
            return {"id": i, "name": name, "app": {"id": app}, "head_sha": rev,
                    "status": "completed", "conclusion": "success"}
        # Mandatory receipts all on page two; unrelated repeated names allowed.
        return [row(i, "triage", 222) for i in range(1, 111)] + [
            row(i + 111, name, app) for i, (name, app) in enumerate(required.items())]

    def api(self, args):
        path = args[-1]
        if "pulls/544" in path:
            data = {"state": "closed", "merged": True, "merge_commit_sha": SHA,
                    "user": {"login": OWNER}, "head": {"sha": HEAD, "repo": {"full_name": self.gh.repo}},
                    "base": {"ref": "main", "repo": {"full_name": self.gh.repo}}}
        elif "protection/" in path:
            self.policy_reads += 1
            if self.drift_policy and self.policy_reads > 1:
                self.policy["unknown-check"] = 999
            data = {"strict": True, "checks": [
                {"context": n, "app_id": a} for n, a in self.policy.items()]}
        elif "rules/" in path:
            data = [{"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True, "required_status_checks": [
                    {"context": n, "integration_id": a} for n, a in self.policy.items()]}}]
        elif "git/commits/" in path:
            data = {"sha": SHA, "tree": {"sha": "c" * 40}}
        elif "compare/" in path:
            data = {"status": "ahead", "merge_base_commit": {"sha": HEAD}}
        elif path.endswith("/branches/main"):
            data = {"commit": {"sha": SHA}}
        elif "/check-suites?" in path:
            data = {"total_count": self.suites, "check_suites": [{"id": 1}]}
        else:
            assert "filter=all" in path and "per_page=100" in path
            rev = HEAD if HEAD in path else SHA
            rows = self.head if rev == HEAD else self.main
            page = int(path.split("&page=")[-1]) if "&page=" in path else 1
            key = (rev, page)
            self.calls[key] = self.calls.get(key, 0) + 1
            data = self.mutate(rev, page, self.calls[key], copy.deepcopy({
                "total_count": len(rows), "check_runs": rows[(page-1)*100:page*100]}))
        return json.dumps(data)

    def run_gate(self):
        with patch.object(m, "cmd", self.api):
            return self.gh.native_checks(HEAD, self.pilot)

    def test_required_receipts_after_first_page(self):
        proof = self.run_gate()
        self.assertEqual(proof[HEAD]["python-tests"]["id"], 111)
        self.assertEqual(len(proof[HEAD]), 10)
        self.assertEqual(len(proof[SHA]), 9)
        self.assertEqual(self.calls, {(rev, page): 2 for rev in (HEAD, SHA) for page in (1, 2)})

    def test_duplicate_later_page_even_with_alternate_case(self):
        self.head.append({**self.head[110], "id": 999, "name": "PYTHON-TESTS"})
        with self.assertRaises(m.Blocked):
            self.run_gate()

    def test_wrong_app_and_missing_phase_receipts(self):
        self.head[110]["app"]["id"] = 999
        with self.assertRaises(m.Blocked):
            self.run_gate()
        self.head[110]["app"]["id"] = 15368
        self.head.pop()
        with self.assertRaises(m.Blocked):
            self.run_gate()

    def test_count_drift_and_truncation(self):
        for field in ("count", "rows"):
            with self.subTest(field=field):
                def mutate(rev, page, visit, data):
                    if rev == HEAD and page == 2:
                        if field == "count":
                            data["total_count"] += 1
                        else:
                            data["check_runs"].pop()
                    return data
                self.mutate = mutate
                with self.assertRaises(m.Blocked):
                    self.run_gate()

    def test_same_count_identity_or_conclusion_drift(self):
        for field, value in (("id", 9999), ("conclusion", "failure"), ("name", "other")):
            with self.subTest(field=field):
                self.calls.clear()
                def mutate(rev, page, visit, data):
                    if rev == HEAD and page == 2 and visit == 2:
                        data["check_runs"][0][field] = value
                    return data
                self.mutate = mutate
                with self.assertRaises(m.Blocked):
                    self.run_gate()

    def test_duplicate_id_across_pages(self):
        self.head[100]["id"] = self.head[0]["id"]
        with self.assertRaises(m.Blocked):
            self.run_gate()

    def test_failure_or_timeout_on_later_page(self):
        for error in (subprocess.CalledProcessError(1, "gh"), subprocess.TimeoutExpired("gh", 4)):
            with self.subTest(error=type(error).__name__):
                def mutate(rev, page, visit, data):
                    if rev == HEAD and page == 2:
                        raise error
                    return data
                self.mutate = mutate
                with self.assertRaises(m.Blocked):
                    self.run_gate()

    def test_inventory_bound_suite_cap_and_policy(self):
        self.suites = 1001
        with self.assertRaises(m.Blocked):
            self.run_gate()
        self.suites = 120
        self.head += [{**self.head[0], "id": i} for i in range(2000, 2501)]
        with self.assertRaises(m.Blocked):
            self.run_gate()
        self.head = self.rows(HEAD, {**FLOOR, "impact": 15368, "CodeQL": 57789})
        self.policy["unknown-check"] = 123
        with self.assertRaises(m.Blocked):
            self.run_gate()

    def test_exact_multiple_and_explicit_empty_terminal_page(self):
        for size in (100, 500):
            with self.subTest(size=size):
                self.calls.clear()
                self.head = self.rows(HEAD, {**FLOOR, "impact": 15368, "CodeQL": 57789})
                if size == 100:
                    self.head = self.head[20:]
                else:
                    self.head.extend({**self.head[0], "id": i} for i in range(1000, 1380))
                self.assertEqual(len(self.head), size)
                self.run_gate()
                self.assertEqual(self.calls[(HEAD, size // 100 + 1)], 2)

    def test_deadline_not_extended_between_pages(self):
        clock = [10.0]

        def mutate(rev, page, visit, data):
            if rev == HEAD and page == 2:
                clock[0] = 14.1
            return data

        self.mutate = mutate
        with patch.object(m.time, "monotonic", side_effect=lambda: clock[0]):
            with m.command_window(14.0):
                with self.assertRaisesRegex(m.Blocked, "control_plane_deadline"):
                    self.run_gate()

    def test_policy_drift_between_scans(self):
        self.drift_policy = True
        with self.assertRaisesRegex(m.Blocked, "native_protection_drift"):
            self.run_gate()
