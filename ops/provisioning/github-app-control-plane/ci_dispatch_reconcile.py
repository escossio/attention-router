#!/usr/bin/env python3
"""Hold exact interrupted CI attempts without publishing or dispatching work."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import sqlite3

from ci_job_lifecycle import Lifecycle, TABLES, Uncertain


def fingerprint(record: dict) -> str:
    body = {key: value for key, value in record.items() if key != "evidence_sha256"}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode()).hexdigest()


def reconcile(database: Path, manifest: Path, *, apply: bool) -> list[tuple]:
    document = json.loads(manifest.read_text())
    if document.get("schema") != 1 or not isinstance(document.get("jobs"), list):
        raise ValueError("invalid manifest schema")
    if apply and document.get("mode") != "authorized-live":
        raise ValueError("manifest does not authorize live disposition")
    rows = document["jobs"]
    if not rows or len(rows) > 32:
        raise ValueError("invalid manifest size")
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid job record")
        key = (row.get("table"), row.get("job_id"))
        if (key[0] not in TABLES or type(key[1]) is not int or key[1] <= 0
                or key in seen):
            raise ValueError("invalid or duplicate job")
        seen.add(key)
        if row.get("evidence_sha256") != fingerprint(row):
            raise ValueError("evidence digest mismatch")
        if row.get("classification") not in {
            "TERMINAL_PROOF_INCOMPLETE", "NO_TERMINAL_EVIDENCE",
            "LEGACY_ATTEMPT_UNLINKED",
        }:
            raise ValueError("invalid disposition")
    if not database.is_file():
        raise ValueError("database missing")
    result = []
    if apply:
        # Reject a mismatched manifest before any schema or job mutation.
        reconcile(database, manifest, apply=False)
        # Hold every publisher lock before schema changes. A batch may still
        # stop after earlier dispositions; rerun the exact manifest to resume.
        with ExitStack() as locks:
            for table in sorted({row["table"] for row in rows}):
                if not locks.enter_context(Lifecycle(database, table, None).lock("daemon")):
                    raise Uncertain("DISPOSITION_PUBLISHER_ACTIVE")
            with sqlite3.connect(database, timeout=15) as db:
                for table in sorted({row["table"] for row in rows}):
                    Lifecycle(database, table, None).install(db)
                    db.commit()
            for row in rows:
                table, job_id = row["table"], row["job_id"]
                changed = Lifecycle(database, table, None)._hold_unreconciled_locked(
                    job_id, repository=row["repository"], pr_number=row["pr_number"],
                    sha=row["sha"], suite=row["suite"], check_run_id=row["check_run_id"],
                    reason=row["classification"], evidence_sha256=row["evidence_sha256"],
                )
                result.append((table, job_id, "HELD" if changed else "ALREADY_HELD"))
        return result
    for row in rows:
        table, job_id = row["table"], row["job_id"]
        expected = (row["repository"], row["pr_number"], row["sha"],
                    row["suite"], row["check_run_id"])
        with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
            db.row_factory = sqlite3.Row
            current = db.execute(f"SELECT * FROM {table} WHERE id=?", (job_id,)).fetchone()
        if current is None:
            raise Uncertain("DISPOSITION_JOB_MISSING")
        actual = (current["repository"], current["pr_number"], current["head_sha"],
                  current["suite"] if table == "distributed_shadow_jobs" else "postgres",
                  current["check_run_id"])
        if actual != expected or current["state"] not in {"RUNNING", "UNRECONCILED"}:
            raise Uncertain("DISPOSITION_PREFLIGHT_MISMATCH")
        if current["phase"] not in {None, "dispatch"} or current["publication"] is not None:
            raise Uncertain("DISPOSITION_UNSAFE_STATE")
        result.append((table, job_id, "READY"))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        for table, job_id, state in reconcile(args.database, args.manifest, apply=args.apply):
            print(f"{table}:{job_id}:{state}")
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, Uncertain) as error:
        parser.exit(2, f"CI_RECONCILIATION_BLOCKED={type(error).__name__}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
