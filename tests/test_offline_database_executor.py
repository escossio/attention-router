"""Directed journal and refusal tests for the CI-only offline executor."""

import json
from hashlib import sha256
import runpy
from contextlib import contextmanager
from pathlib import Path
from typing import ClassVar

import pytest

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "ops/context-canary/execute_offline_database.py"))


class Window:
    instances: ClassVar[list] = []

    def __init__(self, control, target, *, fixture_only):
        assert fixture_only is True
        self.closed = False
        self.reopened = False
        self.instances.append(self)

    def close_admission(self):
        self.closed = True

    def verify(self):
        assert self.closed and not self.reopened
        return {"other_backends": 0}

    @contextmanager
    def transaction(self):
        self.verify()
        yield object()
        self.verify()

    def reopen_after_reconciliation(self):
        self.verify()
        self.reopened = True
        return self.verify_reopened()

    def verify_reopened(self):
        assert self.reopened
        return {"admission_open": True, "other_backends": 0, "prepared_transactions": 0,
                "pinned_backend": True, "database_sha256": "a" * 64}


def fixture(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps({"version": 1, "custody_sha256": "a" * 64,
        "backup_sha256": "b" * 64, "restore_sha256": "c" * 64,
        "no_write_gap": True}))
    evidence.chmod(0o600)
    monkeypatch.setitem(MODULE["WINDOW"], "OfflineWindow", Window)
    Window.instances.clear()
    return evidence


def callbacks(evidence, fail=None):
    seen = []

    def phase(name):
        def invoke(connection, verify):
            verify()
            seen.append(name)
            if name == fail:
                raise RuntimeError("INJECTED_FAILURE")
            return {"status": "COMMITTED", "operation": name}
        return invoke

    phases = {name: phase(name) for name in MODULE["PHASES"]}
    evidence_hash = sha256(evidence.read_bytes()).hexdigest()

    def approvals(name):
        return {"version": 2, "decision": "accepted", "operation": name,
                "comment_id": 123 + MODULE["PHASES"].index(name),
                "approval_ref": sha256(name.encode()).hexdigest(),
                "origin": "SYNTHETIC_CI_ONLY", "evidence_sha256": evidence_hash}
    return phases, approvals, seen


def test_ordered_commit_and_reopen(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence)
    result = MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
        approvals=approvals, phases=phases,
        reconcile=lambda verify, completed: verify()["other_backends"] == 0 and len(completed) == 3)
    journal = json.loads((tmp_path / "offline-journal.json").read_text())
    assert result["status"] == "REOPENED"
    assert seen == list(MODULE["PHASES"])
    assert journal["status"] == "COMPLETED" and len(journal["completed"]) == 3
    assert Window.instances[-1].reopened
    with pytest.raises(RuntimeError, match="PRIOR_ATTEMPT"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)


def test_phase_failure_preserves_closed_admission(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence, "roles_apply")
    with pytest.raises(RuntimeError, match="INJECTED_FAILURE"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)
    journal = json.loads((tmp_path / "offline-journal.json").read_text())
    assert seen == ["schema_apply", "roles_apply"]
    assert journal["status"] == "UNCONFIRMED"
    assert [r["phase"] for r in journal["completed"]] == ["schema_apply"]
    assert Window.instances[-1].closed and not Window.instances[-1].reopened


def test_evidence_refusal_before_admission(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    value = json.loads(evidence.read_text())
    value["no_write_gap"] = False
    evidence.write_text(json.dumps(value))
    phases, approvals, _ = callbacks(evidence)
    with pytest.raises(RuntimeError, match="EVIDENCE_INVALID"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)
    assert not Window.instances
    assert not (tmp_path / "offline-journal.json").exists()


def test_v2_refusal_before_admission(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, _, _ = callbacks(evidence)
    with pytest.raises(RuntimeError, match="V2_APPROVAL_REQUIRED"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=lambda name: {"operation": name}, phases=phases,
            reconcile=lambda *_: True)
    assert not Window.instances
    assert not (tmp_path / "offline-journal.json").exists()

def test_all_approvals_bound_before_first_mutation(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence)
    original = Window.close_admission

    def close(self):
        journal = json.loads((tmp_path / "offline-journal.json").read_bytes())
        assert journal["status"] == "STARTED"
        assert journal["admission"] == "CLOSING_UNCONFIRMED"
        assert journal["production_authorization"] is False
        assert journal["approval_origin"] == "SYNTHETIC_CI_ONLY"
        assert journal["evidence_sha256"] == sha256(evidence.read_bytes()).hexdigest()
        assert set(journal["approvals"]) == set(MODULE["PHASES"])
        for phase, record in journal["approvals"].items():
            digest = record.pop("record_sha256")
            assert record == approvals(phase)
            assert digest == sha256(MODULE["canonical"](record)).hexdigest()
        assert not seen
        original(self)

    monkeypatch.setattr(Window, "close_admission", close)
    MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
        approvals=approvals, phases=phases, reconcile=lambda *_: True)


def test_concurrent_attempt_cannot_overwrite_journal(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence)
    original = Window.close_admission

    def close(self):
        path = tmp_path / "offline-journal.json"
        before = path.read_bytes()
        with pytest.raises(RuntimeError, match="ATTEMPT_BUSY"):
            MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
                approvals=approvals, phases=phases, reconcile=lambda *_: True)
        assert before == path.read_bytes()
        assert len(Window.instances) == 1
        original(self)

    monkeypatch.setattr(Window, "close_admission", close)
    MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
        approvals=approvals, phases=phases, reconcile=lambda *_: True)
    assert seen == list(MODULE["PHASES"])


def test_evidence_changed_during_approval_refuses_before_mutation(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)

    def changed(name):
        approval = approvals(name)
        if name == "authority_apply":
            evidence.write_bytes(evidence.read_bytes() + b" ")
        return approval

    with pytest.raises(RuntimeError, match="EVIDENCE_CHANGED"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=changed, phases=phases, reconcile=lambda *_: True)
    assert not Window.instances
    assert not (tmp_path / "offline-journal.json").exists()


def test_evidence_changed_during_phase_refuses_before_next_phase(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence)

    def changed(connection, verify):
        seen.append("schema_apply")
        evidence.write_bytes(evidence.read_bytes() + b" ")
        return {"status": "COMMITTED", "operation": "schema_apply"}

    phases["schema_apply"] = changed
    with pytest.raises(RuntimeError, match="EVIDENCE_CHANGED"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)
    journal = json.loads((tmp_path / "offline-journal.json").read_bytes())
    assert journal["status"] == "UNCONFIRMED"
    assert journal["completed"] == []
    assert seen == ["schema_apply"]
    assert Window.instances[-1].closed and not Window.instances[-1].reopened


@pytest.mark.parametrize("field,value", [("origin", "GITHUB"), ("comment_id", True),
    ("evidence_sha256", "0" * 64), ("operation", "other")])
def test_invalid_fixture_binding_refuses_before_admission(tmp_path, monkeypatch, field, value):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)

    def invalid(name):
        record = approvals(name)
        record[field] = value
        return record

    with pytest.raises(RuntimeError, match="V2_APPROVAL_REQUIRED"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=invalid, phases=phases, reconcile=lambda *_: True)
    assert not Window.instances


def test_reused_fixture_approval_refused(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)

    def reused(name):
        return {**approvals(name), "comment_id": 123}

    with pytest.raises(RuntimeError, match="V2_APPROVAL_REUSED"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=reused, phases=phases, reconcile=lambda *_: True)
    assert not Window.instances


def test_lost_reopen_acknowledgment_is_not_reported_as_closed(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)
    original = Window.reopen_after_reconciliation

    def ambiguous(self):
        journal = json.loads((tmp_path / "offline-journal.json").read_bytes())
        assert journal["phase"] == "reopen" and journal["admission"] == "REOPENING_UNCONFIRMED"
        original(self)
        raise RuntimeError("LOST_ACK")

    monkeypatch.setattr(Window, "reopen_after_reconciliation", ambiguous)
    with pytest.raises(RuntimeError, match="LOST_ACK"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)
    journal = json.loads((tmp_path / "offline-journal.json").read_bytes())
    assert journal["status"] == "UNCONFIRMED"
    assert journal["admission"] == "REOPENING_UNCONFIRMED"
    assert Window.instances[-1].reopened


def test_wrong_phase_receipt_refuses(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)
    phases["schema_apply"] = lambda *_: {"status": "COMMITTED", "operation": "authority_apply"}
    with pytest.raises(RuntimeError, match="PHASE_RECEIPT_INVALID"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)
    assert json.loads((tmp_path / "offline-journal.json").read_bytes())["completed"] == []


def test_duplicate_evidence_keys_refused(tmp_path, monkeypatch):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)
    evidence.write_bytes(evidence.read_bytes().replace(b'"version": 1', b'"version": 1, "version": 1'))
    with pytest.raises(RuntimeError, match="DUPLICATE_INPUT_FIELD"):
        MODULE["execute"](tmp_path, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True)
    assert not Window.instances


@pytest.mark.parametrize("mode", ["valid", "drift_before", "drift_during", "wrong_receipt"])
def test_canonical_pins_bound_before_admission_and_per_receipt(tmp_path, monkeypatch, mode):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, _ = callbacks(evidence)
    pins = {}
    for name in ("catalog.json", "acl.json", "scope.json"):
        path = tmp_path / name
        path.write_text("{}")
        path.chmod(0o600)
        pins[path] = sha256(path.read_bytes()).hexdigest()
    pin_digest = sha256(MODULE["canonical"]({p.name: d for p, d in pins.items()})).hexdigest()
    if mode == "drift_before":
        (tmp_path / "acl.json").write_text('{"changed":true}')
    for name in phases:
        def phase(connection, verify, *, operation=name):
            verify()
            if mode == "drift_during" and operation == "schema_apply":
                (tmp_path / "acl.json").write_text('{"changed":true}')
            return {"status": "COMMITTED", "operation": operation,
                    "inputs_sha256": "f" * 64 if mode == "wrong_receipt" else pin_digest}
        phases[name] = phase

    def run():
        with MODULE["attempt_lock"](tmp_path) as verify_lock:
            return MODULE["_execute"](tmp_path, control=None, target=None, evidence=evidence,
                approvals=approvals, phases=phases, reconcile=lambda *_: True,
                verify_lock=verify_lock, canonical_inputs=pins)

    if mode == "valid":
        assert run()["status"] == "REOPENED"
        journal = json.loads((tmp_path / "offline-journal.json").read_text())
        assert journal["database_inputs_sha256"] == pin_digest
        assert journal["production_authorization"] is False
    else:
        with pytest.raises(RuntimeError, match="CANONICAL_"):
            run()
        if mode == "drift_before":
            assert not Window.instances
            assert not (tmp_path / "offline-journal.json").exists()
        else:
            journal = json.loads((tmp_path / "offline-journal.json").read_text())
            assert journal["status"] == "UNCONFIRMED"
            assert journal["database_inputs_sha256"] == pin_digest
            assert not journal["completed"]
            assert Window.instances[-1].closed and not Window.instances[-1].reopened


def canonical_fixture_run(tmp_path, monkeypatch, *, mutate=None):
    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence)
    pins = {}
    for name in ("catalog.json", "acl.json", "scope.json"):
        path = tmp_path / name
        path.write_text("{}")
        path.chmod(0o600)
        pins[path] = sha256(path.read_bytes()).hexdigest()
    pin_digest = sha256(MODULE["canonical"]({p.name: d for p, d in pins.items()})).hexdigest()
    extras = {"schema_apply": {"revision": "0072_context_index_fence"},
              "roles_apply": {"legacy_acl_preserved": True},
              "authority_apply": {"authority_receipt_sha256": "a" * 64}}
    for name in phases:
        def phase(connection, verify, *, operation=name):
            verify()
            seen.append(operation)
            saved = json.loads((tmp_path / "offline-journal.json").read_text())
            assert saved["active_fixture_binding"] == MODULE["fixture_phase_binding"](saved, operation)
            if mutate is not None:
                mutate(operation, tmp_path)
            return {"status": "COMMITTED", "operation": operation, "inputs_sha256": pin_digest,
                    **extras[operation]}
        phases[name] = phase

    def run():
        with MODULE["attempt_lock"](tmp_path) as verify_lock:
            return MODULE["_execute"](tmp_path, control=None, target=None, evidence=evidence,
                approvals=approvals, phases=phases, reconcile=lambda *_: True,
                verify_lock=verify_lock, canonical_inputs=pins)
    return run, seen


def test_canonical_handoff_rechecks_full_receipts(tmp_path, monkeypatch):
    run, seen = canonical_fixture_run(tmp_path, monkeypatch)
    result = run()
    handoff = MODULE["inspect_fixture_handoff"](tmp_path, journal_sha256=result["journal_sha256"])
    assert seen == list(MODULE["PHASES"])
    assert handoff["status"] == "FIXTURE_HANDOFF_REVIEW_ONLY"
    assert handoff["boundary_status"] == "SYNTHETIC_UNVERIFIED"
    assert handoff["production_authorization"] is False
    assert handoff["runtime_authorized"] is False
    assert handoff["live_admission_verified"] is False


@pytest.mark.parametrize("field", ["receipt", "binding", "attempt", "approval", "order", "state", "origin"])
def test_handoff_refuses_inconsistent_journal_even_with_new_hash(tmp_path, monkeypatch, field):
    run, _ = canonical_fixture_run(tmp_path, monkeypatch)
    run()
    path = tmp_path / "offline-journal.json"
    journal = json.loads(path.read_text())
    if field == "receipt":
        journal["completed"][0]["receipt"]["revision"] = "0067_vector_lock_order"
    elif field == "binding":
        journal["completed"][1]["fixture_binding_sha256"] = "0" * 64
    elif field == "attempt":
        journal["attempt_id"] = "f" * 32
    elif field == "approval":
        journal["completed"][2]["comment_id"] = journal["completed"][0]["comment_id"]
    elif field == "order":
        journal["completed"].reverse()
    elif field == "state":
        journal["status"] = "UNCONFIRMED"
    else:
        journal["approval_origin"] = "GITHUB_V2"
    path.write_text(json.dumps(journal))
    with pytest.raises(RuntimeError, match="HANDOFF_"):
        MODULE["inspect_fixture_handoff"](tmp_path, journal_sha256=sha256(path.read_bytes()).hexdigest())


@pytest.mark.parametrize("filename", ["offline-journal.json", "scope.json", "evidence.json"])
def test_handoff_refuses_file_drift(tmp_path, monkeypatch, filename):
    run, _ = canonical_fixture_run(tmp_path, monkeypatch)
    result = run()
    path = tmp_path / filename
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(RuntimeError, match="HANDOFF_"):
        MODULE["inspect_fixture_handoff"](tmp_path, journal_sha256=result["journal_sha256"])


def test_journal_conflict_is_preserved_and_no_later_phase_runs(tmp_path, monkeypatch):
    def mutate(operation, directory):
        if operation == "schema_apply":
            (directory / "offline-journal.json").write_text('{"conflict":true}')
    run, seen = canonical_fixture_run(tmp_path, monkeypatch, mutate=mutate)
    with pytest.raises(RuntimeError, match="JOURNAL_CHANGED"):
        run()
    assert seen == ["schema_apply"]
    assert (tmp_path / "offline-journal.json").read_text() == '{"conflict":true}'
    assert Window.instances[-1].closed and not Window.instances[-1].reopened



@pytest.mark.parametrize("field,value", [
    ("admission_open", False), ("other_backends", 1), ("other_backends", False),
    ("prepared_transactions", 1), ("pinned_backend", False), ("database_sha256", "b" * 64),
])
def test_reopened_observation_rejects_inconsistent_database_or_admission(field, value):
    receipt = {"admission_open": True, "other_backends": 0, "prepared_transactions": 0,
               "pinned_backend": True, "database_sha256": "a" * 64}
    boundary = {"status": "BACKUP_BOUNDARY_VERIFIED", "database_sha256": "a" * 64}
    MODULE["verify_reopened_receipt"](receipt, boundary)
    receipt[field] = value
    with pytest.raises(RuntimeError, match="REOPEN_"):
        MODULE["verify_reopened_receipt"](receipt, boundary)


@pytest.mark.parametrize("fault", [None, "wrong_ref", "reused", "expired", "real_origin", "custody_changed"])
def test_bound_fixture_approval_is_consumed_at_phase_boundary(tmp_path, monkeypatch, fault):
    from datetime import UTC, datetime, timedelta

    evidence = fixture(tmp_path, monkeypatch)
    phases, approvals, seen = callbacks(evidence)
    pins = {}
    for name in ("catalog.json", "acl.json", "scope.json"):
        path = tmp_path / name
        path.write_text("{}")
        path.chmod(0o600)
        pins[path] = sha256(path.read_bytes()).hexdigest()
    pin_digest = sha256(MODULE["canonical"]({p.name: d for p, d in pins.items()})).hexdigest()
    runtime_pin = {"inputs_sha256": "e" * 64, "database_inputs_sha256": pin_digest}
    events = []
    observed = {"admission_open": False, "other_backends": 0, "prepared_transactions": 0,
                "pinned_backend": True, "database_sha256": "a" * 64}
    original = Window.verify
    def verify(self):
        original(self)
        return dict(observed)
    monkeypatch.setattr(Window, "verify", verify)

    def phase_approval(request):
        name = request["operation"]
        events.append(("approval", name))
        assert request["origin"] == "SYNTHETIC_CI_ONLY"
        assert request["observation"] == observed
        assert Window.instances[-1].closed and not Window.instances[-1].reopened
        journal = json.loads((tmp_path / "offline-journal.json").read_text())
        assert journal["active_fixture_binding"] == request["approval_ref"]
        assert name not in journal["phase_approvals"]
        assert [r["phase"] for r in request["predecessors"]] == list(MODULE["PHASES"][:MODULE["PHASES"].index(name)])
        decision = {"version": 3, "origin": "SYNTHETIC_CI_ONLY", "decision": "accepted",
                    "operation": name, "approval_ref": request["approval_ref"],
                    "comment_id": 500 + MODULE["PHASES"].index(name),
                    "expires_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat()}
        if name == "roles_apply":
            if fault == "wrong_ref":
                decision["approval_ref"] = "b" * 64
            elif fault == "reused":
                decision["comment_id"] = 500
            elif fault == "expired":
                decision["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
            elif fault == "real_origin":
                decision["origin"] = "GITHUB_V2"
            elif fault == "custody_changed":
                observed["database_sha256"] = "f" * 64
        return decision

    extras = {"schema_apply": {"revision": "0072_context_index_fence"},
              "roles_apply": {"legacy_acl_preserved": True},
              "authority_apply": {"authority_receipt_sha256": "b" * 64, "anchor_sha256": "c" * 64}}
    for name in phases:
        def phase(connection, held, *, operation=name):
            held()
            seen.append(operation)
            events.append(("phase", operation))
            journal = json.loads((tmp_path / "offline-journal.json").read_text())
            assert journal["phase_approvals"][operation]["approval_ref"] == journal["active_fixture_binding"]
            return {"status": "COMMITTED", "operation": operation, "inputs_sha256": pin_digest,
                    **extras[operation]}
        phases[name] = phase

    def run():
        with MODULE["attempt_lock"](tmp_path) as lock:
            return MODULE["_execute"](tmp_path, control=None, target=None, evidence=evidence,
                approvals=approvals, phases=phases, reconcile=lambda *_: True, verify_lock=lock,
                canonical_inputs=pins, runtime_pin=runtime_pin, phase_approvals=phase_approval)
    if fault is None:
        result = run()
        journal = json.loads((tmp_path / "offline-journal.json").read_text())
        assert journal["phase_approval_mode"] == "BOUND_CI_FIXTURE"
        assert [r["comment_id"] for r in journal["completed"]] == [500, 501, 502]
        assert events == [(kind, name) for name in MODULE["PHASES"] for kind in ("approval", "phase")]
        handoff = MODULE["inspect_fixture_handoff"](tmp_path, journal_sha256=result["journal_sha256"])
        assert handoff["production_authorization"] is False
        assert handoff["runtime_authorized"] is False
        assert Window.instances[-1].reopened
    else:
        with pytest.raises(RuntimeError, match="PHASE_"):
            run()
        journal = json.loads((tmp_path / "offline-journal.json").read_text())
        assert journal["status"] == "UNCONFIRMED"
        assert seen == ["schema_apply"]
        assert events == [("approval", "schema_apply"), ("phase", "schema_apply"),
                          ("approval", "roles_apply")]
        assert Window.instances[-1].closed and not Window.instances[-1].reopened
