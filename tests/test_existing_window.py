"""The operational window must never invent phase proofs or retry uncertain steps."""

import importlib.util
from pathlib import Path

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
