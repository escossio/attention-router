"""The operational window must never invent phase proofs or retry uncertain steps."""

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("existing_window", ROOT / "ops/context-canary/execute_existing_window.py")
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


@pytest.fixture
def window(monkeypatch, tmp_path):
    manifest = {"publication": {}}
    monkeypatch.setitem(ops.C, "load", lambda _: (manifest, {}))
    monkeypatch.setitem(ops.C, "sealed", lambda _: tmp_path / "contract")
    monkeypatch.setitem(ops.R, "digest", lambda _: "a" * 64)
    monkeypatch.setitem(ops.R, "read", lambda _: {"operations": ["maintenance_apply", "schema_apply"]})
    monkeypatch.setitem(ops.P, "validate_authorization", lambda *a, **kw: None)
    return tmp_path


def test_window_derives_real_evidence_before_publishing_each_phase(window):
    seen = []
    replies = iter([{"status": "AWAITING_EXISTING_PHASE_APPROVAL", "phase": "maintenance_apply"},
                    {"status": "AWAITING_EXISTING_PHASE_APPROVAL", "phase": "schema_apply"},
                    {"status": "APPLIED"}])
    def command(args):
        seen.append(Path(args[1]).name)
        return next(replies) if seen[-1] == "existing_intervention.py" else {"status": "OK"}
    assert ops.execute(window, mode="apply", authorization=window / "authorization", publish=True,
                       worker="ci03", runner=command)["status"] == "APPLIED"
    assert seen == ["existing_intervention.py", "prepare_existing_phase.py", "existing_operation_records.py",
                    "existing_intervention.py", "prepare_existing_phase.py", "existing_operation_records.py",
                    "existing_intervention.py"]


def test_no_execution_without_explicit_publication_authorization(window):
    with pytest.raises(ValueError, match="EXPLICIT_OPERATION_REQUIRED"):
        ops.execute(window, mode="apply", authorization=None, publish=False, worker="ci03",
                    runner=lambda _: pytest.fail("unauthorized operation"))


def test_uncertain_evidence_stops_without_publication_or_retry(window):
    calls = []
    def command(args):
        calls.append(Path(args[1]).name)
        if len(calls) == 1:
            return {"status": "AWAITING_EXISTING_PHASE_APPROVAL", "phase": "schema_apply"}
        raise ValueError("RESTORE_UNCONFIRMED")
    with pytest.raises(ValueError, match="RESTORE_UNCONFIRMED"):
        ops.execute(window, mode="apply", authorization=window / "authorization", publish=True,
                    worker="ci03", runner=command)
    assert calls == ["existing_intervention.py", "prepare_existing_phase.py"]


def test_restore_refuses_control_plane_before_any_container_command(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("restore_worker", ROOT / "ops/context-canary/restore_existing_backup_worker.py")
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    monkeypatch.setattr(worker.socket, "gethostname", lambda: "agt")
    monkeypatch.setattr(worker, "command", lambda *a, **kw: pytest.fail("local heavy fallback"))
    with pytest.raises(ValueError, match="RESTORE_WORKER_REFUSED"):
        worker.restore(tmp_path)


@pytest.fixture
def diagnostic(tmp_path, monkeypatch):
    if os.geteuid() != 0:
        pytest.skip("Operational receipts are root-owned")
    directory = tmp_path / "intervention"
    directory.mkdir(mode=0o700)
    (directory / "approvals").mkdir(mode=0o700)
    maintenance = tmp_path / "maintenance"
    maintenance.mkdir(mode=0o700)
    ops.R["write"](maintenance / "package.json", {"synthetic": True})
    package_hash = ops.R["digest"](maintenance / "package.json")
    manifest = {"maintenance": {"directory": str(maintenance), "sha256": package_hash}}
    manifest_hash, attempt_id = "a" * 64, "b" * 32
    context = ops.F["create_context"](maintenance, phase="maintenance_apply", manifest_sha256=manifest_hash,
        package_sha256=package_hash, comment_id=123, attempt_id=attempt_id)
    monkeypatch.setenv("ANDY_OPERATION_FAILURE_CONTEXT", str(context))
    recorder = ops.F["Recorder"].from_context(maintenance, phase="maintenance_apply",
        package_sha256=package_hash, comment_id=123)
    recorder.enter("intermediate_custody", "worker")
    recorder.observe(counts={"unknown_clients": 1})
    recorder.record(ValueError("WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT"))
    approval = {"manifest_sha256": manifest_hash, "operation": "maintenance_apply",
                "approval_ref": "c" * 64, "comment_id": 123, "inputs": {}}
    approval_path = directory / "approvals/maintenance_apply.json"
    ops.R["write"](approval_path, approval)
    row = {"phase": "maintenance_apply", "status": "UNCERTAIN", "receipt": {}, "attempt_id": attempt_id,
           "input_sha256": ops.R["digest"](approval_path)}
    ops.C["capture_failure"](manifest, manifest_hash, row, approval, ops.C["ChildRefused"](1), context_ready=True)
    state = ops.C["new_state"](manifest_hash)
    state["apply"].append(row)
    ops.R["write"](directory / "state.json", state)
    ops.R["write"](maintenance / "state.json", {"state": "FAILED", "failure_ref": row["failure_ref"]})
    return directory, manifest, manifest_hash, attempt_id, maintenance


def test_origin_refusal_is_verified_again_at_window_and_never_changes_journals(diagnostic):
    directory, manifest, manifest_hash, attempt_id, maintenance = diagnostic
    originals = {p: p.read_bytes() for p in (directory / "state.json", maintenance / "state.json")}
    ref = ops.capture_intervention_failure(directory, manifest, manifest_hash, "apply", attempt_id,
                                          ops.WindowChildRefused(1))
    receipt = ops.R["read"](directory / "window-failure.json")
    assert receipt["status"] == "REFUSED" and receipt["diagnostic_status"] == "ORIGIN_RECEIPT_VERIFIED"
    assert receipt["failure_code"] == "WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT"
    assert receipt["failure_ref"]["sha256"] == ops.R["digest"](maintenance / "failure-receipt.json")
    assert ref["sha256"] == ops.R["digest"](directory / "window-failure.json")
    assert all(path.read_bytes() == contents for path, contents in originals.items())
    assert (directory / "window-failure.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("tamper", ["hash", "nonce", "path", "symlink", "mode", "scope", "local-code"])
def test_adulterated_or_replayed_origin_is_not_propagated(diagnostic, tamper):
    directory, manifest, manifest_hash, attempt_id, maintenance = diagnostic
    state = ops.R["read"](directory / "state.json")
    row = state["apply"][-1]
    if tamper == "hash":
        row["failure_ref"]["sha256"] = "0" * 64
    elif tamper == "nonce":
        attempt_id = "d" * 32
    elif tamper == "path":
        row["failure_ref"]["path"] = str(maintenance.parent / "outside.json")
    elif tamper == "symlink":
        target = maintenance / "failure-receipt.json"
        target.rename(maintenance / "moved.json")
        target.symlink_to(maintenance / "moved.json")
    elif tamper == "mode":
        (maintenance / "failure-receipt.json").chmod(0o644)
    elif tamper == "scope":
        row["phase"] = "schema_apply"
    elif tamper == "local-code":
        row["local_failure_code"] = "synthetic-private-details"
        row["local_failure_substep"] = "synthetic-private-details"
    ops.R["write"](directory / "state.json", state)
    before = (directory / "state.json").read_bytes()
    ops.capture_intervention_failure(directory, manifest, manifest_hash, "apply", attempt_id, ops.WindowChildRefused(1))
    value = ops.R["read"](directory / "window-failure.json")
    assert value["diagnostic_status"] == "DIAGNOSTIC_UNAVAILABLE" and "failure_ref" not in value
    assert "synthetic-private-details" not in json.dumps(value)
    assert (directory / "state.json").read_bytes() == before


def test_window_persistence_failure_is_explicit_and_keeps_uncertain_state(diagnostic, monkeypatch):
    directory, manifest, manifest_hash, attempt_id, _ = diagnostic
    before = (directory / "state.json").read_bytes()
    monkeypatch.setattr(ops, "persist_failure", lambda *a: (_ for _ in ()).throw(OSError("synthetic private filesystem")))
    with pytest.raises(ops.WindowFailurePersistenceRefused, match="EXISTING_WINDOW_FAILURE_PERSISTENCE_REFUSED"):
        ops.capture_intervention_failure(directory, manifest, manifest_hash, "apply", attempt_id, ops.WindowChildRefused(1))
    assert (directory / "state.json").read_bytes() == before


def test_failed_window_cannot_retry_or_overwrite_old_receipt(window):
    path = window / "window-failure.json"
    path.write_bytes(b"previous private failure")
    with pytest.raises(ValueError, match="PRIOR_WINDOW_FAILURE_REQUIRES_RECONCILIATION"):
        ops.execute(window, mode="apply", authorization=window / "authorization", publish=True, worker="ci03",
                    runner=lambda *a: pytest.fail("must not launch another child"))
    assert path.read_bytes() == b"previous private failure"


def test_window_failed_child_streams_are_not_interpreted_as_success(monkeypatch):
    monkeypatch.setattr(ops.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1,
        stdout=b'{"status":"APPLIED","secret":"synthetic-private"}', stderr=b'synthetic-private'))
    with pytest.raises(ops.WindowChildRefused) as error:
        ops.command(["synthetic"])
    assert str(error.value) == "EXISTING_RUNTIME_INTERVENTION_STEP_REFUSED" and error.value.returncode == 1
