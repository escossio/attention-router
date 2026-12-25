"""Offline recovery helper tests; no GitHub or worker calls."""

import json
from pathlib import Path
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/provisioning/github-app-control-plane"))
from ci_dispatch_reconcile import fingerprint, reconcile  # noqa: E402
from ci_job_lifecycle import Lifecycle  # noqa: E402


@pytest.fixture
def interrupted(tmp_path):
    database = tmp_path / "events.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE distributed_shadow_jobs (
            id INTEGER PRIMARY KEY, repository TEXT, pr_number INTEGER,
            head_sha TEXT, suite TEXT, state TEXT, check_run_id INTEGER,
            created_at TEXT, updated_at TEXT, detail TEXT, phase TEXT,
            lease_until INTEGER, publication TEXT
        )""")
        db.execute("""INSERT INTO distributed_shadow_jobs VALUES
            (7,'escossio/attention-router',19,?,'docker','RUNNING',123,
             '2026-12-24T22:00:00+00:00','2026-12-24T22:01:00+00:00',NULL,
             'dispatch',10,NULL)""", ("a" * 40,))
    record = {
        "table": "distributed_shadow_jobs", "job_id": 7,
        "repository": "escossio/attention-router", "pr_number": 19,
        "sha": "a" * 40, "suite": "docker", "check_run_id": 123,
        "classification": "TERMINAL_PROOF_INCOMPLETE", "worker": "ci01",
        "app_id": 4982054, "receipt_sha256": "c" * 64,
    }
    record["evidence_sha256"] = fingerprint(record)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema": 1, "mode": "authorized-live", "jobs": [record]}))
    return database, manifest, record


def test_manifest_dry_run_and_repeated_apply(interrupted):
    database, manifest, _ = interrupted
    assert reconcile(database, manifest, apply=False) == [
        ("distributed_shadow_jobs", 7, "READY")]
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='ci_dispatch_dispositions'").fetchone() is None
    assert reconcile(database, manifest, apply=True) == [
        ("distributed_shadow_jobs", 7, "HELD")]
    assert reconcile(database, manifest, apply=True) == [
        ("distributed_shadow_jobs", 7, "ALREADY_HELD")]
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state,phase,check_run_id,publication FROM distributed_shadow_jobs").fetchone() == (
            "UNRECONCILED", "dispatch", 123, None)
        assert db.execute("SELECT count(*) FROM ci_dispatch_dispositions").fetchone()[0] == 1


def test_bad_second_job_blocks_before_any_write(interrupted):
    database, manifest, record = interrupted
    bad = {**record, "job_id": 8}
    bad["evidence_sha256"] = fingerprint(bad)
    manifest.write_text(json.dumps({"schema": 1, "mode": "authorized-live", "jobs": [record, bad]}))
    with pytest.raises(RuntimeError, match="DISPOSITION_JOB_MISSING"):
        reconcile(database, manifest, apply=True)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state FROM distributed_shadow_jobs").fetchone()[0] == "RUNNING"
        assert db.execute("SELECT name FROM sqlite_master WHERE name='ci_dispatch_dispositions'").fetchone() is None


def test_isolated_manifest_cannot_apply(interrupted):
    database, manifest, record = interrupted
    manifest.write_text(json.dumps({"schema": 1, "mode": "isolated-copy-only", "jobs": [record]}))
    assert reconcile(database, manifest, apply=False)[0][2] == "READY"
    with pytest.raises(ValueError, match="does not authorize"):
        reconcile(database, manifest, apply=True)


def test_busy_publisher_blocks_schema_before_any_write(interrupted):
    database, manifest, _ = interrupted
    owner = Lifecycle(database, "distributed_shadow_jobs", None)
    with owner.lock("daemon") as acquired:
        assert acquired
        with pytest.raises(RuntimeError, match="DISPOSITION_PUBLISHER_ACTIVE"):
            reconcile(database, manifest, apply=True)
    with sqlite3.connect(database) as db:
        assert db.execute(
            "SELECT name FROM sqlite_master WHERE name='ci_dispatch_dispositions'"
        ).fetchone() is None


def test_partial_batch_is_explicit_and_idempotently_resumable(interrupted, monkeypatch):
    database, manifest, record = interrupted
    second = {**record, "job_id": 8}
    second["evidence_sha256"] = fingerprint(second)
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO distributed_shadow_jobs SELECT 8,repository,pr_number,"
                   "head_sha,suite,state,check_run_id,created_at,updated_at,detail,"
                   "phase,lease_until,publication FROM distributed_shadow_jobs WHERE id=7")
    manifest.write_text(json.dumps({"schema": 1, "mode": "authorized-live",
                                    "jobs": [record, second]}))
    original = Lifecycle._hold_unreconciled_locked

    def interrupt_second(self, job_id, **kwargs):
        if job_id == 8:
            raise RuntimeError("SIMULATED_INTERRUPTION")
        return original(self, job_id, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Lifecycle, "_hold_unreconciled_locked", interrupt_second)
        with pytest.raises(RuntimeError, match="SIMULATED_INTERRUPTION"):
            reconcile(database, manifest, apply=True)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT job_id FROM ci_dispatch_dispositions").fetchall() == [(7,)]
    assert reconcile(database, manifest, apply=True) == [
        ("distributed_shadow_jobs", 7, "ALREADY_HELD"),
        ("distributed_shadow_jobs", 8, "HELD"),
    ]
