"""Inactive boot guard for the existing explicit CI installation.

Read original ledgers using normal SQLite read-only semantics; never ignore a
hot journal, restore a database, acquire a worker lock, or release a claim.
"""
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import time


class Refusal(RuntimeError):
    pass


def require(ok, diagnostic):
    if not ok:
        raise Refusal(diagnostic)


def inspect_db(path, inspect):
    deadline = time.monotonic() + 3
    require(path.is_file(), "LEDGER_UNAVAILABLE")
    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro",
                             uri=True, timeout=1) as db:
            db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            db.execute("PRAGMA query_only=ON")
            require(db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",),
                    "LEDGER_INTEGRITY_UNVERIFIED")
            inspect(db)
            require(time.monotonic() < deadline, "LEDGER_READ_DEADLINE")
    except (OSError, sqlite3.Error):
        raise Refusal("LEDGER_READ_UNAVAILABLE") from None


def preflight(queue, registry, profile, expected_digest):
    require(bool(re.fullmatch(r"[0-9a-f]{64}", expected_digest or "")),
            "PROFILE_IDENTITY_REQUIRED")
    require(profile.is_absolute() and profile.is_file(), "PROFILE_UNAVAILABLE")
    try:
        with profile.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        require(len(raw) <= 1024 * 1024, "PROFILE_SIZE")
        require(hashlib.sha256(raw).hexdigest() == expected_digest, "PROFILE_DRIFT")
    except OSError:
        raise Refusal("PROFILE_UNAVAILABLE") from None

    def inspect_registry(db):
        require(db.execute(
            "SELECT value FROM registry_meta WHERE key='ci_selection_policy'"
        ).fetchone() == ("explicit",), "EXPLICIT_POLICY_REQUIRED")
        for table in ("ci_group_admissions", "ci_main_intents"):
            require(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is None,
                    "ADMISSION_RECONCILIATION_REQUIRED")

    def inspect_queue(db):
        for table in ("distributed_shadow_jobs", "distributed_postgres_jobs"):
            require(db.execute(
                f"SELECT 1 FROM {table} WHERE state='RUNNING' AND phase='dispatch' LIMIT 1"
            ).fetchone() is None, "DISPATCH_RECONCILIATION_REQUIRED")

    inspect_db(registry, inspect_registry)
    inspect_db(queue, inspect_queue)


def main():
    try:
        preflight(
            Path("/var/lib/andy-github-app/events.sqlite3"),
            Path(os.getenv("ANDY_CI_HOST_REGISTRY_DB", "/var/lib/andy-ci/host-registry.sqlite3")),
            Path(os.getenv("ANDY_CI_SUITE_CONFIG", "")),
            os.getenv("ANDY_CI_VERIFIED_PROFILE_SHA256"),
        )
    except (Refusal, OSError) as error:
        print("CI_BOOT_PREFLIGHT=REFUSED", str(error) if isinstance(error, Refusal) else "IO_UNAVAILABLE")
        return 1
    print("CI_BOOT_PREFLIGHT=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
