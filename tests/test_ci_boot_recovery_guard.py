"""Synthetic boot guard tests: no systemd or production registry."""
import hashlib
import importlib.util
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main

SOURCE = (Path(__file__).resolve().parents[1] / "ops/provisioning/github-app-control-plane"
          / "boot-profile-candidate")
SPEC = importlib.util.spec_from_file_location("ci_boot_preflight", SOURCE / "ci_boot_preflight.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class BootGuard(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        self.registry, self.queue, self.profile = (path / name for name in ("reg", "queue", "profile"))
        self.profile.write_bytes(b'{"synthetic":true}')
        self.digest = hashlib.sha256(self.profile.read_bytes()).hexdigest()
        with sqlite3.connect(self.registry) as db:
            db.executescript("""
                CREATE TABLE registry_meta(key,value);
                INSERT INTO registry_meta VALUES('ci_selection_policy','explicit');
                CREATE TABLE ci_group_admissions(id);
                CREATE TABLE ci_main_intents(id);
            """)
        with sqlite3.connect(self.queue) as db:
            db.executescript("""
                CREATE TABLE distributed_shadow_jobs(state,phase);
                CREATE TABLE distributed_postgres_jobs(state,phase);
                INSERT INTO distributed_shadow_jobs VALUES('PENDING','admitted');
            """)

    def check(self):
        guard.preflight(self.queue, self.registry, self.profile, self.digest)

    def test_valid_read_only(self):
        before = self.queue.read_bytes(), self.registry.read_bytes()
        self.check()
        self.assertEqual(before, (self.queue.read_bytes(), self.registry.read_bytes()))

    def test_unavailable_registry_fails_closed(self):
        self.registry.unlink()
        with self.assertRaisesRegex(guard.Refusal, "LEDGER_UNAVAILABLE"):
            self.check()

    def test_corrupt_registry_fails_closed(self):
        self.registry.write_bytes(b"not sqlite")
        with self.assertRaisesRegex(guard.Refusal, "LEDGER_READ_UNAVAILABLE"):
            self.check()

    def test_crash_journal_preserved_and_refused(self):
        with sqlite3.connect(self.registry) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("CREATE TABLE crash_fixture(id INTEGER PRIMARY KEY, payload BLOB)")
            db.executemany("INSERT INTO crash_fixture(payload) VALUES(?)",
                           [(b"a"*4096,) for _ in range(40)])
        child = """import os, sqlite3, sys
db=sqlite3.connect(sys.argv[1])
db.execute('PRAGMA journal_mode=DELETE')
db.execute('PRAGMA cache_size=1')
db.execute('BEGIN IMMEDIATE')
for n in range(1,41):
    db.execute('UPDATE crash_fixture SET payload=? WHERE id=?',(b'b'*4096,n))
os._exit(0)
"""
        subprocess.run([sys.executable, "-B", "-c", child, str(self.registry)], check=True)
        journal = Path(str(self.registry)+"-journal")
        self.assertTrue(journal.is_file())
        before = self.registry.read_bytes(), journal.read_bytes()
        with self.assertRaisesRegex(guard.Refusal, "LEDGER_READ_UNAVAILABLE"):
            self.check()
        self.assertEqual(before, (self.registry.read_bytes(), journal.read_bytes()))

    def test_stale_reservation_or_intent_refused(self):
        for table in ("ci_group_admissions", "ci_main_intents"):
            with sqlite3.connect(self.registry) as db:
                db.execute(f"INSERT INTO {table} VALUES(1)")
            with self.assertRaisesRegex(guard.Refusal, "ADMISSION_RECONCILIATION_REQUIRED"):
                self.check()
            with sqlite3.connect(self.registry) as db:
                db.execute(f"DELETE FROM {table}")

    def test_ambiguous_dispatch_refused(self):
        with sqlite3.connect(self.queue) as db:
            db.execute("INSERT INTO distributed_postgres_jobs VALUES('RUNNING','dispatch')")
        with self.assertRaisesRegex(guard.Refusal, "DISPATCH_RECONCILIATION_REQUIRED"):
            self.check()

    def test_profile_drift_refused(self):
        self.profile.write_bytes(b'{"other":true}')
        with self.assertRaisesRegex(guard.Refusal, "PROFILE_DRIFT"):
            self.check()

    def test_missing_profile_identity_refused(self):
        self.digest = ""
        with self.assertRaisesRegex(guard.Refusal, "PROFILE_IDENTITY_REQUIRED"):
            self.check()

    def test_target_only_named_services_and_guards(self):
        wants = (SOURCE / "agt-operational.target.d/50-github-ci.conf").read_text()
        unit_names = next(x for x in wants.splitlines() if x.startswith("Wants=")).split("=",1)[1].split()
        self.assertEqual(set(unit_names), {"andy-github-webhook.service",
            "andy-github-distributed-shadow-ci.service", "andy-github-distributed-postgres.service"})
        for name in unit_names[1:]:
            guard_text = (SOURCE / (name+".d/50-boot-recovery-guard.conf")).read_text()
            self.assertIn("ExecCondition=", guard_text)
            self.assertNotIn("ExecStart=", guard_text)


if __name__ == "__main__":
    main()
