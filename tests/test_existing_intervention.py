"""Synthetic coordinator invariants; no Docker, DB, GitHub or real credentials."""

from contextlib import contextmanager
import importlib.util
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
    manifest = {"python": "/usr/bin/python3", "maintenance": {"directory": str(maintenance)},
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
