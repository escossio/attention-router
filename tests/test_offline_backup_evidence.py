"""Directed refusal tests; independent real restore is covered by the CI proof."""
from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

OPS = Path(__file__).resolve().parents[1] / "ops/context-canary"
B = runpy.run_path(str(OPS / "offline_backup_evidence.py"))
E = runpy.run_path(str(OPS / "execute_offline_database.py"))


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def snapshots():
    before = {
        "database": {"system_id": "12345", "database": "fixture", "oid": 42},
        "backend": {"pid": 321, "started_at": "2026-11-29T00:00:00+00:00"},
        "revision": "0067_vector_lock_order",
        "snapshot": "500:500:", "admission_open": True,
        "claims": dict.fromkeys(B["CLAIMS"], 0),
        "sequence_sha256": "a" * 64, "sequence_count": 1,
        "counts_sql": "SELECT 'fixture'", "counts": '{"fixture": 1}',
    }
    after = {**deepcopy(before), "admission_open": False, "snapshot": "501:501:"}
    return before, after


def test_only_closure_xid_is_accepted(snapshots):
    before, after = snapshots
    result = B["verify_continuity"](before, after)
    assert result["status"] == "BACKUP_BOUNDARY_VERIFIED"
    assert result["closure_xid_advance"] == 1


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("snapshot", "502:502:", "TRANSACTION_GAP"),
    ("snapshot", "500:500:", "TRANSACTION_GAP"),
    ("snapshot", "500:502:500", "SNAPSHOT_NOT_QUIESCENT"),
    ("sequence_sha256", "b" * 64, "STATE_CHANGED_SEQUENCE_SHA256"),
    ("counts", '{"fixture": 2}', "STATE_CHANGED_COUNTS"),
    ("backend", {"pid": 456}, "STATE_CHANGED_BACKEND"),
    ("database", {"oid": 99}, "STATE_CHANGED_DATABASE"),
    ("admission_open", True, "ADMISSION_STATE_INVALID"),
])
def test_continuity_refuses_drift(snapshots, field, value, reason):
    before, after = snapshots
    after[field] = value
    with pytest.raises(RuntimeError, match=reason):
        B["verify_continuity"](before, after)


@pytest.fixture
def bundle(tmp_path, monkeypatch, snapshots):
    before, after = snapshots
    tmp_path.chmod(0o700)
    stopped = {"scope": "SEALED_STOPPED_INVENTORY_ONLY", "stopped_sha256": "b" * 64}
    monkeypatch.setitem(B["verify_bundle"].__globals__, "stopped_inventory", lambda spec: stopped)
    write(tmp_path / "stop-spec.json", {"fixture_only": True})
    write(tmp_path / "custody.json", {"version": 1, "stopped": stopped, "snapshot": before})
    for name in ("backup.dump", "roles.sql"):
        (tmp_path / name).write_bytes(b"fixture test only")
        (tmp_path / name).chmod(0o600)
    h = B["file_hash"](tmp_path / "backup.dump", E)
    roles = B["file_hash"](tmp_path / "roles.sql", E)
    write(tmp_path / "expected.json", {
        "backup_sha256": h, "roles_sha256": roles, "database": before["database"]["database"],
        "revision": before["revision"], "counts_sql": before["counts_sql"], "counts": before["counts"],
    })
    write(tmp_path / "restore-receipt.json", {
        "status": "RESTORE_VERIFIED", "backup_sha256": h, "roles_sha256": roles,
        "revision": before["revision"], "verified_at_utc": datetime.now(UTC).isoformat(),
    })
    facts, _ = B["verify_bundle"](tmp_path, helpers=E)
    write(tmp_path / "evidence.json", facts)
    return facts, before, after


def test_bundle_does_not_claim_gap_before_closure(bundle):
    facts, _, _ = bundle
    assert facts["version"] == 2 and facts["no_write_gap"] == "PENDING_CLOSURE"


@pytest.mark.parametrize(("name", "reason"), [
    ("backup.dump", "BACKUP_EXPECTATION_MISMATCH"),
    ("roles.sql", "BACKUP_EXPECTATION_MISMATCH"),
])
def test_tampered_artifact_refused(tmp_path, bundle, name, reason):
    path = tmp_path / name
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(RuntimeError, match=reason):
        B["verify_bundle"](tmp_path, helpers=E)


def test_restore_receipt_must_bind_both_artifacts(tmp_path, bundle):
    path = tmp_path / "restore-receipt.json"
    value = json.loads(path.read_bytes())
    value["roles_sha256"] = "f" * 64
    write(path, value)
    with pytest.raises(RuntimeError, match="RESTORE_RECEIPT_MISMATCH"):
        B["verify_bundle"](tmp_path, helpers=E)


def test_changed_stopped_inventory_refused(tmp_path, monkeypatch, bundle):
    monkeypatch.setitem(B["verify_bundle"].__globals__, "stopped_inventory", lambda _: {"changed": True})
    with pytest.raises(RuntimeError, match="STOPPED_INVENTORY_CHANGED"):
        B["verify_bundle"](tmp_path, helpers=E)


def test_refused_boundary_never_runs_schema_or_reopens(tmp_path, monkeypatch, bundle):
    _, _, after = bundle
    after["snapshot"] = "502:502:"
    monkeypatch.setitem(B["verify_boundary"].__globals__, "capture", lambda *a, **k: after)

    class Window:
        def __init__(self, *args, **kwargs):
            self.closed = False

        def close_admission(self):
            self.closed = True

        def verify(self):
            assert self.closed
            return {"other_backends": 0}

        def reopen_after_reconciliation(self):
            pytest.fail("reopen must not run")

        def transaction(self):
            pytest.fail("schema transaction must not run")

    monkeypatch.setitem(E["WINDOW"], "OfflineWindow", Window)
    monkeypatch.setitem(E["execute"].__globals__, "runpy", SimpleNamespace(run_path=lambda _: B))
    evidence = tmp_path / "evidence.json"
    def approvals(name):
        return {"version": 2, "decision": "accepted", "operation": name,
                "comment_id": 10 + E["PHASES"].index(name),
                "approval_ref": sha256(name.encode()).hexdigest(),
                "origin": "SYNTHETIC_CI_ONLY", "evidence_sha256": E["digest"](evidence)}

    def never(*args):
        pytest.fail("later phase must not run")

    with pytest.raises(RuntimeError, match="TRANSACTION_GAP"):
        E["execute"](tmp_path, control=None, target=None, evidence=evidence,
                     approvals=approvals, phases=dict.fromkeys(E["PHASES"], never), reconcile=never)
    journal = json.loads((tmp_path / "offline-journal.json").read_bytes())
    assert journal["status"] == "UNCONFIRMED"
    assert journal["phase"] == "backup_boundary"
    assert journal["admission"] == "CLOSED_LAST_CONFIRMED"
    assert journal["completed"] == []
    assert journal["backup_boundary"] == "PENDING_CLOSURE"



def test_static_artifact_review_never_observes_live_inventory(tmp_path, monkeypatch, bundle):
    facts, _, _ = bundle
    def forbidden(*args):
        pytest.fail("static review cannot inspect live inventory")
    monkeypatch.setitem(B["verify_artifacts"].__globals__, "stopped_inventory", forbidden)
    observed, _ = B["verify_artifacts"](tmp_path, helpers=E)
    assert observed == facts
    assert observed["no_write_gap"] == "PENDING_CLOSURE"


@pytest.mark.parametrize("field,value", [("admission_open", False),
    ("revision", "0072_context_index_fence"), ("snapshot", "500:502:500"),
    ("claims", {"unknown": 0})])
def test_artifact_review_rejects_invalid_custody_snapshot(tmp_path, bundle, field, value):
    path = tmp_path / "custody.json"
    data = json.loads(path.read_bytes())
    data["snapshot"][field] = value
    write(path, data)
    with pytest.raises(RuntimeError):
        B["verify_artifacts"](tmp_path, helpers=E)


def test_verified_boundary_returns_exact_closure_witness(tmp_path, monkeypatch, bundle):
    facts, before, after = bundle
    calls = []
    monkeypatch.setitem(B["verify_boundary"].__globals__, "capture", lambda *a, **k: after)
    window = SimpleNamespace(verify=lambda: calls.append("held"))
    receipt, witness = B["verify_boundary"](tmp_path, helpers=E, target=None, window=window,
                                             expected_facts=facts, include_witness=True)
    assert calls == ["held", "held"]
    assert witness == after
    assert receipt["after_sha256"] == B["seal"](witness)
    assert receipt["before_sha256"] == B["seal"](before)
    assert receipt["bundle_sha256"] == B["seal"](facts)
