"""Origin receipts are private evidence, never process output or authorization."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="Root-owned operational receipt fixture")

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("failure_receipt_test", ROOT / "ops/context-canary/existing_failure_receipt.py")
receipt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receipt)


def recorder(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    context = receipt.create_context(tmp_path, phase="maintenance_apply", manifest_sha256="b" * 64,
        package_sha256="a" * 64, comment_id=123, attempt_id="c" * 32)
    monkeypatch.setenv(receipt.ENVIRONMENT, str(context))
    return receipt.Recorder.from_context(tmp_path, phase="maintenance_apply", package_sha256="a" * 64, comment_id=123)


def verify(ref, tmp_path, **updates):
    arguments = dict(expected_directory=tmp_path, expected_phase="maintenance_apply", expected_manifest_sha256="b" * 64,
        expected_package_sha256="a" * 64, expected_comment_id=123, expected_attempt_id="c" * 32)
    arguments.update(updates)
    return receipt.verify_reference(ref, **arguments)


def test_bound_origin_and_no_secret_fields(tmp_path, monkeypatch):
    rec = recorder(tmp_path, monkeypatch)
    rec.enter("intermediate_custody", "worker")
    rec.observe(counts={"clients": 2, "unknown_clients": 1, "active_claims": 0}, observation_index=2,
        rows=[{"Id": "private-id", "Image": "private-image", "Config": {"Env": ["SECRET=fixture-only"]},
               "State": {"Running": False, "ExitCode": 130}}], returncode=0)
    ref = rec.record(ValueError("WRITER_CUSTODY_WORKER_TRANSITION_CUSTODY_CHANGED"))
    value = verify(ref, tmp_path)
    assert value["guard_code"] == "WRITER_CUSTODY_WORKER_TRANSITION_CUSTODY_CHANGED"
    assert value["observations"]["observation_index"] == 2
    assert value["observations"]["identities"][0]["exit_code"] == 130
    assert rec.record(ValueError("later unrelated failure")) == ref
    raw = (tmp_path / receipt.RECEIPT_NAME).read_text()
    assert all(secret not in raw for secret in ("private-id", "private-image", "SECRET", "fixture-only", "later unrelated"))
    assert (tmp_path / receipt.RECEIPT_NAME).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("message", ["WRITER_CUSTODY_secret123", "postgres://secret123", "secret123"])
def test_unknown_exception_is_literal_refusal(tmp_path, monkeypatch, message):
    rec = recorder(tmp_path, monkeypatch)
    value = verify(rec.record(ValueError(message)), tmp_path)
    assert value["guard_code"] == "UNCLASSIFIED_REFUSAL"
    assert "secret123" not in json.dumps(value)


@pytest.mark.parametrize("update", [{"expected_attempt_id": "d" * 32}, {"expected_phase": "maintenance_rollback"},
    {"expected_manifest_sha256": "d" * 64}, {"expected_package_sha256": "d" * 64}, {"expected_comment_id": 456}])
def test_refuses_replay_binding(tmp_path, monkeypatch, update):
    ref = recorder(tmp_path, monkeypatch).record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    with pytest.raises(receipt.ReceiptError):
        verify(ref, tmp_path, **update)


def test_storage_failure_does_not_claim_receipt(tmp_path, monkeypatch):
    rec = recorder(tmp_path, monkeypatch)
    monkeypatch.setattr(receipt.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("secret")))
    with pytest.raises(receipt.ReceiptError, match="^FAILURE_RECEIPT_UNAVAILABLE$"):
        rec.record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    assert rec.reference is None


@pytest.mark.parametrize("attack", ["symlink", "hardlink", "mode", "extra"])
def test_refuses_altered_private_evidence(tmp_path, monkeypatch, attack):
    rec = recorder(tmp_path, monkeypatch)
    ref = rec.record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    path = Path(ref["path"])
    if attack == "symlink":
        target = tmp_path / "elsewhere"
        path.rename(target)
        path.symlink_to(target)
    elif attack == "hardlink":
        os.link(path, tmp_path / "alias")
    elif attack == "mode":
        path.chmod(0o644)
    else:
        value = json.loads(path.read_text())
        value["secret"] = "untrusted"
        path.write_text(json.dumps(value))
        ref["sha256"] = receipt.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(receipt.ReceiptError):
        verify(ref, tmp_path)


def test_freeze_records_origin_before_recovery(tmp_path, monkeypatch):
    import test_existing_writer_release as suite
    live, commands, package = suite.fake_pool(monkeypatch)
    rec = recorder(tmp_path, monkeypatch)
    def probe(*args):
        raise ValueError("WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT")
    original = suite.release.command
    def command(args):
        if args[1] == "unpause":
            assert rec.reference is not None
            verify(rec.reference, tmp_path)
        return original(args)
    monkeypatch.setattr(suite.release, "command", command)
    with pytest.raises(ValueError, match="UNKNOWN_DATABASE_CLIENT"):
        suite.release.freeze_and_prove(package, custody_probe=probe, recorder=rec)
    assert all(not row["State"]["Paused"] for row in live.values())


def test_storage_refusal_keeps_frozen_and_sends_no_recovery(tmp_path, monkeypatch):
    import test_existing_writer_release as suite
    live, commands, package = suite.fake_pool(monkeypatch)
    rec = recorder(tmp_path, monkeypatch)
    def probe(*args):
        raise ValueError("WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT")
    monkeypatch.setattr(receipt, "_write", lambda *args: (_ for _ in ()).throw(OSError("private-error")))
    with pytest.raises(receipt.ReceiptError):
        suite.release.freeze_and_prove(package, custody_probe=probe, recorder=rec)
    assert all(row["State"]["Paused"] for row in live.values())
    assert not any("unpause" in command for command in commands)


@pytest.mark.parametrize("filename", [receipt.CONTEXT_NAME, receipt.RECEIPT_NAME])
def test_duplicate_json_fields_refused(tmp_path, monkeypatch, filename):
    rec = recorder(tmp_path, monkeypatch)
    ref = rec.record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    path = tmp_path / filename
    path.write_bytes(path.read_bytes().replace(b'{', b'{"version":1,', 1))
    if filename == receipt.RECEIPT_NAME:
        ref["sha256"] = receipt.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(receipt.ReceiptError):
        verify(ref, tmp_path)


@pytest.mark.parametrize("state", ["IN_PROGRESS", "APPLIED", "FAILED"])
def test_journal_failure_is_static_persistence_exit_without_retries(tmp_path, monkeypatch, state):
    import test_existing_writer_release as suite
    rec = recorder(tmp_path, monkeypatch)
    previous = None
    if state == "FAILED":
        previous = rec.record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    calls = []
    def fail(path, value):
        calls.append(value)
        raise OSError("fixture-private-path")
    monkeypatch.setattr(suite.release, "write", fail)
    with pytest.raises(suite.release.failure_receipt.ReceiptError):
        suite.release._persist_transition_state(tmp_path, {"state": state}, rec)
    assert len(calls) == 1
    value = verify(rec.reference, tmp_path)
    if previous:
        assert rec.reference == previous
        assert value["guard_code"] == "WRITER_CUSTODY_CUSTODY_CHANGED"
    else:
        assert value["substep"] == "journal" and value["exception_type"] == "OSError"
    assert "fixture-private-path" not in json.dumps(value)


@pytest.mark.parametrize("observation", [1, 2])
@pytest.mark.parametrize("violation", ["connection", "busy", "claim", "background"])
def test_intermediate_origin_captures_exact_observation_and_condition(tmp_path, monkeypatch, observation, violation):
    from copy import deepcopy
    from datetime import UTC, datetime, timedelta
    import runpy
    import test_existing_worker_stop as suite
    spec, rows = suite.pool.__wrapped__()
    frozen = deepcopy(rows)
    worker = rows[0]
    sent = {"identity": suite.stop["identity"](worker), "signal": "INT",
            "sent_at": datetime.now(UTC).isoformat(), "status": "SENT"}
    spec["stop_evidence"]["signals"].append(sent)
    worker["State"].update(Running=False, Paused=False, ExitCode=130,
        FinishedAt=(datetime.now(UTC) + timedelta(seconds=1)).isoformat())
    custody = runpy.run_path(str(ROOT / "ops/context-canary/existing_writer_custody.py"))
    function = custody["probe_worker_stopped"]
    function.__globals__["inspect"] = lambda ids: deepcopy(rows)
    samples = []
    def snapshot(_):
        value = {"revision": "0067_vector_lock_order", "clients": [],
                 "background_writers": 0, "claims": dict.fromkeys(custody["CLAIMS"], 0)}
        if len(samples) + 1 == observation:
            if violation in {"connection", "busy"}:
                value["clients"] = [{"address": "192.0.2.1" if violation == "connection" else "192.0.2.2",
                                     "idle": violation != "busy", "transaction": False}]
            elif violation == "claim":
                value["claims"]["queue"] = 1
            else:
                value["background_writers"] = 1
        samples.append(value)
        return value
    function.__globals__["database_snapshot"] = snapshot
    rec = recorder(tmp_path, monkeypatch)
    rec.enter("intermediate_custody")
    with pytest.raises(ValueError, match="WORKER_TRANSITION_CUSTODY_CHANGED"):
        function(spec, frozen, rows, recorder=rec)
    value = verify(rec.reference, tmp_path)
    observed = value["observations"]
    assert observed["observation_index"] == observation and len(samples) == observation
    key = {"connection": "unknown_clients", "busy": "busy_clients", "claim": "active_claims", "background": "background_writers"}[violation]
    assert observed["counts"][key] == 1
    assert observed["observed_at"] <= value["failed_at"]
    assert len(observed["identities"]) == 7
    stopped = [row for row in observed["identities"] if not row["running"]]
    assert len(stopped) == 1 and stopped[0]["exit_code"] == 130
    assert all(row["paused"] for row in observed["identities"] if row["running"])
    assert "192.0.2" not in json.dumps(value)


def test_direct_cli_context_is_still_bound_and_create_once(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.delenv(receipt.ENVIRONMENT, raising=False)
    rec = receipt.Recorder.from_context(tmp_path, phase="maintenance_apply", package_sha256="a" * 64, comment_id=1)
    assert rec.context["manifest_sha256"] == "a" * 64
    assert len(rec.context["attempt_id"]) == 32
    with pytest.raises(receipt.ReceiptError):
        receipt.Recorder.from_context(tmp_path, phase="maintenance_apply", package_sha256="a" * 64, comment_id=1)


def test_partial_sidecar_failure_is_sticky_and_never_retried(tmp_path, monkeypatch):
    rec = recorder(tmp_path, monkeypatch)
    original = receipt._write
    calls = []
    def write(path, value):
        calls.append(path.name)
        if path.name == receipt.REFERENCE_NAME:
            raise OSError("private")
        return original(path, value)
    monkeypatch.setattr(receipt, "_write", write)
    for _ in range(2):
        with pytest.raises(receipt.ReceiptError):
            rec.record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    assert calls == [receipt.RECEIPT_NAME, receipt.REFERENCE_NAME]
    assert rec.reference is None and rec.persistence_failed


def test_receipt_rehash_does_not_replace_original_sidecar_anchor(tmp_path, monkeypatch):
    rec = recorder(tmp_path, monkeypatch)
    ref = rec.record(ValueError("WRITER_CUSTODY_CUSTODY_CHANGED"))
    path = Path(ref["path"])
    value = json.loads(path.read_text())
    value["guard_code"] = "WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT"
    path.write_text(json.dumps(value))
    substituted = {"path": str(path), "sha256": receipt.sha256(path.read_bytes()).hexdigest()}
    with pytest.raises(receipt.ReceiptError):
        verify(substituted, tmp_path)


def test_command_failure_retains_only_bounded_returncode(tmp_path, monkeypatch):
    class CommandRefused(ValueError):
        returncode = 17
        stderr = b"private-stderr"
        command = ["private-args"]
    rec = recorder(tmp_path, monkeypatch)
    value = verify(rec.record(CommandRefused("EXISTING_RUNTIME_COMMAND_REFUSED")), tmp_path)
    assert value["observations"]["returncode"] == 17
    assert value["exception_type"] == "CommandRefused"
    assert "private" not in json.dumps(value)


def test_second_snapshot_refusal_never_reuses_first_snapshot_counts(tmp_path, monkeypatch):
    rec = recorder(tmp_path, monkeypatch)
    rec.observe(counts={"clients": 1}, observation_index=1, returncode=0)
    rec.observe(observation_index=2)
    value = verify(rec.record(ValueError("WRITER_CUSTODY_READ_FAILED")), tmp_path)
    assert value["observations"] == {"observation_index": 2}


@pytest.mark.parametrize("status_available", [False, True])
def test_gate_refusal_keeps_exact_guard_and_only_available_counts(tmp_path, monkeypatch, status_available):
    import test_existing_writer_release as suite
    from attention_router.infrastructure.maintenance_gate import GateError
    rec = recorder(tmp_path, monkeypatch)
    rec.enter("gate_drain")
    class Gate:
        def status(self):
            if not status_available:
                raise GateError("GATE_LOCK_INVALID")
            return {"active": 1, "uncertain": 0, "missing": ["worker"]}
    calls = []
    def refused():
        calls.append(1)
        raise GateError("GATE_DRAIN_TIMEOUT")
    with pytest.raises(GateError, match="GATE_DRAIN_TIMEOUT"):
        suite.release._gate_action(Gate(), rec, refused)
    assert calls == [1]
    value = verify(rec.reference, tmp_path)
    assert value["guard_code"] == "GATE_DRAIN_TIMEOUT"
    if status_available:
        assert value["observations"]["counts"] == {"active": 1, "uncertain": 0, "missing": 1}
        assert value["observations"]["observation_basis"] == "AFTER_GATE_REFUSAL"
    else:
        assert value["observations"] == {}


def test_rejected_signal_is_never_labeled_sent(tmp_path, monkeypatch):
    from copy import deepcopy
    import test_existing_worker_stop as suite
    spec, rows = suite.pool.__wrapped__()
    rec = recorder(tmp_path, monkeypatch)
    def refused(args):
        raise ValueError("EXISTING_RUNTIME_COMMAND_REFUSED")
    with pytest.raises(ValueError, match="COMMAND_REFUSED"):
        suite.stop["terminate"](spec, deepcopy(rows), command=refused,
            inspect=lambda ids: deepcopy([row for row in rows if row["Id"] in ids]),
            transition_probe=lambda *_: pytest.fail("Must not probe after refused signal"),
            persist=lambda _: None, monotonic=lambda: 0, sleep=lambda _: None, recorder=rec)
    value = verify(rec.reference, tmp_path)
    assert value["observations"]["signal"] == "INT"
    assert value["observations"]["signal_status"] == "STARTED"
    assert spec["stop_evidence"]["signals"][0]["status"] == "STARTED"


def test_stop_inspection_subprocess_refusal_captures_code_without_streams(tmp_path, monkeypatch):
    import runpy
    from types import SimpleNamespace
    custody = runpy.run_path(str(ROOT / "ops/context-canary/existing_writer_custody.py"))
    monkeypatch.setattr(custody["subprocess"], "run", lambda *args, **kwargs:
        SimpleNamespace(returncode=9, stdout=b"private-out", stderr=b"private-err"))
    rec = recorder(tmp_path, monkeypatch)
    rec.enter("legacy_stop")
    with pytest.raises(ValueError, match="WRITER_CUSTODY_READ_FAILED"):
        custody["inspect"](["a" * 64], recorder=rec)
    value = verify(rec.reference, tmp_path)
    assert value["guard_code"] == "WRITER_CUSTODY_READ_FAILED"
    assert value["observations"]["returncode"] == 9
    assert "private" not in json.dumps(value)


def test_malformed_observed_state_is_omitted_without_masking_original_guard(tmp_path, monkeypatch):
    rec = recorder(tmp_path, monkeypatch)
    rec.observe(rows=[{"Id": "id", "Image": "image", "State": {"Running": "untrusted", "ExitCode": -1}}])
    value = verify(rec.record(ValueError("WORKER_STOP_INCOMPLETE_STOP")), tmp_path)
    assert value["guard_code"] == "WORKER_STOP_INCOMPLETE_STOP"
    assert "running" not in value["observations"]["identities"][0]
    assert "exit_code" not in value["observations"]["identities"][0]
