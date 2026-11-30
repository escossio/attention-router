"""Synthetic coordinator invariants; no Docker, DB, GitHub or real credentials."""

from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intervention", ROOT / "ops/context-canary/existing_intervention.py")
ops = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ops)


@pytest.fixture
def harness(tmp_path, monkeypatch):
    directory = tmp_path / "intervention"
    directory.mkdir(mode=0o700)
    (directory / "approvals").mkdir(mode=0o700)
    maintenance = tmp_path / "maintenance"
    maintenance.mkdir(mode=0o700)
    ops.write(maintenance / "package.json", {"synthetic": True})
    manifest = {"python": "/usr/bin/python3", "maintenance": {"directory": str(maintenance),
                "sha256": ops.digest(maintenance / "package.json")},
                "runtime": {"directory": str(tmp_path / "runtime")}}
    ops.write(directory / "manifest.json", {"synthetic": True})
    manifest_hash = ops.digest(directory / "manifest.json")
    binding = {"gate_id": "a" * 32, "window": "b" * 32, "hold": "c" * 32, "participants": ["api-http"]}
    ops.write(maintenance / "maintenance-binding.json", binding)
    approval = directory / "schema.json"
    ops.write(approval, {"maintenance_gate": binding})
    seen = []
    monkeypatch.setattr(ops, "load", lambda _: (manifest, {}))
    monkeypatch.setattr(ops, "prove", lambda *a: None)
    monkeypatch.setattr(ops, "verify_ref", lambda *a: None)
    # This harness replaces the operational child entirely. The real private
    # root-owned receipt transport is exercised separately below and in CI.
    def context(folder, **values):
        path = folder / "failure-context.json"
        ops.write(path, {"version": 1, **values})
        return path
    monkeypatch.setitem(ops.FAILURES, "create_context", context)
    def phase_input(directory, phase, manifest_hash, **kwargs):
        path = directory / "approvals" / (phase + ".json")
        ops.write(path, {"synthetic": phase})
        return {"comment_id": 1, "inputs": {"approval": {"path": str(approval)}}}
    monkeypatch.setattr(ops, "phase_input", phase_input)
    monkeypatch.setattr(ops, "arguments", lambda manifest, phase, approval, binding: [phase])
    statuses = dict(zip(ops.APPLY[:-1], ("APPLIED", "SCHEMA_RELEASE_COMMITTED", "ROLE_RELEASE_COMMITTED", "OFF", "PROVISIONED", "ON")))
    statuses.update(canary_disable="OFF", authority_disable="DISABLED", runtime_rollback="ROLLED_BACK")
    def command(args, env):
        phase = args[0]
        seen.append(phase)
        return {"status": statuses[phase], "revision": "0072_context_index_fence", "schema": "0072_context_index_fence"}
    monkeypatch.setattr(ops, "command", command)
    def release(*args):
        seen.append("gate_release")
        return {"status": "RUNNING"}
    monkeypatch.setattr(ops, "release_gate", release)
    @contextmanager
    def hold(_):
        yield lambda: None
    gate = SimpleNamespace(verify_maintenance_hold=hold,
        request_drain=lambda: seen.append("gate_hold") or {"window": "d" * 32},
        wait_drained=lambda *a: None, claim_maintenance=lambda _: "e" * 32,
        status=lambda: {"gate_id": "a" * 32, "participants": ["api-http"]})
    monkeypatch.setattr(ops, "gate_for", lambda _: gate)
    return directory, manifest_hash, seen


def test_apply_and_operational_rollback_order_preserve_schema_and_hooks(harness):
    directory, digest, seen = harness
    assert ops.execute(directory, "apply", digest)["status"] == "APPLIED"
    assert seen == list(ops.APPLY)
    assert ops.execute(directory, "rollback", digest)["status"] == "ROLLED_BACK"
    assert seen == [*ops.APPLY, *ops.ROLLBACK]
    assert all("schema_rollback" != phase and "maintenance_rollback" != phase for phase in seen)


def test_roles_child_runs_under_parent_hold_with_group_policy(harness, monkeypatch):
    directory, digest, _ = harness
    original_load, original_gate, original_command = ops.load, ops.gate_for, ops.command
    held = []
    group_env = {"ANDY_MAINTENANCE_GATE_GID": "28428", "ANDY_MAINTENANCE_GATE_ALLOWED_UIDS": "0,10001"}
    monkeypatch.setattr(ops, "load", lambda path: (original_load(path)[0], group_env))
    @contextmanager
    def hold(_):
        held.append(True)
        try:
            yield lambda: None
        finally:
            held.pop()
    def gate(manifest):
        value = original_gate(manifest)
        value.verify_maintenance_hold = hold
        return value
    monkeypatch.setattr(ops, "gate_for", gate)
    def command(args, env):
        if args[0] == "roles_apply":
            assert held == [True]
            assert all(env[key] == value for key, value in group_env.items())
        if args[0] == "maintenance_apply":
            assert not held
        return original_command(args, env)
    monkeypatch.setattr(ops, "command", command)
    assert ops.execute(directory, "apply", digest)["status"] == "APPLIED"


def test_missing_later_approval_stops_before_mutation_and_resumes_completed_prefix(harness, monkeypatch):
    directory, digest, seen = harness
    actual = ops.phase_input
    monkeypatch.setattr(ops, "phase_input", lambda directory, phase, hash: None if phase == "roles_apply" else actual(directory, phase, hash))
    assert ops.execute(directory, "apply", digest)["phase"] == "roles_apply"
    assert seen == ["maintenance_apply", "schema_apply"]
    monkeypatch.setattr(ops, "phase_input", actual)
    ops.execute(directory, "apply", digest)
    assert seen == list(ops.APPLY)


def test_child_failure_persists_uncertainty_and_never_retries(harness, monkeypatch):
    directory, digest, seen = harness
    actual = ops.command
    def failure(args, env):
        if args[0] == "runtime_apply":
            raise RuntimeError("synthetic unknown outcome")
        return actual(args, env)
    monkeypatch.setattr(ops, "command", failure)
    with pytest.raises(RuntimeError):
        ops.execute(directory, "apply", digest)
    before = seen.copy()
    with pytest.raises(ValueError, match="UNCERTAIN_PHASE"):
        ops.execute(directory, "apply", digest)
    assert seen == before
    assert ops.read(directory / "state.json")["apply"][-1]["status"] == "UNCERTAIN"


def test_explicit_matching_manifest_authorization_required(harness):
    directory, _, seen = harness
    with pytest.raises(ValueError, match="EXPLICIT_MANIFEST_AUTHORIZATION"):
        ops.execute(directory, "apply", "0" * 64)
    assert not seen


def test_partial_apply_cannot_guess_rollback_state(harness):
    directory, digest, seen = harness
    with pytest.raises(ValueError, match="ROLLBACK_REQUIRES_COMPLETED_APPLY"):
        ops.execute(directory, "rollback", digest)
    assert not seen


def test_changed_consumed_approval_blocks_resumption(harness, monkeypatch):
    directory, digest, seen = harness
    actual = ops.phase_input
    monkeypatch.setattr(ops, "phase_input", lambda directory, phase, hash: None if phase == "roles_apply" else actual(directory, phase, hash))
    ops.execute(directory, "apply", digest)
    ops.write(directory / "approvals/maintenance_apply.json", {"changed": True})
    with pytest.raises(ValueError, match="CONSUMED_APPROVAL_CHANGED"):
        ops.execute(directory, "apply", digest)
    assert seen == ["maintenance_apply", "schema_apply"]


def test_authority_runs_in_separate_fixed_process():
    manifest = {"python": "/usr/bin/python3", "runtime": {"directory": "/synthetic/runtime"}}
    args = ops.arguments(manifest, "authority_apply", {"comment_id": 123}, Path("/synthetic/binding"))
    assert args[:3] == ["/usr/bin/python3", ops.OPS / "existing_context_authority.py", "authority_apply"]
    assert args[-2:] == ["--comment-id", 123]
    assert all("postgresql" not in str(value) for value in args)


def test_phase_children_do_not_dirty_the_verified_checkout(harness, monkeypatch, tmp_path):
    import subprocess
    import sys
    directory, digest, _ = harness
    source = tmp_path / "child_module.py"
    source.write_text("VALUE = 1\n")
    previous = ops.command
    def child(args, env):
        code = ("import importlib.util,sys; "
                "s=importlib.util.spec_from_file_location('child',sys.argv[1]); "
                "s.loader.exec_module(importlib.util.module_from_spec(s))")
        subprocess.run([sys.executable, "-c", code, str(source)], env=env, check=True)
        assert not (tmp_path / "__pycache__").exists()
        return previous(args, env)
    monkeypatch.setattr(ops, "command", child)
    assert ops.execute(directory, "apply", digest)["status"] == "APPLIED"


def test_subprocess_failure_does_not_expose_captured_diagnostics(monkeypatch):
    monkeypatch.setattr(ops.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stdout=b"private", stderr=b"private"))
    with pytest.raises(ValueError, match="^INTERVENTION_CHILD_REFUSED$"):
        ops.command(["synthetic"], {})


def test_sealed_file_change_and_unsafe_mode_are_refused(tmp_path):
    path = tmp_path / "private.json"
    ops.write(path, {"synthetic": True})
    ref = {"path": str(path), "sha256": ops.digest(path)}
    assert ops.sealed(ref) == path
    ops.write(path, {"changed": True})
    with pytest.raises(ValueError, match="FILE_CHANGED"):
        ops.sealed(ref)
    path.chmod(0o644)
    with pytest.raises(ValueError, match="PRIVATE_MODE"):
        ops.sealed(ref)


def test_phase_order_and_uncertain_journals_are_refused():
    for phase, status in (("schema_apply", "COMPLETED"), ("maintenance_apply", "STARTED")):
        state = ops.new_state("a" * 64)
        state["apply"] = [{"phase": phase, "status": status, "receipt": {}}]
        with pytest.raises(ValueError, match="UNCERTAIN_PHASE"):
            ops.validate_journal(state, "a" * 64)


def test_release_reconciles_only_completed_schema_and_keeps_gate_closed_on_uncertainty(tmp_path, monkeypatch):
    module = __import__("runpy").run_path(str(ROOT / "attention_router/infrastructure/maintenance_gate.py"))
    gate = module["MaintenanceGate"].initialize(tmp_path / "gate", ["api-http"])
    gate.observe("api-http")
    window = gate.request_drain()["window"]
    hold = gate.claim_maintenance(window)
    binding = {"gate_id": gate.status()["gate_id"], "window": window, "hold": hold, "participants": ["api-http"]}
    path = tmp_path / "binding.json"
    ops.write(path, binding)
    monkeypatch.setattr(ops, "gate_for", lambda _: gate)
    state = ops.new_state("a" * 64)
    state["apply"] = [{"phase": phase, "status": "COMPLETED", "receipt": {
        "status": "SCHEMA_RELEASE_COMMITTED", "revision": "0072_context_index_fence"}} for phase in ops.APPLY[:-1]]
    with pytest.raises(ValueError, match="GATE_EXECUTION_UNCERTAIN"):
        ops.release_gate({}, state, "apply", path)
    assert gate.status()["maintenance_held"]
    with gate.execute_maintenance(binding, operation="schema_apply", approval_ref="a" * 64, comment_id=123):
        pass
    assert ops.release_gate({}, state, "apply", path)["status"] == "RUNNING"
    assert not gate.status()["maintenance_held"]


def test_plan_binds_packages_code_and_protected_environment_without_execution(tmp_path, monkeypatch):
    import sys
    directory = tmp_path / "plan"
    directory.mkdir(mode=0o700)
    maintenance = tmp_path / "maintenance"
    runtime = tmp_path / "runtime"
    for path in (maintenance, runtime):
        path.mkdir(mode=0o700)
    ops.write(maintenance / "package.json", {"gate_directory": "/synthetic/gate", "gate_uid": 123})
    mref = {"directory": str(maintenance), "sha256": ops.digest(maintenance / "package.json")}
    ops.write(runtime / "package.json", {"maintenance": {"directory": str(maintenance), "package_sha256": mref["sha256"]}})
    env = directory / "environment.json"
    ops.write(env, {"APP_ENV": "production", "DATABASE_URL": "synthetic-private", "ANDY_MAINTENANCE_GATE_DIR": "/synthetic/gate", "ANDY_MAINTENANCE_GATE_UID": "123"})
    publication = directory / "publication.json"
    ops.write(publication, {"synthetic": True})
    manifest = {"version": 1, "root": str(ROOT), "python": str(Path(sys.executable).absolute()),
                "code": {name: ops.digest(ROOT / name) for name in ops.CODE},
                "maintenance": mref, "runtime": {"directory": str(runtime), "sha256": ops.digest(runtime / "package.json")},
                "environment": {"path": str(env), "sha256": ops.digest(env)},
                "publication": {"path": str(publication), "sha256": ops.digest(publication)}}
    ops.write(directory / "manifest.json", manifest)
    monkeypatch.setattr(ops, "command", lambda *a: pytest.fail("plan cannot execute"))
    assert ops.plan(directory)["authorized"] is False
    ops.write(runtime / "package.json", {"changed": True})
    with pytest.raises(ValueError, match="PACKAGE_CHANGED"):
        ops.plan(directory)


@pytest.mark.skipif(os.geteuid() != 0, reason="Operational receipts are root-owned")
@pytest.mark.parametrize("pretend_success", [False, True])
def test_origin_refusal_reaches_uncertain_journal_without_leaking_or_retrying(harness, monkeypatch, pretend_success):
    directory, manifest_hash, seen = harness
    manifest, _ = ops.load(directory)
    maintenance = Path(manifest["maintenance"]["directory"])
    calls = []
    def refused(args, env):
        calls.append(args[0])
        monkeypatch.setenv("ANDY_OPERATION_FAILURE_CONTEXT", env["ANDY_OPERATION_FAILURE_CONTEXT"])
        recorder = ops.FAILURES["Recorder"].from_context(maintenance, phase="maintenance_apply",
            package_sha256=manifest["maintenance"]["sha256"], comment_id=1)
        recorder.enter("intermediate_custody", "worker")
        recorder.observe(counts={"unknown_clients": 1}, observed_state="FROZEN")
        recorder.record(ValueError("WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT"))
        if pretend_success:
            return {"status": "APPLIED"}
        raise ops.ChildRefused(1)
    monkeypatch.setattr(ops, "command", refused)
    with pytest.raises(ValueError):
        ops.execute(directory, "apply", manifest_hash, failure_attempt_id="b" * 32)
    state = ops.read(directory / "state.json")
    row, = state["apply"]
    assert row["status"] == "UNCERTAIN" and row["receipt"] == {}
    assert row["failure_code"] == "WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT"
    assert row["failure_status"] == "ORIGIN_RECEIPT_VERIFIED"
    assert row["failure_substep"] == "intermediate_custody"
    assert row["failure_ref"]["sha256"] == ops.digest(maintenance / "failure-receipt.json")
    if pretend_success:
        assert row["local_failure_code"] == "INTERVENTION_CHILD_FAILURE_RECEIPT_WITH_SUCCESS"
    before = (directory / "state.json").read_bytes()
    with pytest.raises(ValueError, match="UNCERTAIN_PHASE"):
        ops.execute(directory, "apply", manifest_hash)
    assert (directory / "state.json").read_bytes() == before
    assert calls == ["maintenance_apply"] and not seen


@pytest.mark.parametrize("returncode", [1, 73])
def test_missing_origin_receipt_records_unavailability_not_arbitrary_child_diagnostics(harness, monkeypatch, returncode):
    directory, manifest_hash, _ = harness
    monkeypatch.setattr(ops, "command", lambda *a: (_ for _ in ()).throw(ops.ChildRefused(returncode)))
    with pytest.raises(ops.ChildRefused):
        ops.execute(directory, "apply", manifest_hash)
    row, = ops.read(directory / "state.json")["apply"]
    assert row["status"] == "UNCERTAIN" and row["failure_status"] == "DIAGNOSTIC_UNAVAILABLE"
    assert row["failure_code"] == ("ORIGIN_PERSISTENCE_REFUSED" if returncode == 73 else "ORIGIN_RECEIPT_UNAVAILABLE")
    assert "failure_ref" not in row and row["child_returncode"] == returncode


@pytest.mark.parametrize("stage", ["context", "started", "uncertain"])
def test_failure_persistence_refuses_without_new_child_or_false_success(harness, monkeypatch, stage):
    directory, manifest_hash, _ = harness
    calls = []
    actual_write = ops.write
    def write(path, value):
        if Path(path).name == "state.json" and value["apply"][-1]["status"] == stage.upper():
            raise OSError("synthetic private storage details must not escape")
        actual_write(path, value)
    monkeypatch.setattr(ops, "write", write)
    def child(*args):
        calls.append("child")
        raise ops.ChildRefused(1)
    monkeypatch.setattr(ops, "command", child)
    if stage == "context":
        monkeypatch.setitem(ops.FAILURES, "create_context", lambda *a, **k: (_ for _ in ()).throw(OSError("synthetic storage")))
    expected = OSError if stage == "context" else ops.FailurePersistenceRefused
    with pytest.raises(expected):
        ops.execute(directory, "apply", manifest_hash)
    assert calls == (["child"] if stage == "uncertain" else [])
    if stage == "context":
        row, = ops.read(directory / "state.json")["apply"]
        assert row["status"] == "UNCERTAIN" and row["failure_code"] == "CONTEXT_PERSISTENCE_REFUSED"
    elif stage == "started":
        assert not (directory / "state.json").exists()
    else:
        assert ops.read(directory / "state.json")["apply"][-1]["status"] == "STARTED"


def test_local_parent_guard_is_recorded_separately_from_unavailable_origin(harness, monkeypatch):
    directory, manifest_hash, _ = harness
    monkeypatch.setattr(ops, "command", lambda *a: {"status": "UNEXPECTED"})
    with pytest.raises(ValueError, match="PHASE_POSTCONDITION_INVALID"):
        ops.execute(directory, "apply", manifest_hash)
    row, = ops.read(directory / "state.json")["apply"]
    assert row["status"] == "UNCERTAIN" and row["failure_status"] == "DIAGNOSTIC_UNAVAILABLE"
    assert row["local_failure_code"] == "INTERVENTION_PHASE_POSTCONDITION_INVALID"
    assert row["local_failure_substep"] == "PHASE_RESULT_VALIDATION"


def test_failed_child_never_parses_or_exposes_output(monkeypatch):
    monkeypatch.setattr(ops.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=73, stdout=b'{"status":"APPLIED","secret":"synthetic-private"}', stderr=b'synthetic-private'))
    with pytest.raises(ops.ChildRefused) as error:
        ops.command(["synthetic"], {})
    assert str(error.value) == "INTERVENTION_CHILD_REFUSED" and error.value.returncode == 73


@pytest.mark.skipif(os.geteuid() != 0, reason="Operational receipts are root-owned")
def test_origin_body_tampering_is_refused_against_durable_reference(harness, monkeypatch):
    directory, manifest_hash, _ = harness
    manifest, _ = ops.load(directory)
    maintenance = Path(manifest["maintenance"]["directory"])
    def refused(args, env):
        monkeypatch.setenv("ANDY_OPERATION_FAILURE_CONTEXT", env["ANDY_OPERATION_FAILURE_CONTEXT"])
        recorder = ops.FAILURES["Recorder"].from_context(maintenance, phase="maintenance_apply",
            package_sha256=manifest["maintenance"]["sha256"], comment_id=1)
        recorder.enter("intermediate_custody", "worker")
        recorder.observe(counts={"unknown_clients": 1})
        recorder.record(ValueError("WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT"))
        # The altered value is still in the schema/allowlist. Only the origin's
        # separately persisted digest can detect this modification.
        value = ops.read(maintenance / "failure-receipt.json")
        value["observations"]["counts"]["unknown_clients"] = 2
        ops.write(maintenance / "failure-receipt.json", value)
        raise ops.ChildRefused(1)
    monkeypatch.setattr(ops, "command", refused)
    with pytest.raises(ops.ChildRefused):
        ops.execute(directory, "apply", manifest_hash)
    row, = ops.read(directory / "state.json")["apply"]
    assert row["status"] == "UNCERTAIN" and row["failure_status"] == "DIAGNOSTIC_UNAVAILABLE"
    assert row["failure_code"] == "ORIGIN_RECEIPT_VERIFICATION_REFUSED" and "failure_ref" not in row


def test_arbitrary_parent_exception_is_not_serialized(harness, monkeypatch):
    directory, manifest_hash, _ = harness
    monkeypatch.setattr(ops, "command", lambda *a: (_ for _ in ()).throw(ValueError("synthetic-private-do-not-log")))
    with pytest.raises(ValueError):
        ops.execute(directory, "apply", manifest_hash)
    state = ops.read(directory / "state.json")
    assert "synthetic-private-do-not-log" not in json.dumps(state)
    assert "local_failure_code" not in state["apply"][-1]



def test_offline_fixture_coordinator_refuses_agt_before_executor(tmp_path, monkeypatch):
    import socket
    monkeypatch.setattr(socket, "gethostname", lambda: "agt01")
    with pytest.raises(ValueError, match="OFFLINE_FIXTURE_REQUIRED"):
        ops.execute_offline_database_fixture(tmp_path, runtime_directory=tmp_path,
                                             control=None, target=None, approvals=None)


@pytest.mark.parametrize("boundary,drift", [("SYNTHETIC_UNVERIFIED", False),
    ("BACKUP_BOUNDARY_VERIFIED", False), ("BACKUP_BOUNDARY_VERIFIED", True)])
def test_offline_fixture_coordinator_sequences_only_database_and_review(tmp_path, monkeypatch, boundary, drift):
    import socket
    monkeypatch.setattr(socket, "gethostname", lambda: "ci03")
    events = []
    runtime = tmp_path / "runtime"
    def execute(directory, **kwargs):
        events.append("database")
        assert kwargs["runtime_directory"] == runtime
        assert kwargs["evidence"] == tmp_path / "evidence.json"
        return {"status": "REOPENED", "journal_sha256": "a" * 64}
    monkeypatch.setattr(ops, "runpy", SimpleNamespace(
        run_path=lambda _: {"execute_canonical_fixture": execute}))
    def handoff(directory, **kwargs):
        events.append("handoff")
        assert kwargs["journal_sha256"] == "a" * 64
        return {"status": "OFFLINE_FIXTURE_PACKAGE_REVIEW_ONLY", "runtime_authority_bound": True,
                "runtime_authorized": False, "production_authorization": False,
                "boundary_status": boundary, "evidence_sha256": "b" * 64,
                "reopened_database_sha256": "c" * 64, "stopped_inventory_sha256": "d" * 64}
    def baseline(directory, **kwargs):
        events.append("baseline")
        assert kwargs["evidence_sha256"] == "b" * 64
        return {"status": "STOPPED_BASELINE_REVIEW_ONLY",
                "database_sha256": ("e" if drift else "c") * 64,
                "stopped_inventory_sha256": "d" * 64, "runtime_authorized": False,
                "production_authorization": False}
    monkeypatch.setitem(ops.RUNTIME, "review_offline_fixture_handoff", handoff)
    monkeypatch.setitem(ops.RUNTIME, "review_offline_stopped_baseline", baseline)
    def run():
        return ops.execute_offline_database_fixture(tmp_path, runtime_directory=runtime,
                                                    control=None, target=None, approvals=None)
    if drift:
        with pytest.raises(ValueError, match="BASELINE_HANDOFF_MISMATCH"):
            run()
    else:
        result = run()
        assert result["next_operation"] == "runtime_apply"
        assert result["next_operation_authorized"] is False
    assert events == (["database", "handoff", "baseline"] if boundary == "BACKUP_BOUNDARY_VERIFIED"
                      else ["database", "handoff"])
