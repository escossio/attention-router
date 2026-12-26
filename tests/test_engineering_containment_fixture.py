"""No provider, no actual systemd; exact adapters and cgroup evidence fixtures."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/github-orchestrator"))
import native_containment as n
from engineering_containment import EngineeringCodexRunner, EngineeringFixtureRunner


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

    def test_codex_runner_requires_approved_prompt_and_terminal_receipt(self):
        import hashlib
        prompt = self.root / "prompt.txt"
        prompt.write_text("bounded engineering task")
        prompt.chmod(0o600)
        self.spec.update(model="model", effort="low")
        self.spec["envelope"].update(
            tools=["codex-app-server"],
            max_gross_tokens=25000,
            prompt_sha256=hashlib.sha256(prompt.read_bytes()).hexdigest(),
        )
        runner = EngineeringCodexRunner(self.root, self.root, self.root, prompt,
                                        clock=lambda:100, backend=self.backend)
        self.assertEqual(runner.job(self.spec)["mode"], "native_engineering")
        saved_limit = self.spec["envelope"].pop("max_gross_tokens")
        with self.assertRaises(n.ContainmentError):
            runner.job(self.spec)
        self.spec["envelope"]["max_gross_tokens"] = saved_limit
        self.spec["envelope"]["prompt_sha256"] = "0" * 64
        with self.assertRaises(n.ContainmentError):
            runner.prepare(self.spec,self.fence)
        self.spec["envelope"]["prompt_sha256"] = hashlib.sha256(prompt.read_bytes()).hexdigest()
        identity = runner.start(self.spec,self.fence,106,lambda:None)
        self.backend.clean = lambda root: True
        self.backend.load = lambda path: (
            {"cleanup_confirmed":True,"outcome":"ok","session":"s","thread":"t",
             "turn":"u","usage":{"input_tokens":1,"cached_input_tokens":0,
             "output_tokens":1,"reasoning_output_tokens":0},"thread_started":True,
             "turn_started":True,"turn_completed":True}
            if path.name == "unit-result.json" else self.bound)
        n.atomic(runner.directory(self.fence)/"unit-result.json", self.backend.load(Path("unit-result.json")))
        receipt = runner.poll(identity,self.fence)
        self.assertEqual(receipt["session"],"s")
        self.assertEqual(receipt["thread"],"t")
        self.assertEqual(receipt["identity"],identity)

    def test_codex_progress_rejects_identity_drift(self):
        import hashlib
        import json
        prompt=self.root/"prompt.txt"
        prompt.write_text("bounded engineering task")
        prompt.chmod(0o600)
        self.spec.update(model="model",effort="low")
        self.spec["envelope"].update(tools=["codex-app-server"],max_gross_tokens=25000,
            prompt_sha256=hashlib.sha256(prompt.read_bytes()).hexdigest())
        runner=EngineeringCodexRunner(self.root,self.root,self.root,prompt,
                                      clock=lambda:100,backend=self.backend)
        identity=runner.start(self.spec,self.fence,106,lambda:None)
        path=runner.directory(self.fence)/"engineering-events.jsonl"
        rows=[{"kind":"thread_started","session":"s","thread":"t"},
              {"kind":"turn_bound","session":"s","thread":"t","turn":"u"},
              {"kind":"progress","session":"s","thread":"t","turn":"u","count":1}]
        path.write_text("".join(json.dumps(row)+"\n" for row in rows))
        path.chmod(0o600)
        if os.geteuid() == 0:
            os.chown(path, 65534, -1)  # Fake backend must also work as CI's unprivileged user.
        self.assertEqual(runner.progress(identity,self.fence)["progress_count"],1)
        rows[-1]["turn"]="different"
        path.write_text("".join(json.dumps(row)+"\n" for row in rows))
        with self.assertRaises(n.ContainmentError):
            runner.progress(identity,self.fence)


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
                ready = attempt / "fixture-ready.json"
                until_ready = time.monotonic() + 3
                while time.monotonic() < until_ready and not ready.exists():
                    time.sleep(0.05)
                self.assertTrue(ready.exists(), "worker must execute inside the unit")
                self.assertEqual(n.inspect_observation(attempt, identity)[1], "present")
                until = time.monotonic() + 12
                while time.monotonic() < until and not n.clean(attempt):
                    time.sleep(0.1)
                self.assertTrue(n.clean(attempt))
                self.assertTrue(runner.cleanup(identity, fence))
                proof = runner.recover(fence)
                self.assertTrue(proof["cleanup_confirmed"])
                self.assertEqual(proof["invocation"], identity["invocation"])
            finally:
                if (attempt / "unit-intent.json").exists():
                    n.reconcile(attempt)
