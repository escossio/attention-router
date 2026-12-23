"""Real SQLite/flock resource-priority and publication-identity tests, no live CI."""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PUB = ROOT / 'ops/provisioning/github-app-control-plane'
sys.path.insert(0, str(PUB))
from ci_job_lifecycle import Lifecycle, Uncertain  # noqa: E402

SHA = 'a' * 40
REPO = 'escossio/attention-router'


class ResourcePriority(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = self.root / 'registry.db'
        self.queue = self.root / 'events.db'
        with sqlite3.connect(self.registry) as db:
            db.executescript('''CREATE TABLE registry_meta(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO registry_meta VALUES('ci_selection_policy','explicit');
                CREATE TABLE ci_main_intents(repository TEXT, suite TEXT, sha TEXT,
                owner_pid INTEGER, owner_start TEXT, owner_boot TEXT,
                PRIMARY KEY(repository,suite,sha));''')
        self.queue.touch()
        env = patch.dict(os.environ, {'ANDY_CI_HOST_REGISTRY_DB':str(self.registry)})
        env.start()
        self.addCleanup(env.stop)
        self.rows = []
        self.main = Lifecycle(self.queue, 'distributed_postgres_jobs', self.request)
        self.shadow = Lifecycle(self.queue, 'distributed_shadow_jobs', self.request)

    def request(self, path, token):
        return 200, {'total_count':len(self.rows), 'check_runs':self.rows}

    def test_unknown_creation_on_another_pr_prevents_a_second_post(self):
        for lifecycle, suite in ((self.main, "postgres"), (self.shadow, "python")):
            with self.subTest(suite=suite), sqlite3.connect(self.queue) as db:
                db.execute(f"CREATE TABLE {lifecycle.table} (id INTEGER, repository TEXT, head_sha TEXT, "
                           "suite TEXT, phase TEXT, state TEXT, check_run_id INTEGER, pr_number INTEGER)")
                db.execute(f"INSERT INTO {lifecycle.table} VALUES(1,?,?,?,'creating','PENDING',NULL,10)",
                           (REPO, SHA, suite))
                db.commit()
                job = dict(id=2, repository=REPO, head_sha=SHA, suite=suite, pr_number=11,
                           phase=None, check_run_id=None)
                with self.assertRaisesRegex(Uncertain, "CHECK_CREATE_UNRECONCILED"):
                    lifecycle.ensure_check(job, "distributed-" + suite, "test", self.fail)

    def test_explicit_main_intent_does_not_lock_other_publisher(self):
        with self.main.main_priority(REPO, SHA, 'postgres'):
            with self.shadow.candidate_admission() as allow:
                self.assertTrue(allow)
            with self.shadow.main_priority(REPO, SHA, 'python'):
                with sqlite3.connect(self.registry) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM ci_main_intents').fetchone()[0],2)
        with sqlite3.connect(self.registry) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM ci_main_intents').fetchone()[0],0)

    def test_legacy_priority_still_excludes_other_queue(self):
        with sqlite3.connect(self.registry) as db:
            db.execute("UPDATE registry_meta SET value='legacy'")
        with self.main.main_priority(), self.shadow.candidate_admission() as allow:
            self.assertFalse(allow)

    def test_exact_lock_is_cross_table_and_suite_specific(self):
        with self.main.exact_lock(REPO,SHA,'python') as first:
            self.assertTrue(first)
            with self.shadow.exact_lock(REPO,SHA,'python') as duplicate:
                self.assertFalse(duplicate)
            with self.shadow.exact_lock(REPO,SHA,'postgres') as distinct:
                self.assertTrue(distinct)
            with self.shadow.exact_lock(REPO,'b'*40,'python') as distinct_sha:
                self.assertTrue(distinct_sha)

    def test_manual_claim_survives_process_scope_and_refuses_second(self):
        self.shadow.manual_claim(REPO,SHA,'python')
        self.assertTrue(self.shadow.manual_claimed(REPO,SHA,'python'))
        with self.assertRaises(Uncertain):
            self.shadow.manual_claim(REPO,SHA,'python')
        self.main.manual_claim(REPO,SHA,'postgres')
        self.shadow.manual_claim(REPO,'b'*40,'python')

    def test_existing_foreign_official_check_never_creates_another(self):
        self.rows.append(dict(id=7, name='distributed-python', head_sha=SHA,
                              app={'id':4982054}, external_id=None, status='completed'))
        job = dict(repository=REPO,pr_number=11,head_sha=SHA,suite='python')
        with self.assertRaisesRegex(Uncertain,'CHECK_ALREADY_EXISTS_FOR_SHA_SUITE'):
            self.shadow.find_check(job,'distributed-python','synthetic-token')


if __name__ == '__main__':
    unittest.main()
