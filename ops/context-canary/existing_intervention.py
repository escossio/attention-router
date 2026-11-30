"""One sealed, resumable existing-Andy intervention; never issues approvals.

A private manifest binds packages, code and inherited configuration. Each private
phase input binds that manifest and the existing independent GitHub approval.
Missing future evidence stops before mutation. STARTED/UNCERTAIN never resumes.
Authority runs in its own process, before any global Settings can be imported.
Operational rollback keeps schema0072, maintenance hooks, grants and history.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
from uuid import uuid4

# The promotion gate requires a completely clean checkout, including ignored
# files. Read-only module loading must not create bytecode in that checkout.
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops/context-canary"
RUNTIME = runpy.run_path(str(OPS / "existing_runtime_release.py"))
FAILURES = runpy.run_path(str(OPS / "existing_failure_receipt.py"))
read, write, digest, private = (RUNTIME[n] for n in ("read", "write", "digest", "private"))
APPLY = ("maintenance_apply", "schema_apply", "roles_apply", "runtime_apply", "authority_apply", "canary_enable", "gate_release")
ROLLBACK = ("gate_hold", "canary_disable", "authority_disable", "runtime_rollback", "gate_release")
SCRIPTS = ("existing_intervention.py", "existing_writer_release.py", "existing_runtime_release.py",
           "existing_context_authority.py", "existing_operation_records.py", "prepare_existing_phase.py",
           "restore_existing_backup_worker.py", "execute_existing_window.py",
           "release_schema.py", "release_roles.py", "verify_github_promotion.py",
           "existing_worker_stop.py", "existing_writer_custody.py", "existing_writers.py", "existing_gate_access.py",
           "existing_failure_receipt.py")
CODE = tuple("ops/context-canary/" + name for name in SCRIPTS) + (
    "attention_router/infrastructure/maintenance_gate.py", "attention_router/infrastructure/worker_shutdown.py",)
HEX = re.compile(r"[0-9a-f]{64}\Z")
LOCAL_FAILURES = {
    "INTERVENTION_CHILD_RECEIPT_INVALID": "CHILD_RECEIPT_VALIDATION",
    "INTERVENTION_PHASE_POSTCONDITION_INVALID": "PHASE_RESULT_VALIDATION",
    "INTERVENTION_CHILD_FAILURE_RECEIPT_WITH_SUCCESS": "PHASE_RESULT_VALIDATION",
}


def require(value, reason):
    if not value:
        raise ValueError("INTERVENTION_" + reason)


def sealed(entry):
    require(isinstance(entry, dict) and set(entry) == {"path", "sha256"}, "FILE_REFERENCE_INVALID")
    require(isinstance(entry["sha256"], str) and HEX.fullmatch(entry["sha256"]), "DIGEST_INVALID")
    path = private(entry["path"])
    require(digest(path) == entry["sha256"], "FILE_CHANGED")
    return path


def load(directory):
    private(directory, directory=True)
    manifest = read(directory / "manifest.json")
    require(set(manifest) == {"version", "root", "python", "code", "maintenance", "runtime", "environment", "publication"}, "MANIFEST_INVALID")
    require(manifest["version"] == 1 and manifest["root"] == str(ROOT), "ROOT_MISMATCH")
    require(manifest["python"] == str(Path(sys.executable).absolute()), "INTERPRETER_MISMATCH")
    require(set(manifest["code"]) == set(CODE), "CODE_SET_INVALID")
    for name, value in manifest["code"].items():
        require(HEX.fullmatch(value) and digest(ROOT / name) == value, "CODE_CHANGED")
    for name in ("maintenance", "runtime"):
        item = manifest[name]
        require(set(item) == {"directory", "sha256"}, "PACKAGE_REFERENCE_INVALID")
        path = private(item["directory"], directory=True)
        require(digest(private(path / "package.json")) == item["sha256"], "PACKAGE_CHANGED")
    sealed(manifest["publication"])
    runtime = read(Path(manifest["runtime"]["directory"]) / "package.json")
    require(runtime.get("maintenance") == {"directory": manifest["maintenance"]["directory"],
                                            "package_sha256": manifest["maintenance"]["sha256"]}, "PACKAGES_NOT_LINKED")
    env = read(sealed(manifest["environment"]))
    require(isinstance(env, dict) and env.get("APP_ENV") == "production" and env.get("DATABASE_URL"), "PRODUCTION_ENVIRONMENT_REQUIRED")
    require(all(isinstance(k, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", k) and isinstance(v, str)
                and not k.startswith(("PYTHON", "LD_")) and k not in {
                    "PATH", "HOME", "BASH_ENV", "ENV", "SHELLOPTS", "IFS"} for k, v in env.items()), "ENVIRONMENT_INVALID")
    maintenance = read(Path(manifest["maintenance"]["directory"]) / "package.json")
    require(env.get("ANDY_MAINTENANCE_GATE_DIR") == maintenance["gate_directory"]
            and env.get("ANDY_MAINTENANCE_GATE_UID") == str(maintenance["gate_uid"]), "GATE_CONFIGURATION_MISMATCH")
    gate_env = RUNTIME["GATE_ACCESS"]["environment"](maintenance)
    for key in ("ANDY_MAINTENANCE_GATE_GID", "ANDY_MAINTENANCE_GATE_ALLOWED_UIDS"):
        require(env.get(key) == gate_env.get(key), "GATE_CONFIGURATION_MISMATCH")
    return manifest, env


def new_state(manifest_hash):
    return {"version": 1, "manifest_sha256": manifest_hash, "apply": [], "rollback": [], "binding": None}


def validate_journal(state, manifest_hash):
    require(set(state) == {"version", "manifest_sha256", "apply", "rollback", "binding"}
            and state["version"] == 1 and state["manifest_sha256"] == manifest_hash, "JOURNAL_MISMATCH")
    for mode, phases in (("apply", APPLY), ("rollback", ROLLBACK)):
        records = state[mode]
        require(isinstance(records, list) and len(records) <= len(phases), "JOURNAL_INVALID")
        for index, record in enumerate(records):
            require(record.get("phase") == phases[index] and record.get("status") == "COMPLETED"
                    and isinstance(record.get("receipt"), dict), "UNCERTAIN_PHASE_REQUIRES_RECONCILIATION")
    require(not state["rollback"] or len(state["apply"]) == len(APPLY), "ROLLBACK_REQUIRES_COMPLETED_APPLY")


class ChildRefused(ValueError):
    """Bounded process outcome, never child output or arbitrary exception text."""

    def __init__(self, returncode=None):
        super().__init__("INTERVENTION_CHILD_REFUSED")
        self.returncode = returncode


class FailurePersistenceRefused(RuntimeError):
    """No success may be emitted when the uncertain journal cannot persist."""


def command(args, env):
    try:
        completed = subprocess.run([str(v) for v in args], cwd=ROOT, env=env, capture_output=True, timeout=600)
    except (subprocess.TimeoutExpired, OSError):
        raise ChildRefused() from None
    if completed.returncode != 0:
        raise ChildRefused(completed.returncode)
    try:
        value = json.loads(completed.stdout)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("INTERVENTION_CHILD_RECEIPT_INVALID") from None
    require(isinstance(value, dict), "CHILD_RECEIPT_INVALID")
    return value


def verified_failure_reference(manifest, manifest_hash, row, approval):
    """Read only the fixed origin file; never follow a reference from stdout."""
    directory = Path(manifest["maintenance"]["directory"])
    path = directory / "failure-reference.json"
    require(path.lstat().st_nlink == 1, "FAILURE_REFERENCE_LINKED")
    reference = read(path)
    receipt = FAILURES["verify_reference"](reference,
        expected_directory=directory, expected_phase=row["phase"],
        expected_manifest_sha256=manifest_hash,
        expected_package_sha256=manifest["maintenance"]["sha256"],
        expected_comment_id=approval["comment_id"], expected_attempt_id=row["attempt_id"])
    return reference, receipt


def capture_failure(manifest, manifest_hash, row, approval, error, *, context_ready):
    """Attach origin evidence without turning a failure into a success receipt."""
    row["failure_status"] = "DIAGNOSTIC_UNAVAILABLE"
    row["failure_code"] = "CONTEXT_PERSISTENCE_REFUSED" if not context_ready else "ORIGIN_RECEIPT_UNAVAILABLE"
    # Only exact built-in errors with literal codes emitted by this module are
    # eligible. Arbitrary text, subclasses and child diagnostics are excluded.
    if type(error) is ValueError and str(error) in LOCAL_FAILURES:
        row["local_failure_code"] = str(error)
        row["local_failure_substep"] = LOCAL_FAILURES[str(error)]
    if isinstance(error, ChildRefused) and type(error.returncode) is int and -255 <= error.returncode <= 255:
        row["child_returncode"] = error.returncode
        if error.returncode == FAILURES["PERSISTENCE_EXIT"]:
            row["failure_code"] = "ORIGIN_PERSISTENCE_REFUSED"
            row["persistence_code"] = "ORIGIN_PERSISTENCE_REFUSED"
    if not context_ready:
        return
    try:
        reference, receipt = verified_failure_reference(manifest, manifest_hash, row, approval)
    except FileNotFoundError:
        return
    except Exception:
        row["failure_code"] = "ORIGIN_RECEIPT_VERIFICATION_REFUSED"
        return
    row.update(failure_status="ORIGIN_RECEIPT_VERIFIED", failure_ref=reference,
               failure_code=receipt["guard_code"], failure_substep=receipt["substep"])
    if row.get("child_returncode") == FAILURES["PERSISTENCE_EXIT"]:
        # A durable origin receipt does not assert that the writer journal also
        # persisted. Keep the separately observed persistence refusal explicit.
        row["failure_status"] = "ORIGIN_VERIFIED_PERSISTENCE_REFUSED"


def gate_for(manifest):
    module = runpy.run_path(str(ROOT / "attention_router/infrastructure/maintenance_gate.py"))
    package = read(Path(manifest["maintenance"]["directory"]) / "package.json")
    require(digest(Path(manifest["maintenance"]["directory"]) / "package.json")
            == manifest["maintenance"]["sha256"], "PACKAGE_CHANGED")
    access = RUNTIME["GATE_ACCESS"]
    access["join_operator_group"](package)
    return module["MaintenanceGate"](package["gate_directory"], **access["policy"](package))


def binding_path(directory, manifest, mode):
    return (Path(manifest["maintenance"]["directory"]) / "maintenance-binding.json" if mode == "apply"
            else directory / "rollback-binding.json")


def phase_input(directory, phase, manifest_hash, *, draft=False):
    path = directory / ("drafts" if draft else "approvals") / (phase + ".json")
    if not path.exists():
        return None
    data = read(path)
    fields = {"manifest_sha256", "operation", "approval_ref", "inputs"} | (set() if draft else {"comment_id"})
    require(set(data) == fields
            and data["manifest_sha256"] == manifest_hash and data["operation"] == phase, "APPROVAL_BINDING_INVALID")
    require((draft or (type(data["comment_id"]) is int and data["comment_id"] > 0))
            and isinstance(data["approval_ref"], str) and HEX.fullmatch(data["approval_ref"]), "APPROVAL_INVALID")
    wanted = ({"catalog", "acl", "approval"} if phase == "schema_apply" else
              {"catalog", "acl", "approval", "scope"} if phase == "roles_apply" else set())
    require(isinstance(data["inputs"], dict) and set(data["inputs"]) == wanted, "APPROVAL_INPUTS_INVALID")
    for item in data["inputs"].values():
        sealed(item)
    if wanted:
        approval = read(Path(data["inputs"]["approval"]["path"]))
        require(approval.get("approval_ref") == data["approval_ref"] and approval.get("operation") == phase,
                "APPROVAL_REFERENCE_MISMATCH")
    return data


def arguments(manifest, phase, approval, binding):
    prefix = [manifest["python"]]
    runtime = Path(manifest["runtime"]["directory"])
    if phase == "maintenance_apply":
        return [*prefix, OPS / "existing_writer_release.py", phase, "--package", manifest["maintenance"]["directory"],
                "--github-comment-id", approval["comment_id"]]
    if phase in {"schema_apply", "roles_apply"}:
        name = "release_schema.py" if phase == "schema_apply" else "release_roles.py"
        args = [*prefix, OPS / name, "apply", "--root", ROOT, "--github-comment-id", approval["comment_id"]]
        for key, item in approval["inputs"].items():
            args += ["--" + key, item["path"]]
        return args
    script = "existing_context_authority.py" if phase.startswith("authority_") else "existing_runtime_release.py"
    return [*prefix, OPS / script, phase, runtime, "--binding", binding, "--comment-id", approval["comment_id"]]


def verify_ref(manifest, phase, approval, binding):
    if phase == "maintenance_apply":
        module = runpy.run_path(str(OPS / "existing_writer_release.py"))
        expected = module["approval_ref"](Path(manifest["maintenance"]["directory"]), phase)
    elif phase in {"schema_apply", "roles_apply"}:
        # Same canonical private binding as schema_approval_ref; no Settings import.
        record = read(Path(approval["inputs"]["approval"]["path"]))
        content = {k: v for k, v in record.items() if k != "approval_ref"}
        expected = sha256(json.dumps(content, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    else:
        expected = RUNTIME["authorization_ref"](Path(manifest["runtime"]["directory"]), phase, binding) if not phase.startswith("authority_") else sha256(RUNTIME["canonical"]({
            "package": manifest["runtime"]["sha256"], "operation": phase, "maintenance": read(binding)})).hexdigest()
    require(expected == approval["approval_ref"], "APPROVAL_REFERENCE_MISMATCH")


def prove(manifest, state, mode, env):
    """Observe live sealed runtime; completed local receipts alone cannot resume."""
    runtime_dir = Path(manifest["runtime"]["directory"])
    package, runtime_state = RUNTIME["check"](runtime_dir)
    done = {row["phase"] for row in state[mode]}
    if mode == "apply":
        expected = "ON" if "canary_enable" in done else "OFF" if "runtime_apply" in done else "PREPARED"
    else:
        expected = "ROLLED_BACK" if "runtime_rollback" in done else "OFF" if "canary_disable" in done else "ON"
    require(runtime_state["state"] == expected, "RUNTIME_RECEIPT_MISMATCH")
    if state["apply"]:
        installed, _ = RUNTIME["maintenance_receipt"](package)
        require(installed["state"] == "APPLIED", "MAINTENANCE_RECEIPT_MISMATCH")
        maintenance_dir = Path(manifest["maintenance"]["directory"])
        maintenance = read(maintenance_dir / "package.json")
        receipt = read(maintenance_dir / "installed-receipt.json")
        for item in maintenance["components"]:
            if item["component"] == "api":
                continue  # Runtime check above verifies the replaced API.
            live = RUNTIME["inspect_container"](item["identity"]["name"])
            require(not live["State"].get("Paused") and live["Id"] == receipt["instances"][item["component"]]["id"]
                    and live["Image"] == item["baseline_image"] and RUNTIME["identity"](live) == item["identity"], "WRITER_CHANGED")
            RUNTIME["verify_service"](live, read(maintenance_dir / item["component"] / "after.json"), item["identity"]["service"])
            for name, hashes in item["outputs"].items():
                target = "/runner.py" if name == "runner.py" else "/app/" + name
                actual = RUNTIME["command"](["docker", "exec", live["Id"], "sha256sum", target]).decode().split()[0]
                require(actual == hashes["after"], "WRITER_SOURCE_CHANGED")
    if "authority_apply" in {r["phase"] for r in state["apply"]}:
        authority = read(runtime_dir / "authority-state.json")
        expected = "DISABLED" if "authority_disable" in done else "PROVISIONED"
        require(authority.get("state") == expected and authority.get("package_sha256") == manifest["runtime"]["sha256"], "AUTHORITY_RECEIPT_MISMATCH")
    if state["binding"]:
        sealed(state["binding"])
    # Schema/role success comes only from a zero-exit existing privileged CLI
    # receipt recorded before advancing. A crash before that write stays refused.


def publication_phase(directory, operation):
    """Trusted publisher callback; caller holds this intervention's lock."""
    directory = Path(directory)
    manifest, env = load(directory)
    manifest_hash = digest(directory / "manifest.json")
    state = read(directory / "state.json") if (directory / "state.json").exists() else new_state(manifest_hash)
    validate_journal(state, manifest_hash)
    mode = "apply" if operation in APPLY else "rollback"
    phases = APPLY if mode == "apply" else ROLLBACK
    require(operation not in {"gate_hold", "gate_release"} and len(state[mode]) < len(phases)
            and phases[len(state[mode])] == operation, "PUBLICATION_PHASE_ORDER_INVALID")
    require(mode != "rollback" or len(state["apply"]) == len(APPLY), "ROLLBACK_REQUIRES_COMPLETED_APPLY")
    require(mode != "apply" or not state["rollback"], "APPLY_AFTER_ROLLBACK_REFUSED")
    prove(manifest, state, mode, env)
    draft = phase_input(directory, operation, manifest_hash, draft=True)
    require(draft is not None, "ACTUAL_PHASE_EVIDENCE_REQUIRED")
    binding = binding_path(directory, manifest, mode)
    verify_ref(manifest, operation, draft, binding)
    if operation != "maintenance_apply":
        with gate_for(manifest).verify_maintenance_hold(read(binding)) as held:
            held()
    if operation == "schema_apply":
        require(read(Path(draft["inputs"]["approval"]["path"])).get("maintenance_gate") == read(binding), "SCHEMA_HOLD_MISMATCH")
    if operation in {"schema_apply", "roles_apply", "maintenance_apply"}:
        artifact = read(Path(manifest["maintenance"]["directory"]) / "package.json")["source_digest"]
    else:
        artifact = read(Path(manifest["runtime"]["directory"]) / "package.json")["artifact"]
    return {"operation": operation, "approval_ref": draft["approval_ref"], "artifact": artifact}


def record_publication(directory, operation, comment_id):
    """Called only after publisher has verified the real V2 record; no ID inference."""
    directory = Path(directory)
    require(type(comment_id) is int and comment_id > 0, "REAL_COMMENT_ID_REQUIRED")
    publication_phase(directory, operation)
    path = directory / "approvals" / (operation + ".json")
    require(not path.exists(), "PUBLICATION_ALREADY_RECORDED")
    private(path.parent, directory=True)
    draft = phase_input(directory, operation, digest(directory / "manifest.json"), draft=True)
    write(path, {**draft, "comment_id": comment_id})
    return {"status": "RECORDED", "operation": operation}


def release_gate(manifest, state, mode, binding):
    gate = gate_for(manifest)
    require(len(state[mode]) == len(APPLY if mode == "apply" else ROLLBACK) - 1, "PHASE_ORDER_INVALID")
    schema = next(row for row in state["apply"] if row["phase"] == "schema_apply")
    require(schema["receipt"].get("status") == "SCHEMA_RELEASE_COMMITTED"
            and schema["receipt"].get("revision") == "0072_context_index_fence", "SCHEMA_PROOF_REQUIRED")
    current = gate.status()
    require(current["execution_state"] in ({"COMPLETED"} if mode == "apply" else {None}), "GATE_EXECUTION_UNCERTAIN")
    with gate.verify_maintenance_hold(read(binding)) as held:
        held()
    value = read(binding)
    gate.release_maintenance(value["window"], value["hold"], reconciled=mode == "apply")
    result = gate.resume(value["window"])
    require(result["state"] == "RUNNING", "GATE_RESUME_UNCONFIRMED")
    return {"status": "RUNNING", "schema": "0072_context_index_fence", "history": "PRESERVED"}


def execute(directory, mode, authorization, *, failure_attempt_id=None):
    require(mode in {"apply", "rollback"}, "MODE_INVALID")
    with RUNTIME["locked"](directory):
        manifest, configured = load(directory)
        manifest_hash = digest(directory / "manifest.json")
        require(authorization == manifest_hash, "EXPLICIT_MANIFEST_AUTHORIZATION_REQUIRED")
        attempt_id = failure_attempt_id or uuid4().hex
        require(isinstance(attempt_id, str) and re.fullmatch(r"[0-9a-f]{32}", attempt_id), "FAILURE_ATTEMPT_INVALID")
        env = {"PATH": str(Path(manifest["python"]).parent) + ":/usr/bin:/bin", "PYTHONPATH": str(ROOT),
               "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(Path.home()), **configured}
        state_path = directory / "state.json"
        state = read(state_path) if state_path.exists() else new_state(manifest_hash)
        validate_journal(state, manifest_hash)
        for records in (state["apply"], state["rollback"]):
            for record in records:
                if record.get("input_sha256"):
                    require(digest(private(directory / "approvals" / (record["phase"] + ".json"))) == record["input_sha256"],
                            "CONSUMED_APPROVAL_CHANGED")
        require(mode != "apply" or not state["rollback"], "APPLY_AFTER_ROLLBACK_REFUSED")
        require(mode != "rollback" or len(state["apply"]) == len(APPLY), "ROLLBACK_REQUIRES_COMPLETED_APPLY")
        phases = APPLY if mode == "apply" else ROLLBACK
        while len(state[mode]) < len(phases):
            phase = phases[len(state[mode])]
            load(directory)
            prove(manifest, state, mode, env)
            binding = binding_path(directory, manifest, mode)
            approval = None if phase in {"gate_hold", "gate_release"} else phase_input(directory, phase, manifest_hash)
            if approval is None and phase not in {"gate_hold", "gate_release"}:
                return {"status": "AWAITING_EXISTING_PHASE_APPROVAL", "phase": phase, "authorized_for_next": False}
            if approval:
                verify_ref(manifest, phase, approval, binding)
                if phase == "schema_apply":
                    require(read(Path(approval["inputs"]["approval"]["path"])).get("maintenance_gate") == read(binding), "SCHEMA_HOLD_MISMATCH")
            row = {"phase": phase, "status": "STARTED", "receipt": {},
                   "input_sha256": digest(directory / "approvals" / (phase + ".json")) if approval else None}
            if phase == "maintenance_apply":
                row["attempt_id"] = attempt_id
            state[mode].append(row)
            try:
                write(state_path, state)
            except BaseException:
                raise FailurePersistenceRefused("INTERVENTION_START_JOURNAL_PERSISTENCE_REFUSED") from None
            context_ready = False
            try:
                if phase == "gate_hold":
                    gate = gate_for(manifest)
                    window = gate.request_drain()["window"]
                    gate.wait_drained(window, 30)
                    hold = gate.claim_maintenance(window)
                    write(binding, {"gate_id": gate.status()["gate_id"], "window": window,
                                    "hold": hold, "participants": gate.status()["participants"]})
                    receipt = {"status": "HELD"}
                elif phase == "gate_release":
                    # The pending row is excluded from the completed-prefix proof.
                    receipt = release_gate(manifest, {**state, mode: state[mode][:-1]}, mode, binding)
                else:
                    child_env = dict(env)
                    if phase == "maintenance_apply":
                        context = FAILURES["create_context"](Path(manifest["maintenance"]["directory"]),
                            phase=phase, manifest_sha256=manifest_hash,
                            package_sha256=manifest["maintenance"]["sha256"],
                            comment_id=approval["comment_id"], attempt_id=attempt_id)
                        context_ready = True
                        child_env["ANDY_OPERATION_FAILURE_CONTEXT"] = str(context)
                    if phase == "schema_apply":
                        child_env["ANDY_SCHEMA_RELEASE_EXPLICIT"] = "SCHEMA_ONLY_NO_TENANT"
                    if phase == "roles_apply":
                        child_env["ANDY_ROLES_RELEASE_EXPLICIT"] = "ROLES_ONLY_NO_TENANT"
                    if phase == "roles_apply":
                        with gate_for(manifest).verify_maintenance_hold(read(binding)) as held:
                            held()
                            receipt = command(arguments(manifest, phase, approval, binding), child_env)
                            held()
                    else:
                        receipt = command(arguments(manifest, phase, approval, binding), child_env)
                    if phase == "maintenance_apply":
                        failure_path = Path(manifest["maintenance"]["directory"]) / "failure-receipt.json"
                        require(not failure_path.exists() and not failure_path.is_symlink(),
                                "CHILD_FAILURE_RECEIPT_WITH_SUCCESS")
                    if phase == "schema_apply":
                        require(receipt.get("revision") == "0072_context_index_fence", "SCHEMA_POSTCONDITION_INVALID")
                    if phase == "roles_apply":
                        require(receipt.get("schema") == "0072_context_index_fence", "ROLES_POSTCONDITION_INVALID")
                if phase in {"maintenance_apply", "gate_hold"}:
                    state["binding"] = {"path": str(binding), "sha256": digest(private(binding))}
                expected = {"maintenance_apply": "APPLIED", "schema_apply": "SCHEMA_RELEASE_COMMITTED",
                            "roles_apply": "ROLE_RELEASE_COMMITTED", "runtime_apply": "OFF",
                            "authority_apply": "PROVISIONED", "canary_enable": "ON", "canary_disable": "OFF",
                            "authority_disable": "DISABLED", "runtime_rollback": "ROLLED_BACK",
                            "gate_hold": "HELD", "gate_release": "RUNNING"}[phase]
                require(receipt.get("status") == expected, "PHASE_POSTCONDITION_INVALID")
                row.update(status="COMPLETED", receipt=receipt)
                write(state_path, state)
            except BaseException as error:
                row["status"] = "UNCERTAIN"
                if phase == "maintenance_apply":
                    capture_failure(manifest, manifest_hash, row, approval, error, context_ready=context_ready)
                try:
                    write(state_path, state)
                except BaseException:
                    raise FailurePersistenceRefused("INTERVENTION_FAILURE_JOURNAL_PERSISTENCE_REFUSED") from None
                raise
        return {"status": "APPLIED" if mode == "apply" else "ROLLED_BACK", "schema": "0072_context_index_fence", "history": "PRESERVED"}


def execute_offline_database_fixture(directory, *, runtime_directory, control, target, approvals,
                                     phase_approvals=None):
    """Compose the fixed CI database path with the existing API handoff review.

    This is not a CLI or production entrypoint. It neither stops nor starts
    services, uses no real V2 authorization, and cannot replace the missing
    native integrated proof. The underlying executor retains its CI guards.
    """
    import socket

    require(socket.gethostname().split(".")[0] == "ci03", "OFFLINE_FIXTURE_REQUIRED")
    from attention_router.config import settings

    require(settings.app_env == "test", "OFFLINE_FIXTURE_REQUIRED")
    directory = Path(directory)
    executor = runpy.run_path(str(OPS / "execute_offline_database.py"))
    result = executor["execute_canonical_fixture"](
        directory, control=control, target=target, evidence=directory / "evidence.json",
        approvals=approvals, runtime_directory=runtime_directory, phase_approvals=phase_approvals)
    require(result["status"] == "REOPENED", "OFFLINE_DATABASE_NOT_REOPENED")
    review = RUNTIME["review_offline_fixture_handoff"](
        Path(runtime_directory), database_directory=directory, journal_sha256=result["journal_sha256"])
    require(review["status"] == "OFFLINE_FIXTURE_PACKAGE_REVIEW_ONLY"
            and review["runtime_authority_bound"] is True
            and review["runtime_authorized"] is False
            and review["production_authorization"] is False,
            "OFFLINE_FIXTURE_HANDOFF_REFUSED")
    if phase_approvals is not None:
        require(review.get("phase_approval_mode") == "BOUND_CI_FIXTURE",
                "OFFLINE_PHASE_APPROVAL_HANDOFF_REFUSED")
    baseline = None
    if review["boundary_status"] == "BACKUP_BOUNDARY_VERIFIED":
        baseline = RUNTIME["review_offline_stopped_baseline"](
            Path(runtime_directory), database_directory=directory, evidence_sha256=review["evidence_sha256"])
        require(baseline["status"] == "STOPPED_BASELINE_REVIEW_ONLY"
                and baseline["database_sha256"] == review["reopened_database_sha256"]
                and baseline["stopped_inventory_sha256"] == review["stopped_inventory_sha256"]
                and baseline["runtime_authorized"] is False
                and baseline["production_authorization"] is False,
                "OFFLINE_BASELINE_HANDOFF_MISMATCH")
    else:
        require(review["boundary_status"] == "SYNTHETIC_UNVERIFIED", "OFFLINE_BOUNDARY_UNKNOWN")
    return {**review, "status": "OFFLINE_FIXTURE_DATABASE_HANDOFF_REVIEWED",
            "stopped_baseline_review": baseline,
            "next_operation": "runtime_apply", "next_operation_authorized": False}


def execute_offline_database_v2_rehearsal(directory, *, runtime_directory, control,
                                         target, archive, authorization_path,
                                         publish=False):
    """Compose real V2 publication with the CI03-only disposable DB executor.

    No production CLI uses this entrypoint. A dry run must stop before closing
    admission because an unpublished approval cannot be consumed afterward.
    """
    import socket
    from attention_router.config import settings

    require(socket.gethostname().split(".")[0] == "ci03" and settings.app_env == "test",
            "OFFLINE_V2_REHEARSAL_CI_ONLY")
    require(publish is True, "OFFLINE_V2_PUBLICATION_AUTHORIZATION_REQUIRED")
    directory, runtime_directory = Path(directory), Path(runtime_directory)
    records = runpy.run_path(str(OPS / "existing_operation_records.py"))
    offline_plan, _, _, _, _ = records["offline_database_preflight"](
        directory, authorization_path, archive, runtime_directory)
    baseline = RUNTIME["review_offline_stopped_baseline"](
        runtime_directory, database_directory=directory,
        evidence_sha256=offline_plan["evidence_sha256"])
    require(baseline["status"] == "STOPPED_BASELINE_REVIEW_ONLY"
            and baseline["database_sha256"] == offline_plan["database_sha256"]
            and baseline["runtime_authorized"] is False,
            "OFFLINE_V2_API_CUSTODY_CHANGED")

    def approval_source(operation, context, approval_ref, journal, preflight):
        result = records["offline_database_phase"](
            directory=directory, runtime_directory=runtime_directory,
            authorization_path=authorization_path, archive=archive,
            operation=operation, context=context, approval_ref=approval_ref,
            journal=journal, preflight=preflight, publish=True)
        require(result["status"] == "VERIFIED", "OFFLINE_V2_PUBLICATION_UNCONFIRMED")
        return result["comment_id"]

    executor = runpy.run_path(str(OPS / "execute_offline_database.py"))
    result = executor["execute_canonical_v2_rehearsal"](
        directory, control=control, target=target, runtime_directory=runtime_directory,
        archive=archive, approval_source=approval_source)
    require(result["status"] == "REOPENED", "OFFLINE_V2_DATABASE_NOT_REOPENED")
    return {**result, "next_operation": "runtime_apply",
            "next_operation_authorized": False, "production_authorization": False}


def plan(directory):
    manifest, _ = load(directory)
    hash_value = digest(directory / "manifest.json")
    state = read(directory / "state.json") if (directory / "state.json").exists() else new_state(hash_value)
    validate_journal(state, hash_value)
    return {"status": "CHECK_ONLY_NO_MUTATION", "manifest_sha256": hash_value,
            "apply": APPLY, "rollback": ROLLBACK, "completed_apply": len(state["apply"]),
            "completed_rollback": len(state["rollback"]), "authorized": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "check", "apply", "rollback"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--authorize-manifest")
    parser.add_argument("--failure-attempt-id")
    args = parser.parse_args()
    try:
        result = plan(args.directory) if args.action in {"plan", "check"} else execute(
            args.directory, args.action, args.authorize_manifest, failure_attempt_id=args.failure_attempt_id)
        print(json.dumps(result, sort_keys=True))
    except FailurePersistenceRefused:
        print("EXISTING_INTERVENTION_FAILURE_PERSISTENCE_REFUSED", file=sys.stderr)
        raise SystemExit(FAILURES["PERSISTENCE_EXIT"]) from None
    except BaseException:
        raise SystemExit("EXISTING_INTERVENTION_REFUSED") from None
