"""Synthetic, isolated bootstrap tests: no SSH/network or GitHub effects."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

HERE = Path(__file__).parent
HELPER = HERE / "andy-ci-bootstrap-python.py"
if not HELPER.exists():
    HELPER = HERE.parent / "ops/provisioning/distributed-ci-lab/control-plane/andy-ci-bootstrap-python.py"
spec = importlib.util.spec_from_file_location("bootstrap", HELPER)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
SHA = "a" * 40
DIGEST = "b" * 64


class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        self.db = self.root / "registry.sqlite3"
        self.config = self.root / "authorized.json"
        self.value = dict(repository="attention-router", suite="python", sha=SHA,
                          worker_id="physical", identity="physical", runner_sha256=DIGEST, expires_at=2000)
        self.write()
        with sqlite3.connect(self.db) as c:
            c.executescript("""CREATE TABLE hosts(host_id TEXT,expected_identity TEXT,access_target TEXT,
                enabled INTEGER,role TEXT); CREATE TABLE host_capabilities(host_id TEXT,capability TEXT);
                CREATE TABLE host_dependencies(host_id TEXT);
                INSERT INTO hosts VALUES ('physical','physical','worker@target',1,'worker'),
                    ('other','other','worker@other',1,'worker');
                INSERT INTO host_capabilities VALUES ('physical','ci-attention-router-python'),
                    ('other','ci-worker'),('other','postgres-worker');""")
        self.calls = []
        self.log = ("CI_HOST=physical\nCI_REPOSITORY=attention-router\nCI_SHA=" + SHA
                    + "\nCI_SUITE=python\nCI_STATUS=PASS\nCI_DURATION_SECONDS=5\n")
        self.rc = 0

    def write(self):
        self.config.write_text(json.dumps(self.value))
        self.config.chmod(0o600)

    def fake(self, args, **kwargs):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, self.rc, self.log)

    def run_once(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return mod.run(self.config, self.db, "attention-router", kwargs.get("sha", SHA),
                           kwargs.get("suite", "python"), execute=self.fake, now=lambda: 1000)

    def sql(self, statement):
        with sqlite3.connect(self.db) as c:
            c.execute(statement)

    def test_pass_and_no_replay(self):
        summary = self.run_once()
        self.assertEqual(summary["selected_worker"], "physical")
        self.assertEqual(len(self.calls), 1)
        args = self.calls[0]
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertIn("worker@target", args)
        self.assertIn("flock -n", args[-1])
        self.assertIn(DIGEST, args[-1])
        self.assertIn("MemAvailable", args[-1])
        self.assertIn("df -Pk", args[-1])
        self.assertIn(SHA, args[-1])
        with self.assertRaises(FileExistsError):
            self.run_once()
        self.assertEqual(len(self.calls), 1)

    def test_empty_pool_no_fallback(self):
        self.sql("DELETE FROM host_capabilities WHERE host_id='physical'")
        with self.assertRaisesRegex(mod.Refused, "pool_not_singular"):
            self.run_once()
        self.assertEqual(self.calls, [])

    def test_disabled_and_multiple_pool(self):
        self.sql("UPDATE hosts SET enabled=0 WHERE host_id='physical'")
        with self.assertRaises(mod.Refused):
            self.run_once()
        self.sql("UPDATE hosts SET enabled=1 WHERE host_id='physical'")
        self.sql("INSERT INTO host_capabilities VALUES ('other','ci-attention-router-python')")
        with self.assertRaises(mod.Refused):
            self.run_once()
        self.assertEqual(self.calls, [])

    def test_identity_and_dependency(self):
        self.sql("UPDATE hosts SET expected_identity='wrong' WHERE host_id='physical'")
        with self.assertRaisesRegex(mod.Refused, "registry_identity"):
            self.run_once()
        self.sql("UPDATE hosts SET expected_identity='physical' WHERE host_id='physical'")
        self.sql("INSERT INTO host_dependencies VALUES ('physical')")
        with self.assertRaisesRegex(mod.Refused, "dependent_worker"):
            self.run_once()
        self.assertEqual(self.calls, [])

    def test_generic_authority_refused(self):
        self.sql("INSERT INTO host_capabilities VALUES ('physical','ci-worker')")
        with self.assertRaisesRegex(mod.Refused, "generic_authority_present"):
            self.run_once()
        self.assertEqual(self.calls, [])

    def test_timeout_is_not_retried(self):
        def lost(args, **kwargs):
            self.calls.append(args)
            raise subprocess.TimeoutExpired(args, 1700)

        with self.assertRaises(subprocess.TimeoutExpired):
            mod.run(self.config, self.db, "attention-router", SHA, "python",
                    execute=lost, now=lambda: 1000)
        with self.assertRaises(FileExistsError):
            self.run_once()
        self.assertEqual(len(self.calls), 1)

    def test_scope_expiry_and_mode(self):
        with self.assertRaises(mod.Refused):
            self.run_once(sha="c" * 40)
        with self.assertRaises(mod.Refused):
            self.run_once(suite="docker")
        self.value["expires_at"] = 999
        self.write()
        with self.assertRaisesRegex(mod.Refused, "expiry"):
            self.run_once()
        self.value["expires_at"] = 2000
        self.write()
        self.config.chmod(0o644)
        with self.assertRaisesRegex(mod.Refused, "private_config"):
            self.run_once()
        self.assertEqual(self.calls, [])

    def test_bad_receipt_and_no_replay(self):
        self.log = self.log.replace(SHA, "c" * 40)
        with self.assertRaisesRegex(mod.Refused, "receipt_CI_SHA"):
            self.run_once()
        with self.assertRaises(FileExistsError):
            self.run_once()
        self.assertEqual(len(self.calls), 1)

    def test_pass_marker_with_nonzero_is_not_pass(self):
        self.rc = 255
        with self.assertRaisesRegex(mod.Refused, "receipt_terminal"):
            self.run_once()
        self.assertEqual(len(self.calls), 1)

    def test_duplicate_status_is_not_pass(self):
        self.log += "CI_STATUS=PASS\n"
        with self.assertRaisesRegex(mod.Refused, "receipt_CI_STATUS"):
            self.run_once()

    def test_busy_or_failed_preflight_is_not_pass(self):
        self.rc = 75
        self.log = "CI_WORKER_BUSY\n"
        with self.assertRaises(mod.Refused):
            self.run_once()
        with self.assertRaises(FileExistsError):
            self.run_once()


if __name__ == "__main__":
    unittest.main()
