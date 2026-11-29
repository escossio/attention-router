from copy import deepcopy
from datetime import UTC, datetime, timedelta
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
stop = runpy.run_path(str(ROOT / "ops/context-canary/existing_worker_stop.py"))


@pytest.fixture
def pool():
    names = ["worker", "api", "vector", "internal-ingress", "neutral-ingress", "maestro", "artifact-worker"]
    rows = [{"Id": f"{i:064x}", "Image": "sha256:" + f"{i+100:064x}", "Mounts": [],
             "Config": {"Env": [], "StopSignal": "", "Entrypoint": None,
                        "Cmd": ["python", "-m", "attention_router.infrastructure.worker"]},
             "HostConfig": {"RestartPolicy": {"Name": "unless-stopped", "MaximumRetryCount": 0}},
             "State": {"StartedAt": "2026-01-01T00:00:00Z", "Running": True, "Paused": True},
             "RestartCount": 0, "NetworkSettings": {"Networks": {"existing": {"IPAddress": f"192.0.2.{i}"}}}}
            for i in range(1, 8)]
    spec = {"package_sha256": "a" * 64, "database_container_id": "d" * 64,
            "stop_authority": {"attempt_id": "synthetic-attempt", "comment_id": 1},
            "components": [{"component": name, "baseline_id": row["Id"], "baseline_image": row["Image"],
                            "sources": {stop["SOURCE"]: stop["LEGACY_SOURCE"]}} for name, row in zip(names, rows)],
            "legacy_worker_transition": stop["legacy_profile"](rows[0], stop["LEGACY_SOURCE"], rows[0]["Id"]),
            "stop_evidence": {"package_sha256": "a" * 64, "attempt_id": "synthetic-attempt", "comment_id": 1, "signals": []}}
    return spec, rows


def execute(spec, rows, *, mutate=None, probe=lambda *_: None, timeout=0):
    original = deepcopy(rows)
    commands = []
    receipts = []
    def command(args):
        commands.append(args)
        row = next(row for row in rows if row["Id"] == args[-1])
        row["State"].update(Running=False, Paused=False, ExitCode=130 if args[-2] == "INT" else 0,
                            FinishedAt=(datetime.now(UTC)+timedelta(seconds=1)).isoformat())
        if mutate:
            mutate(row)
    try:
        stop["terminate"](spec, original, command=command,
            inspect=lambda ids: deepcopy([row for row in rows if row["Id"] in ids]),
            transition_probe=probe, persist=lambda p: receipts.append(deepcopy(p)),
            monotonic=lambda: 1, sleep=lambda _: None, timeout=timeout)
    except ValueError as exc:
        return commands, receipts, str(exc)
    return commands, receipts, None


def test_legacy_int_first_then_term_with_persisted_attempt_and_frozen_peers(pool):
    spec, rows = pool
    def probe(_, original, actual):
        assert all(row["State"]["Paused"] for row in original)
        assert not actual[0]["State"]["Running"]
        assert all(row["State"]["Paused"] for row in actual[1:])
    commands, receipts, error = execute(spec, rows, probe=probe)
    assert error is None
    assert commands[0] == ["docker", "kill", "--signal", "INT", rows[0]["Id"]]
    assert all(command[-2] == "TERM" for command in commands[1:])
    assert receipts[0]["signals"][0]["status"] == "STARTED"
    assert receipts[1]["signals"][0]["status"] == "SENT"
    assert len(receipts) == 14


@pytest.mark.parametrize("change,reason", [
    (lambda r: r["State"].update(Running=True), "GRACEFUL_STOP_TIMEOUT"),
    (lambda r: r.update(RestartCount=1), "INSTANCE_RESTARTED_OR_CHANGED"),
    (lambda r: r.update(Image="sha256:" + "f"*64), "INSTANCE_RESTARTED_OR_CHANGED"),
    (lambda r: r["State"].update(ExitCode=0), "LEGACY_EXIT_MISMATCH"),
    (lambda r: r["State"].update(OOMKilled=True), "INCOMPLETE_STOP"),
    (lambda r: r["State"].update(Paused=True), "INCOMPLETE_STOP"),
])
def test_failed_worker_stop_never_resumes_peers_or_forces_kill(pool, change, reason):
    spec, rows = pool
    commands, _, error = execute(spec, rows, mutate=change)
    assert reason in error
    assert len(commands) == 1 and commands[0][-2] == "INT"
    assert all(row["State"]["Paused"] for row in rows[1:])


def test_new_claim_in_transition_refuses_before_peer_signals(pool):
    spec, rows = pool
    def reject(*_):
        raise ValueError("NEW_CLAIM")
    commands, _, error = execute(spec, rows, probe=reject)
    assert error == "NEW_CLAIM" and len(commands) == 1


@pytest.mark.parametrize("field", ["instance", "configuration", "source", "auxiliary"])
def test_legacy_identity_mismatch_refuses_before_signals(pool, field):
    spec, rows = pool
    if field == "instance":
        spec["legacy_worker_transition"]["identity"]["id"] = "e" * 64
    elif field == "configuration":
        rows[0]["Config"]["StopSignal"] = "SIGTERM"
    elif field == "source":
        spec["components"][0]["sources"][stop["SOURCE"]] = "f" * 64
    else:
        rows[0]["Config"]["Env"] = ["WHATSAPP_VOICE_BACKFILL_ENABLED=true"]
    commands, _, error = execute(spec, rows)
    assert error and commands == []


@pytest.mark.parametrize("tamper", ["no_receipt", "other_signal", "other_attempt", "other_instance", "not_sent", "other_authorization"])
def test_exit_130_requires_exact_sent_signal_and_attempt(pool, tamper):
    spec, rows = pool
    assert execute(spec, rows)[2] is None
    if tamper == "no_receipt":
        del spec["stop_evidence"]
    elif tamper == "other_signal":
        spec["stop_evidence"]["signals"][0]["signal"] = "TERM"
    elif tamper == "other_attempt":
        spec["stop_evidence"]["package_sha256"] = "f" * 64
    elif tamper == "other_instance":
        spec["stop_evidence"]["signals"][0]["identity"]["id"] = "f" * 64
    elif tamper == "other_authorization":
        spec["stop_evidence"]["comment_id"] = 2
    else:
        spec["stop_evidence"]["signals"][0]["status"] = "STARTED"
    with pytest.raises(ValueError):
        stop["stopped_identity"](spec, rows[0])


@pytest.mark.parametrize("kind", ["claim", "worker_connection", "peer_thaw", "restart"])
def test_actual_transition_probe_rejects_loss_of_custody(pool, kind):
    spec, rows = pool
    custody = runpy.run_path(str(ROOT / "ops/context-canary/existing_writer_custody.py"))
    original = deepcopy(rows)
    snapshot = {"revision": "0067_vector_lock_order", "clients": [], "background_writers": 0,
                "claims": dict.fromkeys(custody["CLAIMS"], 0)}
    fn = custody["probe_worker_stopped"]
    fn.__globals__["inspect"] = lambda ids: deepcopy([row for row in rows if row["Id"] in ids])
    fn.__globals__["database_snapshot"] = lambda _: snapshot
    def check(s, _, actual):
        if kind == "claim":
            snapshot["claims"]["queue"] = 1
        elif kind == "worker_connection":
            snapshot["clients"] = [{"address": "192.0.2.1", "idle": True, "transaction": False}]
        elif kind == "peer_thaw":
            rows[1]["State"]["Paused"] = False
        else:
            rows[0]["RestartCount"] = 1
        fn(s, original, actual)
    commands, _, error = execute(spec, rows, probe=check)
    assert error and len(commands) == 1


def test_final_custody_accepts_only_bound_legacy_exit_130(pool):
    spec, rows = pool
    assert execute(spec, rows)[2] is None
    custody = runpy.run_path(str(ROOT / "ops/context-canary/existing_writer_custody.py"))
    fn = custody["probe_stopped"]
    fn.__globals__["inspect"] = lambda _: deepcopy(rows)
    fn.__globals__["database_snapshot"] = lambda _: {"revision": "0067_vector_lock_order",
        "clients": [], "background_writers": 0, "claims": dict.fromkeys(custody["CLAIMS"], 0)}
    assert fn(spec, rows)["safe"]
    del spec["stop_evidence"]
    with pytest.raises(ValueError, match="GRACEFUL_STOP_REQUIRED"):
        fn(spec, rows)


def with_mounts(pool):
    spec, rows = pool
    for row in rows:
        row["Mounts"] = [
            {"Type": "bind", "Source": "/synthetic/a", "Destination": "/app/a", "RW": False},
            {"Type": "bind", "Source": "/synthetic/b", "Destination": "/app/b", "RW": True},
        ]
    spec["legacy_worker_transition"] = stop["legacy_profile"](
        rows[0], stop["LEGACY_SOURCE"], rows[0]["Id"])
    return spec, rows


def test_docker_mount_order_changes_across_inspections_and_exit_receipts(pool):
    spec, rows = with_mounts(pool)
    originals = deepcopy(rows)
    commands, receipts = [], []
    observations = 0
    def inspect(ids):
        nonlocal observations
        observations += 1
        result = deepcopy([row for row in rows if row["Id"] in ids])
        if observations % 2:
            for row in result:
                row["Mounts"].reverse()
        return result
    def command(args):
        commands.append(args)
        row = next(row for row in rows if row["Id"] == args[-1])
        row["State"].update(Running=False, Paused=False, ExitCode=130 if args[-2] == "INT" else 0,
                            FinishedAt=(datetime.now(UTC)+timedelta(seconds=1)).isoformat())
    stop["terminate"](spec, originals, command=command, inspect=inspect,
        transition_probe=lambda *_: None, persist=lambda value: receipts.append(deepcopy(value)),
        monotonic=lambda: 0, sleep=lambda _: None)
    assert [args[-2] for args in commands] == ["INT", *["TERM"] * 6]
    assert len(receipts) == 14
    for row in rows:
        row["Mounts"].reverse()
        stop["stopped_identity"](spec, row)
    assert originals[0]["Mounts"][0]["Source"] == "/synthetic/a"


@pytest.mark.parametrize("field,value", [
    ("Source", "/synthetic/other"), ("Destination", "/app/other"),
    ("Type", "volume"), ("RW", True), ("Propagation", "rshared"),
])
@pytest.mark.parametrize("index", [0, 3])
def test_real_mount_change_still_refuses_before_any_signal(pool, field, value, index):
    spec, rows = with_mounts(pool)
    originals = deepcopy(rows)
    rows[index]["Mounts"][0][field] = value
    with pytest.raises(ValueError, match="INSTANCE_RESTARTED_OR_CHANGED"):
        stop["terminate"](spec, originals, command=lambda _: pytest.fail("signal sent"),
            inspect=lambda ids: deepcopy([row for row in rows if row["Id"] in ids]),
            transition_probe=lambda *_: None, persist=lambda _: pytest.fail("attempt recorded"),
            monotonic=lambda: 0, sleep=lambda _: None)


@pytest.mark.parametrize("change", ["missing", "duplicate"])
def test_mount_membership_is_not_hidden_by_order_normalization(pool, change):
    spec, rows = with_mounts(pool)
    original = deepcopy(rows[0])
    if change == "missing":
        rows[0]["Mounts"].pop()
    else:
        rows[0]["Mounts"].append(deepcopy(rows[0]["Mounts"][0]))
    assert stop["identity"](rows[0]) != stop["identity"](original)
