from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("custody", ROOT / "ops/context-canary/existing_writer_custody.py")
custody = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(custody)


@pytest.fixture()
def frozen(monkeypatch):
    rows = [{"Id": f"{i:064x}", "Image": "sha256:" + f"{i + 100:064x}",
             "State": {"Running": True, "Paused": True, "StartedAt": "synthetic", "ExitCode": 0},
             "RestartCount": 0, "NetworkSettings": {"Networks": {"existing": {"IPAddress": f"192.0.2.{i}"}}}}
            for i in range(1, 8)]
    components = [{"component": name, "baseline_id": row["Id"], "baseline_image": row["Image"],
                   "sources": {"synthetic.py": "b" * 64}} for name, row in zip(sorted(custody.COMPONENTS), rows)]
    spec = {"database_container_id": "d" * 64, "package_sha256": "a" * 64, "components": components}
    database = {"Id": "d" * 64, "Image": "sha256:" + "e" * 64,
                "State": {"Running": True, "Paused": False, "StartedAt": "synthetic"}}
    snapshot = {"revision": "0067_vector_lock_order", "clients": [
        {"address": "192.0.2.1", "idle": True, "transaction": False}],
        "background_writers": 0, "claims": dict.fromkeys(custody.CLAIMS, 0)}
    calls = []
    def run(args, *, input=None):
        calls.append((args, input))
        if args[:3] == ["docker", "container", "inspect"]:
            result = [database] if args[-1] == "d" * 64 else rows
        else:
            assert args[:4] == ["docker", "exec", "-i", "d" * 64]
            assert input.startswith(b"BEGIN TRANSACTION READ ONLY;")
            result = snapshot
        return json.dumps(result).encode()
    monkeypatch.setattr(custody, "run", run)
    return spec, rows, snapshot, calls


def test_probe_rechecks_actual_frozen_instances_and_returns_counters_only(frozen):
    spec, rows, _, calls = frozen
    result = custody.probe(spec, deepcopy(rows))
    assert result["safe"] and result["package_sha256"] == spec["package_sha256"]
    assert result["container_ids"] == sorted(row["Id"] for row in rows)
    assert result["counts"] == {"clients": 1, "unknown_clients": 0, "busy_clients": 0,
                                "background_writers": 0, "active_claims": 0}
    assert "192.0.2" not in json.dumps(result)
    assert len([x for x in calls if x[0][:3] == ["docker", "container", "inspect"]]) == 4
    assert len([x for x in calls if x[1]]) == 2


@pytest.mark.parametrize("state", [{"Running": True, "Paused": False}, {"Running": False, "Paused": True}])
def test_caller_cannot_assert_frozen_without_docker_proof(frozen, state):
    spec, rows, _, calls = frozen
    supplied = deepcopy(rows)
    rows[0]["State"].update(state)
    with pytest.raises(ValueError, match="ALL_WRITERS_MUST_BE_FROZEN"):
        custody.probe(spec, supplied)
    assert not any(input for _, input in calls)


@pytest.mark.parametrize("address", [None, "127.0.0.1", "192.0.2.200"])
def test_unknown_idle_database_clients_refuse(frozen, address):
    spec, rows, snapshot, _ = frozen
    snapshot["clients"][0]["address"] = address
    with pytest.raises(ValueError, match="UNKNOWN_DATABASE_CLIENT"):
        custody.probe(spec, rows)


@pytest.mark.parametrize("change", [{"idle": False}, {"transaction": True}])
def test_idle_in_transaction_and_busy_clients_refuse(frozen, change):
    spec, rows, snapshot, _ = frozen
    snapshot["clients"][0].update(change)
    with pytest.raises(ValueError, match="DATABASE_NOT_QUIESCENT"):
        custody.probe(spec, rows)


@pytest.mark.parametrize("table", sorted(custody.CLAIMS))
def test_every_active_claim_family_refuses_even_if_lease_would_be_expired(frozen, table):
    spec, rows, snapshot, _ = frozen
    snapshot["claims"][table] = 1
    with pytest.raises(ValueError, match="UNRESOLVED_DURABLE_CLAIM"):
        custody.probe(spec, rows)


def test_history_pending_and_ambiguous_are_not_reclassified_as_active():
    assert "AMBIGUOUS" not in custody.SQL
    assert "PENDING" not in custody.CLAIMS["outbox_messages"]
    for word in ("DELETE", "UPDATE", "INSERT", "ALTER", "TRUNCATE"):
        assert word not in custody.SQL
    assert "expires" not in custody.SQL


def test_instance_replacement_and_duplicate_network_identity_refuse(frozen):
    spec, rows, _, _ = frozen
    supplied = deepcopy(rows)
    rows[0]["Image"] = "sha256:" + "f" * 64
    with pytest.raises(ValueError, match="IMAGE_CHANGED"):
        custody.probe(spec, supplied)
    rows[0]["Image"] = supplied[0]["Image"]
    rows[1]["NetworkSettings"] = deepcopy(rows[0]["NetworkSettings"])
    with pytest.raises(ValueError, match="SHARED_NETWORK_IDENTITY"):
        custody.probe(spec, rows)


def test_new_client_between_snapshots_refuses(monkeypatch, frozen):
    spec, rows, snapshot, _ = frozen
    original = custody.database_snapshot
    calls = []
    def changing(database_id):
        calls.append(1)
        if len(calls) == 2:
            snapshot["clients"].append({"address": "192.0.2.99", "idle": True, "transaction": False})
        return original(database_id)
    monkeypatch.setattr(custody, "database_snapshot", changing)
    with pytest.raises(ValueError, match="CUSTODY_CHANGED"):
        custody.probe(spec, rows)


def test_stopped_recheck_requires_no_clients_or_claims(frozen):
    spec, rows, snapshot, _ = frozen
    for row in rows:
        row["State"].update(Running=False, Paused=False, ExitCode=143)
    with pytest.raises(ValueError, match="CUSTODY_NOT_RELEASED"):
        custody.probe_stopped(spec, rows)
    snapshot["clients"] = []
    result = custody.probe_stopped(spec, rows)
    assert result["safe"] and result["counts"]["clients"] == 0
    assert result["scope"] == "STOPPED_INSTANCES_NO_DATABASE_CLIENTS"


@pytest.mark.parametrize("field,value", [("Running", True), ("ExitCode", 137), ("OOMKilled", True)])
def test_forced_or_incomplete_stop_is_not_custody(frozen, field, value):
    spec, rows, snapshot, _ = frozen
    snapshot["clients"] = []
    for row in rows:
        row["State"].update(Running=False, Paused=False, ExitCode=0)
    rows[0]["State"][field] = value
    with pytest.raises(ValueError, match="GRACEFUL_STOP_REQUIRED"):
        custody.probe_stopped(spec, rows)
