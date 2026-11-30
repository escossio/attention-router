"""CI03-only offline database transition with exclusive attempt custody.

The callbacks and approvals are synthetic fixtures. This module cannot grant
production authorization. The actual GitHub verifier, writer custody and
backup evidence adapter must be integrated before a productive release.
"""

import fcntl
import json
import os
import runpy
import stat
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

OPS = Path(__file__).resolve().parent
ROOT = OPS.parents[1]
WINDOW = runpy.run_path(str(OPS / "offline_window.py"))
PHASES = ("schema_apply", "roles_apply", "authority_apply")
FIXTURE_ORIGIN = "SYNTHETIC_CI_ONLY"
MAX_INPUT_BYTES = 65536


def require(value, code):
    if not value:
        raise RuntimeError("OFFLINE_EXECUTOR_" + code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def is_digest(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def sealed(path, *, directory=False):
    path = Path(path)
    info = path.lstat()
    require(path.is_absolute() and path == path.resolve() and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600)
            and (stat.S_ISDIR(info.st_mode) if directory else
                 stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
            "PRIVATE_PATH_REQUIRED")
    return path


def inode(info):
    return info.st_dev, info.st_ino


def private_bytes(path):
    path = sealed(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                and inode(info) == inode(path.lstat()), "PRIVATE_PATH_CHANGED")
        data = stream.read(MAX_INPUT_BYTES + 1)
        require(len(data) <= MAX_INPUT_BYTES, "INPUT_TOO_LARGE")
        require(inode(info) == inode(path.lstat()), "PRIVATE_PATH_CHANGED")
    return data


def digest(path):
    return sha256(private_bytes(path)).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "DUPLICATE_INPUT_FIELD")
        result[key] = value
    return result


@contextmanager
def attempt_lock(directory):
    """Lock the private directory inode, not a replaceable journal file."""
    directory = sealed(directory, directory=True)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        def verify():
            require(inode(os.fstat(fd)) == inode(sealed(directory, directory=True).lstat()),
                    "ATTEMPT_DIRECTORY_CHANGED")

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("OFFLINE_EXECUTOR_ATTEMPT_BUSY") from None
        verify()
        yield verify
    finally:
        os.close(fd)


def persist(path, value):
    """Replace a private journal atomically and fsync file and directory."""
    directory = sealed(path.parent, directory=True)
    if path.exists() or path.is_symlink():
        sealed(path)
    fd, temporary = tempfile.mkstemp(prefix=".offline-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        dirfd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def fixture_approval(approval, phase, evidence_sha256):
    """Validate a fixture shape, not the GitHub V2 authorization contract."""
    require(isinstance(approval, dict) and set(approval) == {
        "version", "decision", "operation", "comment_id", "approval_ref",
        "origin", "evidence_sha256",
    } and type(approval["version"]) is int and approval["version"] == 2
            and approval["decision"] == "accepted"
            and approval["operation"] == phase
            and type(approval["comment_id"]) is int and approval["comment_id"] > 0
            and approval["origin"] == FIXTURE_ORIGIN
            and approval["evidence_sha256"] == evidence_sha256
            and is_digest(approval["approval_ref"]), "V2_APPROVAL_REQUIRED")
    return json.loads(canonical(approval))


def fixture_phase_approval(record, phase, binding, *, now, used):
    """A separately supplied, short-lived CI decision; never a GitHub record."""
    require(isinstance(record, dict) and set(record) == {
        "version", "origin", "decision", "operation", "approval_ref", "comment_id", "expires_at",
    } and type(record["version"]) is int and record["version"] == 3
            and record["origin"] == FIXTURE_ORIGIN and record["decision"] == "accepted"
            and record["operation"] == phase and record["approval_ref"] == binding
            and type(record["comment_id"]) is int and record["comment_id"] > 0
            and record["comment_id"] not in used, "PHASE_FIXTURE_APPROVAL_INVALID")
    expires = datetime.fromisoformat(record["expires_at"])
    require(expires.utcoffset() == timedelta(0) and now < expires <= now + timedelta(minutes=30),
            "PHASE_FIXTURE_APPROVAL_EXPIRED")
    return json.loads(canonical(record))


def fixture_phase_binding(journal, phase):
    """Bind the next CI phase to observed custody and committed predecessors.

    This is evidence, not an approval. The fixture domain deliberately cannot
    be used as a production V2 authorization reference.
    """
    require(phase in PHASES and journal["approval_origin"] == FIXTURE_ORIGIN
            and journal["production_authorization"] is False, "FIXTURE_BINDING_REQUIRED")
    index = PHASES.index(phase)
    require(journal["admission"] == "CLOSED_LAST_CONFIRMED"
            and [r["phase"] for r in journal["completed"]] == list(PHASES[:index]),
            "PHASE_PREDECESSORS_INVALID")
    require(is_digest(journal["database_inputs_sha256"]), "CANONICAL_INPUTS_INVALID")
    boundary = journal["backup_boundary"]
    require(boundary == "SYNTHETIC_UNVERIFIED" or
            (isinstance(boundary, dict) and boundary.get("status") == "BACKUP_BOUNDARY_VERIFIED"),
            "BACKUP_BOUNDARY_REFUSED")
    return sha256(canonical({
        "profile": "offline-fixture-phase-v1", "attempt_id": journal["attempt_id"],
        "phase": phase, "evidence_sha256": journal["evidence_sha256"],
        "database_inputs_sha256": journal["database_inputs_sha256"],
        "boundary_sha256": sha256(canonical(boundary)).hexdigest(),
        "predecessors": journal["completed"],
        **({"phase_observation": journal["active_phase_observation"]}
           if "active_phase_observation" in journal else {}),
        **({"runtime_inputs_sha256": journal["runtime_inputs_sha256"]}
           if "runtime_inputs_sha256" in journal else {}),
    })).hexdigest()


def verify_phase_observation(receipt, boundary):
    require(isinstance(receipt, dict) and set(receipt) == {
        "admission_open", "other_backends", "prepared_transactions", "pinned_backend", "database_sha256"}
        and receipt["admission_open"] is False and receipt["pinned_backend"] is True
        and all(type(receipt[k]) is int and receipt[k] == 0
                for k in ("other_backends", "prepared_transactions"))
        and is_digest(receipt["database_sha256"]), "PHASE_OBSERVATION_INVALID")
    if isinstance(boundary, dict):
        require(boundary.get("status") == "BACKUP_BOUNDARY_VERIFIED"
                and receipt["database_sha256"] == boundary["database_sha256"],
                "PHASE_OBSERVATION_DATABASE_CHANGED")
    else:
        require(boundary == "SYNTHETIC_UNVERIFIED", "PHASE_OBSERVATION_BOUNDARY_INVALID")


def verify_reopened_receipt(receipt, boundary):
    """Check the observation returned by the pinned CI window, not a flag."""
    require(isinstance(receipt, dict) and set(receipt) == {
        "admission_open", "other_backends", "prepared_transactions", "pinned_backend", "database_sha256"}
        and receipt["admission_open"] is True and receipt["pinned_backend"] is True
        and type(receipt["other_backends"]) is int and receipt["other_backends"] == 0
        and type(receipt["prepared_transactions"]) is int and receipt["prepared_transactions"] == 0
        and is_digest(receipt["database_sha256"]), "REOPEN_OBSERVATION_INVALID")
    if isinstance(boundary, dict):
        require(boundary.get("status") == "BACKUP_BOUNDARY_VERIFIED"
                and receipt["database_sha256"] == boundary["database_sha256"],
                "REOPEN_DATABASE_CHANGED")
    else:
        require(boundary == "SYNTHETIC_UNVERIFIED", "REOPEN_BOUNDARY_INVALID")


def inspect_fixture_handoff(directory, *, journal_sha256):
    """Read a complete canonical CI journal; never authorize runtime execution."""
    directory = sealed(directory, directory=True)
    path = directory / "offline-journal.json"
    raw = private_bytes(path)
    require(is_digest(journal_sha256) and sha256(raw).hexdigest() == journal_sha256,
            "HANDOFF_JOURNAL_CHANGED")
    journal = json.loads(raw, object_pairs_hook=unique_pairs)
    require(journal["version"] == 2 and journal["approval_origin"] == FIXTURE_ORIGIN
            and journal["production_authorization"] is False
            and journal["status"] == "COMPLETED" and journal["phase"] == "reopened"
            and journal["admission"] == "OPEN_CONFIRMED"
            and "active_fixture_binding" not in journal, "HANDOFF_INCOMPLETE")
    require(isinstance(journal["attempt_id"], str) and len(journal["attempt_id"]) == 32
            and all(c in "0123456789abcdef" for c in journal["attempt_id"]),
            "HANDOFF_ATTEMPT_INVALID")
    evidence = directory / "evidence.json"
    require(digest(evidence) == journal["evidence_sha256"]
            and json.loads(private_bytes(evidence), object_pairs_hook=unique_pairs) == journal["evidence"],
            "HANDOFF_EVIDENCE_CHANGED")
    pins = {name: digest(directory / name) for name in ("catalog.json", "acl.json", "scope.json")}
    require(sha256(canonical(pins)).hexdigest() == journal["database_inputs_sha256"],
            "HANDOFF_INPUTS_CHANGED")
    rows = journal["completed"]
    require([r["phase"] for r in rows] == list(PHASES)
            and set(journal["approvals"]) == set(PHASES), "HANDOFF_PHASES_INVALID")
    prefix = {**journal, "admission": "CLOSED_LAST_CONFIRMED", "completed": []}
    bound_mode = journal.get("phase_approval_mode") == "BOUND_CI_FIXTURE"
    require((bound_mode and set(journal["phase_approvals"]) == set(PHASES)
             and "active_phase_observation" not in journal)
            or (not bound_mode and "phase_approval_mode" not in journal
                and "phase_approvals" not in journal), "HANDOFF_PHASE_APPROVALS_INVALID")
    seen = set()
    if bound_mode:
        for phase in PHASES:
            initial = dict(journal["approvals"][phase])
            initial_hash = initial.pop("record_sha256")
            fixture_approval(initial, phase, journal["evidence_sha256"])
            require(initial_hash == sha256(canonical(initial)).hexdigest()
                    and initial["comment_id"] not in seen, "HANDOFF_INITIAL_APPROVAL_CHANGED")
            seen.add(initial["comment_id"])
    for phase, row in zip(PHASES, rows, strict=True):
        approval = dict(journal["phase_approvals" if bound_mode else "approvals"][phase])
        approval_hash = approval.pop("record_sha256")
        if bound_mode:
            prefix["active_phase_observation"] = row["phase_observation"]
            verify_phase_observation(row["phase_observation"], journal["backup_boundary"])
            accepted_at = datetime.fromisoformat(approval.pop("verified_at"))
            completed_at = datetime.fromisoformat(row["completed_at"])
            expiry = datetime.fromisoformat(approval["expires_at"])
            require(accepted_at.utcoffset() == completed_at.utcoffset() == timedelta(0)
                    and accepted_at <= completed_at < expiry, "HANDOFF_PHASE_TIME_INVALID")
            fixture_phase_approval(approval, phase, fixture_phase_binding(prefix, phase),
                                   now=accepted_at, used=seen)
            approval["verified_at"] = accepted_at.isoformat()
        else:
            fixture_approval(approval, phase, journal["evidence_sha256"])
        require(approval_hash == sha256(canonical(approval)).hexdigest()
                and row["approval_sha256"] == approval_hash
                and row["comment_id"] == approval["comment_id"]
                and row["approval_ref"] == approval["approval_ref"]
                and row["comment_id"] not in seen, "HANDOFF_APPROVAL_CHANGED")
        seen.add(row["comment_id"])
        receipt = row["receipt"]
        require(receipt["status"] == "COMMITTED" and receipt["operation"] == phase
                and receipt["inputs_sha256"] == journal["database_inputs_sha256"]
                and row["receipt_sha256"] == sha256(canonical(receipt)).hexdigest()
                and row["fixture_binding_sha256"] == fixture_phase_binding(prefix, phase),
                "HANDOFF_RECEIPT_CHANGED")
        if phase == "schema_apply":
            require(receipt.get("revision") == "0072_context_index_fence", "HANDOFF_SCHEMA_INVALID")
        elif phase == "roles_apply":
            require(receipt.get("legacy_acl_preserved") is True, "HANDOFF_ACL_INVALID")
        else:
            require(is_digest(receipt.get("authority_receipt_sha256")), "HANDOFF_AUTHORITY_INVALID")
            if "runtime_inputs_sha256" in journal:
                require(is_digest(journal["runtime_inputs_sha256"])
                        and is_digest(receipt.get("anchor_sha256")), "HANDOFF_ANCHOR_INVALID")
        prefix["completed"].append(row)
    if "runtime_inputs_sha256" in journal:
        if isinstance(journal["backup_boundary"], dict):
            backup = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
            before = json.loads(private_bytes(directory / "custody.json"), object_pairs_hook=unique_pairs)
            require(digest(directory / "custody.json") == journal["evidence"]["custody_sha256"],
                    "HANDOFF_CUSTODY_CHANGED")
            reconstructed = backup["verify_continuity"](before["snapshot"], journal["closure_snapshot"])
            require({**reconstructed, "bundle_sha256": backup["seal"](journal["evidence"]),
                     "stopped_sha256": before["stopped"]["stopped_sha256"]} == journal["backup_boundary"],
                    "HANDOFF_CLOSURE_WITNESS_CHANGED")
        reopened = journal.get("reopened_observation")
        verify_reopened_receipt(reopened, journal["backup_boundary"])
        require(journal["reopened_observation_sha256"] == sha256(canonical(reopened)).hexdigest(),
                "HANDOFF_REOPEN_OBSERVATION_CHANGED")
    require(digest(path) == journal_sha256 and digest(evidence) == journal["evidence_sha256"]
            and all(digest(directory / name) == value for name, value in pins.items()),
            "HANDOFF_INPUTS_CHANGED")
    return {"status": "FIXTURE_HANDOFF_REVIEW_ONLY", "journal_sha256": journal_sha256,
            "attempt_id": journal["attempt_id"], "database_inputs_sha256": journal["database_inputs_sha256"],
            "boundary_sha256": sha256(canonical(journal["backup_boundary"])).hexdigest(),
            "boundary_status": ("SYNTHETIC_UNVERIFIED" if isinstance(journal["backup_boundary"], str)
                                else journal["backup_boundary"]["status"]),
            "approval_origin": FIXTURE_ORIGIN, "production_authorization": False,
            "phase_approval_mode": "BOUND_CI_FIXTURE" if bound_mode else "LEGACY_CI_FIXTURE",
            "live_admission_verified": False, "runtime_authorized": False,
            **({"bound_runtime_inputs_sha256": journal["runtime_inputs_sha256"],
                "anchor_sha256": rows[-1]["receipt"]["anchor_sha256"],
                "reopened_observation_sha256": journal["reopened_observation_sha256"],
                "reopened_database_sha256": journal["reopened_observation"]["database_sha256"]}
               if "runtime_inputs_sha256" in journal else {}),
            **({"stopped_inventory_sha256": journal["backup_boundary"]["stopped_sha256"]}
               if isinstance(journal["backup_boundary"], dict) else {}),
            "evidence_sha256": journal["evidence_sha256"]}


def inspect_v2_authority_handoff(directory, runtime_directory, *, journal_sha256):
    """Reverify a productive V2 attempt; never accept the CI rehearsal journal."""
    directory = sealed(directory, directory=True)
    runtime_directory = sealed(runtime_directory, directory=True)
    path = directory / "offline-journal.json"
    raw = private_bytes(path)
    require(is_digest(journal_sha256) and sha256(raw).hexdigest() == journal_sha256,
            "AUTHORITY_JOURNAL_CHANGED")
    journal = json.loads(raw, object_pairs_hook=unique_pairs)
    require(journal.get("version") == 3
            and journal.get("approval_origin") == "GITHUB_V2"
            and journal.get("production_authorization") is True
            and journal.get("phase_approval_mode") == "BOUND_GITHUB_V2"
            and journal.get("status") == "COMPLETED"
            and journal.get("phase") == "reopened"
            and journal.get("admission") == "OPEN_CONFIRMED"
            and "active_v2_context" not in journal
            and "active_v2_reference" not in journal
            and "authority_mutation_started" in journal,
            "AUTHORITY_PRODUCTIVE_ATTEMPT_REQUIRED")
    rows = journal.get("completed")
    require(isinstance(rows, list) and [row.get("phase") for row in rows] == list(PHASES)
            and set(journal.get("phase_approvals", {})) == set(PHASES)
            and set(journal.get("publication_events", {})) == set(PHASES),
            "AUTHORITY_PHASES_INCOMPLETE")
    preflight = runpy.run_path(str(OPS / "offline_v2_preflight.py"))
    plan_raw = private_bytes(directory / "offline-plan.json")
    plan_hash = sha256(plan_raw).hexdigest()
    plan = json.loads(plan_raw, object_pairs_hook=unique_pairs)
    preflight["validate_plan"](plan)
    require(plan["version"] == 2 and plan_hash == journal["plan_sha256"]
            and plan["attempt_id"] == journal["attempt_id"]
            and plan["evidence_sha256"] == journal["evidence_sha256"]
            and plan["inputs_sha256"] == journal["runtime_inputs_sha256"],
            "AUTHORITY_PLAN_CHANGED")
    runtime = runpy.run_path(str(OPS / "existing_runtime_release.py"))
    package, state = runtime["check"](runtime_directory)
    require(state["state"] == "OFF" and package["sha"] == plan["sha"]
            and package["candidate_image"] == "sha256:" + plan["oci_image_id"]
            and package["archive_sha256"] == plan["oci_archive_sha256"],
            "AUTHORITY_RUNTIME_CHANGED")
    prepared = preflight["verify_bound_inputs"](
        directory, runtime_directory, plan, require_empty_anchor=False,
        allow_applied_off=True)
    require(prepared["database_inputs_sha256"] == journal["database_inputs_sha256"]
            and preflight["runner_digest"](ROOT) == plan["runner_sha256"]
            and preflight["archive_digest"](package["archive"]) == plan["oci_archive_sha256"],
            "AUTHORITY_INPUTS_CHANGED")
    gate = preflight["load_gate"](ROOT)
    gate["verify_checkout"](ROOT, plan["sha"], plan["tree"])
    backup = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
    facts, before = backup["verify_artifacts"](
        directory, helpers=globals(), as_of=datetime.fromisoformat(journal["started_at"]))
    boundary = journal["backup_boundary"]
    require(facts == journal["evidence"]
            and digest(directory / "evidence.json") == journal["evidence_sha256"]
            and digest(directory / "custody.json") == facts["custody_sha256"]
            and isinstance(boundary, dict)
            and {**backup["verify_continuity"](
                before["snapshot"], journal["closure_snapshot"]),
                 "bundle_sha256": backup["seal"](facts),
                 "stopped_sha256": before["stopped"]["stopped_sha256"]} == boundary,
            "AUTHORITY_CUSTODY_CHANGED")
    verify_reopened_receipt(journal.get("reopened_observation"), boundary)
    require(journal["reopened_observation_sha256"] ==
            sha256(canonical(journal["reopened_observation"])).hexdigest(),
            "AUTHORITY_REOPEN_CHANGED")
    predecessors = []
    used = set()
    for phase, row in zip(PHASES, rows, strict=True):
        accepted = journal["phase_approvals"][phase]
        record = accepted["record"]
        context = row["phase_context"]
        require(context["predecessors"] == predecessors
                and context["boundary"] == boundary
                and context["closure_snapshot"] == journal["closure_snapshot"]
                and context["closed_observation"] == row["phase_observation"]
                and context["runtime_inputs_sha256"] == plan["inputs_sha256"]
                and context["database_inputs_sha256"] == journal["database_inputs_sha256"]
                and row["phase_context_sha256"] == sha256(canonical(context)).hexdigest(),
                "AUTHORITY_CONTEXT_CHANGED")
        verify_phase_observation(row["phase_observation"], boundary)
        ref = preflight["database_phase_reference"](plan, plan_hash, phase, context)
        require(ref == row["approval_ref"] == accepted["approval_ref"],
                "AUTHORITY_REFERENCE_CHANGED")
        verified = preflight["verify_operation_record"](
            gate, plan, phase, accepted["comment_id"], root=ROOT,
            archive=package["archive"], approval_ref=ref)
        require(verified == record
                and accepted["record_sha256"] == sha256(canonical(record)).hexdigest()
                and row["approval_sha256"] == accepted["record_sha256"]
                and row["comment_id"] == accepted["comment_id"]
                and row["receipt_sha256"] == sha256(canonical(row["receipt"])).hexdigest()
                and row["receipt"]["status"] == "COMMITTED"
                and row["receipt"]["operation"] == phase
                and row["receipt"]["inputs_sha256"] == journal["database_inputs_sha256"],
                "AUTHORITY_RECEIPT_CHANGED")
        preflight["recheck_operation_record"](
            gate, plan, phase, accepted["comment_id"], record)
        ids = {accepted["comment_id"], record["technical_acceptance_id"]}
        require(not used.intersection(ids), "AUTHORITY_APPROVAL_REUSED")
        used.update(ids)
        events = journal["publication_events"][phase]
        require([event["state"] for event in events] == [
            "TECHNICAL_POST_STARTED", "TECHNICAL_POSTED",
            "OPERATION_POST_STARTED", "OPERATION_POSTED", "VERIFIED"]
            and events[1]["comment_id"] == record["technical_acceptance_id"]
            and events[3]["comment_id"] == accepted["comment_id"]
            and events[4]["comment_id"] == accepted["comment_id"]
            and datetime.fromisoformat(journal["started_at"])
            <= datetime.fromisoformat(accepted["verified_at"])
            <= datetime.fromisoformat(row["completed_at"])
            <= datetime.fromisoformat(journal["finished_at"]),
            "AUTHORITY_PUBLICATION_INCOMPLETE")
        predecessors.append({
            "operation": phase, "approval_origin": "GITHUB_V2",
            "comment_id": accepted["comment_id"],
            "technical_acceptance_id": record["technical_acceptance_id"],
            "approval_ref": ref, "record_sha256": accepted["record_sha256"],
            "receipt": row["receipt"], "receipt_sha256": row["receipt_sha256"]})
    receipt = rows[-1]["receipt"]
    require(receipt.get("anchor_sha256") and is_digest(receipt["anchor_sha256"])
            and is_digest(receipt.get("authority_receipt_sha256"))
            and rows[0]["receipt"].get("revision") == "0072_context_index_fence"
            and rows[1]["receipt"].get("legacy_acl_preserved") is True,
            "AUTHORITY_PROVISION_RECEIPT_INVALID")
    require(digest(path) == journal_sha256, "AUTHORITY_JOURNAL_CHANGED")
    return {"status": "V2_AUTHORITY_HANDOFF_VERIFIED",
            "journal_sha256": journal_sha256,
            "attempt_id": journal["attempt_id"],
            "plan_sha256": plan_hash,
            "package_sha256": runtime["digest"](runtime_directory / "package.json"),
            "database_sha256": plan["database_sha256"],
            "anchor_sha256": receipt["anchor_sha256"],
            "authority_receipt_sha256": receipt["authority_receipt_sha256"],
            "custody_sha256": facts["custody_sha256"],
            "reopened_observation_sha256": journal["reopened_observation_sha256"]}


def execute(directory, *, control, target, evidence, approvals, phases, reconcile):
    """Compose database phases on CI03 under a single exclusive journal lock."""
    with attempt_lock(directory) as verify_lock:
        return _execute(Path(directory), control=control, target=target,
                        evidence=Path(evidence), approvals=approvals, phases=phases,
                        reconcile=reconcile, verify_lock=verify_lock)


def _execute(directory, *, control, target, evidence, approvals, phases,
             reconcile, verify_lock, canonical_inputs=None, runtime_pin=None, phase_approvals=None,
             v2=None):
    path = directory / "offline-journal.json"
    require(not path.exists() and not path.is_symlink(),
            "PRIOR_ATTEMPT_REQUIRES_RECONCILIATION")
    require(set(phases) == set(PHASES) and all(callable(phases[p]) for p in PHASES)
            and (callable(approvals) or (v2 is not None and approvals is None))
            and callable(reconcile), "PHASE_CONTRACT_INVALID")
    phase_callbacks = dict(phases)
    # Only the fixed CI composition supplies these three independently pinned
    # inputs. The legacy synthetic callback entrypoint retains its old format.
    input_sha256 = None
    if canonical_inputs is not None:
        require(set(canonical_inputs) == {directory / name for name in
                ("catalog.json", "acl.json", "scope.json")}
                and all(is_digest(value) for value in canonical_inputs.values()),
                "CANONICAL_INPUTS_INVALID")
        canonical_inputs = dict(canonical_inputs)
        input_sha256 = sha256(canonical({path.name: value for path, value
                                        in canonical_inputs.items()})).hexdigest()
    if runtime_pin is not None:
        require(input_sha256 is not None and is_digest(runtime_pin["inputs_sha256"])
                and runtime_pin["database_inputs_sha256"] == input_sha256,
                "CANONICAL_RUNTIME_PIN_INVALID")
    require(phase_approvals is None or (callable(phase_approvals) and runtime_pin is not None),
            "PHASE_FIXTURE_PROVIDER_INVALID")
    require(v2 is None or (approvals is None and phase_approvals is None
            and runtime_pin is not None and canonical_inputs is not None
            and set(v2) == {"directory", "runtime_directory", "root", "archive", "approval_source"}),
            "V2_MODE_INVALID")
    if v2 is not None:
        require(callable(v2["approval_source"]), "V2_APPROVAL_SOURCE_REQUIRED")
        v2_gate = runpy.run_path(str(OPS / "offline_v2_preflight.py"))
        plan_path = directory / "offline-plan.json"
        plan_raw = private_bytes(plan_path)
        plan = json.loads(plan_raw, object_pairs_hook=unique_pairs)
        v2_gate["validate_plan"](plan)
        plan_sha256 = sha256(plan_raw).hexdigest()
        require(plan["version"] == 2 and plan["evidence_sha256"] == digest(evidence)
                and plan["inputs_sha256"] == runtime_pin["inputs_sha256"], "V2_PLAN_MISMATCH")
        require(Path(v2["directory"]) == directory, "V2_DIRECTORY_MISMATCH")
        gate = v2_gate["load_gate"](Path(v2["root"]))

        def verify_v2_inputs(*, require_empty_anchor=True):
            require(digest(plan_path) == plan_sha256, "V2_PLAN_CHANGED")
            gate["verify_checkout"](Path(v2["root"]), plan["sha"], plan["tree"])
            require(v2_gate["runner_digest"](Path(v2["root"])) == plan["runner_sha256"]
                    and v2_gate["archive_digest"](Path(v2["archive"])) == plan["oci_archive_sha256"],
                    "V2_ARTIFACT_CHANGED")
            prepared = v2_gate["verify_bound_inputs"](
                directory, Path(v2["runtime_directory"]), plan,
                require_empty_anchor=require_empty_anchor)
            require(prepared["database_inputs_sha256"] == input_sha256, "V2_INPUTS_CHANGED")

        verify_v2_inputs()
    raw = private_bytes(evidence)
    evidence_hash = sha256(raw).hexdigest()
    facts = json.loads(raw, object_pairs_hook=unique_pairs)
    # Preserve the original synthetic fixture format. The real artifact bundle
    # does not claim continuity until PostgreSQL admission has been closed.
    fixture_fields = {"version", "custody_sha256", "backup_sha256",
                      "restore_sha256", "no_write_gap"}
    require(isinstance(facts, dict) and type(facts.get("version")) is int,
            "EVIDENCE_INVALID")
    actual_bundle = facts["version"] == 2
    bundle = None
    if actual_bundle:
        require(evidence == directory / "evidence.json", "EVIDENCE_PATH_INVALID")
        bundle = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
        observed, _ = bundle["verify_bundle"](directory, helpers=globals())
        require(facts == observed, "EVIDENCE_INVALID")
    else:
        require(set(facts) == fixture_fields and facts["version"] == 1
                and facts["no_write_gap"] is True
                and all(is_digest(facts[k]) for k in
                        ("custody_sha256", "backup_sha256", "restore_sha256")),
                "EVIDENCE_INVALID")
    require(v2 is None or actual_bundle, "V2_REAL_BUNDLE_REQUIRED")
    fixtures = ({phase: fixture_approval(approvals(phase), phase, evidence_hash)
                 for phase in PHASES} if v2 is None else {})
    if v2 is None:
        require(len({r["comment_id"] for r in fixtures.values()}) == len(PHASES),
                "V2_APPROVAL_REUSED")

    def verify_inputs():
        verify_lock()
        require(digest(evidence) == evidence_hash, "EVIDENCE_CHANGED")
        if canonical_inputs is not None:
            require(all(digest(path) == value for path, value in canonical_inputs.items()),
                    "CANONICAL_INPUT_CHANGED")

    verify_inputs()
    window = WINDOW["OfflineWindow"](control, target, fixture_only=True)
    journal = {
        "version": 3 if v2 is not None else 2,
        "attempt_id": plan["attempt_id"] if v2 is not None else uuid4().hex, "status": "STARTED",
        "phase": "admission", "completed": [], "admission": "CLOSING_UNCONFIRMED",
        "approval_origin": "GITHUB_V2" if v2 is not None else FIXTURE_ORIGIN,
        "production_authorization": False,
        "evidence_sha256": evidence_hash, "evidence": facts,
        "backup_boundary": "PENDING_CLOSURE" if actual_bundle else "SYNTHETIC_UNVERIFIED",
        "approvals": {phase: {**r, "record_sha256": sha256(canonical(r)).hexdigest()}
                      for phase, r in fixtures.items()},
        "started_at": datetime.now(UTC).isoformat(),
    }
    if input_sha256 is not None:
        journal["database_inputs_sha256"] = input_sha256
    if runtime_pin is not None:
        journal["runtime_inputs_sha256"] = runtime_pin["inputs_sha256"]
    if phase_approvals is not None:
        journal["phase_approval_mode"] = "BOUND_CI_FIXTURE"
        journal["phase_approvals"] = {}
    if v2 is not None:
        journal["phase_approval_mode"] = "BOUND_GITHUB_V2_CI_REHEARSAL"
        journal["plan_sha256"] = plan_sha256
        journal["phase_approvals"] = {}
        journal["publication_events"] = {}
    used_ids = {r["comment_id"] for r in fixtures.values()}

    persisted = None

    def verify_journal():
        verify_lock()
        if persisted is None:
            require(not path.exists() and not path.is_symlink(), "JOURNAL_APPEARED")
        else:
            require(private_bytes(path) == persisted, "JOURNAL_CHANGED")

    def save():
        nonlocal persisted
        verify_journal()
        data = canonical(journal) + b"\n"
        persist(path, journal)
        persisted = data
        verify_journal()

    def verify_held():
        verify_inputs()
        verify_journal()
        return window.verify()

    def phase_custody():
        observed = verify_held()
        if bundle is not None:
            spec = json.loads(private_bytes(directory / "stop-spec.json"), object_pairs_hook=unique_pairs)
            require(digest(directory / "stop-spec.json") == facts["stop_spec_sha256"],
                    "PHASE_STOP_SPEC_CHANGED")
            custody_raw = private_bytes(directory / "custody.json")
            require(sha256(custody_raw).hexdigest() == facts["custody_sha256"],
                    "PHASE_CUSTODY_FILE_CHANGED")
            original = json.loads(custody_raw, object_pairs_hook=unique_pairs)["stopped"]
            stopped = bundle["stopped_inventory"](spec)
            require(stopped == original
                    and stopped["stopped_sha256"] == journal["backup_boundary"]["stopped_sha256"],
                    "PHASE_STOPPED_CUSTODY_CHANGED")
            require(verify_held() == observed, "PHASE_CUSTODY_CHANGED")
        return observed

    def verify_v2_phase(phase):
        verify_v2_inputs()
        observation = phase_custody()
        verify_phase_observation(observation, journal["backup_boundary"])
        before = json.loads(private_bytes(directory / "custody.json"), object_pairs_hook=unique_pairs)
        boundary = journal["backup_boundary"]
        require(isinstance(boundary, dict) and boundary["status"] == "BACKUP_BOUNDARY_VERIFIED"
                and sha256(canonical(journal["closure_snapshot"])).hexdigest() == boundary["after_sha256"],
                "V2_BOUNDARY_REQUIRED")
        predecessors = []
        for row in journal["completed"]:
            record = journal["phase_approvals"][row["phase"]]
            predecessors.append({
                "operation": row["phase"], "approval_origin": "GITHUB_V2",
                "comment_id": record["comment_id"],
                "technical_acceptance_id": record["record"]["technical_acceptance_id"],
                "approval_ref": row["approval_ref"], "record_sha256": record["record_sha256"],
                "receipt": row["receipt"], "receipt_sha256": row["receipt_sha256"],
            })
        context = {"version": 1, "attempt_id": journal["attempt_id"],
                   "plan_sha256": plan_sha256, "evidence_sha256": evidence_hash,
                   "runtime_inputs_sha256": runtime_pin["inputs_sha256"],
                   "database_inputs_sha256": input_sha256, "boundary": boundary,
                   "closure_snapshot": journal["closure_snapshot"],
                   "closed_observation": observation, "predecessors": predecessors}
        backup = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
        continuity = backup["verify_continuity"](before["snapshot"], context["closure_snapshot"])
        require({**continuity, "bundle_sha256": backup["seal"](facts),
                 "stopped_sha256": before["stopped"]["stopped_sha256"]} == boundary,
                "V2_BOUNDARY_CHANGED")
        ref = v2_gate["database_phase_reference"](plan, plan_sha256, phase, context)
        journal["active_v2_context"] = context
        journal["active_v2_reference"] = ref
        save()  # Durable evidence precedes any GitHub request or phase mutation.
        artifact = (plan["runner_sha256"] if phase != "authority_apply" else
                    "ghcr.io/escossio/attention-router@sha256:" + plan["oci_manifest_sha256"])
        phase_evidence = {"operation": phase, "approval_ref": ref, "artifact": artifact}

        def publication_preflight():
            verify_held()
            verify_v2_inputs()
            require(journal["active_v2_context"] == context
                    and journal["active_v2_reference"] == ref
                    and phase_custody() == observation, "V2_PUBLICATION_EVIDENCE_CHANGED")
            return dict(phase_evidence)

        def publication_journal(event):
            require(isinstance(event, dict) and event.get("operation") == phase
                    and event.get("state") in {"TECHNICAL_POST_STARTED", "TECHNICAL_POSTED",
                                               "OPERATION_POST_STARTED", "OPERATION_POSTED", "VERIFIED"}
                    and set(event) <= {"operation", "state", "comment_id"},
                    "V2_PUBLICATION_EVENT_INVALID")
            rows = journal["publication_events"].setdefault(phase, [])
            order = ("TECHNICAL_POST_STARTED", "TECHNICAL_POSTED",
                     "OPERATION_POST_STARTED", "OPERATION_POSTED", "VERIFIED")
            require(len(rows) < len(order) and event["state"] == order[len(rows)]
                    and ("comment_id" in event) == (event["state"] in
                    {"TECHNICAL_POSTED", "OPERATION_POSTED", "VERIFIED"}),
                    "V2_PUBLICATION_ORDER_INVALID")
            if "comment_id" in event:
                require(type(event["comment_id"]) is int and event["comment_id"] > 0,
                        "V2_PUBLICATION_COMMENT_INVALID")
            rows.append(dict(event))
            save()

        # The reference is unknowable before the database is actually closed.
        # A separate owner-authorized publisher may supply an ID now; only the
        # canonical GitHub verifier can turn that ID into an accepted record.
        comment_id = v2["approval_source"](
            phase, json.loads(canonical(context)), ref, publication_journal,
            publication_preflight)
        require(type(comment_id) is int and comment_id > 0, "V2_COMMENT_REQUIRED")
        record = v2_gate["verify_operation_record"](
            gate, plan, phase, comment_id, root=Path(v2["root"]),
            archive=Path(v2["archive"]), approval_ref=ref)
        used = {value for predecessor in predecessors for value in
                (predecessor["comment_id"], predecessor["technical_acceptance_id"])}
        require(not used.intersection((comment_id, record["technical_acceptance_id"])),
                "V2_APPROVAL_REUSED")
        for predecessor in predecessors:
            prior = journal["phase_approvals"][predecessor["operation"]]
            v2_gate["recheck_operation_record"](
                gate, plan, predecessor["operation"], prior["comment_id"], prior["record"])
        v2_gate["recheck_operation_record"](gate, plan, phase, comment_id, record)
        require(phase_custody() == observation, "V2_CUSTODY_CHANGED")
        verify_v2_inputs()
        require(datetime.now(UTC) < gate["utc_time"](record["expires_at"]), "V2_APPROVAL_EXPIRED")
        accepted = {"comment_id": comment_id, "approval_ref": ref, "record": record,
                    "record_sha256": sha256(canonical(record)).hexdigest(),
                    "verified_at": datetime.now(UTC).isoformat()}
        journal["phase_approvals"][phase] = accepted
        save()
        return accepted

    verify_inputs()
    save()  # Inputs and the attempt precede closure; V2 records follow live evidence.
    try:
        verify_inputs()
        verify_journal()
        window.close_admission()
        journal["admission"] = "CLOSED_LAST_CONFIRMED"
        save()
        if bundle is not None:
            journal.update(phase="backup_boundary", status="STARTED")
            save()
            if runtime_pin is not None:
                receipt, witness = bundle["verify_boundary"](
                    directory, helpers=globals(), target=target, window=window,
                    expected_facts=facts, include_witness=True)
                require(sha256(canonical(witness)).hexdigest() == receipt["after_sha256"],
                        "CLOSURE_WITNESS_CHANGED")
                journal["backup_boundary"] = receipt
                journal["closure_snapshot"] = witness
            else:
                journal["backup_boundary"] = bundle["verify_boundary"](
                    directory, helpers=globals(), target=target, window=window, expected_facts=facts)
            require(journal["backup_boundary"]["status"] == "BACKUP_BOUNDARY_VERIFIED",
                    "BACKUP_BOUNDARY_REFUSED")
            verify_held()
            save()
        for phase in PHASES:
            verify_held()
            journal.update(phase=phase, status="STARTED")
            if phase_approvals is not None or v2 is not None:
                journal["active_phase_observation"] = phase_custody()
                verify_phase_observation(journal["active_phase_observation"], journal["backup_boundary"])
            if input_sha256 is not None and v2 is None:
                journal["active_fixture_binding"] = fixture_phase_binding(journal, phase)
            save()
            approval = fixtures[phase] if v2 is None else None
            if phase_approvals is not None:
                binding = journal["active_fixture_binding"]
                request = {"operation": phase, "approval_ref": binding,
                           "attempt_id": journal["attempt_id"], "origin": FIXTURE_ORIGIN,
                           "evidence_sha256": evidence_hash,
                           "observation": journal["active_phase_observation"],
                           "predecessors": journal["completed"]}
                decision = phase_approvals(json.loads(canonical(request)))
                accepted_at = datetime.now(UTC)
                approval = fixture_phase_approval(decision, phase, binding, now=accepted_at, used=used_ids)
                require(phase_custody() == journal["active_phase_observation"], "PHASE_CUSTODY_CHANGED")
                accepted = {**approval, "verified_at": accepted_at.isoformat()}
                journal["phase_approvals"][phase] = {**accepted,
                    "record_sha256": sha256(canonical(accepted)).hexdigest()}
                used_ids.add(approval["comment_id"])
                save()
            if v2 is not None:
                approval = verify_v2_phase(phase)

            def phase_held():
                observed = verify_held()
                if phase_approvals is not None:
                    require(observed == journal["active_phase_observation"], "PHASE_CUSTODY_CHANGED")
                    require(datetime.now(UTC) < datetime.fromisoformat(approval["expires_at"]),
                            "PHASE_FIXTURE_APPROVAL_EXPIRED")
                if v2 is not None:
                    require(phase_custody() == journal["active_phase_observation"], "V2_CUSTODY_CHANGED")
                    verify_v2_inputs(require_empty_anchor=phase != "authority_apply"
                                     or not journal.get("authority_mutation_started", False))
                    record = journal["phase_approvals"][phase]["record"]
                    require(datetime.now(UTC) < gate["utc_time"](record["expires_at"]),
                            "V2_APPROVAL_EXPIRED")
                return observed

            phase_held()
            with window.transaction() as connection:
                phase_held()
                if v2 is not None:
                    v2_gate["recheck_operation_record"](
                        gate, plan, phase, approval["comment_id"], approval["record"])
                if v2 is not None and phase == "authority_apply":
                    journal["authority_mutation_started"] = True
                    save()
                result = phase_callbacks[phase](connection, phase_held)
                require(isinstance(result, dict) and result.get("status") == "COMMITTED"
                        and result.get("operation") == phase, "PHASE_RECEIPT_INVALID")
                if input_sha256 is not None:
                    require(result.get("inputs_sha256") == input_sha256,
                            "CANONICAL_RECEIPT_INPUT_MISMATCH")
                # Compute and validate the receipt before the real commit.
                receipt_hash = sha256(canonical(result)).hexdigest()
                phase_held()
            phase_held()
            if phase_approvals is not None or v2 is not None:
                require(phase_custody() == journal["active_phase_observation"], "PHASE_CUSTODY_CHANGED")
                completed_at = datetime.now(UTC)
                if phase_approvals is not None:
                    require(completed_at < datetime.fromisoformat(approval["expires_at"]),
                            "PHASE_FIXTURE_APPROVAL_EXPIRED")
                else:
                    require(completed_at < gate["utc_time"](approval["record"]["expires_at"]),
                            "V2_APPROVAL_EXPIRED")
            journal["completed"].append({
                "phase": phase, "comment_id": approval["comment_id"],
                "approval_ref": approval["approval_ref"],
                "approval_sha256": journal["phase_approvals" if phase_approvals is not None or v2 is not None else
                                           "approvals"][phase]["record_sha256"],
                "receipt_sha256": receipt_hash,
            })
            if input_sha256 is not None:
                if v2 is None:
                    journal["completed"][-1]["fixture_binding_sha256"] = journal.pop("active_fixture_binding")
                journal["completed"][-1]["receipt"] = json.loads(canonical(result))
            if phase_approvals is not None or v2 is not None:
                journal["completed"][-1]["phase_observation"] = journal.pop("active_phase_observation")
                journal["completed"][-1]["completed_at"] = completed_at.isoformat()
            if v2 is not None:
                context = journal.pop("active_v2_context")
                journal["completed"][-1]["phase_context"] = context
                journal["completed"][-1]["phase_context_sha256"] = sha256(
                    canonical(context)).hexdigest()
                journal.pop("active_v2_reference")
            journal["status"] = "IN_PROGRESS"
            save()
        journal.update(phase="reconciliation", status="STARTED")
        save()
        completed = tuple(dict(row) for row in journal["completed"])
        require(reconcile(verify_held, completed) is True, "RECONCILIATION_REFUSED")
        if v2 is not None:
            for completed_phase in PHASES:
                previous = journal["phase_approvals"][completed_phase]
                v2_gate["recheck_operation_record"](
                    gate, plan, completed_phase, previous["comment_id"], previous["record"])
            verify_v2_inputs(require_empty_anchor=False)
        if phase_approvals is not None or v2 is not None:
            require(phase_custody() == completed[-1]["phase_observation"], "PHASE_CUSTODY_CHANGED")
        verify_held()
        # If the command succeeds but its acknowledgment is lost, the durable
        # journal must not claim that admission is closed or that it is open.
        journal.update(phase="reopen", admission="REOPENING_UNCONFIRMED")
        save()
        verify_held()
        reopened = window.reopen_after_reconciliation()
        if runtime_pin is not None:
            verify_reopened_receipt(reopened, journal["backup_boundary"])
            require(window.verify_reopened() == reopened, "REOPEN_OBSERVATION_CHANGED")
            verify_inputs()
            verify_journal()
            journal["reopened_observation"] = json.loads(canonical(reopened))
            journal["reopened_observation_sha256"] = sha256(canonical(reopened)).hexdigest()
        journal.update(phase="reopened", status="COMPLETED", admission="OPEN_CONFIRMED",
                       finished_at=datetime.now(UTC).isoformat())
        save()
        return {"status": "REOPENED", "journal_sha256": digest(path)}
    except BaseException:
        journal["status"] = "UNCONFIRMED"
        # If the on-disk journal has changed, refuse to overwrite the conflicting
        # evidence. Reconciliation is mandatory; never infer or repeat a phase.
        save()
        raise


def fixture_runtime_material(directory, runtime_directory, target_url):
    """Resolve only a disposable runtime package and its exact authority material."""
    from sqlalchemy.engine import make_url

    directory = sealed(directory, directory=True)
    runtime_directory = sealed(runtime_directory, directory=True)
    require(runtime_directory != directory and runtime_directory.is_relative_to(directory),
            "FIXTURE_RUNTIME_OUTSIDE_DIRECTORY")
    runtime = runpy.run_path(str(OPS / "existing_runtime_release.py"))
    package = runtime["read"](runtime_directory / "package.json")
    config = runtime["unescape_interpolation"](
        runtime["read"](runtime_directory / "on.json"))["services"][package["identity"]["service"]]
    declared = [*package["base_files"], *package["secrets"], package["archive"],
                package["gateway"]["source"]]
    declared.extend(m["source"] for m in config.get("volumes", []) if m["type"] == "bind")
    require(all(Path(p).is_absolute() and Path(p).resolve().is_relative_to(directory)
                for p in declared), "FIXTURE_RUNTIME_EXTERNAL_INPUT")
    require(make_url(config["environment"]["DATABASE_URL"]) == target_url,
            "FIXTURE_RUNTIME_DATABASE_MISMATCH")
    preflight = runpy.run_path(str(OPS / "offline_v2_preflight.py"))
    prepared = preflight["prepared_inputs"](directory, runtime_directory)
    authority = runpy.run_path(str(OPS / "existing_context_authority.py"))
    material = authority["authority_inputs"](runtime, runtime_directory, package, require_empty_anchor=True)
    require(material["environment"] == "test", "FIXTURE_RUNTIME_ENVIRONMENT_INVALID")
    return prepared, material


def execute_canonical_fixture(directory, *, control, target, evidence, approvals,
                              key=None, passwords=None, runtime_directory=None, phase_approvals=None,
                              v2=None):
    """Fixed CI-only database composition; no caller-selected phase callbacks.

    Reuses the existing schema/roles/authority primitives. The fixture scope
    and reviewed catalog are private inputs, NOT productive authorization.
    The outer executor still owns every transaction and admission boundary.
    """
    import socket
    from time import monotonic

    require(socket.gethostname().split(".")[0] == "ci03", "CANONICAL_FIXTURE_CI_ONLY")
    require(v2 is None or (approvals is None and phase_approvals is None
            and runtime_directory is not None), "CANONICAL_V2_MODE_INVALID")
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from attention_router.config import settings
    from attention_router.application.context_epoch import ContextEpoch
    from attention_router.application.context_validity import ContextValidity
    from attention_router.infrastructure.context_epoch_durable import DurableEpochAuthority

    url = target.engine.url
    require(settings.app_env == "test" and url.host == "127.0.0.1"
            and url.database == "attention_router_test" and url.username == "ar_test",
            "CANONICAL_FIXTURE_REQUIRED")
    directory = sealed(directory, directory=True)
    root = OPS.parents[1]
    catalog_path, acl_path, scope_path = (directory / name for name in
                                         ("catalog.json", "acl.json", "scope.json"))
    pinned = {path: digest(path) for path in (catalog_path, acl_path, scope_path)}
    catalog = json.loads(private_bytes(catalog_path), object_pairs_hook=unique_pairs)
    acl = json.loads(private_bytes(acl_path), object_pairs_hook=unique_pairs)
    inputs = json.loads(private_bytes(scope_path), object_pairs_hook=unique_pairs)
    require(isinstance(inputs, dict) and set(inputs) == {
        "scope", "indexer_roles", "authority_id", "environment",
    }, "CANONICAL_SCOPE_INVALID")
    scope = inputs["scope"]
    runtime_pin = None
    if runtime_directory is not None:
        require(key is None and passwords is None, "FIXTURE_RUNTIME_AMBIGUOUS_MATERIAL")
        runtime_pin, material = fixture_runtime_material(directory, runtime_directory, url)
        require(material["scope"] == scope and material["authority_id"] == inputs["authority_id"]
                and material["environment"] == inputs["environment"], "FIXTURE_RUNTIME_SCOPE_CHANGED")
        key, passwords, anchor = material["key"], material["passwords"], material["anchor_path"]
    else:
        anchor = directory / "anchor.sqlite"
    require(isinstance(scope, dict) and set(scope) == {
        "tenant_id", "owner_id", "binding_id", "account", "start",
    } and isinstance(key, bytes) and len(key) >= 32, "CANONICAL_SCOPE_INVALID")
    passwords = dict(passwords)
    require(not anchor.exists() and not anchor.is_symlink(), "CANONICAL_ANCHOR_ALREADY_EXISTS")
    schema = runpy.run_path(str(OPS / "release_schema.py"))
    roles = runpy.run_path(str(OPS / "release_roles.py"))
    plan = runpy.run_path(str(OPS / "role_plan.py"))
    audit = runpy.run_path(str(OPS / "audit_live_readonly.py"))
    review = runpy.run_path(str(OPS / "preflight_review.py"))
    authority = runpy.run_path(str(OPS / "existing_context_authority.py"))
    names = authority["role_names"](scope)
    require(set(passwords) == set(names), "CANONICAL_CREDENTIALS_INVALID")
    args = dict(tenant=scope["tenant_id"], owner=scope["owner_id"], account=scope["account"],
                legacy_manifest=acl, indexer_roles=inputs["indexer_roles"])
    ddl = plan["generate"](**args)
    plan["generate_rollback"](**args)  # Preserve the canonical inverse contract.
    input_sha256 = sha256(canonical({path.name: value for path, value in pinned.items()})).hexdigest()
    if runtime_pin is not None:
        runtime_directory = Path(runtime_directory)
        runtime_helpers = runpy.run_path(str(OPS / "existing_runtime_release.py"))
        runtime_package = runtime_helpers["read"](runtime_directory / "package.json")
        runtime_files = {runtime_directory / name: digest(runtime_directory / name)
                         for name in ("package.json", "state.json", "on.json", "off.json")}
        for name in ("on.json", "off.json"):
            require(runtime_files[runtime_directory / name] == runtime_package["files"][name],
                    "CANONICAL_RUNTIME_CHANGED")
        runtime_state = runtime_helpers["read"](runtime_directory / "state.json")
        require(runtime_state["state"] == "PREPARED" and runtime_state["attempts"] == []
                and runtime_state["package_sha256"] == runtime_files[runtime_directory / "package.json"],
                "CANONICAL_RUNTIME_CHANGED")
        combined = {path.name: value for path, value in pinned.items()}
        combined["runtime_package"] = runtime_files[runtime_directory / "package.json"]
        require(sha256(canonical(combined)).hexdigest() == runtime_pin["inputs_sha256"]
                and runtime_pin["database_inputs_sha256"] == input_sha256,
                "CANONICAL_RUNTIME_CHANGED")

    def check(held):
        require(all(digest(path) == value for path, value in pinned.items()), "CANONICAL_INPUT_CHANGED")
        if runtime_pin is not None:
            require(all(digest(path) == expected for path, expected in runtime_files.items()),
                    "CANONICAL_RUNTIME_CHANGED")
            observed = authority["authority_inputs"](runtime_helpers, runtime_directory, runtime_package)
            require(observed == material, "CANONICAL_AUTHORITY_MATERIAL_CHANGED")
        return held()

    def check_legacy(connection):
        observed = plan["audit_catalog"](connection, legacy_roles=acl["roles"])
        require(all(observed["tables"][table]["roles"] == acl["tables"][table]["roles"]
                    for table in acl["tables"]), "CANONICAL_LEGACY_ACL_CHANGED")
        for name in names:
            roles["_verify_effective_privileges"](connection, name, reader=name == names[0], plan=plan)
        return observed

    def schema_apply(connection, held):
        check(held)
        info = schema["baseline"](connection)
        require(info["revision"] == "0067_vector_lock_order" and info["fence_table_count"] == 0,
                "CANONICAL_BASELINE_INVALID")
        schema["verify_snapshot"](connection, root=root, acl_path=acl_path, catalog_path=catalog_path)
        schema["_preflight_running_writers"](connection)
        check(held)
        started = monotonic()
        revision = schema["_migrate_in_transaction"](connection, root=root, action="apply")
        check(held)
        require(monotonic() - started <= 45, "CANONICAL_SCHEMA_DURATION_EXCEEDED")
        return {"status": "COMMITTED", "operation": "schema_apply", "revision": revision,
                "inputs_sha256": input_sha256}

    def roles_apply(connection, held):
        check(held)
        current = audit["snapshot"](connection)
        require(current["schema_revision"] == roles["EXPECTED_REVISION"]
                and all(current[name] == catalog[name] for name in (
                    "contact_columns", "contact_indexes", "vector_policies", "roles",
                    "memberships", "effective_access_roles", "extensions", "column_acls")),
                "CANONICAL_SCHEMA_OR_LEGACY_CATALOG_CHANGED")
        require(plan["audit_catalog"](connection, legacy_roles=acl["roles"]) == acl,
                "CANONICAL_LEGACY_ACL_CHANGED")
        result = review["evaluate"](current, acl, root=root, revision=roles["EXPECTED_REVISION"])
        require(result["status"] == "PASS_FOR_DISPOSABLE_REHEARSAL" and not result["blockers"],
                "CANONICAL_ROLE_REVIEW_REFUSED")
        roles["_review_rollback_state"](connection)
        require(not connection.execute(text("SELECT rolname FROM pg_roles WHERE rolname=ANY(:roles)"),
                                       {"roles": list(names)}).all(), "CANONICAL_ROLES_ALREADY_PRESENT")
        schema["_preflight_running_writers"](connection)
        check(held)
        started = roles["_execute_role_ddl"](connection, ddl=ddl, names=names, plan=plan, action="apply")
        check_legacy(connection)
        check(held)
        require(monotonic() - started <= 45, "CANONICAL_ROLES_DURATION_EXCEEDED")
        return {"status": "COMMITTED", "operation": "roles_apply",
                "legacy_acl_preserved": True, "inputs_sha256": input_sha256}

    def authority_apply(connection, held):
        check(held)
        transaction = connection.get_transaction()
        with Session(bind=connection, join_transaction_mode="rollback_only") as session, session.begin():
            receipt = authority["provision"](
                session, scope=scope, anchor_path=anchor, authority_id=inputs["authority_id"],
                environment=inputs["environment"], key=key, passwords=passwords, held=lambda: check(held),
            )
            session.flush()
        require(connection.get_transaction() is transaction and transaction.is_active,
                "CANONICAL_OUTER_TRANSACTION_CHANGED")
        require(receipt["status"] == "PROVISIONED", "CANONICAL_AUTHORITY_REFUSED")
        check(held)
        return {"status": "COMMITTED", "operation": "authority_apply",
                "authority_receipt_sha256": sha256(canonical(receipt)).hexdigest(),
                "inputs_sha256": input_sha256,
                **({"anchor_sha256": sha256(sealed(anchor).read_bytes()).hexdigest()}
                   if runtime_pin is not None else {})}

    def reconcile(held, completed):
        check(held)
        require([row["phase"] for row in completed] == list(PHASES), "CANONICAL_PHASES_INCOMPLETE")
        with target.begin():
            require(schema["baseline"](target)["revision"] == roles["EXPECTED_REVISION"],
                    "CANONICAL_SCHEMA_RESULT_INVALID")
            require(target.execute(text("SELECT tenant_id,enabled FROM andy_context_fenced_tenants")).all()
                    == [(scope["tenant_id"], True)], "CANONICAL_FENCE_RESULT_INVALID")
            for table in ("context_consent_scopes", "context_source_consents"):
                require(target.scalar(text(f"SELECT count(*) FROM public.{table}")) == 0,
                        "CANONICAL_UNEXPECTED_CONSENT")
            check_legacy(target)
            with Session(bind=target, join_transaction_mode="rollback_only") as session, session.begin():
                context = ContextValidity(
                    session, tenant_id=scope["tenant_id"], binding_id=scope["binding_id"],
                    owner_human_identity_id=scope["owner_id"], source_account=scope["account"],
                    start=datetime.fromisoformat(scope["start"]), now=datetime.now(UTC),
                    source_allowed=lambda *a, **kw: False,
                )
                durable = DurableEpochAuthority(anchor, authority_id=inputs["authority_id"], key=key)
                epoch = ContextEpoch(durable, authority_id=inputs["authority_id"],
                                     environment=inputs["environment"], key=key)
                require(epoch.token(context).revision == 0, "CANONICAL_EPOCH_RECONCILIATION_REFUSED")
            if runtime_pin is not None:
                require(sha256(sealed(anchor).read_bytes()).hexdigest()
                        == completed[-1]["receipt"]["anchor_sha256"], "CANONICAL_ANCHOR_CHANGED")
            check(held)
        return True

    with attempt_lock(directory) as verify_lock:
        if runtime_pin is not None:
            check(verify_lock)
            require(not anchor.exists() and not anchor.is_symlink(), "CANONICAL_ANCHOR_ALREADY_EXISTS")
        return _execute(directory, control=control, target=target, evidence=Path(evidence),
                        approvals=approvals, phases={"schema_apply": schema_apply,
                        "roles_apply": roles_apply, "authority_apply": authority_apply},
                        reconcile=reconcile, verify_lock=verify_lock, canonical_inputs=pinned,
                        runtime_pin=runtime_pin, phase_approvals=phase_approvals, v2=v2)


def execute_canonical_v2_rehearsal(directory, *, control, target, runtime_directory,
                                   archive, approval_source):
    """CI03 disposable database only; consume existing V2 records, never publish.

    The caller must supply a prepared runtime package, real backup bundle and
    independently issued phase records. This cannot operate on the live DB.
    """
    directory = sealed(directory, directory=True)
    return execute_canonical_fixture(
        directory, control=control, target=target, evidence=directory / "evidence.json",
        approvals=None, runtime_directory=runtime_directory,
        v2={"directory": directory, "runtime_directory": Path(runtime_directory),
            "root": OPS.parents[1], "archive": Path(archive),
            "approval_source": approval_source})
