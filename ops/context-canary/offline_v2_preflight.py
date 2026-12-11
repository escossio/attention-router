"""Read-only V2 authorization adapter for a sealed offline database plan.

This does not publish records, change admission, execute SQL or authorize a
productive window by itself. The future operational coordinator must establish
actual writer custody, verified backup/restore and exclusive database custody.
The CI-only executor continues to reject productive authorization records.
"""
from copy import deepcopy
import json
from datetime import UTC, datetime, timedelta
from hashlib import file_digest, sha256
from pathlib import Path
import re
import runpy

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops/context-canary"
PHASES = ("schema_apply", "roles_apply", "authority_apply")
PROFILE = "existing-offline-database-v1"
HELPERS = runpy.run_path(str(OPS / "execute_offline_database.py"))
PLAN_FIELDS = {
    "version", "profile", "attempt_id", "sha", "tree", "pr",
    "database_sha256", "evidence_sha256", "runner_sha256",
    "oci_manifest_sha256", "oci_image_id", "oci_archive_sha256",
}


def require(ok, code):
    if not ok:
        raise RuntimeError("OFFLINE_V2_" + code)


def utc_now():
    return datetime.now(UTC)


def load_gate(root):
    return runpy.run_path(str(root / "ops/context-canary/verify_github_promotion.py"))


def runner_digest(root):
    records = runpy.run_path(str(root / "ops/context-canary/existing_operation_records.py"))
    return records["source_digest"](root)


def hex_value(value, size):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{" + str(size) + "}", value) is not None


def archive_digest(path):
    path = HELPERS["sealed"](path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def prepared_inputs(directory, runtime_directory, *, require_empty_anchor=True,
                    allow_applied_off=False):
    """Pin reviewable inputs BEFORE custody; this is not a window receipt."""
    directory = HELPERS["sealed"](directory, directory=True)
    runtime_directory = HELPERS["sealed"](runtime_directory, directory=True)
    def read(path):
        return json.loads(HELPERS["private_bytes"](path), object_pairs_hook=HELPERS["unique_pairs"])

    pins = {name: HELPERS["digest"](directory / name)
            for name in ("catalog.json", "acl.json", "scope.json")}
    database_inputs_sha256 = sha256(HELPERS["canonical"](pins)).hexdigest()
    scope = read(directory / "scope.json")
    require(isinstance(scope, dict) and set(scope) == {
        "scope", "indexer_roles", "authority_id", "environment"}, "SCOPE_INVALID")
    owner = scope["scope"]
    require(isinstance(owner, dict) and set(owner) == {
        "tenant_id", "owner_id", "binding_id", "account", "start"}
        and all(isinstance(v, str) and v for v in owner.values()), "SCOPE_INVALID")
    package_path = runtime_directory / "package.json"
    package_raw = HELPERS["private_bytes"](package_path)
    package = json.loads(package_raw, object_pairs_hook=HELPERS["unique_pairs"])
    require(package.get("version") == 1 and package.get("directory") == str(runtime_directory)
            and package.get("maintenance") is None, "OFFLINE_RUNTIME_PACKAGE_REQUIRED")
    files = package.get("files")
    required = {"before.json", "off.json", "on.json", "rollback-evidence.json",
                "rollback-evidence.log", "gateway-before.conf", "gateway-on.conf"}
    require(isinstance(files, dict) and required <= set(files), "RUNTIME_FILES_MISSING")
    for name, expected in files.items():
        require(Path(name).name == name and hex_value(expected, 64)
                and archive_digest(runtime_directory / name) == expected, "RUNTIME_FILE_CHANGED")
    runtime = runpy.run_path(str(OPS / "existing_runtime_release.py"))
    checked, state = runtime["check_package"](runtime_directory)
    require(checked == package and
            ((state["state"] == "PREPARED" and state["attempts"] == []) or
             (allow_applied_off and state["state"] == "OFF" and
              [row.get("operation") for row in state["attempts"]] == ["runtime_apply"])),
            "RUNTIME_PREPARATION_STATE_INVALID")
    require(runtime["digest"](package["gateway"]["source"]) == package["gateway"]["baseline_sha256"],
            "RUNTIME_GATEWAY_BASELINE_REQUIRED")
    service = package["identity"]["service"]
    off, on = (read(runtime_directory / name) for name in ("off.json", "on.json"))
    runtime["require_active_configuration"](on, service)
    off_env = off["services"][service]["environment"]
    on_env = on["services"][service]["environment"]
    require(all(str(off_env.get(flag, "")).lower() == "false" for flag in runtime["FLAGS"]),
            "RUNTIME_OFF_FLAGS_INVALID")
    normalized_on = deepcopy(on)
    for flag in runtime["FLAGS"]:
        normalized_on["services"][service]["environment"][flag] = off_env[flag]
    require(normalized_on == off, "RUNTIME_OFF_ON_DRIFT")
    bindings = {
        "COGNITIVE_RUNTIME_CANARY_TENANT_ID": owner["tenant_id"],
        "PERSISTENT_MEMORY_CANARY_BINDING_ID": owner["binding_id"],
        "STAGED_CONTEXT_CANARY_OWNER_ID": owner["owner_id"],
        "STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT": owner["account"],
        "OWNER_DIRECT_TEXT_START_AT": owner["start"],
        "CONTEXT_EPOCH_AUTHORITY_ID": scope["authority_id"],
        "CONTEXT_EPOCH_ENVIRONMENT": scope["environment"],
    }
    require(all(off_env.get(k) == v and on_env.get(k) == v for k, v in bindings.items()),
            "RUNTIME_OWNER_SCOPE_MISMATCH")
    authority = runpy.run_path(str(OPS / "existing_context_authority.py"))
    authority_material = authority["authority_inputs"](
        runtime, runtime_directory, package, require_empty_anchor=require_empty_anchor)
    require(authority_material["scope"] == owner
            and authority_material["authority_id"] == scope["authority_id"]
            and authority_material["environment"] == scope["environment"],
            "RUNTIME_AUTHORITY_SCOPE_MISMATCH")
    pins["runtime_package"] = sha256(package_raw).hexdigest()
    require(HELPERS["digest"](package_path) == pins["runtime_package"], "RUNTIME_PACKAGE_CHANGED")
    require(all(HELPERS["digest"](directory / name) == pins[name]
                for name in ("catalog.json", "acl.json", "scope.json")), "INPUT_CHANGED")
    return {"status": "PREPARED_INPUTS_ONLY",
            "inputs_sha256": sha256(HELPERS["canonical"](pins)).hexdigest(),
            "database_inputs_sha256": database_inputs_sha256,
            "custody_verified": False, "production_authorization": False,
            "source_sha": package["sha"], "artifact": package["artifact"],
            "image_id": package["candidate_image"], "archive_sha256": package["archive_sha256"]}


def verify_bound_inputs(directory, runtime_directory, plan, *, require_empty_anchor=True,
                        allow_applied_off=False):
    """Bind post-stop artifact files, but do not assert live custody or closure."""
    prepared = prepared_inputs(directory, runtime_directory,
                               require_empty_anchor=require_empty_anchor,
                               allow_applied_off=allow_applied_off)
    require(prepared["inputs_sha256"] == plan["inputs_sha256"]
            and prepared["source_sha"] == plan["sha"]
            and prepared["artifact"] == "ghcr.io/escossio/attention-router@sha256:" + plan["oci_manifest_sha256"]
            and prepared["image_id"] == "sha256:" + plan["oci_image_id"]
            and prepared["archive_sha256"] == plan["oci_archive_sha256"], "PREPARED_INPUTS_CHANGED")
    def read(name):
        return json.loads(HELPERS["private_bytes"](directory / name),
                          object_pairs_hook=HELPERS["unique_pairs"])
    evidence = read("evidence.json")
    require(isinstance(evidence, dict) and type(evidence.get("version")) is int
            and evidence["version"] == 2 and evidence.get("no_write_gap") == "PENDING_CLOSURE",
            "BOUND_EVIDENCE_REQUIRED")
    backup = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
    observed, custody = backup["verify_artifacts"](directory, helpers=HELPERS)
    require(observed == evidence, "BOUND_ARTIFACT_CHANGED")
    database = custody["snapshot"]["database"]
    require(isinstance(database, dict) and set(database) == {"system_id", "database", "oid"}
            and sha256(HELPERS["canonical"](database)).hexdigest() == plan["database_sha256"],
            "DATABASE_BINDING_MISMATCH")
    require(HELPERS["digest"](directory / "evidence.json") == plan["evidence_sha256"]
            and HELPERS["digest"](directory / "custody.json") == evidence["custody_sha256"],
            "BOUND_ARTIFACT_CHANGED")
    return prepared


def approval_reference(plan_sha256, operation):
    require(hex_value(plan_sha256, 64) and operation in PHASES, "REFERENCE_INVALID")
    return sha256(HELPERS["canonical"]({
        "version": 1, "profile": PROFILE, "plan_sha256": plan_sha256,
        "operation": operation,
    })).hexdigest()


def verify_operation_record(gate, plan, operation, comment_id, *, root, archive, approval_ref):
    """Shared record verifier, not a permission to execute an operation.

    The caller must derive approval_ref from the actual phase evidence and
    recheck local custody/inputs at the execution boundary. The batch preflight
    below intentionally uses its original plan-only reference.
    """
    operations = PHASES + ("runtime_apply", "canary_enable", "canary_disable",
                           "authority_disable", "runtime_rollback")
    require(operation in operations and type(comment_id) is int and comment_id > 0
            and hex_value(approval_ref, 64), "OPERATION_REFERENCE_INVALID")
    uses_runner = operation in ("schema_apply", "roles_apply")
    expected_digest = plan["runner_sha256"] if uses_runner else plan["oci_manifest_sha256"]
    artifact = expected_digest if uses_runner else gate["IMAGE"] + "@sha256:" + expected_digest
    record = gate["verify"](
        comment_id, operation, root, artifact, archive=None if uses_runner else archive,
        approval_ref=approval_ref, return_record=True, runtime_profile="existing-api")
    fields = gate["V2_OPERATION_FIELDS"] | (set() if uses_runner else {"oci_image_id"})
    require(isinstance(record, dict) and set(record) == fields
            and type(record["version"]) is int and record["version"] == 2
            and record["record_type"] == "operation_authorization"
            and record["mode"] == gate["SINGLE_OWNER_MODE"]
            and record["operation"] == operation and record["gate"] == gate["OPERATIONS"][operation]
            and record["pr"] == plan["pr"] and record["sha"] == plan["sha"]
            and record["artifact_sha256"] == expected_digest and record["approval_ref"] == approval_ref
            and type(record["technical_acceptance_id"]) is int
            and record["technical_acceptance_id"] > 0
            and record["technical_acceptance_id"] != comment_id
            and hex_value(record["technical_acceptance_sha256"], 64)
            and utc_now() < gate["utc_time"](record["expires_at"]), "RECORD_MISMATCH")
    if not uses_runner:
        require(record["oci_image_id"] == "sha256:" + plan["oci_image_id"], "IMAGE_CHANGED")
    return json.loads(HELPERS["canonical"](record))


def recheck_operation_record(gate, plan, operation, comment_id, record):
    """Re-read the two original GitHub records; do not renew an approval."""
    comment = gate["github"](f"issues/comments/{comment_id}")
    technical = gate["github"](f"issues/comments/{record['technical_acceptance_id']}")
    original = {k: record[k] for k in gate["V2_OPERATION_FIELDS"]}
    require(comment.get("id") == comment_id
            and technical.get("id") == record["technical_acceptance_id"]
            and gate["approval_record"](comment, operation, utc_now()) == original
            and sha256(technical["body"].encode()).hexdigest() == record["technical_acceptance_sha256"],
            "RECORD_CHANGED")
    acceptance = gate["record_body"](technical)
    require(acceptance.get("tree") == plan["tree"], "TREE_CHANGED")
    gate["immutable_comment_window"](technical, acceptance, utc_now(), timedelta(hours=24))


def validate_plan(plan):
    require(isinstance(plan, dict) and type(plan.get("version")) is int
            and plan["version"] in (1, 2)
            and set(plan) == PLAN_FIELDS | ({"inputs_sha256"} if plan["version"] == 2 else set())
            and plan["profile"] == PROFILE
            and hex_value(plan["attempt_id"], 32)
            and all(hex_value(plan[k], 40) for k in ("sha", "tree"))
            and type(plan["pr"]) is int and plan["pr"] > 0
            and all(hex_value(plan[k], 64) for k in (
                "database_sha256", "evidence_sha256", "runner_sha256",
                "oci_manifest_sha256", "oci_image_id", "oci_archive_sha256")),
            "PLAN_INVALID")

def database_phase_reference(plan, plan_hash, operation, context):
    """Derive a V2 reference from a closed-window evidence record.

    This checks consistency, NOT provenance or live custody. A trusted
    coordinator must derive and observe the context itself. Never accept
    a CI fixture journal as a real operation authorization.
    """
    validate_plan(plan)
    require(plan["version"] == 2 and hex_value(plan_hash, 64)
            and operation in PHASES, "PHASE_REFERENCE_INVALID")
    require(isinstance(context, dict) and set(context) == {
        "version", "attempt_id", "plan_sha256", "evidence_sha256",
        "runtime_inputs_sha256", "database_inputs_sha256", "boundary",
        "closure_snapshot", "closed_observation", "predecessors",
    } and type(context["version"]) is int and context["version"] == 1
            and context["attempt_id"] == plan["attempt_id"]
            and context["plan_sha256"] == plan_hash
            and context["evidence_sha256"] == plan["evidence_sha256"]
            and context["runtime_inputs_sha256"] == plan["inputs_sha256"]
            and hex_value(context["database_inputs_sha256"], 64), "PHASE_CONTEXT_INVALID")
    boundary = context["boundary"]
    require(isinstance(boundary, dict) and set(boundary) == {
        "status", "scope", "closure_xid_advance", "other_backends", "active_claims",
        "database_sha256", "before_sha256", "after_sha256", "bundle_sha256", "stopped_sha256",
    } and boundary["status"] == "BACKUP_BOUNDARY_VERIFIED"
            and boundary["scope"] == "TRANSACTIONAL_DURABLE_STATE_AND_SEQUENCE_STATE"
            and boundary["database_sha256"] == plan["database_sha256"]
            and all(hex_value(boundary[k], 64) for k in
                    ("before_sha256", "after_sha256", "bundle_sha256", "stopped_sha256"))
            and all(type(boundary[k]) is int and boundary[k] == n for k, n in
                    (("closure_xid_advance", 1), ("other_backends", 0), ("active_claims", 0))),
            "PHASE_BOUNDARY_INVALID")
    witness = context["closure_snapshot"]
    require(isinstance(witness, dict)
            and sha256(HELPERS["canonical"](witness)).hexdigest() == boundary["after_sha256"],
            "PHASE_CLOSURE_WITNESS_CHANGED")
    observed = context["closed_observation"]
    require(isinstance(observed, dict) and set(observed) == {
        "admission_open", "other_backends", "prepared_transactions",
        "pinned_backend", "database_sha256",
    } and observed["admission_open"] is False and observed["pinned_backend"] is True
            and observed["database_sha256"] == plan["database_sha256"]
            and all(type(observed[k]) is int and observed[k] == 0
                    for k in ("other_backends", "prepared_transactions")), "PHASE_EXCLUSION_INVALID")
    previous = context["predecessors"]
    require(isinstance(previous, list)
            and [row.get("operation") for row in previous] == list(PHASES[:PHASES.index(operation)]),
            "PHASE_ORDER_INVALID")
    used = set()
    for index, row in enumerate(previous):
        require(set(row) == {"operation", "approval_origin", "comment_id", "technical_acceptance_id",
                            "approval_ref", "record_sha256", "receipt", "receipt_sha256"}
                and row["approval_origin"] == "GITHUB_V2"
                and all(type(row[k]) is int and row[k] > 0 for k in ("comment_id", "technical_acceptance_id"))
                and row["comment_id"] != row["technical_acceptance_id"]
                and not used.intersection((row["comment_id"], row["technical_acceptance_id"]))
                and all(hex_value(row[k], 64) for k in ("approval_ref", "record_sha256", "receipt_sha256")),
                "PHASE_PREDECESSOR_INVALID")
        used.update((row["comment_id"], row["technical_acceptance_id"]))
        # The preceding phase must have been bound to its own exact prefix.
        prior_context = {**context, "predecessors": previous[:index]}
        require(row["approval_ref"] == database_phase_reference(plan, plan_hash, row["operation"], prior_context),
                "PHASE_PREDECESSOR_REFERENCE_CHANGED")
        receipt = row["receipt"]
        require(isinstance(receipt, dict) and receipt.get("status") == "COMMITTED"
                and receipt.get("operation") == row["operation"]
                and receipt.get("inputs_sha256") == context["database_inputs_sha256"]
                and sha256(HELPERS["canonical"](receipt)).hexdigest() == row["receipt_sha256"],
                "PHASE_PREDECESSOR_RECEIPT_CHANGED")
        if row["operation"] == "schema_apply":
            require(receipt.get("revision") == "0072_context_index_fence", "PHASE_SCHEMA_REQUIRED")
        if row["operation"] == "roles_apply":
            require(receipt.get("legacy_acl_preserved") is True, "PHASE_ACL_REQUIRED")
    return sha256(HELPERS["canonical"]({
        "version": 1, "profile": "existing-offline-v2-database-phase",
        "operation": operation, "context": context,
    })).hexdigest()


def review_database_phase(directory, *, root, archive, runtime_directory, operation, comment_id):
    """Review one existing V2 record against the sealed phase context.

    No publication or database/service calls. The result cannot authorize
    mutation: neither the provenance of predecessor receipts nor ongoing
    exclusive custody is established by a static review.
    """
    root = Path(root)
    require(root == ROOT, "CHECKOUT_REQUIRED")
    directory = HELPERS["sealed"](directory, directory=True)
    plan_path = directory / "offline-plan.json"
    context_path = directory / "offline-phase-context.json"
    raw = HELPERS["private_bytes"](plan_path)
    plan_hash = sha256(raw).hexdigest()
    plan = json.loads(raw, object_pairs_hook=HELPERS["unique_pairs"])
    context_raw = HELPERS["private_bytes"](context_path)
    context_hash = sha256(context_raw).hexdigest()
    context = json.loads(context_raw, object_pairs_hook=HELPERS["unique_pairs"])
    ref = database_phase_reference(plan, plan_hash, operation, context)
    gate = load_gate(root)

    def check():
        require(HELPERS["digest"](plan_path) == plan_hash
                and HELPERS["digest"](context_path) == context_hash, "PHASE_FILES_CHANGED")
        gate["verify_checkout"](root, plan["sha"], plan["tree"])
        require(runner_digest(root) == plan["runner_sha256"]
                and archive_digest(archive) == plan["oci_archive_sha256"], "PHASE_ARTIFACT_CHANGED")
        prepared = verify_bound_inputs(directory, runtime_directory, plan)
        require(prepared["database_inputs_sha256"] == context["database_inputs_sha256"],
                "PHASE_INPUTS_CHANGED")
        # Recompute continuity from the two actual recorded snapshots.
        # This still does not attest the current state of a live backend.
        def read(name):
            return json.loads(HELPERS["private_bytes"](directory / name),
                              object_pairs_hook=HELPERS["unique_pairs"])
        facts, custody = read("evidence.json"), read("custody.json")
        backup = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
        reconstructed = backup["verify_continuity"](custody["snapshot"], context["closure_snapshot"])
        require({**reconstructed, "bundle_sha256": backup["seal"](facts),
                 "stopped_sha256": custody["stopped"]["stopped_sha256"]} == context["boundary"],
                "PHASE_BOUNDARY_CHANGED")

    check()
    record = verify_operation_record(gate, plan, operation, comment_id, root=root,
                                     archive=Path(archive), approval_ref=ref)
    used = {row[k] for row in context["predecessors"] for k in
            ("comment_id", "technical_acceptance_id")}
    require(not used.intersection((comment_id, record["technical_acceptance_id"])), "PHASE_APPROVAL_REUSED")
    recheck_operation_record(gate, plan, operation, comment_id, record)
    check()
    require(utc_now() < gate["utc_time"](record["expires_at"]), "RECORD_EXPIRED")
    return {"status": "VERIFIED_PHASE_RECORD_REVIEW_ONLY", "operation": operation,
            "attempt_id": plan["attempt_id"], "plan_sha256": plan_hash,
            "phase_context_sha256": context_hash, "approval_ref": ref,
            "comment_id": comment_id, "record_sha256": sha256(HELPERS["canonical"](record)).hexdigest(),
            "custody_verified": False, "predecessor_provenance_verified": False,
            "production_authorization": False}


def verify_plan(directory, *, root, archive, comment_ids, runtime_directory=None):
    """Verify real origin via the existing verifier; return read-only evidence."""
    root = Path(root)
    require(root == ROOT, "CHECKOUT_REQUIRED")
    directory = HELPERS["sealed"](directory, directory=True)
    plan_path = directory / "offline-plan.json"
    evidence_path = directory / "evidence.json"
    raw = HELPERS["private_bytes"](plan_path)
    plan_hash = sha256(raw).hexdigest()
    plan = json.loads(raw, object_pairs_hook=HELPERS["unique_pairs"])
    validate_plan(plan)
    require(isinstance(comment_ids, dict) and set(comment_ids) == set(PHASES)
            and all(type(i) is int and i > 0 for i in comment_ids.values())
            and len(set(comment_ids.values())) == len(PHASES), "COMMENTS_INVALID")
    require((plan["version"] == 1 and runtime_directory is None)
            or (plan["version"] == 2 and runtime_directory is not None
                and hex_value(plan["inputs_sha256"], 64)), "BOUND_PLAN_INVALID")
    ids = dict(comment_ids)
    archive = Path(archive)
    gate = load_gate(root)

    def verify_inputs():
        require(HELPERS["digest"](plan_path) == plan_hash, "PLAN_CHANGED")
        require(HELPERS["digest"](evidence_path) == plan["evidence_sha256"], "EVIDENCE_CHANGED")
        gate["verify_checkout"](root, plan["sha"], plan["tree"])
        require(runner_digest(root) == plan["runner_sha256"], "RUNNER_CHANGED")
        require(archive_digest(archive) == plan["oci_archive_sha256"], "ARCHIVE_CHANGED")
        if plan["version"] == 2:
            return verify_bound_inputs(directory, runtime_directory, plan)

    verify_inputs()
    verified = {}
    for phase in PHASES:
        verified[phase] = verify_operation_record(
            gate, plan, phase, ids[phase], root=root, archive=archive,
            approval_ref=approval_reference(plan_hash, phase))

    technical_ids = {r["technical_acceptance_id"] for r in verified.values()}
    require(len(technical_ids) == len(PHASES) and not technical_ids.intersection(ids.values()),
            "ACCEPTANCE_REUSED")
    # The full verifier rechecks both records, policy and checks per operation.
    # Recheck the records together at the final boundary, without issuing or
    # renewing approvals, to catch an earlier phase edited during preflight.
    for phase, record in verified.items():
        recheck_operation_record(gate, plan, phase, ids[phase], record)

    bound = verify_inputs()
    require(all(utc_now() < gate["utc_time"](r["expires_at"]) for r in verified.values()),
            "RECORD_EXPIRED")
    return {
        "status": "VERIFIED_PREFLIGHT_ONLY", "profile": PROFILE,
        "plan_sha256": plan_hash, "attempt_id": plan["attempt_id"],
        "database_sha256": plan["database_sha256"], "evidence_sha256": plan["evidence_sha256"],
        "source_sha": plan["sha"], "source_tree": plan["tree"], "approval_origin": "GITHUB_V2",
        "production_authorization": False,
        "custody_verified": False,
        **({"inputs_sha256": plan["inputs_sha256"],
            "database_inputs_sha256": bound["database_inputs_sha256"]} if bound is not None else {}),
        "approvals": {phase: {"comment_id": ids[phase], "record": r,
                             "record_sha256": sha256(HELPERS["canonical"](r)).hexdigest()}
                      for phase, r in verified.items()},
    }
