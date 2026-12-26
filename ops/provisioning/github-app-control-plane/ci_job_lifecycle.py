"""Durable admission and publication for the existing distributed CI queues."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import json
import hashlib
from pathlib import Path
import os
import sqlite3
import subprocess
import time

from merged_main_evidence import APP_ID

CAPACITY_DEADLINE_SECONDS = 3600
MAX_ADMISSION_AGE_SECONDS = 24 * 3600
MAX_OUTAGE_CREDIT_SECONDS = 12 * 3600
HEARTBEAT_GRACE_SECONDS = 5
CLOCK_SKEW_SECONDS = 30
PUBLICATION_DEADLINE_SECONDS = 300
PRIORITY_AGING_SECONDS = 900
# Longer than the existing subprocess timeout. A vanished publisher cannot
# prove that an SSH dispatch ended, even after the local timeout.
EXECUTION_LEASE_SECONDS = 2100
TABLES = {"distributed_shadow_jobs", "distributed_postgres_jobs"}


def stamp():
    return datetime.now(timezone.utc).isoformat()


class Uncertain(RuntimeError):
    pass


class AdmissionClockUncertain(Uncertain):
    pass


def synchronized_clock():
    """Only a synchronized system clock can bridge different kernel boots."""
    try:
        result = subprocess.run(
            ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
            capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and result.stdout.strip() == "yes"


class Lifecycle:
    def __init__(self, path, table, request, *, clock=None, priority_prs=None,
                 boottime=None, boot_id=None, clock_trusted=None):
        if table not in TABLES:
            raise ValueError("unknown CI queue")
        self.path, self.table, self.request = path, table, request
        self.clock = clock or time.time
        self.boottime = boottime or (lambda: time.clock_gettime(time.CLOCK_BOOTTIME))
        self.boot_id = boot_id or (lambda: Path("/proc/sys/kernel/random/boot_id").read_text().strip())
        self.clock_trusted = clock_trusted or synchronized_clock
        raw = os.getenv("ANDY_CI_PRIORITY_PRS", "")
        configured = tuple(int(number) for number in raw.split(",")) if raw else ()
        self.priority_prs = configured if priority_prs is None else tuple(priority_prs)
        if len(self.priority_prs) > 16 or any(number <= 0 for number in self.priority_prs):
            raise ValueError("invalid configured CI priority PRs")

    def install(self, db):
        db.execute("BEGIN IMMEDIATE")
        current = {row[1] for row in db.execute(f"PRAGMA table_info({self.table})")}
        columns = {
            "not_before": "INTEGER NOT NULL DEFAULT 0",
            "retry_count": "INTEGER NOT NULL DEFAULT 0",
            "phase": "TEXT",
            "lease_until": "INTEGER",
            "publication": "TEXT",
        }
        for name, kind in columns.items():
            if name not in current:
                db.execute(f"ALTER TABLE {self.table} ADD COLUMN {name} {kind}")
        db.execute("""CREATE TABLE IF NOT EXISTS ci_dispatch_dispositions (
            queue_table TEXT NOT NULL,
            job_id INTEGER NOT NULL,
            repository TEXT NOT NULL,
            pr_number INTEGER NOT NULL,
            head_sha TEXT NOT NULL,
            suite TEXT NOT NULL,
            check_run_id INTEGER,
            reason TEXT NOT NULL,
            evidence_sha256 TEXT NOT NULL,
            prior_state TEXT NOT NULL,
            prior_phase TEXT,
            prior_lease_until INTEGER,
            prior_updated_at TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            PRIMARY KEY(queue_table, job_id)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS ci_controller_heartbeat (
            queue_table TEXT PRIMARY KEY,
            wall_time REAL NOT NULL,
            boot_time REAL NOT NULL,
            boot_id TEXT NOT NULL,
            synchronized INTEGER NOT NULL,
            recorded_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS ci_controller_outages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            queue_table TEXT NOT NULL,
            start_time REAL NOT NULL,
            end_time REAL NOT NULL,
            credit_seconds REAL NOT NULL,
            basis TEXT NOT NULL,
            prior_boot_id TEXT NOT NULL,
            resumed_boot_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            UNIQUE(queue_table, start_time, end_time)
        )""")

    def controller_heartbeat(self, *, resume=False):
        """Persist availability under the daemon lock; credit only proven gaps.

        The first observation establishes a baseline and never invents prior uptime.
        A restart and its outage row commit atomically, so repeating a restart
        cannot count the same interval twice. Worker leases are unaffected.
        """
        wall, uptime, boot = self.clock(), self.boottime(), self.boot_id()
        if not boot or wall <= 0 or uptime < 0:
            raise AdmissionClockUncertain("CONTROLLER_CLOCK_INVALID")
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT * FROM ci_controller_heartbeat WHERE queue_table=?", (self.table,)
            ).fetchone()
            if (prior and not resume and 0 <= wall - prior["wall_time"]
                    < HEARTBEAT_GRACE_SECONDS):
                return
            synchronized = bool(self.clock_trusted())
            if prior:
                elapsed = wall - prior["wall_time"]
                if elapsed > HEARTBEAT_GRACE_SECONDS or elapsed < 0:
                    same_boot = boot == prior["boot_id"]
                    monotonic_elapsed = uptime - prior["boot_time"] if same_boot else None
                    trusted = (elapsed > 0 and (
                        (same_boot and monotonic_elapsed >= 0
                         and abs(elapsed - monotonic_elapsed) <= CLOCK_SKEW_SECONDS)
                        or (not same_boot and prior["synchronized"] and synchronized)
                    ))
                    gap = max(0, elapsed - HEARTBEAT_GRACE_SECONDS)
                    # Only startup under the newly acquired daemon lock proves
                    # interruption. A slow live loop is still availability.
                    if resume or not trusted:
                        basis = ("SAME_BOOT" if same_boot else "SYNCED_NEW_BOOT") if trusted else "CLOCK_UNVERIFIED"
                        if gap > MAX_OUTAGE_CREDIT_SECONDS:
                            basis = "OUTAGE_EXCEEDS_BOUND"
                        credit = gap if resume and trusted and gap <= MAX_OUTAGE_CREDIT_SECONDS else 0
                        if not resume:
                            basis = "CLOCK_UNVERIFIED"
                        start = min(prior["wall_time"] + HEARTBEAT_GRACE_SECONDS, wall)
                        end = max(prior["wall_time"] + HEARTBEAT_GRACE_SECONDS, wall)
                        db.execute("""INSERT OR IGNORE INTO ci_controller_outages
                            (queue_table,start_time,end_time,credit_seconds,basis,
                             prior_boot_id,resumed_boot_id,recorded_at)
                            VALUES (?,?,?,?,?,?,?,?)""",
                            (self.table, start, end, credit, basis,
                             prior["boot_id"], boot, stamp()))
            db.execute("""INSERT INTO ci_controller_heartbeat VALUES (?,?,?,?,?,?)
                ON CONFLICT(queue_table) DO UPDATE SET wall_time=excluded.wall_time,
                boot_time=excluded.boot_time,boot_id=excluded.boot_id,
                synchronized=excluded.synchronized,recorded_at=excluded.recorded_at""",
                (self.table, wall, uptime, boot, int(synchronized), stamp()))

    def hold_unreconciled(self, job_id, *, repository, pr_number, sha, suite,
                          check_run_id, reason, evidence_sha256):
        """Record an exact, evidence-bound operator hold without publishing.

        This is a disposition of uncertainty, never a terminal test result or
        authority to release a physical worker reservation.
        """
        with self.lock("daemon") as acquired:
            if not acquired:
                raise Uncertain("DISPOSITION_PUBLISHER_ACTIVE")
            return self._hold_unreconciled_locked(
                job_id, repository=repository, pr_number=pr_number, sha=sha,
                suite=suite, check_run_id=check_run_id, reason=reason,
                evidence_sha256=evidence_sha256,
            )

    def _hold_unreconciled_locked(self, job_id, *, repository, pr_number, sha,
                                  suite, check_run_id, reason, evidence_sha256):
        if (reason not in {"TERMINAL_PROOF_INCOMPLETE", "NO_TERMINAL_EVIDENCE",
                           "LEGACY_ATTEMPT_UNLINKED"}
                or len(evidence_sha256) != 64
                or any(c not in "0123456789abcdef" for c in evidence_sha256)):
            raise ValueError("invalid disposition evidence")
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(f"SELECT * FROM {self.table} WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise Uncertain("DISPOSITION_JOB_MISSING")
            identity = (row["repository"], row["pr_number"], row["head_sha"],
                        row["suite"] if self.table == "distributed_shadow_jobs" else "postgres",
                        row["check_run_id"])
            if identity != (repository, pr_number, sha, suite, check_run_id):
                raise Uncertain("DISPOSITION_IDENTITY_MISMATCH")
            recorded = db.execute(
                "SELECT reason,evidence_sha256 FROM ci_dispatch_dispositions "
                "WHERE queue_table=? AND job_id=?", (self.table, job_id)
            ).fetchone()
            if recorded:
                if (recorded["reason"], recorded["evidence_sha256"]) != (reason, evidence_sha256):
                    raise Uncertain("DISPOSITION_EVIDENCE_CONFLICT")
                if row["state"] != "UNRECONCILED":
                    raise Uncertain("DISPOSITION_STATE_DRIFT")
                return False
            if (row["state"] not in {"RUNNING", "UNRECONCILED"}
                    or row["phase"] not in {None, "dispatch"}
                    or row["publication"] is not None):
                raise Uncertain("DISPOSITION_UNSAFE_STATE")
            db.execute("""INSERT INTO ci_dispatch_dispositions VALUES
                (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                self.table, job_id, repository, pr_number, sha, suite,
                check_run_id, reason, evidence_sha256, row["state"], row["phase"],
                row["lease_until"], row["updated_at"], stamp(),
            ))
            db.execute(f"UPDATE {self.table} SET state='UNRECONCILED', "
                       "detail=?,lease_until=NULL,updated_at=? WHERE id=?",
                       (reason, stamp(), job_id))
            return True

    @contextmanager
    def lock(self, kind, *, shared=False, table=None):
        # Lock files, like the worker lock, are stable inodes. Never unlink.
        path = self.path.with_name(f"{self.path.name}.{table or self.table}.{kind}.lock")
        with path.open("a") as stream:
            try:
                kind = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
                fcntl.flock(stream, kind | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                yield True

    @contextmanager
    def main_priority(self, repository=None, sha=None, suite=None):
        if self.explicit_policy():
            if not all((repository, sha, suite)):
                raise Uncertain("MAIN_PRIORITY_IDENTITY_REQUIRED")
            with self.main_intent(repository, sha, suite):
                yield
            return
        # Serialize announcements and give in-flight jobs the worker ownership
        # they already have. New candidate dispatch checks this lock.
        with self.lock("main") as acquired:
            if not acquired:
                raise RuntimeError("MAIN_CERTIFICATION_ALREADY_ACTIVE")
            yield

    def registry_path(self):
        return Path(os.environ.get("ANDY_CI_HOST_REGISTRY_DB", "/var/lib/andy-ci/host-registry.sqlite3"))

    def explicit_policy(self):
        path = self.registry_path()
        if not path.is_file():
            if os.getenv("ANDY_CI_SUITE_CONFIG") or "ANDY_CI_HOST_REGISTRY_DB" in os.environ:
                raise Uncertain("CI_CONFIG_REGISTRY_UNAVAILABLE")
            return False  # genuinely unconfigured legacy installation
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1) as db:
            row = db.execute("SELECT value FROM registry_meta WHERE key='ci_selection_policy'").fetchone()
            mode = row[0] if row else "legacy"
            if mode not in {"legacy", "explicit"}:
                raise Uncertain("CI_INVALID_SELECTION_POLICY")
            return mode == "explicit"

    def prospective_guard(self, repository, sha, suite, *, claim=False):
        """An enrolled target cannot take an alternate claim/dispatch path.

        Only the in-process journal holding the exact lock can advance it.
        Persisted fences after process loss never authorize redispatch.
        """
        if not self.path.is_file():
            return
        with sqlite3.connect(self.path, timeout=1) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ci_preexecution_occurrences'").fetchone():
                return
            row = db.execute(
                "SELECT occurrence,state FROM ci_preexecution_occurrences "
                "WHERE repository=? AND sha=? AND suite=?", (repository,sha,suite)
            ).fetchone()
        if row is None:
            return
        active = getattr(self, "_receipt_occurrence", None)
        expected = "BEGUN" if claim else "DISPATCH_FENCED"
        if row != (active, expected):
            raise Uncertain("PROSPECTIVE_OCCURRENCE_GUARD")

    @contextmanager
    def main_intent(self, repository, sha, suite):
        self.prospective_guard(repository, sha, suite)
        project = repository.split("/", 1)[1]
        key = (project, suite, sha)
        pid = os.getpid()
        start = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        db_path = self.registry_path()
        with sqlite3.connect(db_path, timeout=15) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT value FROM registry_meta WHERE key='ci_selection_policy'").fetchone() != ("explicit",):
                raise Uncertain("CI_EXPLICIT_POLICY_NOT_ACTIVE")
            db.execute("INSERT INTO ci_main_intents VALUES(?,?,?,?,?,?)", (*key, pid, start, boot))
        try:
            yield
        finally:
            with sqlite3.connect(db_path, timeout=15) as db:
                db.execute("DELETE FROM ci_main_intents WHERE repository=? AND suite=? AND sha=? AND owner_pid=? AND owner_start=? AND owner_boot=?",
                           (*key, pid, start, boot))

    @contextmanager
    def exact_lock(self, repository, sha, suite):
        key = hashlib.sha256(f"{repository}\0{sha}\0{suite}".encode()).hexdigest()
        # Shared by both publisher tables and all PR numbers. Never unlink.
        with self.lock("exact-" + key, table="ci") as acquired:
            yield acquired

    def manual_claim(self, repository, sha, suite):
        self.prospective_guard(repository, sha, suite, claim=True)
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'", (self.table,)).fetchone():
                suite_clause = " AND suite=?" if self.table == "distributed_shadow_jobs" else ""
                params = (repository, sha, suite) if suite_clause else (repository, sha)
                if db.execute(f"SELECT 1 FROM {self.table} WHERE repository=? AND head_sha=?{suite_clause} "
                              "AND (check_run_id IS NOT NULL OR phase IS NOT NULL OR state IN ('RUNNING','FINALIZING','UNRECONCILED'))", params).fetchone():
                    raise Uncertain("QUEUED_CERTIFICATION_ALREADY_CLAIMED")
            db.execute("CREATE TABLE IF NOT EXISTS ci_manual_claims (repository TEXT NOT NULL, sha TEXT NOT NULL, suite TEXT NOT NULL, PRIMARY KEY(repository,sha,suite))")
            try:
                db.execute("INSERT INTO ci_manual_claims VALUES(?,?,?)", (repository, sha, suite))
            except sqlite3.IntegrityError:
                raise Uncertain("MANUAL_CERTIFICATION_ALREADY_CLAIMED") from None

    def manual_claimed(self, repository, sha, suite):
        with sqlite3.connect(self.path) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ci_manual_claims' AND type='table'").fetchone():
                return False
            return db.execute("SELECT 1 FROM ci_manual_claims WHERE repository=? AND sha=? AND suite=?", (repository, sha, suite)).fetchone() is not None

    @contextmanager
    def candidate_admission(self):
        if self.explicit_policy():
            # Explicit scheduler/registry admits per resource, not publisher.
            yield True
            return
        # Worker capabilities overlap. Either main publisher may need a host
        # that would otherwise be admitted by the other queue.
        with ExitStack() as locks:
            for table in sorted(TABLES):
                if not locks.enter_context(self.lock("main", shared=True, table=table)):
                    yield False
                    return
            yield True

    def claim(self, limit, *, preflight=None):
        with sqlite3.connect(self.path, timeout=1) as db:
            db.row_factory = sqlite3.Row
            suite_order = (
                "CASE WHEN suite='python' THEN 0 ELSE 1 END,"
                if self.table == "distributed_shadow_jobs"
                else ""
            )
            priority = "0"
            if self.priority_prs:
                placeholders = ",".join("?" for _ in self.priority_prs)
                priority = f"job.repository='escossio/attention-router' AND job.pr_number IN ({placeholders})"
            old = datetime.fromtimestamp(
                self.clock() - PRIORITY_AGING_SECONDS, timezone.utc
            ).isoformat()
            # Legacy mode retains the per-PR exclusion. Explicit mode
            # admits independent suites of the same SHA, with exact identity
            # exclusion plus registry-owned physical resource admission.
            try:
                explicit = self.explicit_policy()
            except (Uncertain, OSError, sqlite3.Error):
                # Policy unavailable: only established publication identity
                # can be reconciled; no new admission or check creation.
                explicit = None
            exclusive_suite = explicit is not False and self.table == "distributed_shadow_jobs"
            publication_only = ("AND job.state='FINALIZING' AND job.publication IS NOT NULL "
                                "AND job.phase='publication' AND job.check_run_id IS NOT NULL"
                                if explicit is None else "")
            active_scope = (
                "AND active.head_sha=job.head_sha AND active.suite=job.suite"
                if exclusive_suite else "AND active.pr_number=job.pr_number"
            )
            sql = f"""SELECT * FROM {self.table} AS job
                WHERE job.state IN ('PENDING','FINALIZING') AND job.not_before<=?
                {publication_only}
                AND NOT EXISTS (SELECT 1 FROM {self.table} AS active
                    WHERE active.repository=job.repository {active_scope}
                    AND active.state='RUNNING' AND active.phase IS NOT NULL)
                ORDER BY CASE WHEN job.state='FINALIZING' THEN 0 WHEN job.created_at<=? THEN 1
                    WHEN {priority} THEN 2 ELSE 3 END,
                    job.not_before, job.created_at, {suite_order} job.id LIMIT 64"""
            parameters = (int(self.clock()), old, *self.priority_prs)
            # Snapshot bounded candidates without holding the write lock.
            # No external/config callback under BEGIN IMMEDIATE.
            verdicts = {}
            deadline = time.monotonic() + 2
            if preflight is not None:
                for row in db.execute(sql, parameters).fetchall():
                    if time.monotonic() >= deadline:
                        break
                    if not row["publication"] and row["check_run_id"] is None and row["phase"] is None:
                        suite = row["suite"] if self.table == "distributed_shadow_jobs" else "postgres"
                        key = (row["id"], row["repository"], row["head_sha"], suite)
                        try:
                            preflight(row["repository"], row["head_sha"], suite)
                            verdicts[key] = None
                        except Uncertain as error:
                            verdicts[key] = str(error)
            db.execute("BEGIN IMMEDIATE")
            picked = []
            prs = set()
            identities = set()
            additional = []
            for row in db.execute(sql, parameters):
                if (preflight is not None and not row["publication"]
                        and row["check_run_id"] is None and row["phase"] is None):
                    suite = row["suite"] if self.table == "distributed_shadow_jobs" else "postgres"
                    key = (row["id"], row["repository"], row["head_sha"], suite)
                    if key not in verdicts:
                        continue
                    error = verdicts[key]
                    if error is not None:
                        pending = dict(row)
                        self.update(db, pending, "UNRECONCILED" if self.expired(pending) else "PENDING",
                                    detail=error, lease_until=None,
                                    not_before=int(self.clock()) + 30)
                        continue
                pr = (row["repository"], row["pr_number"])
                identity = (row["repository"], row["head_sha"], row["suite"]) if exclusive_suite else pr
                if identity in identities:
                    continue
                identities.add(identity)
                if pr in prs:
                    if exclusive_suite:
                        additional.append(dict(row))
                    continue
                prs.add(pr)
                picked.append(dict(row))
                if len(picked) == limit:
                    break
            if exclusive_suite and len(picked) < limit:
                picked.extend(additional[:limit-len(picked)])
            for row in picked:
                self.update(
                    db,
                    row,
                    "RUNNING",
                    phase=row["phase"] or "claimed",
                    lease_until=int(self.clock()) + EXECUTION_LEASE_SECONDS,
                )
            return picked

    def update(self, db, job, state, **fields):
        fields.update(state=state, updated_at=stamp())
        assignments = ",".join(f"{field}=?" for field in fields)
        db.execute(
            f"UPDATE {self.table} SET {assignments} WHERE id=?", (*fields.values(), job["id"])
        )
        job.update(fields)

    def save(self, job, state, **fields):
        with sqlite3.connect(self.path) as db:
            self.update(db, job, state, **fields)

    def expired(self, job):
        created = datetime.fromisoformat(job["created_at"]).timestamp()
        now = self.clock()
        age = now - created
        if age < -CLOCK_SKEW_SECONDS:
            raise AdmissionClockUncertain("ADMISSION_CLOCK_MOVED_BACKWARD")
        if age >= MAX_ADMISSION_AGE_SECONDS:
            return True  # Absolute safety bound, including every outage.
        credit = 0.0
        with sqlite3.connect(self.path) as db:
            for start, end, allowed, basis in db.execute(
                "SELECT start_time,end_time,credit_seconds,basis "
                "FROM ci_controller_outages WHERE queue_table=? AND end_time>? "
                "AND start_time<? ORDER BY start_time", (self.table, created, now)
            ):
                overlap = max(0, min(end, now) - max(start, created))
                if not overlap:
                    continue
                if basis in {"CLOCK_UNVERIFIED", "OUTAGE_EXCEEDS_BOUND"}:
                    raise AdmissionClockUncertain("ADMISSION_OUTAGE_UNVERIFIED")
                credit += min(overlap, allowed)
        return age - min(credit, MAX_OUTAGE_CREDIT_SECONDS) >= CAPACITY_DEADLINE_SECONDS

    def defer(self, job, detail, *, finalizing=False):
        count = job["retry_count"] + 1
        delay = min(60, 5 * 2 ** min(4, count - 1))
        self.save(
            job,
            "FINALIZING" if finalizing else "PENDING",
            not_before=int(self.clock()) + delay,
            retry_count=count,
            lease_until=None,
            detail=detail[:2000],
        )

    def recover(self, *, restart=False, active=()):
        """Release safe work after a singleton restart; quarantine ambiguous dispatches."""
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                f"SELECT * FROM {self.table} WHERE state='RUNNING' AND phase IS NOT NULL"
            ).fetchall()
            for row in rows:
                if row["id"] in active:
                    continue
                job = dict(row)
                phase = row["phase"]
                expired = row["lease_until"] is not None and row["lease_until"] <= int(self.clock())
                if (restart or expired) and phase != "dispatch":
                    state = "FINALIZING" if row["publication"] else "PENDING"
                    self.update(db, job, state, not_before=0, lease_until=None)
                elif phase == "dispatch" and expired:
                    # The lease only describes controller ownership. A remote
                    # runner may have completed after the controller vanished.
                    # Keep the check untouched until an exact receipt is
                    # reconciled with this job and dispatch attempt.
                    self.update(
                        db,
                        job,
                        "UNRECONCILED",
                        detail="DISPATCH_LEASE_EXPIRED_UNVERIFIED",
                        lease_until=None,
                    )

    def external_id(self, job):
        suite = job.get("suite", "postgres")
        return f"andy-ci:{job['pr_number']}:{job['head_sha']}:{suite}"

    def check_identity(self, job, name, remote):
        if not isinstance(remote, dict) or (
            remote.get("head_sha"),
            remote.get("name"),
            remote.get("external_id"),
            (remote.get("app") or {}).get("id"),
        ) != (job["head_sha"], name, self.external_id(job), APP_ID):
            raise Uncertain("CHECK_IDENTITY_MISMATCH")
        return remote

    def read_check(self, job, name, token):
        path = f"/repos/{job['repository']}/check-runs/{job['check_run_id']}"
        code, remote = self.request(path, token)
        if code != 200:
            raise Uncertain("CHECK_READ_UNAVAILABLE")
        remote = self.check_identity(job, name, remote)
        if remote.get("id") != job["check_run_id"]:
            raise Uncertain("CHECK_ID_MISMATCH")
        return remote

    def find_check(self, job, name, token):
        matches = []
        count = 0
        explicit = self.explicit_policy()
        for page in range(1, 101):
            path = (
                f"/repos/{job['repository']}/commits/{job['head_sha']}/check-runs"
                f'?filter=all&per_page=100&page={page}'
            )
            code, body = self.request(path, token)
            if (
                code != 200
                or not isinstance(body, dict)
                or not isinstance(body.get("check_runs"), list)
            ):
                raise Uncertain("CHECK_LIST_UNAVAILABLE")
            if not isinstance(body.get("total_count"), int):
                raise Uncertain("CHECK_LIST_PARTIAL")
            rows = body["check_runs"]
            count += len(rows)
            for remote in rows:
                if (explicit and remote.get("name") == name
                    and remote.get("head_sha") == job["head_sha"]
                    and (remote.get("app") or {}).get("id") == APP_ID
                    and remote.get("external_id") != self.external_id(job)):
                    raise Uncertain("CHECK_ALREADY_EXISTS_FOR_SHA_SUITE")
                if (
                    remote.get("external_id") == self.external_id(job)
                    and (remote.get("app") or {}).get("id") == APP_ID
                ):
                    matches.append(self.check_identity(job, name, remote))
            if count >= body["total_count"]:
                break
            if len(rows) < 100:
                raise Uncertain("CHECK_LIST_PARTIAL")
        else:
            raise Uncertain("CHECK_LIST_EXHAUSTED")
        if len(matches) > 1:
            raise Uncertain("CHECK_DUPLICATE")
        return matches[0] if matches else None

    def ensure_check(self, job, name, token, create):
        if job["check_run_id"] is not None:
            remote = self.read_check(job, name, token)
            if self.explicit_policy():
                exact = self.find_check(job, name, token)
                if exact is None or exact.get("id") != job["check_run_id"]:
                    raise Uncertain("CHECK_LIST_IDENTITY_MISMATCH")
            return remote
        remote = self.find_check(job, name, token)
        if remote is None:
            # A lost creation response is not a license for another POST.
            if job["phase"] == "creating":
                raise Uncertain("CHECK_CREATE_UNRECONCILED")
            if self.explicit_policy():
                # The lock prevents simultaneous POSTs. An earlier POST for a
                # different PR may still be invisible after losing its ACK.
                shadow = self.table == "distributed_shadow_jobs"
                clause = " AND suite=?" if shadow else ""
                params = (job["id"], job["repository"], job["head_sha"])
                if shadow:
                    params += (job["suite"],)
                with sqlite3.connect(self.path) as db:
                    if db.execute(
                        f"SELECT 1 FROM {self.table} WHERE id<>? AND repository=? AND head_sha=?{clause} "
                        "AND (phase='creating' OR check_run_id IS NOT NULL OR state='UNRECONCILED')",
                        params,
                    ).fetchone():
                        raise Uncertain("CHECK_CREATE_UNRECONCILED")
            self.save(job, "RUNNING", phase="creating")
            try:
                check_id = create(self.external_id(job))
            except (OSError, RuntimeError, ValueError):
                remote = self.find_check(job, name, token)
                if remote is None:
                    raise Uncertain("CHECK_CREATE_UNRECONCILED") from None
            else:
                self.save(job, "RUNNING", phase="admitted", check_run_id=check_id)
                return {"status": "in_progress", "id": check_id}
        self.save(job, "RUNNING", phase="admitted", check_run_id=int(remote["id"]))
        return remote

    def begin_dispatch(self, job):
        self.prospective_guard(job["repository"], job["head_sha"], job.get("suite", "postgres"))
        self.save(
            job,
            "RUNNING",
            phase="dispatch",
            lease_until=int(self.clock()) + EXECUTION_LEASE_SECONDS,
        )

    def retain_capacity(self, job, detail):
        job["phase"] = "admitted"
        self.save(job, "RUNNING", phase="admitted")
        self.defer(job, detail)

    def stage_result(self, job, state, conclusion, title, detail):
        result = {
            "state": state,
            "conclusion": conclusion,
            "title": title,
            "detail": detail,
            "deadline": int(self.clock()) + PUBLICATION_DEADLINE_SECONDS,
        }
        self.save(
            job,
            "RUNNING",
            phase="publication",
            publication=json.dumps(result),
            lease_until=result["deadline"],
        )

    def publish(self, job, name, token, complete, current):
        result = json.loads(job["publication"])
        remote = self.read_check(job, name, token)
        if remote.get("status") != "completed":
            if result["state"] not in ("STALE", "UNRECONCILED") and not current(token):
                result.update(
                    state="STALE", conclusion="cancelled", title="CI candidate superseded"
                )
                self.save(job, "RUNNING", publication=json.dumps(result))
            try:
                complete(
                    job["check_run_id"], result["conclusion"], result["title"], result["detail"]
                )
            except (OSError, RuntimeError, ValueError):
                remote = self.read_check(job, name, token)
                if remote.get("status") != "completed":
                    raise Uncertain("CHECK_COMPLETION_UNRECONCILED") from None
            else:
                self.save(
                    job,
                    result["state"],
                    detail=result["detail"][:2000],
                    publication=None,
                    phase=None,
                )
                return
        if remote.get("conclusion") != result["conclusion"]:
            raise Uncertain("CHECK_TERMINAL_CONTRADICTION")
        self.save(
            job, result["state"], detail=result["detail"][:2000], publication=None, phase=None
        )

    def run(self, job, *, name, authenticate, current, create, complete, execute, preflight=None):
        kwargs = dict(name=name, authenticate=authenticate, current=current,
                      create=create, complete=complete, execute=execute, preflight=preflight)
        # Publication has its own durable result and exact check identity.
        # Do not consult admission policy before taking its exact lock.
        if not job["publication"]:
            if not self.explicit_policy():
                return self.run_claimed(job, **kwargs)
        elif job["phase"] != "publication" or not job["check_run_id"]:
            self.save(job, "UNRECONCILED", detail="PUBLICATION_IDENTITY_UNCERTAIN", lease_until=None)
            return
        suite = job.get("suite", "postgres")
        with self.exact_lock(job["repository"], job["head_sha"], suite) as acquired:
            if not acquired:
                self.defer(job, "Exact SHA/suite publisher busy", finalizing=bool(job["publication"]))
                return
            if self.manual_claimed(job["repository"], job["head_sha"], suite):
                self.save(job, "UNRECONCILED", detail="MANUAL_CERTIFICATION_ALREADY_CLAIMED", lease_until=None)
                return
            return self.run_claimed(job, **kwargs)

    def run_claimed(self, job, *, name, authenticate, current, create, complete, execute, preflight=None):
        """Run a claimed row, preserving the external identity at every retry."""
        try:
            token = authenticate()
            if job["publication"]:
                self.publish(job, name, token, lambda *args: complete(token, *args), current)
                return
            self.prospective_guard(job["repository"], job["head_sha"], job.get("suite", "postgres"))
            if not current(token):
                if job["check_run_id"] is None and job["phase"] != "creating":
                    self.save(
                        job,
                        "STALE",
                        phase=None,
                        lease_until=None,
                        detail="PR closed or SHA superseded",
                    )
                    return
                if job["check_run_id"] is None:
                    remote = self.find_check(job, name, token)
                    if remote is None:
                        raise Uncertain("SUPERSEDED_CHECK_CREATION_UNRECONCILED")
                    self.save(job, "RUNNING", check_run_id=int(remote["id"]))
                self.stage_result(
                    job,
                    "STALE",
                    "cancelled",
                    "CI candidate superseded",
                    "PR closed or SHA superseded",
                )
            else:
                if preflight is not None:
                    preflight(job["repository"], job["head_sha"], job.get("suite", "postgres"))
                remote = self.ensure_check(
                    job, name, token, lambda external: create(token, external)
                )
                if remote.get("status") == "completed":
                    raise Uncertain("CHECK_COMPLETED_WITHOUT_LOCAL_RESULT")
                if self.expired(job):
                    self.stage_result(
                        job,
                        "INFRA_EXHAUSTED",
                        "action_required",
                        "CI capacity deadline exhausted",
                        "No verified run within the operational deadline.",
                    )
                else:
                    if preflight is not None:
                        preflight(job["repository"], job["head_sha"], job.get("suite", "postgres"))
                    with self.candidate_admission() as can_dispatch:
                        if not can_dispatch:
                            self.defer(job, "Integrated main certification has dispatch priority")
                            return
                        self.begin_dispatch(job)
                    # The worker owns the atomic flock. The main priority
                    # announcement blocks new admissions, never a running job.
                    publication = []
                    state, detail, _ = execute(
                        token, job["check_run_id"], lambda *args: publication.append(args)
                    )
                    if state == "WAITING_CAPACITY":
                        self.retain_capacity(job, detail)
                        return
                    if len(publication) != 1:
                        raise Uncertain("DISPATCH_RESULT_UNRECONCILED")
                    conclusion, title, detail = publication[0]
                    self.stage_result(job, state, conclusion, title, detail)
            self.publish(job, name, token, lambda *args: complete(token, *args), current)
        except AdmissionClockUncertain as error:
            self.save(job, "UNRECONCILED", detail=str(error), lease_until=None)
        except (OSError, RuntimeError, ValueError) as error:
            detail = str(error) if isinstance(error, Uncertain) else type(error).__name__
            if job["phase"] == "dispatch":
                # SSH loss or a malformed/partial scheduler receipt does not
                # prove whether the worker finished. Preserve the exact check
                # and stop here; the operator must reconcile this attempt.
                self.save(
                    job, "UNRECONCILED", detail=detail[:2000], lease_until=None,
                )
                return
            try:
                deadline_expired = (
                    self.clock() >= json.loads(job["publication"])["deadline"]
                    if job["publication"] else self.expired(job)
                )
            except AdmissionClockUncertain as clock_error:
                self.save(job, "UNRECONCILED", detail=str(clock_error), lease_until=None)
                return
            if deadline_expired:
                self.save(job, "UNRECONCILED", detail=detail[:2000], lease_until=None)
            else:
                self.defer(job, detail, finalizing=bool(job["publication"]))


def serve(lifecycle, enqueue, run, parallel, *, preflight=None):
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

    with lifecycle.lock("daemon") as acquired:
        if not acquired:
            raise RuntimeError("CI_QUEUE_DAEMON_ALREADY_ACTIVE")
        lifecycle.controller_heartbeat(resume=True)
        lifecycle.recover(restart=True)
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            running = {}
            while True:
                try:
                    lifecycle.controller_heartbeat()
                    enqueue()
                    lifecycle.recover(active=running.values())
                    free = parallel - len(running)
                    if free:
                        for item in lifecycle.claim(free, preflight=preflight):
                            running[pool.submit(run, item)] = item["id"]
                    if not running:
                        time.sleep(1)
                        continue
                    done, _ = wait(running, timeout=1, return_when=FIRST_COMPLETED)
                    for future in done:
                        running.pop(future)
                        try:
                            future.result()
                        except (OSError, RuntimeError, sqlite3.Error, ValueError) as error:
                            print(f"CI_JOB_ERROR={type(error).__name__}", flush=True)
                except (OSError, RuntimeError, sqlite3.Error, ValueError) as error:
                    print(f"DAEMON_ERROR={type(error).__name__}", flush=True)
                    time.sleep(3)

