"""Read-only consumer of the sanitized #535 snapshot. No controller dependency."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import stat

STATES = ("Planejado", "Fila de execução", "Em execução", "Fila de auditoria",
          "Aguardando proprietário", "Concluído")
TOKEN_KEYS = ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_output_tokens")
LIMIT = 128 * 1024
# Producer v1: poll_seconds 10..3600; valid_until = observed_at + 2 * poll_seconds.
MAX_VALIDITY = dt.timedelta(seconds=7200)


def integer(v):
    if type(v) is not int or not 0 <= v <= 2**53 - 1:
        raise ValueError("integer")
    return v


def choice(v, allowed):
    if v not in allowed:
        raise ValueError("enum")
    return v


def stamp(v):
    t = dt.datetime.fromisoformat(v)
    if t.utcoffset() != dt.timedelta(0):
        raise ValueError("UTC required")
    return t


def time_value(v):
    return None if v is None else stamp(v).isoformat()


def tokens(v):
    if v is None:
        return None
    if not isinstance(v, dict):
        raise ValueError("usage")
    return {k: integer(v[k]) for k in TOKEN_KEYS if k in v and v[k] is not None} or None


def issue(v):
    n = integer(v)
    if not n:
        raise ValueError("issue")
    return n


def entry(v, returned=False):
    if v is None:
        return None
    sha = v["sha"]
    if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("sha")
    result = {"issue": issue(v["issue"]), "sha": sha, "tokens": tokens(v["tokens"])}
    if returned:
        duration = v["duration_seconds"]
        if duration is not None and (type(duration) not in (int, float) or not 0 <= duration <= 86400):
            raise ValueError("duration")
        result.update(outcome=choice(v["outcome"], ("ok", "timeout", "failed",
                      "invalid_output", "blocked_or_failed", "unknown")),
                      at=time_value(v["at"]), duration_seconds=duration)
    else:
        result["started_at"] = time_value(v["started_at"])
    return result


def execution_health(value, observed, now):
    """Optional v1 extension. No private provenance, PID, argv or raw errors."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 256:
        raise ValueError("execution health")
    states = ("active", "waiting", "unknown", "suspect_inactive", "terminated_without_return", "orphan")
    reasons = ("evidence_unavailable", "host_or_boot_changed", "sample_expired",
               "identity_mismatch", "absence_confirmed", "return_recorded",
               "live_without_expected_owner", "heartbeat_unavailable", "heartbeat_expired",
               "waiting_ci", "waiting_dependency", "verified_checkpoint", "unbound_remote")
    rows = []
    for row in value:
        attempt, run = row["attempt"], row["run"]
        unbound = attempt is None and run is None
        if not unbound and any(not isinstance(v, str) or not re.fullmatch("[0-9a-f]{32}", v) for v in (attempt, run)):
            raise ValueError("attempt or run")
        elapsed = row["heartbeat_age_seconds"]
        duration = integer(row["valid_for_seconds"])
        if duration > 8:
            raise ValueError("execution health validity")
        validity = observed + dt.timedelta(seconds=duration)
        state, reason = choice(row["state"], states), choice(row["reason"], reasons)
        elapsed = None if elapsed is None else integer(elapsed)
        if now >= validity and state != "unknown":
            state, reason, elapsed = "unknown", "sample_expired", None
        source = choice(row.get("progress_source","none"), ("none","codex_event","workspace_checkpoint","terminal"))
        progress_age = row.get("progress_age_seconds")
        progress_age = None if progress_age is None else integer(progress_age)
        phase = choice(row.get("agent_phase","unknown"), ("unknown","thread_open","turn_open","turn_closed"))
        terminal_activity = choice(row.get("terminal_activity","unknown"), ("unknown","observed","not_observed"))
        if unbound and (state != "unknown" or reason != "unbound_remote" or source != "none"
                        or progress_age is not None or phase != "unknown" or terminal_activity != "unknown"
                        or elapsed is not None):
            raise ValueError("unbound is not runtime")
        if progress_age is not None:
            if progress_age + max(0, int((now-observed).total_seconds())) > 30:
                source, progress_age, phase = "none", None, "unknown"
        rows.append({"issue": issue(row["issue"]), "run": run, "attempt": attempt,
                     "progress_source":source,"progress_age_seconds":progress_age,"agent_phase":phase,
                     "terminal_activity":terminal_activity,
                     "state": state, "reason": reason, "valid_until": validity.isoformat(),
                     "heartbeat_age_seconds": elapsed})
    if len({(row["issue"],row["attempt"]) if row["attempt"] is None else row["attempt"] for row in rows}) != len(rows):
        raise ValueError("duplicate attempt")
    return rows


def budget_view(v, now):
    if not isinstance(v, dict) or v.get("version") != 1:
        raise ValueError("budget schema")
    result = {"version": 1, **{k: integer(v[k]) for k in
              ("active_reservations", "reserved_tokens", "measured_tokens", "uncertain_attempts")}}
    q = v["quota"]
    out = {"status": "unknown", "source": "codex-app-server/account/rateLimits/read", "windows": []}
    if q.get("source") != out["source"]:
        raise ValueError("budget provenance")
    if q.get("status") == "known":
        observed, valid = integer(q["observed_at"]), integer(q["valid_until"])
        if observed <= now.timestamp() < valid <= observed + 300:
            w = q["windows"]
            if not isinstance(w, list) or len(w) != 2 or {x["kind"] for x in w} != {"primary", "secondary"}:
                raise ValueError("budget windows")
            rows = []
            for x in w:
                used, reset, duration = integer(x["used_percent"]), integer(x["reset_at"]), integer(x["duration_minutes"])
                if used > 100 or reset <= now.timestamp() or not 1 <= duration <= 525600:
                    raise ValueError("budget window")
                rows.append({"kind": x["kind"], "used_percent": used, "reset_at": reset, "duration_minutes": duration})
            out.update(status="known", windows=rows, observed_at=observed, valid_until=valid,
                       ordinary_allowed=q.get("ordinary_allowed") is True)
    result["quota"] = out
    return result


def manual_presence(value, observed, now):
    """Allowlisted optional observation; invalid extension never breaks v1 readers."""
    try:
        status = choice(value["status"], ("ok", "overflow", "unavailable"))
        rows = value["rows"]
        if not isinstance(rows, list) or len(rows) > 256 or (status == "ok" and len(rows) > 8):
            raise ValueError("manual rows")
        out = []
        for row in rows:
            n = issue(row["issue"])
            attempt = row["attempt"]
            activity = choice(row["activity"], ("recent", "unknown"))
            reason = choice(row["reason"], ("unbound", "incomplete", "invalid_event", "conflict", "checkpoint", "expired"))
            checkpoint, valid = row["checkpoint_at"], row["valid_until"]
            phase = choice(row["phase"], (None, "progress", "waiting_ci", "waiting_dependency"))
            comment = row["comment_id"]
            dep = row["dependency"]
            dep_state = choice(row["dependency_state"], (None, *STATES))
            ci = choice(row["ci"], ("unknown", "pending", "completed"))
            ci_valid = row["ci_valid_until"]
            if attempt is None:
                if (any(v is not None for v in (checkpoint, valid, phase, comment, dep, dep_state, ci_valid))
                        or activity != "unknown" or ci != "unknown" or reason in ("checkpoint", "expired")):
                    raise ValueError("unbound manual row")
            else:
                if not isinstance(attempt, str) or not re.fullmatch("[0-9a-f]{32}", attempt):
                    raise ValueError("attempt")
                if (not phase or not issue(comment) or reason not in ("checkpoint", "expired")
                        or stamp(checkpoint) > observed or stamp(valid)-stamp(checkpoint) != dt.timedelta(seconds=120)
                        or (activity == "recent") != (reason == "checkpoint")):
                    raise ValueError("checkpoint")
                if now >= stamp(valid):
                    activity, reason = "unknown", "expired"
                if dep is not None and (not issue(dep) or dep == n or phase != "waiting_dependency"):
                    raise ValueError("dependency")
                if dep is None and dep_state is not None:
                    raise ValueError("dependency state")
                if ci == "unknown" and ci_valid is not None:
                    raise ValueError("CI validity")
                if ci != "unknown":
                    if ci_valid is None or stamp(ci_valid) > observed + dt.timedelta(seconds=60):
                        raise ValueError("CI validity")
                    if now >= stamp(ci_valid):
                        ci, ci_valid = "unknown", None
            if status != "ok" and attempt is not None:
                raise ValueError("partial inventory")
            out.append(dict(issue=n, attempt=attempt, activity=activity, reason=reason,
                phase=phase, checkpoint_at=time_value(checkpoint), valid_until=time_value(valid),
                comment_id=comment, dependency=dep, dependency_state=dep_state,
                ci=ci, ci_valid_until=time_value(ci_valid)))
        if len({r["issue"] for r in out}) != len(out):
            raise ValueError("duplicate issue")
        return {"status":status, "rows":out}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {"status":"unavailable", "rows":[]}


def sanitize(raw, now):
    if type(raw["schema_version"]) is not int or raw["schema_version"] != 1:
        raise ValueError("schema")
    observed, valid = stamp(raw["observed_at"]), stamp(raw["valid_until"])
    if valid <= observed or valid - observed > MAX_VALIDITY or observed > now:
        raise ValueError("snapshot time")
    if now > valid:
        return {"status": "stale", "observed_at": observed.isoformat(),
                "valid_until": valid.isoformat()}
    running = entry(raw["running"])
    slots = integer(raw["slot_limit"])
    scope = choice(raw.get("observation_scope", "runtime"), ("runtime", "queue_only"))
    if scope == "queue_only":
        if (raw["mode"] != "inactive" or raw["health"] != "unknown"
                or raw["running_count"] is not None or raw["pending_reconciliation_count"] is not None
                or running is not None or raw["last_return"] is not None):
            raise ValueError("queue observation cannot assert runtime")
        count, pending = None, None
    else:
        count = integer(raw["running_count"])
        pending = integer(raw["pending_reconciliation_count"])
        if count != int(running is not None):
            raise ValueError("slots")
    if slots != 1:
        raise ValueError("slots")
    historical = raw.get("historical_return")
    if historical is not None:
        if scope != "queue_only":
            raise ValueError("historical scope")
        source_at = stamp(historical["source_observed_at"])
        history = entry(historical, True)
        if history["at"] is None or not stamp(history["at"]) <= source_at < observed:
            raise ValueError("historical time")
        historical = dict(history, source_observed_at=source_at.isoformat())
    queue = raw["queue"]
    if queue is not None:
        pilots = queue["pilots"]
        if not isinstance(pilots, list) or len(pilots) > 1000:
            raise ValueError("pilots")
        pilots = [{"issue": issue(p["issue"]), "state": choice(p["state"], STATES)} for p in pilots]
        if len({p["issue"] for p in pilots}) != len(pilots):
            raise ValueError("duplicate pilot")
        queue = {"counts": {k: integer(queue["counts"][k]) for k in STATES}, "pilots": pilots}
    health_rows = execution_health(raw.get("execution_health"), observed, now)
    if scope == "queue_only" and health_rows is not None and any(row["attempt"] is not None for row in health_rows):
        raise ValueError("queue observation cannot assert execution health")
    poll = raw["last_poll"]
    return {"status": "fresh", "schema_version": 1, "observed_at": observed.isoformat(),
            "valid_until": valid.isoformat(), "mode": choice(raw["mode"], ("inactive", "dry_run", "isolated_pilot")),
            "health": choice(raw["health"], ("idle", "running", "blocked", "unknown")),
            "running_count": count, "slot_limit": slots,
            "pending_reconciliation_count": pending,
            "observation_scope": scope,
            "last_poll": {"at": time_value(poll["at"]), "outcome": choice(poll["outcome"], (None, "ok", "error"))},
            "queue": queue, "running": running, "last_return": entry(raw["last_return"], True),
            "historical_return": historical, "execution_health": health_rows,
            **({"budget": budget_view(raw["budget"], now)} if "budget" in raw else {}),
            **({"manual_presence": manual_presence(raw["manual_presence"], observed, now)} if "manual_presence" in raw else {})}


def configured_id(name):
    raw = os.environ.get(name, "")
    if not re.fullmatch(r"[0-9]{1,10}", raw):
        raise ValueError("identity configuration")
    value = int(raw)
    if value >= 2**32 - 1:
        raise ValueError("identity configuration")
    return value


def open_private_directory(directory, producer, group):
    """Walk each absolute path component by fd; never follow a symlink.
    Root-owned sticky directories (e.g. /tmp) are safe only because each
    selected child must also have a trusted owner and protected metadata.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in directory.parts[1:]:
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
            info = os.fstat(fd)
            trusted_sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
            if info.st_uid not in (0, producer) or (info.st_mode & 0o022 and not trusted_sticky):
                raise PermissionError("untrusted ancestor")
        info = os.fstat(fd)
        if (info.st_uid != producer or info.st_gid != group
                or stat.S_IMODE(info.st_mode) not in (0o700, 0o750)):
            raise PermissionError("directory identity or permissions")
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_snapshot(static_root, now=None):
    """Only a fixed filename in a privately configured local directory.
    No query/path inputs, symlinks, FIFOs, network requests or raw errors.
    Explicit Unix identities are required whenever the source is enabled.
    """
    configured = os.environ.get("ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR")
    if not configured:
        return {"status": "disabled"}
    try:
        producer = configured_id("ANDY_OPS_ORCHESTRATOR_PRODUCER_UID")
        group = configured_id("ANDY_OPS_ORCHESTRATOR_PROJECTION_GID")
        reader = configured_id("ANDY_OPS_ORCHESTRATOR_READER_UID")
        if os.geteuid() != reader:
            raise PermissionError("reader identity")
        directory = Path(configured)
        if (not directory.is_absolute() or directory == Path("/")
                or str(directory) != configured or ".." in directory.parts):
            raise ValueError("directory")
        root = Path(static_root).resolve()
        if directory == root or root in directory.parents:
            raise ValueError("static root")
        fd = open_private_directory(directory, producer, group)
        try:
            directory_mode = stat.S_IMODE(os.fstat(fd).st_mode)
            # For a distinct reader, require real group membership and group
            # read/traverse even when the reader is privileged.
            if reader != producer and (group not in {os.getegid(), *os.getgroups()} or directory_mode != 0o750):
                raise PermissionError("reader group")
            f = os.open("state-v1.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(f, "rb") as stream:
                info = os.fstat(stream.fileno())
                mode = stat.S_IMODE(info.st_mode)
                if (not stat.S_ISREG(info.st_mode) or mode not in (0o600, 0o640)
                        or info.st_nlink != 1 or info.st_size > LIMIT):
                    raise ValueError("file boundary")
                if info.st_uid != producer or info.st_gid != group or (reader != producer and mode != 0o640):
                    raise PermissionError("file identity or reader group")
                data = stream.read(LIMIT + 1)
                if len(data) > LIMIT:
                    raise ValueError("size")
        finally:
            os.close(fd)
        return sanitize(json.loads(data), now or dt.datetime.now(dt.timezone.utc))
    except FileNotFoundError:
        return {"status": "unavailable"}
    except PermissionError:
        return {"status": "access_denied"}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError):
        return {"status": "invalid"}
