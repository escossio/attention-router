"""Prospective receipt custody candidate; no production entry point.

An authorized publisher must hold the shared exact lock across begin, bind,
refuse or fence. The inputs must come from authenticated check readback and
the publisher's own guarded branch, never from historical log interpretation.
No existing terminal can be enrolled retrospectively.
"""
from contextlib import contextmanager
import json
import re
import sqlite3
import uuid

from ci_job_lifecycle import Uncertain
from terminal_recovery import APP, REPO, SUITES, digest, require


class PreexecutionJournal:
    def __init__(self, manager):
        self.manager = manager
        self._active = None

    @contextmanager
    def occurrence(self, repo, sha, suite, verified_empty_inventory):
        """Own the existing exact-SHA/suite lock through the refusal/fence."""
        require(self._active is None, "RECEIPT_BUSY")
        with self.manager.exact_lock(repo,sha,suite) as acquired:
            require(acquired, "RECEIPT_BUSY")
            token = self._begin(repo,sha,suite,verified_empty_inventory)
            self._active = token
            self.manager._receipt_occurrence = token
            try:
                yield token
            finally:
                self._active = None
                self.manager._receipt_occurrence = None

    def _held(self, occurrence):
        require(self._active == occurrence, "RECEIPT_LOCK_REQUIRED")

    def _db(self):
        return sqlite3.connect(self.manager.path, timeout=1)

    def _install(self, db):
        db.execute("""CREATE TABLE IF NOT EXISTS ci_preexecution_occurrences(
            occurrence TEXT PRIMARY KEY, repository TEXT, sha TEXT, suite TEXT,
            state TEXT NOT NULL, check_id INTEGER UNIQUE,
            UNIQUE(repository,sha,suite))""")
        db.execute("""CREATE TABLE IF NOT EXISTS ci_preexecution_receipts(
            repository TEXT, sha TEXT, suite TEXT, check_id INTEGER, app_id INTEGER,
            proof TEXT NOT NULL, occurrence TEXT NOT NULL UNIQUE,
            PRIMARY KEY(repository,sha,suite,check_id,app_id))""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS ci_preexecution_receipts_no_update
                    BEFORE UPDATE ON ci_preexecution_receipts
                    BEGIN SELECT RAISE(ABORT,'immutable receipt'); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS ci_preexecution_receipts_no_delete
                    BEFORE DELETE ON ci_preexecution_receipts
                    BEGIN SELECT RAISE(ABORT,'immutable receipt'); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS ci_preexecution_occurrences_no_delete
                    BEFORE DELETE ON ci_preexecution_occurrences
                    BEGIN SELECT RAISE(ABORT,'immutable occurrence'); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS ci_preexecution_occurrences_transitions
                    BEFORE UPDATE ON ci_preexecution_occurrences
                    WHEN NEW.occurrence IS NOT OLD.occurrence OR NEW.repository IS NOT OLD.repository
                    OR NEW.sha IS NOT OLD.sha OR NEW.suite IS NOT OLD.suite OR NOT (
                      (OLD.state='BEGUN' AND NEW.state='BOUND' AND OLD.check_id IS NULL AND NEW.check_id IS NOT NULL)
                      OR (OLD.state='BOUND' AND NEW.state IN ('REFUSED','DISPATCH_FENCED')
                          AND NEW.check_id IS OLD.check_id))
                    BEGIN SELECT RAISE(ABORT,'invalid occurrence transition'); END""")

    def _begin(self, repo, sha, suite, verified_empty_inventory):
        """Only before a newly authorized claim/check; no historical enrollment."""
        require(repo == REPO and suite in SUITES and isinstance(sha,str) and bool(re.fullmatch(r"[0-9a-f]{40}",sha)), "RECEIPT_IDENTITY")
        require(verified_empty_inventory(repo,sha,suite) is True, "RECEIPT_EXISTING_CHECK_OR_UNCERTAIN")
        require(not self.manager.manual_claimed(repo,sha,suite), "RECEIPT_EXISTING_CLAIM")
        occurrence = uuid.uuid4().hex
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._install(db)
            try:
                db.execute("INSERT INTO ci_preexecution_occurrences VALUES(?,?,?,?,'BEGUN',NULL)",
                           (occurrence,repo,sha,suite))
            except sqlite3.IntegrityError:
                raise Uncertain("RECEIPT_OCCURRENCE_EXISTS") from None
        return occurrence

    def bind(self, occurrence, authenticated_check):
        """Bind newly created, non-terminal, authenticated exact check."""
        self._held(occurrence)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT repository,sha,suite,state FROM ci_preexecution_occurrences WHERE occurrence=?",
                             (occurrence,)).fetchone()
            require(row is not None and row[3] == "BEGUN", "RECEIPT_STATE")
            repo,sha,suite,_ = row
            c = authenticated_check
            require(c.get("head_sha") == sha and c.get("name") == SUITES[suite]
                    and c.get("app",{}).get("id") == APP and type(c.get("id")) is int
                    and c["id"] > 0 and c.get("status") in {"queued","in_progress"}
                    and c.get("conclusion") is None, "RECEIPT_CHECK_MISMATCH")
            require(self.manager.manual_claimed(repo,sha,suite), "RECEIPT_CLAIM_MISSING")
            db.execute("UPDATE ci_preexecution_occurrences SET state='BOUND',check_id=? WHERE occurrence=?",
                       (c["id"],occurrence))

    def fence_dispatch(self, occurrence):
        """Persist before any intent/admission/SSH; no receipt after this fence."""
        self._held(occurrence)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute("UPDATE ci_preexecution_occurrences SET state='DISPATCH_FENCED' "
                                "WHERE occurrence=? AND state='BOUND'",(occurrence,))
            require(cursor.rowcount == 1, "RECEIPT_STATE")

    def refuse(self, occurrence):
        """Observe an actual local config refusal; never accept caller status."""
        from ci_configuration import effective_preflight
        self._held(occurrence)
        with self._db() as db:
            target = db.execute("SELECT repository,sha,suite,state FROM ci_preexecution_occurrences WHERE occurrence=?",
                                (occurrence,)).fetchone()
        require(target is not None and target[3] == "BOUND", "RECEIPT_DISPATCH_NOT_EXCLUDED")
        try:
            effective_preflight(self.manager, target[0], target[2])
        except Uncertain as error:
            diagnostic = str(error)
        else:
            raise Uncertain("RECEIPT_NO_POSITIVE_REFUSAL")
        require(diagnostic in {"CI_CONFIG_INVALID_OR_UNAVAILABLE","CI_CONFIG_REGISTRY_UNAVAILABLE",
                               "CI_CONFIG_CONTEXT_MISMATCH"}, "RECEIPT_DIAGNOSTIC_UNVERIFIED")
        # Current absence is only a secondary check; positive refusal and
        # continuous exact-lock/fence ownership supply the prospective proof.
        project = target[0].split("/",1)[1]
        try:
            with sqlite3.connect(self.manager.registry_path().resolve().as_uri()+"?mode=ro",
                                 uri=True,timeout=1) as reg:
                for table in ("ci_group_admissions","ci_main_intents"):
                    require(reg.execute(f"SELECT 1 FROM {table} WHERE repository=? AND sha=? AND suite=?",
                                        (project,target[1],target[2])).fetchone() is None,
                            "RECEIPT_ADMISSION_OR_INTENT_EXISTS")
        except (OSError,sqlite3.Error):
            raise Uncertain("RECEIPT_REGISTRY_UNAVAILABLE") from None
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT repository,sha,suite,state,check_id FROM ci_preexecution_occurrences "
                             "WHERE occurrence=?",(occurrence,)).fetchone()
            require(row is not None and row[3] == "BOUND", "RECEIPT_DISPATCH_NOT_EXCLUDED")
            repo,sha,suite,_,check = row
            if suite == "postgres":
                existing = db.execute("SELECT 1 FROM distributed_postgres_jobs WHERE repository=? AND head_sha=?",
                                      (repo,sha)).fetchone()
            else:
                existing = db.execute("SELECT 1 FROM distributed_shadow_jobs WHERE repository=? AND head_sha=? AND suite=?",
                                      (repo,sha,suite)).fetchone()
            require(existing is None, "RECEIPT_JOB_EXISTS")
            proof = {"classification":"PRE_EXECUTION_REFUSED","verified":True,"complete":True,
                     "job":"ABSENT_VERIFIED","intent":"ABSENT_VERIFIED","admission":"ABSENT_VERIFIED",
                     "dispatch":"NOT_STARTED_VERIFIED","effect":"NONE_VERIFIED",
                     "identity":[repo,sha,suite,check,APP],"receipt":occurrence,"diagnostic":diagnostic}
            db.execute("INSERT INTO ci_preexecution_receipts VALUES(?,?,?,?,?,?,?)",
                       (repo,sha,suite,check,APP,json.dumps(proof,sort_keys=True),occurrence))
            db.execute("UPDATE ci_preexecution_occurrences SET state='REFUSED' WHERE occurrence=?",
                       (occurrence,))
        return digest(proof)


def prospective_attempt(manager, session, repo, sha, suite, create, dispatch):
    """Inactive integrated entry: a future authorized manual occurrence.

    session is the existing authenticated App session. No entry point nor
    automatic authorization. create must return the server-assigned check ID;
    dispatch is invoked only under the real main intent and continuous lock.
    A verified refusal returns a receipt, not an invented terminal conclusion.
    """
    from ci_configuration import effective_preflight
    from recovery_evidence import prospective_inventory_empty

    journal = PreexecutionJournal(manager)
    # Refuse invalid configuration before any new occurrence/claim/check.
    effective_preflight(manager, repo, suite)
    with journal.occurrence(repo, sha, suite,
                            lambda r, h, s: prospective_inventory_empty(session,r,h,s)) as occurrence:
        manager.manual_claim(repo, sha, suite)
        check_id = create()
        check = session.read(f"check-runs/{check_id}", "prospective_readback")
        require(check.get("id") == check_id, "RECEIPT_CHECK_MISMATCH")
        journal.bind(occurrence, check)
        try:
            effective_preflight(manager, repo, suite)
        except Uncertain:
            return "REFUSED", journal.refuse(occurrence)
        journal.fence_dispatch(occurrence)
        with manager.main_intent(repo, sha, suite):
            manager.prospective_guard(repo, sha, suite)
            return "DISPATCHED", dispatch(check_id)
