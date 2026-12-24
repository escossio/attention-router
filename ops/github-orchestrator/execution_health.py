"""Observation only; never an authorization, dispatch, cleanup or return gate."""
import math

STATES = ("active", "waiting", "unknown", "suspect_inactive",
          "terminated_without_return", "orphan")
SAMPLE_TTL = 8
HEARTBEAT_TTL = 12
PROGRESS_TTL = 30
WAIT_PHASES = ("waiting_ci", "waiting_dependency")


def age(now, stamp):
    if type(stamp) not in (float, int) or not math.isfinite(stamp) or not 0 <= stamp <= now:
        return None
    return now - stamp


def classify(binding, sample, heartbeat, phase, *, now, host_boot, controller_active,
             queue_state=None, return_confirmed=False):
    """Only exact identity + fresh evidence support a positive classification.

    Heartbeat is liveness from an explicit controller checkpoint, not progress
    or completion. Waiting requires an explicit phase, not low CPU/log silence.
    """
    unknown = ("unknown", "evidence_unavailable")
    if not binding or not sample or not host_boot:
        return unknown
    if (binding.get("host"), binding.get("boot")) != host_boot:
        return "unknown", "host_or_boot_changed"
    elapsed = age(now, sample.get("at"))
    if elapsed is None or elapsed > SAMPLE_TTL:
        return "unknown", "sample_expired"
    if sample.get("binding") != binding:
        return "unknown", "identity_mismatch"
    presence = sample.get("presence")
    if presence == "absent":
        if not return_confirmed:
            return "terminated_without_return", "absence_confirmed"
        return "unknown", "return_recorded"
    if presence != "present":
        return unknown
    if not controller_active or (queue_state is not None and queue_state != "Em execução"):
        return "orphan", "live_without_expected_owner"
    elapsed = age(now, heartbeat)
    if elapsed is None:
        return "unknown", "heartbeat_unavailable"
    if elapsed > HEARTBEAT_TTL:
        return "suspect_inactive", "heartbeat_expired"
    if phase in WAIT_PHASES:
        return "waiting", phase
    if phase == "running":
        return "active", "verified_checkpoint"
    return unknown


def progress_evidence(event, *, now, attempt):
    """Progress is independently sourced, never a heartbeat or process claim."""
    if not event or event.get("attempt") != attempt:
        return {"progress_source": "none", "progress_age_seconds": None, "agent_phase": "unknown"}
    elapsed = age(now, event.get("at"))
    source, phase = event.get("source"), event.get("phase")
    if elapsed is None or elapsed > PROGRESS_TTL or source not in ("codex_event", "workspace_checkpoint", "terminal"):
        return {"progress_source": "none", "progress_age_seconds": None, "agent_phase": "unknown"}
    return {"progress_source": source, "progress_age_seconds": math.ceil(elapsed),
            "agent_phase": phase if source == "codex_event" and phase in ("thread_open","turn_open","turn_closed") else "unknown"}


def unbound_rows(queue, bound_issues=()):
    """GitHub routing alone: no inferred terminal activity or agent state."""
    if queue is None:
        return None
    rows = [{"issue": n, "run": None, "attempt": None, "state": "unknown",
             "reason": "unbound_remote", "heartbeat_age_seconds":None, "valid_for_seconds":0,
             "progress_source":"none","progress_age_seconds":None,"agent_phase":"unknown",
             "terminal_activity":"unknown"} for n, status in sorted(queue.items())
            if status == "Em execução" and n not in bound_issues]
    return rows if len(rows) <= 256 else None


def alert_transition(previous, state, reason):
    """Deduplicate by attempt (caller journal key) and state/reason transition."""
    if state not in STATES:
        raise ValueError("state")
    signature = [state, reason]
    if previous == signature:
        return previous, False
    return signature, state in ("suspect_inactive", "terminated_without_return", "orphan")


def project(records, *, now, host_boot, active_attempts, queue):
    """Bounded allowlist, no raw process, host, session, unit, journal or token data."""
    rows = []
    for r in records:
        obs = r.get("execution_observation")
        if not obs or (r.get("phase") == "done" and r.get("cleanup_confirmed") is True):
            continue
        binding = obs.get("binding")
        attempt = obs.get("attempt")
        state, reason = classify(binding, obs.get("sample"), obs.get("heartbeat"),
                                 obs.get("phase"), now=now, host_boot=host_boot,
                                 controller_active=attempt in active_attempts,
                                 queue_state=queue.get(r["number"]),
                                 return_confirmed=r.get("phase") == "done")
        elapsed = age(now, obs.get("heartbeat")) if binding and (
            binding.get("host"), binding.get("boot")) == host_boot else None
        sample_age = age(now, (obs.get("sample") or {}).get("at"))
        remaining = max(0, SAMPLE_TTL - sample_age) if sample_age is not None else 0
        if state in ("active", "waiting") and elapsed is not None:
            remaining = min(remaining, max(0, HEARTBEAT_TTL-elapsed))
        progress = progress_evidence(obs.get("progress"), now=now, attempt=attempt) if binding and (
            binding.get("host"),binding.get("boot")) == host_boot else progress_evidence(None,now=now,attempt=attempt)
        rows.append({"issue": r["number"], "run": obs["run"], "attempt": attempt,
                     **progress, "terminal_activity":"unknown",
                     "state": state, "reason": reason,
                     "heartbeat_age_seconds": math.ceil(elapsed) if elapsed is not None else None,
                     "valid_for_seconds": int(remaining)})
    # Overflow is unknown rather than an apparently complete truncated view.
    return rows if len(rows) <= 256 else None
