"""No provider, no actual systemd; exact adapters and cgroup evidence fixtures."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/github-orchestrator"))
import native_containment as n
from engineering_containment import EngineeringFixtureRunner


class Adapter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fence = "f" * 32
        self.ident = {
            "host": "fake",
            "boot": "fake-boot",
            "unit": "andy-eng-" + self.fence + ".service",
            "invocation": "a" * 32,
            "kernel": [1, 2],
        }
        self.bound = {
            "intent": {"boot": self.ident["boot"], "unit": self.ident["unit"]},
            "invocation": self.ident["invocation"],
            "kernel": self.ident["kernel"],
        }
        self.cleaned = False
        self.renewed = []
        self.backend = SimpleNamespace(
            command=lambda args: SimpleNamespace(
                returncode=0, stdout="a" * 40 if "rev-parse" in args else ""
            ),
            start=lambda root, seconds, job: self.bound,
            show=lambda root: {},
            observe_binding=lambda root, bound, info: self.ident,
            inspect_observation=lambda root, identity: (identity, "present"),
            load=lambda path: {"clean": self.cleaned}
            if path.name == "unit-clean.json"
            else self.bound,
            renew=lambda root, bound, max_seconds: self.renewed.append(max_seconds),
            reconcile=lambda root: setattr(self, "cleaned", True),
            clean=lambda root: self.cleaned,
        )
        self.runner = EngineeringFixtureRunner(
            self.root, self.root, clock=lambda: 100, backend=self.backend
        )
        self.spec = {
            "sha": "a" * 40,
            "envelope": {
                "cpu": 1,
                "memory_bytes": 32 * 1024**2,
                "pids": 8,
                "seconds": 20,
                "tools": ["synthetic"],
                "workspace_only": True,
                "network_denied": True,
                "auth_read_denied": True,
                "docker_denied": True,
            },
        }

    def test_identity_lease_and_cleanup(self):
        identity = self.runner.start(self.spec, self.fence, 106, lambda: None)
        self.assertEqual(identity["fence"], self.fence)
        self.assertEqual(self.renewed, [6])
        self.assertTrue(self.runner.cleanup(identity, self.fence))
        self.assertFalse(self.runner.cleanup({**identity, "invocation": "bad"}, self.fence))

    def test_tool_and_checkout_drift(self):
        self.spec["envelope"]["tools"] = ["shell"]
        with self.assertRaises(n.ContainmentError):
            self.runner.prepare(self.spec, self.fence)
        self.spec["envelope"]["tools"] = ["synthetic"]
        self.backend.command = lambda args: SimpleNamespace(returncode=0, stdout="wrong")
        with self.assertRaises(n.ContainmentError):
            self.runner.prepare(self.spec, self.fence)

    def test_kernel_limit_verification(self):
        root = self.runner.directory(self.fence)
        cg = self.root / n.cg_for(root).lstrip("/")
        cg.mkdir(parents=True)
        (cg / "cpu.max").write_text("100000 100000")
        (cg / "memory.max").write_text(str(32 * 1024**2))
        (cg / "pids.max").write_text("8")
        limit = n.engineering_limits(self.runner.job(self.spec))
        with patch.object(n, "CGROOT", self.root):
            n.verify_effective_limits(root, limit)
            (cg / "cpu.max").write_text("max 100000")
            with self.assertRaises(n.ContainmentError):
                n.verify_effective_limits(root, limit)

    def test_no_unacknowledged_renewal(self):
        identity = {**self.ident, "fence": self.fence}
        self.backend.inspect_observation = lambda root, identity: (None, "unknown")
        self.assertFalse(self.runner.renew(identity, self.fence, 106))
        self.assertEqual(self.renewed, [])

    def test_native_optin_gate(self):
        with patch.dict("os.environ", {"ANDY554_SEGREGATED_FIXTURE": "0"}):
            with self.assertRaises(n.ContainmentError):
                EngineeringFixtureRunner(self.root, self.root)

    def test_recover_only_exact_durable_bound_and_clean_receipt(self):
        root = self.runner.directory(self.fence)
        rec = {
            "attempt": root.name,
            "unit": n.unit_for(root),
            "cgroup": n.cg_for(root),
            "boot": "fake-boot",
        }
        self.bound["intent"] = rec
        self.backend.intent_for = lambda path: rec
        self.backend.load = lambda path: (
            {"clean": self.cleaned, "attempt": root.name, "boot": rec["boot"]}
            if path.name == "unit-clean.json"
            else self.bound
        )
        proof = self.runner.recover(self.fence)
        self.assertEqual(proof["fence"], self.fence)
        self.assertTrue(proof["cleanup_confirmed"])
        self.bound["intent"] = {**rec, "attempt": "wrong"}
        with self.assertRaises(n.ContainmentError):
            self.runner.recover(self.fence)


@unittest.skipUnless(
    __import__("os").environ.get("ANDY554_SEGREGATED_FIXTURE") == "1"
    and __import__("os").geteuid() == 0,
    "explicit segregated root/systemd fixture host only",
)
class PhysicalFixture(unittest.TestCase):
    def test_independent_lease_and_exact_cleanup(self):
        import subprocess
        import time
        import uuid

        with tempfile.TemporaryDirectory(prefix="andy554-fixture-") as parent:
            root = Path(parent)
            checkout = root / "checkout"
            checkout.mkdir()
            for args in (
                ["init", "-q"],
                [
                    "-c",
                    "user.name=fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    "commit",
                    "--allow-empty",
                    "-qm",
                    "fixture",
                ],
            ):
                subprocess.run(["/usr/bin/git", "-C", str(checkout), *args], check=True)
            sha = subprocess.check_output(
                ["/usr/bin/git", "-C", str(checkout), "rev-parse", "HEAD"], text=True
            ).strip()
            spec = {
                "sha": sha,
                "envelope": {
                    "cpu": 1,
                    "memory_bytes": 32 * 1024**2,
                    "pids": 8,
                    "seconds": 15,
                    "tools": ["synthetic"],
                    "workspace_only": True,
                    "network_denied": True,
                    "auth_read_denied": True,
                    "docker_denied": True,
                },
            }
            runner = EngineeringFixtureRunner(root, checkout)
            fence = uuid.uuid4().hex
            attempt = runner.directory(fence)
            try:
                identity = runner.start(spec, fence, time.time() + 6, lambda: None)
                until = time.monotonic() + 12
                while time.monotonic() < until and not n.clean(attempt):
                    time.sleep(0.1)
                self.assertTrue(n.clean(attempt))
                self.assertTrue(runner.cleanup(identity, fence))
            finally:
                if (attempt / "unit-intent.json").exists():
                    n.reconcile(attempt)
