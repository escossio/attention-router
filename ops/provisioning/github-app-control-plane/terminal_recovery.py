"""Focal recovery core; deliberately no live CLI or production App adapter.

Callers must supply independently verified authority, provenance and a complete
pre-execution proof. This module never creates a check, deletes a claim,
retries a dispatch or changes selection. Not an operational authorization.
"""
from contextlib import contextmanager
from dataclasses import dataclass, asdict
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from ci_job_lifecycle import Uncertain

APP = 4982054
REPO = "escossio/attention-router"
SUITES = {"python": "distributed-python", "postgres": "distributed-postgres",
          "docker": "distributed-docker", "transport": "distributed-transport"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(condition, code):
    if not condition:
        raise Uncertain(code)


def check_config(path, project, suite, workers):
    """Pure configuration preflight; no SSH, registry mutations or claims."""
    try:
        config = json.loads(Path(path).read_text())
        require(bool(workers) and len(set(workers)) == len(workers), "CI_CONFIG_WORKERS")
        for host in workers:
            worker = config["workers"][host]
            require(bool(re.fullmatch(r"[0-9a-f]{64}", worker["runner_sha256"])), "CI_CONFIG_RUNNER")
            if suite == "transport":
                node = worker["node_bin_dir"]
                require(node.startswith("/") and not any(c in node for c in "\n\r:"), "CI_CONFIG_NODE")
            if host in {"ci03", "ci04"}:
                parent = config["notebook_capacity_host"]
                require(bool(parent) and parent not in {"ci03", "ci04"}, "CI_CONFIG_PARENT")
                policy = config["notebook_budget"]
                profile = policy["suites"][f"{project}:{suite}"]
                values = (profile["memory_kib"], profile["disk_kib"],
                          policy["max_reserved_memory_kib"], policy["max_reserved_disk_kib"],
                          policy["min_unreserved_memory_kib"])
                require(all(type(v) is int and v > 0 for v in values), "CI_CONFIG_PROFILE")
                memory, disk, max_memory, max_disk, unreserved = values
                require(memory <= max_memory and disk <= max_disk and unreserved >= 1024**2,
                        "CI_CONFIG_BUDGET")
        require(suite != "postgres" or tuple(workers) == ("ci03",), "CI_CONFIG_POSTGRES")
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise Uncertain("CI_CONFIG_INVALID_OR_UNAVAILABLE") from None


@dataclass(frozen=True)
class Authorization:
    decision_id: int
    repository: str
    sha: str
    suite: str
    name: str
    check_id: int
    app_id: int
    expires_at: int
    prior_digest: str
    proof_digest: str


class Recovery:
    """State machine for a single authorized attempt. No implicit recovery."""
    def __init__(self, lifecycle, clock, authority, observe, proof, config):
        self.manager = lifecycle
        self.clock = clock
        # Trusted adapters must be implemented/approved separately; no defaults.
        self.authority, self.observe, self.proof, self.config = authority, observe, proof, config

    def identity(self, a):
        require(a.repository == REPO and a.app_id == APP and a.suite in SUITES
                and a.name == SUITES[a.suite] and bool(re.fullmatch(r"[0-9a-f]{40}", a.sha))
                and type(a.check_id) is int and a.check_id > 0
                and type(a.decision_id) is int and a.decision_id > 0, "RECOVERY_IDENTITY")

    def authorized(self, a):
        self.identity(a)
        require(type(a.expires_at) is int and self.clock() < a.expires_at, "RECOVERY_EXPIRED")
        require(self.authority(a) is True, "RECOVERY_NOT_AUTHORIZED")
        require(self.config(a) is True, "RECOVERY_CONFIG_UNVERIFIED")

    def remote(self, a):
        # observe must return a complete inventory and exact current provenance.
        current = self.observe(a)
        require(current["complete"] is True and current["provenance"] is True, "RECOVERY_INVENTORY")
        checks = [c for c in current["checks"] if c.get("name") == a.name
                  and c.get("app", {}).get("id") == a.app_id]
        require(len(checks) == 1, "RECOVERY_CHECK_AMBIGUOUS")
        c = checks[0]
        require(c.get("id") == a.check_id and c.get("head_sha") == a.sha
                and c.get("status") == "completed", "RECOVERY_DRIFT")
        return c

    def preexecution(self, a):
        p = self.proof(a)
        # Positive evidence of pre-dispatch refusal, not missing observations.
        require(p.get("classification") == "PRE_EXECUTION_REFUSED"
                and p.get("verified") is True and p.get("complete") is True
                and p.get("job") == "ABSENT_VERIFIED"
                and p.get("intent") == "ABSENT_VERIFIED"
                and p.get("admission") == "ABSENT_VERIFIED"
                and p.get("dispatch") == "NOT_STARTED_VERIFIED"
                and p.get("effect") == "NONE_VERIFIED"
                and isinstance(p.get("receipt"), str) and bool(p["receipt"])
                and p.get("identity") == [a.repository, a.sha, a.suite, a.check_id, a.app_id]
                and digest(p) == a.proof_digest, "RECOVERY_PROOF_INSUFFICIENT")
        return p

    @contextmanager
    def lock(self, a):
        self.identity(a)
        with self.manager.exact_lock(a.repository, a.sha, a.suite) as acquired:
            require(acquired, "RECOVERY_BUSY")
            yield

    def db(self):
        require(self.manager.path.is_file(), "RECOVERY_LEDGER_UNAVAILABLE")
        return sqlite3.connect(self.manager.path)

    def reserve(self, a):
        with self.lock(a):
            self.authorized(a)
            before = self.remote(a)
            require(before.get("conclusion") in {"failure", "action_required"}
                    and digest(before) == a.prior_digest, "RECOVERY_PRIOR_DRIFT")
            proof = self.preexecution(a)
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                require(db.execute("SELECT 1 FROM ci_manual_claims WHERE repository=? AND sha=? AND suite=?",
                                   (a.repository, a.sha, a.suite)).fetchone(), "RECOVERY_ORIGINAL_CLAIM")
                db.execute("""CREATE TABLE IF NOT EXISTS ci_terminal_recovery(
                    repository TEXT, sha TEXT, suite TEXT, check_id INTEGER UNIQUE,
                    decision_id INTEGER UNIQUE, authorization TEXT NOT NULL,
                    prior TEXT NOT NULL, prior_digest TEXT NOT NULL, proof TEXT NOT NULL,
                    state TEXT NOT NULL, result TEXT, receipt TEXT,
                    PRIMARY KEY(repository,sha,suite))""")
                db.execute("""CREATE TRIGGER IF NOT EXISTS ci_terminal_recovery_immutable
                    BEFORE UPDATE ON ci_terminal_recovery
                    WHEN NEW.repository IS NOT OLD.repository OR NEW.sha IS NOT OLD.sha
                      OR NEW.suite IS NOT OLD.suite OR NEW.check_id IS NOT OLD.check_id
                      OR NEW.decision_id IS NOT OLD.decision_id OR NEW.authorization IS NOT OLD.authorization
                      OR NEW.prior IS NOT OLD.prior OR NEW.prior_digest IS NOT OLD.prior_digest
                      OR NEW.proof IS NOT OLD.proof
                      OR (OLD.result IS NOT NULL AND NEW.result IS NOT OLD.result)
                      OR (OLD.receipt IS NOT NULL AND NEW.receipt IS NOT OLD.receipt)
                    BEGIN SELECT RAISE(ABORT,'immutable recovery evidence'); END""")
                db.execute("""CREATE TRIGGER IF NOT EXISTS ci_terminal_recovery_no_delete
                    BEFORE DELETE ON ci_terminal_recovery
                    BEGIN SELECT RAISE(ABORT,'immutable recovery record'); END""")
                try:
                    db.execute("INSERT INTO ci_terminal_recovery VALUES(?,?,?,?,?,?,?,?,?,'RESERVED',NULL,NULL)",
                               (a.repository,a.sha,a.suite,a.check_id,a.decision_id,
                                canonical(asdict(a)),canonical(before),a.prior_digest,canonical(proof)))
                except sqlite3.IntegrityError:
                    raise Uncertain("RECOVERY_ALREADY_RESERVED") from None

    def row(self, db, a):
        row = db.execute("SELECT authorization,prior,state,result,receipt FROM ci_terminal_recovery "
                         "WHERE repository=? AND sha=? AND suite=?", (a.repository,a.sha,a.suite)).fetchone()
        require(row is not None and row[0] == canonical(asdict(a)), "RECOVERY_RESERVATION_MISMATCH")
        return row

    def move(self, a, expected, state, result=None, receipt=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.row(db, a)
            require(row[2] == expected, "RECOVERY_STATE_" + row[2])
            db.execute("UPDATE ci_terminal_recovery SET state=?,result=COALESCE(?,result),receipt=COALESCE(?,receipt) "
                       "WHERE repository=? AND sha=? AND suite=?",
                       (state,result,receipt,a.repository,a.sha,a.suite))

    def execute(self, a, dispatch, verify):
        with self.lock(a):
            self.authorized(a)
            require(digest(self.remote(a)) == a.prior_digest, "RECOVERY_PRIOR_DRIFT")
            self.preexecution(a)
            # Crash after this fence is uncertain, and no automatic redispatch.
            self.move(a,"RESERVED","DISPATCH_UNCERTAIN")
            result, receipt = dispatch(a)
            require(verify(a,result,receipt) is True, "RECOVERY_RESULT_UNVERIFIED")
            require(result.get("conclusion") in {"success","failure","action_required"}
                    and isinstance(result.get("output"),dict), "RECOVERY_RESULT_INVALID")
            self.move(a,"DISPATCH_UNCERTAIN","RESULT_VERIFIED",canonical(result),canonical(receipt))

    def publish(self, a, patch):
        with self.lock(a):
            self.authorized(a)
            require(digest(self.remote(a)) == a.prior_digest, "RECOVERY_PRIOR_DRIFT")
            with self.db() as db:
                row = self.row(db,a)
            require(row[2] == "RESULT_VERIFIED", "RECOVERY_PUBLICATION_STATE")
            self.move(a,"RESULT_VERIFIED","PUBLICATION_UNCERTAIN")
            # Exactly one logical PATCH attempt; timeout does not authorize retry.
            patch(a, json.loads(row[3]))
            self._reconcile(a)

    def reconcile(self, a):
        with self.lock(a):
            self._reconcile(a)

    def _reconcile(self, a):
        with self.db() as db:
            row = self.row(db,a)
        require(row[2] == "PUBLICATION_UNCERTAIN", "RECOVERY_PUBLICATION_STATE")
        actual = self.remote(a)
        prior, result = json.loads(row[1]), json.loads(row[3])
        require(actual.get("external_id") == prior.get("external_id")
                and actual.get("conclusion") == result["conclusion"]
                and actual.get("output") == result["output"]
                and digest(actual) != a.prior_digest, "RECOVERY_PUBLICATION_UNRECONCILED")
        self.move(a,"PUBLICATION_UNCERTAIN","RECONCILED")
