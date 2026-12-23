"""Offline-first budget contract; no authorization, inference or paid fallback."""
import json
import os
import re
import selectors
import subprocess
import time

MODEL, EFFORT = "gpt-6.2-sol", "low"
COUNTERS = ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_output_tokens")
WIRE = dict(zip(COUNTERS, ("inputTokens", "outputTokens", "cachedInputTokens", "reasoningOutputTokens")))
SOURCE = "codex-app-server/account/rateLimits/read"
MAX_INT = 2**53 - 1
UNKNOWN = "unknown"


def integer(v, low=0, high=MAX_INT):
    return type(v) is int and low <= v <= high


def usage(raw):
    """Unknown is absent; subsets never added to gross tokens."""
    if not isinstance(raw, dict):
        return {}
    out = {k: raw[k] for k in COUNTERS if integer(raw.get(k))}
    for sub, parent in ((COUNTERS[2], COUNTERS[0]), (COUNTERS[3], COUNTERS[1])):
        if sub in out and parent in out and out[sub] > out[parent]:
            out.pop(sub)
    return out


def gross(u):
    if not all(k in u for k in COUNTERS[:2]):
        return None
    return u[COUNTERS[0]] + u[COUNTERS[1]]


def limits(result, expected_account, bucket, observed, ttl):
    """Sanitize only provider fields; account ID is verified, never projected."""
    unknown = {"source": SOURCE, "status": UNKNOWN, "observed_at": observed,
               "valid_until": observed, "windows": [], "ordinary_allowed": False}
    if (not isinstance(result, dict) or not isinstance(expected_account, str)
            or not expected_account or result.get("accountId") != expected_account
            or not integer(observed) or not integer(ttl, 1, 300)):
        return unknown
    buckets = result.get("rateLimitsByLimitId")
    row = buckets.get(bucket) if isinstance(buckets, dict) else None
    if not isinstance(row, dict):
        return unknown
    windows = []
    for name in ("primary", "secondary"):
        w = row.get(name)
        if (not isinstance(w, dict) or not integer(w.get("usedPercent"), 0, 100)
                or not integer(w.get("resetsAt"), observed + 1)
                or not integer(w.get("windowDurationMins"), 1, 525600)):
            return unknown
        windows.append({"kind": name, "used_percent": w["usedPercent"],
                        "reset_at": w["resetsAt"], "duration_minutes": w["windowDurationMins"]})
    ordinary = (result.get("ordinaryUsageAllowed") is True
                and not row.get("rateLimitReachedType")
                and row.get("spendControlReached") is not True)
    return {"source": SOURCE, "status": "known", "observed_at": observed,
            "valid_until": min(observed + ttl, *(w["reset_at"] for w in windows)),
            "windows": windows, "ordinary_allowed": ordinary}


def read_limits(codex, expected_account, bucket="codex", *, timeout=5, ttl=20):
    """Only called by a trusted operator in the verified account context.
    No thread/start, turn/start, credit redemption, login or logging raw payloads.
    """
    started = time.monotonic()
    result = None
    process = None
    try:
        if not os.path.isabs(codex) or not 0 < timeout <= 15:
            raise ValueError("client")
        process = subprocess.Popen([codex, "app-server", "--listen", "stdio://"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=0)
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            pending = bytearray()
            def send(obj):
                process.stdin.write(json.dumps(obj).encode() + b"\n")
            def receive(request_id):
                while time.monotonic() - started < timeout:
                    while b"\n" in pending:
                        line, _, tail = pending.partition(b"\n")
                        pending[:] = tail
                        v = json.loads(line)
                        if isinstance(v, dict) and v.get("id") == request_id:
                            return v.get("result")
                    left = timeout - (time.monotonic() - started)
                    if left <= 0 or not selector.select(left):
                        break
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk or len(pending) + len(chunk) > 262144:
                        break
                    pending.extend(chunk)
                return None
            send({"id": 1, "method": "initialize", "params": {"clientInfo":
                  {"name": "andy-budget-reader", "version": "1"}}})
            if receive(1) is not None:
                send({"method": "initialized"})
                send({"id": 2, "method": "account/rateLimits/read",
                      "params": {"excludeResetCreditDetails": True, "supportsLunaReserve": False}})
                result = receive(2)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        result = None
    finally:
        if process is not None:
            process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()
    # Read latency cannot extend validity; stale response becomes unknown.
    observed = int(time.time())
    if time.monotonic() - started > timeout:
        result = None
    return limits(result, expected_account, bucket, observed, ttl)


def policy_valid(p):
    return (isinstance(p, dict) and integer(p.get("slots"), 1, 6)
            and integer(p.get("global_tokens"), 1)
            and integer(p.get("task_tokens"), 1, p["global_tokens"])
            and integer(p.get("audit_margin_percent"), 1, 99)
            and integer(p.get("epoch_start"), 1)
            and isinstance(p.get("classes"), dict))


class Budget:
    """Durable independent namespace of the existing private Journal.
    Journal factory acquires flock; each transaction reopens and rereads.
    The configured epoch is a local operator budget, NOT a subscription quota.
    """
    def __init__(self, directory, journal_factory, policy, clock=lambda: int(time.time())):
        if not policy_valid(policy) or policy["epoch_start"] > clock():
            raise ValueError("budget_policy")
        self.directory, self.journal_factory, self.policy, self.clock = directory, journal_factory, policy, clock

    def transaction(self, fn):
        deadline = time.monotonic() + 1
        while True:
            try:
                j = self.journal_factory(self.directory)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    return "budget_lock_unavailable"
                time.sleep(.005)
        try:
            return fn(j)
        finally:
            j.close()

    def admit(self, issue, run, attempt, task_class, snapshot, model=MODEL, effort=EFFORT):
        if (not integer(issue, 1) or not all(isinstance(x, str) and re.fullmatch("[a-zA-Z0-9_-]{1,80}", x)
                for x in (run, attempt, task_class)) or model != MODEL or effort != EFFORT):
            return "budget_identity_or_model"
        key = f"{issue}/{run}/{attempt}"
        def reserve(j):
            p, now = self.policy, self.clock()
            if key in j.data:
                return "duplicate_attempt"
            if (not isinstance(snapshot, dict) or snapshot.get("source") != SOURCE
                    or snapshot.get("status") != "known" or snapshot.get("ordinary_allowed") is not True
                    or not integer(snapshot.get("observed_at")) or not integer(snapshot.get("valid_until"))
                    or not snapshot["observed_at"] <= now < snapshot["valid_until"] <= snapshot["observed_at"] + 300):
                return "quota_unknown_or_blocked"
            sanitized = public_quota(snapshot, now)
            if sanitized["status"] != "known" or not sanitized["ordinary_allowed"]:
                return "quota_unknown_or_blocked"
            ws = sanitized["windows"]
            estimate = p["classes"].get(task_class)
            if not isinstance(estimate, dict) or not integer(estimate.get("tokens"), 1, p["task_tokens"]) or not integer(estimate.get("percent"), 1, 100):
                return "estimate_unknown"
            rows = list(j.data.values())
            # Never reuse a provider observation older than an admitted reservation.
            if any(r["observed_at"] > snapshot["observed_at"] for r in rows):
                return "quota_observation_regressed"
            active = [r for r in rows if r["phase"] != "settled"]
            if len(active) >= p["slots"]:
                return "slot_limit"
            history = [gross(r.get("usage", {})) for r in rows if r["phase"] == "settled"
                       and r["task_class"] == task_class and r["model"] == model and r["effort"] == effort]
            tokens = max([estimate["tokens"]] + [v for v in history if v is not None])
            if tokens > p["task_tokens"]:
                return "task_budget"
            # Local budget with unknown terminal usage held until reconciliation.
            spent = sum(max(r["reserved_tokens"], gross(r.get("usage", {})) or 0)
                        if r["phase"] != "settled" else gross(r["usage"])
                        for r in rows if r["phase"] != "settled" or r["ended_at"] >= p["epoch_start"])
            if spent + tokens > p["global_tokens"]:
                return "global_budget"
            # Percent envelope is an independently approved conservative bound,
            # not a conversion from tokens. Include unsettled and post-read usage.
            for w in ws:
                pending = sum(r["reserved_percent"] for r in rows
                              if r["phase"] != "settled" or r["ended_at"] >= snapshot["observed_at"])
                if w["used_percent"] + pending + estimate["percent"] + p["audit_margin_percent"] > 100:
                    return "quota_margin"
            j.save(key, phase="held", issue=issue, run=run, attempt=attempt, task_class=task_class,
                   model=model, effort=effort, started_at=now, observed_at=snapshot["observed_at"],
                   reserved_tokens=tokens, reserved_percent=estimate["percent"],
                   usage={}, uncertainty=True, outcome="unknown")
            return "admitted"
        return self.transaction(reserve)

    def revalidate(self, issue, run, attempt, snapshot):
        """Immediately before dispatch; external consumption can close admission."""
        key = f"{issue}/{run}/{attempt}"
        def check(j):
            now = self.clock()
            q = public_quota(snapshot, now)
            current = j.data.get(key)
            if current is None or current["phase"] != "held":
                return "reservation_missing"
            if q["status"] != "known" or not q["ordinary_allowed"]:
                return "quota_unknown_or_blocked"
            if any(r["observed_at"] > q["observed_at"] for r in j.data.values()):
                return "quota_observation_regressed"
            pending = sum(r["reserved_percent"] for r in j.data.values()
                          if r["phase"] != "settled" or r["ended_at"] >= q["observed_at"])
            if any(w["used_percent"] + pending + self.policy["audit_margin_percent"] > 100
                   for w in q["windows"]):
                return "quota_margin"
            return "admitted"
        return self.transaction(check)

    def bind_thread(self, issue, run, attempt, thread_id):
        """Trusted launch receipt: one fresh thread per reserved attempt."""
        if not isinstance(thread_id, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,100}", thread_id):
            return "invalid_thread"
        key = f"{issue}/{run}/{attempt}"
        def bind(j):
            r = j.data.get(key)
            if r is None or r["phase"] != "held":
                return "unknown_attempt"
            if r.get("thread_id") == thread_id:
                return "bound"
            if r.get("thread_id") is not None or any(x.get("thread_id") == thread_id for x in j.data.values()):
                return "thread_conflict"
            j.save(key, phase="held", thread_id=thread_id)
            return "bound"
        return self.transaction(bind)

    def record_event(self, issue, run, attempt, event):
        counters = app_server_total(event)
        if not counters:
            return "unknown_event"
        thread_id = event["params"].get("threadId")
        if not isinstance(thread_id, str) or not thread_id:
            return "thread_conflict"
        return self.record(issue, run, attempt, counters, cumulative=True, thread_id=thread_id)

    def record(self, issue, run, attempt, counters, *, cumulative=False, outcome=None, cleanup=False, thread_id=None):
        """Same attempt only. Late duplicate cumulative totals never add counters.
        Terminal settlement requires complete observed counts and verified cleanup.
        Caller binds app-server thread/turn identity before giving cumulative totals.
        """
        key = f"{issue}/{run}/{attempt}"
        def update(j):
            r = j.data.get(key)
            if r is None:
                return "unknown_attempt"
            if r["phase"] == "settled":
                return "already_settled"
            if cumulative and (r.get("thread_id") is not None or thread_id is not None) and (
                    not thread_id or r.get("thread_id") != thread_id):
                return "thread_conflict"
            old = r["usage"]
            new = usage(counters)
            if cumulative and any(new[k] < old[k] for k in new.keys() & old.keys()):
                if any(new[k] > old[k] for k in new.keys() & old.keys()):
                    return "counter_regression_reconcile"
                return "duplicate_or_old_event"
            if cumulative and new == old and outcome is None:
                return "duplicate_or_old_event"
            merged = usage({**old, **new})
            terminal = outcome in ("ok", "failed", "timeout", "invalid_output", "blocked_or_failed")
            complete = len(new) == len(COUNTERS) and len(merged) == len(COUNTERS)
            settled = terminal and cleanup is True and complete
            j.save(key, phase="settled" if settled else "held", usage=merged,
                   uncertainty=not settled, outcome=outcome if terminal else r["outcome"],
                   ended_at=self.clock() if terminal else None)
            return "settled" if settled else "held"
        return self.transaction(update)

    def projection(self, snapshot):
        def view(j):
            rows = list(j.data.values())
            return {"version": 1, "quota": public_quota(snapshot, self.clock()), "active_reservations":
                    sum(r["phase"] != "settled" for r in rows),
                    "reserved_tokens": sum(r["reserved_tokens"] for r in rows if r["phase"] != "settled"),
                    "measured_tokens": sum(gross(r["usage"]) or 0 for r in rows),
                    "uncertain_attempts": sum(r["uncertainty"] for r in rows)}
        return self.transaction(view)


def app_server_total(event):
    """Return only cumulative totals, never last+total. Identity bound by caller."""
    if not isinstance(event, dict) or event.get("method") != "thread/tokenUsage/updated":
        return {}
    try:
        total = event["params"]["tokenUsage"]["total"]
        return usage({k: total.get(v) for k, v in WIRE.items()})
    except (KeyError, AttributeError, TypeError):
        return {}


def public_quota(snapshot, now):
    unknown = {"source": SOURCE, "status": "unknown", "windows": []}
    if not isinstance(snapshot, dict) or snapshot.get("status") != "known" or snapshot.get("source") != SOURCE:
        return unknown
    if not integer(snapshot.get("observed_at")) or not integer(snapshot.get("valid_until")) or not snapshot["observed_at"] <= now < snapshot["valid_until"] <= snapshot["observed_at"] + 300:
        return unknown
    windows = snapshot.get("windows")
    if not isinstance(windows, list) or len(windows) != 2:
        return unknown
    clean = []
    for w in windows:
        if (not isinstance(w, dict) or w.get("kind") not in ("primary", "secondary")
                or not integer(w.get("used_percent"), 0, 100) or not integer(w.get("reset_at"), now+1)
                or not integer(w.get("duration_minutes"), 1, 525600)):
            return unknown
        clean.append({k: w[k] for k in ("kind", "used_percent", "reset_at", "duration_minutes")})
    if len({w["kind"] for w in clean}) != 2:
        return unknown
    return {"source": SOURCE, "status": "known", "windows": clean,
            "observed_at": snapshot["observed_at"], "valid_until": snapshot["valid_until"],
            "ordinary_allowed": snapshot.get("ordinary_allowed") is True}
