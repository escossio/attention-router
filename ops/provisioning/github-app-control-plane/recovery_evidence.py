"""Strict read adapters for the inactive #324 recovery candidate.

No production CLI, installation or credentials. AppSession must already have
been authenticated by merged_main_evidence.authenticate. No authority comes
from a caller's text, a webhook, or a missing local row.
"""
from dataclasses import asdict
import json
import sqlite3
import time

from ci_job_lifecycle import Uncertain
from merged_main_evidence import validate, EvidenceError
from terminal_recovery import canonical, digest, require


def bounded_check_inventory(read, sha):
    def suite_count():
        block = read(f"commits/{sha}/check-suites?per_page=1&page=1", "recovery_suite_count")
        count, batch = block["total_count"], block["check_suites"]
        require(type(count) is int and 0 <= count <= 1000
                and isinstance(batch,list) and len(batch) == min(1,count), "RECOVERY_SUITE_LIMIT")
        return count

    def sweep():
        rows, seen, total = [], set(), None
        for page in range(1,7):
            data = read(f"commits/{sha}/check-runs?filter=all&per_page=100&page={page}",
                        "recovery_inventory")
            count, batch = data["total_count"], data["check_runs"]
            require(type(count) is int and 0 <= count <= 500
                    and (total is None or total == count), "RECOVERY_INVENTORY_LIMIT_OR_DRIFT")
            total = count
            require(isinstance(batch,list) and len(batch) == min(100,total-len(rows)),
                    "RECOVERY_INVENTORY_TRUNCATED")
            for row in batch:
                ident = row["id"]
                require(type(ident) is int and ident > 0 and ident not in seen
                        and row["head_sha"] == sha and type(row["app"]["id"]) is int
                        and row["app"]["id"] > 0 and isinstance(row["name"],str)
                        and bool(row["name"]) and isinstance(row["status"],str)
                        and "conclusion" in row, "RECOVERY_INVENTORY_DUPLICATE_OR_DRIFT")
                seen.add(ident)
                rows.append(row)
            if len(batch) < 100:
                return rows
        raise Uncertain("RECOVERY_INVENTORY_LIMIT")

    suites = suite_count()
    rows = sweep()
    require(not rows or suites > 0, "RECOVERY_SUITE_COUNT_CONTRADICTION")
    require(suite_count() == suites, "RECOVERY_SUITE_COUNT_DRIFT")
    if len(rows) >= 100:
        require(sweep() == rows and suite_count() == suites, "RECOVERY_INVENTORY_DRIFT")
    return rows


def prospective_inventory_empty(session, repo, sha, suite):
    from terminal_recovery import REPO, SUITES
    require(repo == REPO and suite in SUITES, "RECEIPT_IDENTITY")
    deadline = time.monotonic() + 30

    def read(path, source):
        require(time.monotonic() < deadline, "RECOVERY_EVIDENCE_DEADLINE")
        result = session.read(path, source)
        require(time.monotonic() < deadline, "RECOVERY_EVIDENCE_DEADLINE")
        return result

    rows = bounded_check_inventory(read, sha)
    return not any(row["name"].casefold() == SUITES[suite].casefold() for row in rows)


class GithubRecovery:
    def __init__(self, session, pr_number):
        self.session = session
        self.pr_number = pr_number

    def authority(self, authorization):
        """Owner-authored, unedited, single-target JSON authorization."""
        try:
            comment = self.session.read(
                f"issues/comments/{authorization.decision_id}", "recovery_authority")
            body = json.loads(comment["body"])
            target = asdict(authorization)
            # Server-assigned immutable comment ID is verified out-of-band.
            # It cannot be in the body before the comment exists.
            del target["decision_id"]
            return (
                comment["id"] == authorization.decision_id
                and comment["user"]["login"] == "escossio"
                and comment["author_association"] == "OWNER"
                and comment["issue_url"] == (
                    f"https://api.github.com/repos/{authorization.repository}/issues/324")
                and comment["created_at"] == comment["updated_at"]
                and canonical(body) == canonical({"version": 1, "operation": "terminal_check_recovery",
                             "pr_number": self.pr_number,
                             "authorization": target}))
        except (EvidenceError, KeyError, TypeError, ValueError):
            return False

    def observe(self, authorization):
        """Bounded #557-style inventory, strict for recovery only."""
        a = authorization
        deadline = time.monotonic() + 30
        original = self.session
        def budgeted(call, *args):
            require(time.monotonic() < deadline, "RECOVERY_EVIDENCE_DEADLINE")
            result = call(*args)
            require(time.monotonic() < deadline, "RECOVERY_EVIDENCE_DEADLINE")
            return result

        class BudgetSession:
            def read(self, path, source):
                return budgeted(original.read, path, source)

            def graphql(self, number):
                return budgeted(original.graphql, number)

        budget_session = BudgetSession()
        read = budget_session.read

        def inventory(sha):
            return bounded_check_inventory(read, sha)

        def pairs(rules):
            values = set()
            for rule in rules:
                if rule.get("type") == "required_status_checks":
                    for row in rule["parameters"]["required_status_checks"]:
                        key = row["context"], row["integration_id"]
                        require(isinstance(key[0],str) and key[0] and type(key[1]) is int
                                and key[1] > 0, "RECOVERY_GATE_POLICY_INVALID")
                        values.add(key)
            require({("distributed-python", a.app_id), ("distributed-postgres", a.app_id)} <= values,
                    "RECOVERY_GATE_POLICY_MISSING")
            return values

        def strict_required(rows, required, success):
            selected = {}
            for row in rows:
                key = row["name"], row["app"]["id"]
                if key not in required:
                    continue
                require(key not in selected, "RECOVERY_GATE_AMBIGUOUS")
                if success:
                    require(row["status"] == "completed" and row["conclusion"] == "success",
                            "RECOVERY_GATE_NOT_APPROVED")
                selected[key] = row["id"]
            require(set(selected) == required, "RECOVERY_GATE_MISSING")
            return tuple(sorted(selected.values()))

        try:
            policy = read("rules/branches/main", "recovery_rules")
            required = pairs(policy)
            def strict_head(_session, head):
                return strict_required(inventory(head), required, True)
            integration = validate(budget_session, a.repository, self.pr_number, a.sha, head_checks=strict_head)
            require(integration.commit == a.sha, "RECOVERY_INTEGRATION")
            rows = inventory(a.sha)
            strict_required(rows, required, False)
            target = [row for row in rows if row["app"]["id"] == a.app_id and row["name"] == a.name]
            require(len(target) == 1 and target[0]["id"] == a.check_id, "RECOVERY_TARGET_AMBIGUOUS")
            current = read(f"check-runs/{a.check_id}", "recovery_check_readback")
            require(current == target[0], "RECOVERY_INVENTORY_READBACK_DRIFT")
            require(validate(budget_session, a.repository, self.pr_number, a.sha, head_checks=strict_head)
                    == integration, "RECOVERY_INTEGRATION_DRIFT")
            require(read("rules/branches/main", "recovery_rules") == policy, "RECOVERY_POLICY_DRIFT")
            require(read(f"check-runs/{a.check_id}", "recovery_check_readback") == current,
                    "RECOVERY_CHECK_DRIFT")
            return {"complete": True, "provenance": True, "checks": rows}
        except (EvidenceError, KeyError, TypeError, ValueError) as error:
            raise Uncertain("RECOVERY_EVIDENCE_UNAVAILABLE") from error


class LedgerProof:
    """Read only an immutable positive, externally audited pre-dispatch receipt.

    No receipt writer is installed by this candidate. Existing historical
    failures without such evidence remain ineligible. A receipt's digest must
    be bound to the separate owner decision. Current absence does not prove
    historical non-execution; both positive receipt and current checks required.
    """
    def __init__(self, manager):
        self.manager = manager

    def __call__(self, a):
        key = (a.repository, a.sha, a.suite)
        project = a.repository.split("/", 1)[1]
        try:
            with sqlite3.connect(self.manager.path.resolve().as_uri() + "?mode=ro",
                                 uri=True, timeout=2) as db:
                db.execute("BEGIN")
                rows = db.execute(
                    "SELECT r.proof,r.occurrence FROM ci_preexecution_receipts r "
                    "JOIN ci_preexecution_occurrences o ON o.occurrence=r.occurrence "
                    "AND o.repository=r.repository AND o.sha=r.sha AND o.suite=r.suite "
                    "AND o.check_id=r.check_id AND o.state='REFUSED' "
                    "WHERE r.repository=? AND r.sha=? AND r.suite=? AND r.check_id=? AND r.app_id=?", (*key, a.check_id, a.app_id)).fetchall()
                require(len(rows) == 1, "RECOVERY_POSITIVE_RECEIPT_MISSING")
                proof = json.loads(rows[0][0])
                require(digest(proof) == a.proof_digest and proof.get("receipt") == rows[0][1],
                        "RECOVERY_RECEIPT_DIGEST")
                for table in ("distributed_shadow_jobs", "distributed_postgres_jobs"):
                    if table == "distributed_shadow_jobs":
                        match = db.execute(f"SELECT 1 FROM {table} WHERE repository=? AND head_sha=? AND suite=?",
                                           key).fetchone()
                    elif a.suite == "postgres":
                        match = db.execute(f"SELECT 1 FROM {table} WHERE repository=? AND head_sha=?",
                                           key[:2]).fetchone()
                    else:
                        continue
                    require(match is None, "RECOVERY_JOB_EXISTS")
            with sqlite3.connect(self.manager.registry_path().resolve().as_uri() + "?mode=ro",
                                 uri=True, timeout=2) as db:
                db.execute("BEGIN")
                for table in ("ci_group_admissions", "ci_main_intents"):
                    require(db.execute(f"SELECT 1 FROM {table} WHERE repository=? AND sha=? AND suite=?",
                                       (project,a.sha,a.suite)).fetchone() is None,
                            "RECOVERY_ADMISSION_OR_INTENT_EXISTS")
            return proof
        except (OSError, sqlite3.Error, KeyError, TypeError, ValueError):
            raise Uncertain("RECOVERY_LEDGER_EVIDENCE_UNAVAILABLE") from None

