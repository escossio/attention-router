"""Read-only custody proof while every pinned existing writer is frozen.

No lease is reset, no attempt is refunded, no history is deleted, and no expiry
is treated as proof of a completed external effect. This proves only the frozen
instances and current DB connections; its caller must preserve that exclusion
until graceful termination and recheck before any schema work.
"""

from contextvars import ContextVar
from functools import wraps
from datetime import UTC, datetime
from hashlib import sha256
from ipaddress import ip_address
import json
import re
import subprocess
import runpy
from pathlib import Path

_RECORDER = ContextVar("custody_failure_recorder", default=None)


def _with_receipt(function):
    @wraps(function)
    def wrapped(*args, recorder=None, **kwargs):
        recorder = recorder if recorder is not None else _RECORDER.get()
        token = _RECORDER.set(recorder)
        try:
            return function(*args, **kwargs)
        except BaseException as exc:
            if recorder is not None:
                recorder.record(exc)
            raise
        finally:
            _RECORDER.reset(token)
    return wrapped


def _observe(**kwargs):
    recorder = _RECORDER.get()
    if recorder is not None:
        recorder.observe(**kwargs)


STOP = runpy.run_path(str(Path(__file__).with_name("existing_worker_stop.py")))

COMPONENTS = {"worker", "api", "vector", "internal-ingress", "neutral-ingress",
              "maestro", "artifact-worker"}
HEX = re.compile(r"[0-9a-f]{64}\Z")
ACTIVE = "('PROCESSING','RUNNING','CLAIMED','VERIFYING')"
CLAIMS = {
    "queue": f"upper(status) IN {ACTIVE}",
    "outbox_messages": f"upper(status) IN {ACTIVE}",
    "timers": f"upper(status) IN {ACTIVE}",
    "execution_leases": "status = 'CLAIMED'",
    "voice_transcriptions": "status = 'PROCESSING'",
    "tts_derivations": "status = 'PROCESSING'",
    "artifact_understandings": "status = 'PROCESSING'",
    "conversation_response_grace_windows":
        "state = 'OPEN' AND (claimed_at IS NOT NULL OR claimed_by IS NOT NULL OR claimed_generation IS NOT NULL)",
    "memory_ingestion_jobs": f"upper(status) IN {ACTIVE}",
    "personal_context_bootstrap_runs": "state = 'RUNNING'",
    "personal_context_bootstrap_batches": "state = 'RUNNING'",
    "scenario_runs": "status IN ('RUNNING','VERIFYING') OR cleanup_state = 'RUNNING'",
    "scenario_step_runs": "status IN ('RUNNING','VERIFYING') OR cleanup_state = 'RUNNING'",
}

# Identifiers/predicates are code constants, never supplied by a manifest. One
# readonly transaction produces a bounded JSON result; no query text/payload,
# usernames, tokens, DSNs or source content are returned.
SQL = """BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='3000ms';
SET LOCAL lock_timeout='1000ms';
SELECT json_build_object(
 'revision', (SELECT version_num FROM alembic_version),
 'clients', coalesce((SELECT json_agg(json_build_object(
   'address', host(client_addr), 'idle', state = 'idle', 'transaction', xact_start IS NOT NULL))
   FROM pg_stat_activity WHERE datname=current_database()
   AND backend_type='client backend' AND pid<>pg_backend_pid()), '[]'::json),
 'background_writers', (SELECT count(*) FROM pg_stat_activity
   WHERE datname=current_database() AND backend_type NOT IN ('client backend','autovacuum worker')),
 'claims', json_build_object(""" + ",".join(
    "'" + table + "', (SELECT count(*) FROM public." + table + " WHERE " + predicate + ")"
    for table, predicate in CLAIMS.items()
) + ")) ;\nCOMMIT;\n"
PSQL = 'exec psql -X -q -A -t -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'


def require(condition, reason):
    if not condition:
        raise ValueError("WRITER_CUSTODY_" + reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def run(args, *, input=None):
    completed = subprocess.run(args, input=input, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=12, check=False)
    _observe(returncode=completed.returncode)
    require(completed.returncode == 0 and len(completed.stdout) <= 1024 * 1024,
            "READ_FAILED")
    return completed.stdout


@_with_receipt
def inspect(ids):
    require(ids and all(isinstance(value, str) and HEX.fullmatch(value) for value in ids)
            and len(set(ids)) == len(ids), "PINNED_IDS_REQUIRED")
    result = json.loads(run(["docker", "container", "inspect", *ids]))
    require(isinstance(result, list) and sorted(row["Id"] for row in result) == sorted(ids),
            "INSTANCE_CHANGED")
    if len(result) > 1:
        _observe(rows=result)
    return result


def frozen_identity(row):
    require(row["State"].get("Running") is True and row["State"].get("Paused") is True,
            "ALL_WRITERS_MUST_BE_FROZEN")
    addresses = []
    for network in row["NetworkSettings"]["Networks"].values():
        for field in ("IPAddress", "GlobalIPv6Address"):
            if value := network.get(field):
                address = ip_address(value)
                require(not address.is_loopback and not address.is_unspecified, "NETWORK_IDENTITY_INVALID")
                addresses.append(str(address))
    require(addresses, "NETWORK_IDENTITY_REQUIRED")
    return {"id": row["Id"], "image": row["Image"], "addresses": sorted(addresses),
            "started_at": row["State"].get("StartedAt"),
            "restart_count": row.get("RestartCount")}


def database_snapshot(database_id):
    require(isinstance(database_id, str) and HEX.fullmatch(database_id), "DATABASE_PIN_REQUIRED")
    # The existing image supplies its existing username/database internally.
    # Neither password nor resolved environment enters the command arguments.
    raw = run(["docker", "exec", "-i", database_id, "sh", "-c", PSQL], input=SQL.encode())
    result = json.loads(raw)
    require(isinstance(result, dict) and set(result) == {
        "revision", "clients", "background_writers", "claims"}, "DATABASE_RESULT_INVALID")
    require(result["revision"] in {"0067_vector_lock_order", "0072_context_index_fence"}, "SCHEMA_UNEXPECTED")
    require(isinstance(result["clients"], list) and len(result["clients"]) <= 1024,
            "CLIENT_RESULT_INVALID")
    require(type(result["background_writers"]) is int and result["background_writers"] >= 0,
            "DATABASE_RESULT_INVALID")
    require(isinstance(result["claims"], dict) and set(result["claims"]) == set(CLAIMS)
            and all(type(n) is int and n >= 0 for n in result["claims"].values()), "CLAIM_RESULT_INVALID")
    return result


def evaluate(snapshot, addresses):
    unknown = busy = 0
    for client in snapshot["clients"]:
        require(isinstance(client, dict) and set(client) == {"address", "idle", "transaction"}
                and type(client["idle"]) is bool and type(client["transaction"]) is bool,
                "CLIENT_RESULT_INVALID")
        address = client["address"]
        if address is None or str(ip_address(address)) not in addresses:
            unknown += 1
        if not client["idle"] or client["transaction"]:
            busy += 1
    return {"clients": len(snapshot["clients"]), "unknown_clients": unknown,
            "busy_clients": busy, "background_writers": snapshot["background_writers"],
            "active_claims": sum(snapshot["claims"].values())}


@_with_receipt
def probe(spec, inspections):
    """Fail closed unless pinned frozen writers have no unresolved custody.

    The caller performs freeze/unfreeze and supplies a hash-bound package. These
    operations are deliberately absent here, so a caller cannot get safe=True by
    asking this module to reset a lease or simply asserting a status.
    """
    require(isinstance(spec, dict) and HEX.fullmatch(spec.get("package_sha256", "")), "PACKAGE_BINDING_REQUIRED")
    components = spec.get("components")
    require(isinstance(components, list) and len(components) == len(COMPONENTS)
            and {item["component"] for item in components} == COMPONENTS, "COMPONENTS_INCOMPLETE")
    expected = {item["baseline_id"]: item["baseline_image"] for item in components}
    require(len(expected) == len(COMPONENTS), "DUPLICATE_INSTANCE")
    require(sorted(row["Id"] for row in inspections) == sorted(expected), "INSTANCE_CHANGED")
    for row in inspections:
        require(row["Image"] == expected[row["Id"]], "IMAGE_CHANGED")
        frozen_identity(row)
    before = inspect(sorted(expected))
    identities = sorted((frozen_identity(row) for row in before), key=lambda row: row["id"])
    require({row["id"]: row["image"] for row in identities} == expected, "IMAGE_CHANGED")
    original = sorted((frozen_identity(row) for row in inspections), key=lambda row: row["id"])
    require(identities == original, "INSTANCE_CHANGED")
    addresses = {value for row in identities for value in row["addresses"]}
    require(len(addresses) == sum(len(row["addresses"]) for row in identities), "SHARED_NETWORK_IDENTITY")
    db_before, = inspect([spec["database_container_id"]])
    require(db_before["State"].get("Running") is True and not db_before["State"].get("Paused"), "DATABASE_UNAVAILABLE")
    _observe(observation_index=1)
    snapshot = database_snapshot(spec["database_container_id"])
    counts = evaluate(snapshot, addresses)
    _observe(counts=counts, observation_basis="DATABASE_SNAPSHOT", observation_index=1)
    require(counts["unknown_clients"] == 0, "UNKNOWN_DATABASE_CLIENT")
    require(counts["busy_clients"] == 0 and counts["background_writers"] == 0, "DATABASE_NOT_QUIESCENT")
    require(counts["active_claims"] == 0, "UNRESOLVED_DURABLE_CLAIM")
    after = sorted((frozen_identity(row) for row in inspect(sorted(expected))), key=lambda row: row["id"])
    require(after == identities, "FREEZE_CHANGED")
    db_after, = inspect([spec["database_container_id"]])
    require(db_after["Image"] == db_before["Image"]
            and db_after["State"].get("StartedAt") == db_before["State"].get("StartedAt")
            and db_after["State"].get("Running") is True and not db_after["State"].get("Paused"), "DATABASE_CHANGED")
    # A second fresh READ COMMITTED snapshot catches connections/claims appearing
    # during the checks. Keep only counters in the returned private receipt.
    _observe(observation_index=2)
    final = database_snapshot(spec["database_container_id"])
    final_counts = evaluate(final, addresses)
    _observe(counts=final_counts, observation_basis="DATABASE_SNAPSHOT", observation_index=2)
    require(final["revision"] == snapshot["revision"] and all(final_counts[key] == 0 for key in
            ("unknown_clients", "busy_clients", "background_writers", "active_claims")), "CUSTODY_CHANGED")
    return {"version": 1, "safe": True, "package_sha256": spec["package_sha256"],
            "container_ids": sorted(expected), "instance_manifest_sha256": sha256(canonical(identities)).hexdigest(),
            "source_manifest_sha256": sha256(canonical(components)).hexdigest(),
            "database_container_id": spec["database_container_id"], "schema": final["revision"],
            "observed_at": datetime.now(UTC).isoformat(), "counts": final_counts,
            "scope": "FROZEN_INSTANCES_CURRENT_CONNECTIONS_ONLY"}


@_with_receipt
def probe_stopped(spec, inspections):
    """Recheck after graceful TERM, before mounting overlays or opening schema work.

    Every database client must now be gone. A refused grace stop or an orphaned
    lease remains an operator-visible refusal, never permission to force-kill.
    """
    require(isinstance(spec, dict) and HEX.fullmatch(spec.get("package_sha256", "")), "PACKAGE_BINDING_REQUIRED")
    components = spec.get("components")
    require(isinstance(components, list) and len(components) == len(COMPONENTS)
            and {item["component"] for item in components} == COMPONENTS, "COMPONENTS_INCOMPLETE")
    expected = {item["baseline_id"]: item["baseline_image"] for item in components}
    require(len(expected) == len(COMPONENTS)
            and sorted(row["Id"] for row in inspections) == sorted(expected), "INSTANCE_CHANGED")

    def stopped(rows):
        values = []
        for row in rows:
            require(row["Image"] == expected[row["Id"]], "IMAGE_CHANGED")
            state = row["State"]
            if spec.get("stop_evidence") is not None:
                STOP["stopped_identity"](spec, row)
            else:
                require(state.get("Running") is False and not state.get("Paused")
                        and not state.get("OOMKilled") and state.get("ExitCode") in (0, 143), "GRACEFUL_STOP_REQUIRED")
            values.append({"id": row["Id"], "image": row["Image"], "exit_code": state["ExitCode"],
                           "finished_at": state.get("FinishedAt"), "restart_count": row.get("RestartCount")})
        return sorted(values, key=lambda row: row["id"])

    original = stopped(inspections)
    before = stopped(inspect(sorted(expected)))
    require(original == before, "INSTANCE_CHANGED")
    _observe(observation_index=1)
    snapshot = database_snapshot(spec["database_container_id"])
    counts = evaluate(snapshot, set())
    _observe(counts=counts, observation_basis="DATABASE_SNAPSHOT", observation_index=1)
    require(counts["clients"] == 0 and counts["background_writers"] == 0
            and counts["active_claims"] == 0, "CUSTODY_NOT_RELEASED")
    after = stopped(inspect(sorted(expected)))
    require(after == before, "STOP_CHANGED")
    _observe(observation_index=2)
    final = database_snapshot(spec["database_container_id"])
    final_counts = evaluate(final, set())
    _observe(counts=final_counts, observation_basis="DATABASE_SNAPSHOT", observation_index=2)
    require(final["revision"] == snapshot["revision"] and final_counts["clients"] == 0
            and final_counts["background_writers"] == 0 and final_counts["active_claims"] == 0,
            "CUSTODY_CHANGED")
    return {"version": 1, "safe": True, "package_sha256": spec["package_sha256"],
            "container_ids": sorted(expected), "instance_manifest_sha256": sha256(canonical(after)).hexdigest(),
            "database_container_id": spec["database_container_id"], "schema": final["revision"],
            "observed_at": datetime.now(UTC).isoformat(), "counts": final_counts,
            "scope": "STOPPED_INSTANCES_NO_DATABASE_CLIENTS"}


@_with_receipt
def probe_worker_stopped(spec, frozen, inspections):
    """The INT worker must release custody while every other writer stays frozen.

    Reject even a transiently observed new claim or worker connection. This is
    paired with the pinned default SIGINT handler and disabled legacy backfill;
    it does not infer absence of external effects from exit 130 alone.
    """
    worker_id = spec["legacy_worker_transition"]["identity"]["id"]
    expected = {row["Id"]: frozen_identity(row) for row in frozen}
    require(len(expected) == len(COMPONENTS) and worker_id in expected, "COMPONENTS_INCOMPLETE")
    def verify(rows):
        _observe(rows=rows)
        require(sorted(row["Id"] for row in rows) == sorted(expected), "INSTANCE_CHANGED")
        for row in rows:
            if row["Id"] == worker_id:
                STOP["stopped_identity"](spec, row)
            else:
                require(frozen_identity(row) == expected[row["Id"]], "FREEZE_CHANGED")
    verify(inspections)
    addresses = {a for key, row in expected.items() if key != worker_id for a in row["addresses"]}
    revision = None
    for observation_index in (1, 2):
        verify(inspect(sorted(expected)))
        _observe(observation_index=observation_index)
        snapshot = database_snapshot(spec["database_container_id"])
        counts = evaluate(snapshot, addresses)
        _observe(counts=counts, observation_basis="DATABASE_SNAPSHOT", observation_index=observation_index)
        require(all(counts[key] == 0 for key in ("unknown_clients", "busy_clients", "background_writers", "active_claims")),
                "WORKER_TRANSITION_CUSTODY_CHANGED")
        require(revision in (None, snapshot["revision"]), "SCHEMA_CHANGED")
        revision = snapshot["revision"]
    verify(inspect(sorted(expected)))
    return {"safe": True, "package_sha256": spec["package_sha256"], "counts": counts,
            "stop_evidence_sha256": sha256(canonical(spec["stop_evidence"])).hexdigest(),
            "schema": revision, "scope": "LEGACY_WORKER_STOPPED_PEERS_FROZEN"}
