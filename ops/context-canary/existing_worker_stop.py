"""One explicit legacy INT transition, bound to a sealed instance and attempt.

The original Python PID 1 has no TERM handler. Only its certified source and
configuration qualify. Future overlays use cooperative TERM instead. A signal
or exit code alone is never evidence of released database custody.
"""

from datetime import UTC, datetime
from hashlib import sha256
import json

LEGACY_SOURCE = "65936cea28cddd170bf83dd63966f8de6434cced581cad46971999a1ad5f3728"
SOURCE = "attention_router/infrastructure/worker.py"


def require(value, reason):
    if not value:
        raise ValueError("WORKER_STOP_" + reason)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def identity(row):
    # Docker does not guarantee Mounts list order across inspect calls. Preserve
    # every complete mount object (and multiplicity), canonicalizing order only.
    configuration = {k: row[k] for k in ("Config", "HostConfig", "Mounts")}
    configuration["Mounts"] = sorted(row["Mounts"], key=digest)
    return {"id": row["Id"], "image": row["Image"],
            "started_at": row["State"]["StartedAt"], "restart_count": row["RestartCount"],
            "configuration_sha256": digest(configuration)}


def legacy_profile(row, source_hash, explicit_id):
    require(row["Id"] == explicit_id and source_hash == LEGACY_SOURCE, "LEGACY_IDENTITY_REQUIRED")
    env = dict(item.split("=", 1) for item in row["Config"]["Env"])
    require(env.get("WHATSAPP_VOICE_BACKFILL_ENABLED") != "true", "LEGACY_AUXILIARY_WRITER_ENABLED")
    require(row["Config"].get("StopSignal", "") == ""
            and row["Config"].get("Entrypoint") is None
            and row["Config"]["Cmd"] == ["python", "-m", "attention_router.infrastructure.worker"]
            and row["HostConfig"]["RestartPolicy"] == {"Name": "unless-stopped", "MaximumRetryCount": 0},
            "LEGACY_CONFIGURATION_CHANGED")
    return {"version": 1, "component": "worker", "signal": "INT", "expected_exit": 130,
            "source_sha256": source_hash, "identity": identity(row)}


def validate_legacy(spec, row):
    profile = spec.get("legacy_worker_transition")
    require(profile is not None, "LEGACY_TRANSITION_NOT_AUTHORIZED")
    worker = next(item for item in spec["components"] if item["component"] == "worker")
    require(worker["baseline_id"] == row["Id"] and worker["baseline_image"] == row["Image"],
            "LEGACY_INSTANCE_CHANGED")
    require(profile == legacy_profile(row, worker["sources"][SOURCE], worker["baseline_id"]),
            "LEGACY_PROFILE_CHANGED")


def stopped_identity(spec, row):
    state = row["State"]
    require(state.get("Running") is False and not state.get("Paused")
            and not state.get("Restarting") and not state.get("OOMKilled"), "INCOMPLETE_STOP")
    proof = spec.get("stop_evidence")
    code = state.get("ExitCode")
    if proof is not None:
        require(proof["package_sha256"] == spec["package_sha256"]
                and type(proof["comment_id"]) is int and proof["comment_id"] > 0
                and bool(proof["attempt_id"])
                and spec["stop_authority"] == {k: proof[k] for k in ("comment_id", "attempt_id")},
                "ATTEMPT_BINDING_REQUIRED")
        signals = [x for x in proof["signals"] if x["identity"]["id"] == row["Id"]]
        require(len(signals) == 1, "SIGNAL_RECEIPT_REQUIRED")
        sent, = signals
        require(sent["status"] == "SENT" and sent["identity"] == identity(row), "INSTANCE_RESTARTED_OR_CHANGED")
        require(datetime.fromisoformat(state["FinishedAt"]) >= datetime.fromisoformat(sent["sent_at"]),
                "STOP_PREDATES_SIGNAL")
        if sent["signal"] == "INT":
            validate_legacy(spec, row)
            require(code == 130, "LEGACY_EXIT_MISMATCH")
        else:
            require(sent["signal"] == "TERM" and code in (0, 143), "TERM_EXIT_MISMATCH")
    else:
        require(code in (0, 143), "SIGNAL_RECEIPT_REQUIRED")
    return {**identity(row), "exit_code": code, "finished_at": state["FinishedAt"]}


def terminate(spec, inspections, *, command, inspect, transition_probe, persist,
              monotonic, sleep, timeout=30, recorder=None):
    try:
        return _terminate(spec, inspections, command=command, inspect=inspect,
            transition_probe=transition_probe, persist=persist, monotonic=monotonic,
            sleep=sleep, timeout=timeout, recorder=recorder)
    except BaseException as exc:
        if recorder is not None:
            recorder.record(exc)
        raise


def _terminate(spec, inspections, *, command, inspect, transition_probe, persist,
               monotonic, sleep, timeout, recorder):
    """Worker first, all peers remain frozen until its custody recheck passes."""
    originals = {row["Id"]: row for row in inspections}
    for row in inspections:
        require(row["State"]["Running"] and row["State"]["Paused"], "FROZEN_WRITERS_REQUIRED")
        require(row["Config"].get("StopSignal", "") in ("", "SIGTERM", "TERM", "15"),
                "STOP_SIGNAL_UNSUPPORTED")
    legacy = spec.get("legacy_worker_transition")
    worker_id = legacy["identity"]["id"] if legacy else None
    if legacy:
        require(worker_id in originals, "LEGACY_INSTANCE_CHANGED")
        validate_legacy(spec, originals[worker_id])
    proof = spec["stop_evidence"]
    require(proof["signals"] == [], "SIGNAL_ATTEMPT_ALREADY_STARTED")
    order = sorted(originals, key=lambda value: (value != worker_id, value))
    for container in order:
        if recorder is not None:
            recorder.enter("legacy_stop" if container == worker_id else "peer_stop")
        # Reinspect ALL peers at each boundary, including already stopped ones.
        observed = inspect(order)
        if recorder is not None:
            recorder.observe(rows=observed)
        for row in observed:
            require(identity(row) == identity(originals[row["Id"]]), "INSTANCE_RESTARTED_OR_CHANGED")
            if any(x["identity"]["id"] == row["Id"] for x in proof["signals"]):
                stopped_identity(spec, row)
            else:
                require(row["State"]["Running"] and row["State"]["Paused"], "FREEZE_CHANGED")
        signal = "INT" if container == worker_id else "TERM"
        sent = {"identity": identity(originals[container]), "signal": signal,
                "sent_at": datetime.now(UTC).isoformat(), "status": "STARTED"}
        if recorder is not None:
            recorder.observe(signal=signal, signal_sent_at=sent["sent_at"], signal_status=sent["status"])
        proof["signals"].append(sent)
        persist(proof)
        command(["docker", "kill", "--signal", signal, container])
        sent["status"] = "SENT"
        if recorder is not None:
            recorder.observe(signal_status="SENT")
        persist(proof)
        deadline = monotonic() + timeout
        while True:
            row, = inspect([container])
            if recorder is not None:
                recorder.observe(rows=[row], observed_state="FROZEN" if row["State"].get("Paused") else
                                 "RUNNING" if row["State"].get("Running") else "STOPPED")
            require(identity(row) == sent["identity"], "INSTANCE_RESTARTED_OR_CHANGED")
            if not row["State"]["Running"]:
                stopped_identity(spec, row)
                break
            require(monotonic() < deadline, "GRACEFUL_STOP_TIMEOUT")
            sleep(0.1)
        if container == worker_id:
            # Allow Docker's restart path to become visible before any peer is
            # resumed. The legacy microproof used the same bounded observation.
            sleep(2)
            if recorder is not None:
                recorder.enter("intermediate_custody")
                recorder.observe(signal=signal, signal_sent_at=sent["sent_at"], signal_status=sent["status"])
            transition_probe(spec, inspections, inspect(order))
    return proof
