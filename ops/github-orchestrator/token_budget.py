"""Offline-first budget contract; no authorization, inference or paid fallback."""
import copy
import hashlib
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
WATERMARK = "_quota_observation"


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


KINDS = ("primary", "secondary")
PROTOCOL = "3d86e43b075adeba2193ec5c22ac92f55afd82e6"
WINDOW_STATES = ("valid", "absent", "null", "malformed", "used_invalid",
                 "reset_missing", "reset_invalid", "expired", "duration_missing",
                 "duration_invalid", "non_applicable", "unknown")
REACHED = ("rate_limit_reached", "workspace_owner_credits_depleted",
           "workspace_member_credits_depleted", "workspace_owner_usage_limit_reached",
           "workspace_member_usage_limit_reached")
CLASSIFICATIONS = {
    "identity": ("verified", "mismatch", "unknown"),
    "bucket": ("coherent", "missing", "mismatch", "extra_unmapped", "conflict", "malformed", "unknown"),
    "ordinary": ("allowed", "denied", "unknown"),
    "spend": ("clear", "reached", "unknown"),
    "reached": ("clear", "reached", "unknown"),
    **{k: WINDOW_STATES for k in KINDS},
}


def contract_binding(contract):
    """Trusted PRIVATE policy, not derived from the RPC response.
    The audit evidence digest identifies the independent account, topology and
    reached-null semantics approval. No default grant or live policy is installed.
    """
    if not isinstance(contract, dict):
        return None
    if (not isinstance(contract.get("account_id"), str) or not contract["account_id"]
            or contract.get("bucket") != "codex" or contract.get("model") != MODEL
            or contract.get("protocol") != PROTOCOL
            or contract.get("windows") not in (["primary"], list(KINDS))
            or contract.get("reached_null_approved") is not True
            or not isinstance(contract.get("evidence_sha256"), str)
            or not re.fullmatch("[0-9a-f]{64}", contract["evidence_sha256"])):
        return None
    fields = {k: contract[k] for k in ("account_id", "bucket", "model", "protocol",
                                      "windows", "reached_null_approved", "evidence_sha256")}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def classify_window(row, name, observed):
    if name not in row:
        return "absent", None
    w = row[name]
    if w is None:
        return "null", None
    if not isinstance(w, dict):
        return "malformed", None
    if not integer(w.get("usedPercent"), 0, 100):
        return "used_invalid", None
    if w.get("resetsAt") is None:
        return "reset_missing", None
    if not integer(w["resetsAt"]):
        return "reset_invalid", None
    if w["resetsAt"] <= observed:
        return "expired", None
    if w.get("windowDurationMins") is None:
        return "duration_missing", None
    if not integer(w["windowDurationMins"], 1, 525600):
        return "duration_invalid", None
    return "valid", {"kind": name, "used_percent": w["usedPercent"],
                     "reset_at": w["resetsAt"], "duration_minutes": w["windowDurationMins"]}


def limits(result, expected_account, bucket, observed, ttl, *, contract=None):
    """Classify wire evidence independently from eligibility. No raw IDs projected."""
    states = {k: UNKNOWN for k in CLASSIFICATIONS}
    q = {"source": SOURCE, "status": UNKNOWN, "observed_at": observed,
         "valid_until": observed, "windows": [], "ordinary_allowed": False,
         "classification": states}
    if not isinstance(result, dict) or not integer(observed) or not integer(ttl, 1, 300):
        return q
    account = result.get("accountId")
    if isinstance(expected_account, str) and expected_account and isinstance(account, str) and account:
        states["identity"] = "verified" if account == expected_account else "mismatch"
    ordinary = result.get("ordinaryUsageAllowed")
    states["ordinary"] = "allowed" if ordinary is True else "denied" if ordinary is False else UNKNOWN
    buckets = result.get("rateLimitsByLimitId")
    row = buckets.get(bucket) if isinstance(buckets, dict) and isinstance(bucket, str) else None
    if not isinstance(row, dict):
        states["bucket"] = "missing" if row is None else "malformed"
        return q
    if bucket != "codex" or row.get("limitId") != bucket:
        states["bucket"] = "mismatch"
    elif set(buckets) != {bucket}:
        states["bucket"] = "extra_unmapped"
    elif not isinstance(result.get("rateLimits"), dict) or result["rateLimits"] != row:
        states["bucket"] = "conflict"
    else:
        states["bucket"] = "coherent"
    spend = row.get("spendControlReached")
    states["spend"] = "clear" if spend is False else "reached" if spend is True else UNKNOWN
    # Individual spend controls need independent applicable-limit semantics.
    if row.get("individualLimit") is not None:
        states["spend"] = UNKNOWN if spend is not True else "reached"
    binding = contract_binding(contract)
    bound = bool(binding and states["identity"] == "verified"
                 and contract["account_id"] == expected_account and contract["bucket"] == bucket)
    reached = row.get("rateLimitReachedType")
    if isinstance(reached, str) and reached in REACHED:
        states["reached"] = "reached"
    elif "rateLimitReachedType" in row and reached is None and bound:
        # Only an explicit, independently audited null interpretation permits clear.
        states["reached"] = "clear"
    windows = []
    for name in KINDS:
        state, window = classify_window(row, name, observed)
        if bound and name not in contract["windows"] and state in ("absent", "null"):
            state = "non_applicable"
        states[name] = state
        if window is not None:
            windows.append(window)
    # Partial evidence is never a quota. Preserve classifications but not percentages.
    if not bound or states["bucket"] != "coherent":
        return q
    applicable = contract["windows"]
    if any(states[k] == "valid" for k in KINDS if k not in applicable):
        # Positive conflicting evidence is private and time-bounded. Unlike a
        # missing/incomplete window, it requires audited reconciliation.
        q.update(_binding=binding, _topology_conflict=True,
                 valid_until=min(observed + ttl, *(w["reset_at"] for w in windows)))
        return q
    if any(states[k] != ("valid" if k in applicable else "non_applicable") for k in KINDS):
        return q
    q.update(status="known", windows=windows, topology=list(applicable),
             valid_until=min(observed + ttl, *(w["reset_at"] for w in windows)),
             ordinary_allowed=all(states[k] == v for k, v in
                                  (("ordinary", "allowed"), ("spend", "clear"), ("reached", "clear"))),
             _binding=binding)
    return q


def strict_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def reject_constant(_value):
    raise ValueError("non-JSON numeric constant")


def initialize_valid(result):
    # InitializeResponse v1 in PROTOCOL; no path is retained or projected.
    return (isinstance(result, dict)
            and all(isinstance(result.get(k), str) and result[k]
                    for k in ("codexHome", "platformFamily", "platformOs", "userAgent"))
            and os.path.isabs(result["codexHome"])
            and os.path.normpath(result["codexHome"]) == result["codexHome"])


def workspace_identity(result):
    """Return only the selected ChatGPT workspace ID, never user/email/auth."""
    if not isinstance(result, dict) or result.get("requiresOpenaiAuth") is not True:
        return None
    account = result.get("account")
    routing = result.get("workspaceRouting")
    if not isinstance(account, dict) or account.get("type") != "chatgpt" or not isinstance(routing, dict):
        return None
    identity = routing.get("chatgptAccountId")
    return identity if isinstance(identity, str) and identity else None


def rpc_response(value, request_id):
    """Return (notification, result); fail closed on ambiguous or unrelated messages.
    The pinned app-server wire omits the jsonrpc marker. A 2.0 marker is
    tolerated, never a different version. No server requests are serviced.
    """
    if not isinstance(value, dict) or value.get("jsonrpc", "2.0") != "2.0":
        raise ValueError("rpc envelope")
    if "id" not in value:
        if (isinstance(value.get("method"), str) and value["method"]
                and "result" not in value and "error" not in value):
            return True, None
        raise ValueError("rpc notification")
    if (type(value["id"]) is not int or value["id"] != request_id
            or "method" in value or "params" in value
            or "error" in value or "result" not in value
            or not isinstance(value["result"], dict)):
        raise ValueError("rpc response")
    return False, value["result"]


def read_limits(codex, expected_account, bucket="codex", *, timeout=5, ttl=20, contract=None):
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
                        v = json.loads(line, object_pairs_hook=strict_object, parse_constant=reject_constant)
                        notification, payload = rpc_response(v, request_id)
                        if not notification:
                            return payload
                    left = timeout - (time.monotonic() - started)
                    if left <= 0 or not selector.select(left):
                        break
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk or len(pending) + len(chunk) > 262144:
                        break
                    pending.extend(chunk)
                return None
            send({"id": 1, "method": "initialize", "params": {"clientInfo":
                  {"name": "andy-budget-reader", "version": "1"},
                  "capabilities": {"experimentalApi": True}}})
            if initialize_valid(receive(1)):
                send({"method": "initialized"})
                send({"id": 2, "method": "account/read", "params": {}})
                before = workspace_identity(receive(2))
                if before is not None:
                    send({"id": 3, "method": "account/rateLimits/read",
                          "params": {"excludeResetCreditDetails": True, "supportsLunaReserve": False}})
                    result = receive(3)
                    send({"id": 4, "method": "account/read", "params": {}})
                    after = workspace_identity(receive(4))
                    if after != before or not isinstance(result, dict) or result.get("accountId") != before:
                        result = None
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
    return limits(result, expected_account, bucket, observed, ttl, contract=contract)


def envelope_binding(policy):
    """Private canonical envelope, independently approved for this version.
    Evidence digest is an attestation input, not generated from provider quota.
    """
    if not policy_valid(policy) or type(policy.get("envelope_version")) is not int or policy["envelope_version"] != 1:
        return None
    evidence = policy.get("envelope_evidence_sha256")
    binding = contract_binding(policy.get("quota_contract"))
    if not binding or not isinstance(evidence, str) or not re.fullmatch("[0-9a-f]{64}", evidence):
        return None
    classes = policy["classes"]
    if any(not isinstance(k, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,80}", k)
           or not isinstance(v, dict) or set(v) != {"tokens", "percent"}
           or not integer(v.get("tokens"), 1, policy["task_tokens"])
           or not integer(v.get("percent"), 1, 100) for k, v in classes.items()):
        return None
    fields = {k: policy[k] for k in ("slots", "global_tokens", "task_tokens", "epoch_start",
                                     "audit_margin_percent", "classes", "envelope_version")}
    fields.update(evidence=evidence, quota_binding=binding, model=MODEL, effort=EFFORT)
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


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
        self._policy = copy.deepcopy(policy)
        self.binding = contract_binding(self._policy.get("quota_contract"))
        self.envelope = envelope_binding(self._policy)
        self.topology = tuple(self._policy["quota_contract"]["windows"]) if self.binding else ()

    def policy_current(self):
        return bool(self.envelope and envelope_binding(self.policy) == self.envelope
                    and envelope_binding(self._policy) == self.envelope)

    def topology_conflict(self, snapshot, now, floor):
        return (isinstance(snapshot, dict) and snapshot.get("_topology_conflict") is True
                and snapshot.get("source") == SOURCE and snapshot.get("_binding") == self.binding
                and self.binding is not None and snapshot.get("status") == UNKNOWN
                and integer(snapshot.get("observed_at")) and integer(snapshot.get("valid_until"))
                and floor <= snapshot["observed_at"] <= now < snapshot["valid_until"] <= snapshot["observed_at"] + 300
                and isinstance(snapshot.get("classification"), dict)
                and snapshot["classification"].get("identity") == "verified"
                and snapshot["classification"].get("bucket") == "coherent"
                and any(snapshot["classification"].get(k) == "valid" for k in KINDS if k not in self.topology))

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

    @staticmethod
    def attempts(j):
        # The watermark shares the journal lock but is not a reservation.
        return [r for key, r in j.data.items() if key != WATERMARK]

    def checked_quota(self, snapshot, now):
        q = public_quota(snapshot, now)
        if (q["status"] == "known" and (not self.policy_current() or not self.binding
                or snapshot.get("_binding") != self.binding
                or tuple(q["topology"]) != self.topology)):
            return public_quota(None, now)
        return q

    def ledger_conflict(self, prior, attempts, snapshot, q, now, floor):
        anchor, shape, envelope = prior.get("binding"), prior.get("shape"), prior.get("envelope")
        previous = prior.get("snapshot")
        if prior.get("conflict"):
            return prior.get("conflict_reason", "historical_conflict")
        if self.topology_conflict(snapshot, now, floor):
            return "unexpected_valid_window"
        if self.envelope and not self.policy_current():
            return "envelope_mutation"
        if envelope and envelope != self.envelope:
            return "envelope_drift"
        if (anchor and not envelope) or (not anchor and (attempts or (previous and previous.get("status") == "known"))):
            return "legacy_ledger"
        if any(r.get("envelope") != self.envelope for r in attempts if r["phase"] != "settled"):
            return "attempt_envelope_drift"
        if (anchor and anchor != self.binding) or (anchor and isinstance(snapshot, dict)
                and snapshot.get("status") == "known" and snapshot.get("_binding") != anchor):
            return "binding_drift"
        if (shape and q["status"] == "known" and q["observed_at"] >= floor
                and {w["kind"]: w["duration_minutes"] for w in q["windows"]} != shape):
            return "duration_drift"
        return None

    def observe(self, j, snapshot, now):
        """Serialize observations; topology/account/envelope drift requires audit."""
        q = self.checked_quota(snapshot, now)
        prior = j.data.get(WATERMARK, {})
        previous = prior.get("snapshot")
        attempts = self.attempts(j)
        floor = max([prior.get("observed_at", 0)] + [r["observed_at"] for r in attempts])
        anchor, shape, envelope = prior.get("binding"), prior.get("shape"), prior.get("envelope")
        current_shape = {w["kind"]: w["duration_minutes"] for w in q["windows"]}
        conflict = self.ledger_conflict(prior, attempts, snapshot, q, now, floor)
        if conflict:
            # Preserve the first durable conflict receipt and all attempt rows.
            if not prior.get("conflict"):
                evidence = {"reason": conflict, "detected_at": now}
                if conflict == "unexpected_valid_window":
                    evidence.update(observed_at=snapshot["observed_at"],
                                    classification=q.get("classification", {}))
                j.save(WATERMARK, phase="observation", observed_at=max(now, floor),
                       snapshot=public_quota(None, now), binding=anchor, shape=shape,
                       envelope=envelope, conflict=True, conflict_reason=conflict,
                       conflict_receipt=evidence)
            return "quota_unknown_or_blocked", public_quota(None, now)
        if q["status"] != "known":
            stamp = max(now, floor)
            if prior.get("observed_at") != stamp or previous != q:
                j.save(WATERMARK, phase="observation", observed_at=stamp, snapshot=q, binding=anchor, shape=shape, envelope=envelope)
            return "quota_unknown_or_blocked", q
        stamp = q["observed_at"]
        if stamp < floor:
            return "quota_observation_regressed", q
        if stamp == prior.get("observed_at") and previous is not None:
            q = merge_equal(q, previous, now)
        if prior.get("observed_at") != stamp or previous != q:
            j.save(WATERMARK, phase="observation", observed_at=stamp, snapshot=q,
                   binding=anchor or self.binding, shape=shape or current_shape,
                   envelope=envelope or self.envelope)
        q = public_quota(q, now)
        return ("admitted" if q["status"] == "known" and q["ordinary_allowed"]
                else "quota_unknown_or_blocked"), q

    def admit(self, issue, run, attempt, task_class, snapshot, model=MODEL, effort=EFFORT):
        if (not integer(issue, 1) or not all(isinstance(x, str) and re.fullmatch("[a-zA-Z0-9_-]{1,80}", x)
                for x in (run, attempt, task_class)) or model != MODEL or effort != EFFORT):
            return "budget_identity_or_model"
        key = f"{issue}/{run}/{attempt}"
        def reserve(j):
            p, now = self._policy, self.clock()
            reason, sanitized = self.observe(j, snapshot, now)
            if key in j.data:
                return "duplicate_attempt"
            if reason != "admitted":
                return reason
            ws = sanitized["windows"]
            estimate = p["classes"].get(task_class)
            if not isinstance(estimate, dict) or not integer(estimate.get("tokens"), 1, p["task_tokens"]) or not integer(estimate.get("percent"), 1, 100):
                return "estimate_unknown"
            rows = self.attempts(j)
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
                              if r["phase"] != "settled" or r["ended_at"] >= sanitized["observed_at"])
                if w["used_percent"] + pending + estimate["percent"] + p["audit_margin_percent"] > 100:
                    return "quota_margin"
            j.save(key, phase="held", issue=issue, run=run, attempt=attempt, task_class=task_class,
                   model=model, effort=effort, started_at=now, observed_at=sanitized["observed_at"],
                   reserved_tokens=tokens, reserved_percent=estimate["percent"], envelope=self.envelope,
                   usage={}, uncertainty=True, outcome="unknown")
            return "admitted"
        return self.transaction(reserve)

    def revalidate(self, issue, run, attempt, snapshot):
        """Immediately before dispatch; external consumption can close admission."""
        key = f"{issue}/{run}/{attempt}"
        def check(j):
            now = self.clock()
            reason, q = self.observe(j, snapshot, now)
            current = j.data.get(key)
            if current is None or current["phase"] != "held":
                return "reservation_missing"
            if reason != "admitted":
                return reason
            if not self.policy_current() or current.get("envelope") != self.envelope:
                return "quota_unknown_or_blocked"
            pending = sum(r["reserved_percent"] for r in self.attempts(j)
                          if r["phase"] != "settled" or r["ended_at"] >= q["observed_at"])
            if any(w["used_percent"] + pending + self._policy["audit_margin_percent"] > 100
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
            if r.get("thread_id") is not None or any(x.get("thread_id") == thread_id for x in self.attempts(j)):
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
            if cumulative and (r.get("thread_id") is not None or thread_id is not None) and (
                    not thread_id or r.get("thread_id") != thread_id):
                return "thread_conflict"
            old, new = r["usage"], usage(counters)
            terminal = outcome in ("ok", "failed", "timeout", "invalid_output", "blocked_or_failed")
            overlaps = new.keys() & old.keys()
            lower = any(new[k] < old[k] for k in overlaps)
            higher = any(new[k] > old[k] for k in overlaps) or bool(new.keys() - old.keys())
            source = "terminal_receipt" if terminal else "cumulative_event" if cumulative else "partial_receipt"
            # Old cumulative updates are not a terminal receipt. They may be
            # discarded only if they contain no new/higher count.
            if cumulative and not terminal and not higher and (lower or new == old):
                return "duplicate_or_old_event"
            if r["phase"] == "settled" and terminal and cleanup is True and new == old and outcome == r["outcome"]:
                return "already_settled"
            # Never overwrite a higher count, even if the terminal source says
            # cleanup succeeded. Keep both sanitized evidence and the hold;
            # a later repeat is not authority to resolve a discrepancy.
            merged = {**old, **{k: max(old.get(k, 0), v) for k, v in new.items()}}
            coherent = usage(merged) == merged
            if (r.get("counter_conflict") or lower or not coherent or
                    r["phase"] == "settled"):
                if not r.get("counter_conflict") or (coherent and merged != old):
                    j.save(key, phase="held", usage=merged if coherent else old,
                           counter_conflict=True, uncertainty=True, conflict_usage=new,
                           conflict_source=source, conflict_outcome=outcome if terminal else None)
                return "counter_regression_reconcile"
            complete = len(new) == len(COUNTERS) and len(merged) == len(COUNTERS)
            settled = terminal and cleanup is True and complete
            sources = {**r.get("usage_sources", {}), **{k: source for k in new if k not in old or new[k] > old[k]}}
            j.save(key, phase="settled" if settled else "held", usage=merged, usage_sources=sources,
                   uncertainty=not settled, outcome=outcome if terminal else r["outcome"],
                   terminal_usage=new if terminal else r.get("terminal_usage"),
                   ended_at=self.clock() if terminal else r.get("ended_at"))
            return "settled" if settled else "held"
        return self.transaction(update)

    def projection(self, snapshot):
        def view(j):
            rows = self.attempts(j)
            now = self.clock()
            q = self.checked_quota(snapshot, now)
            prior = j.data.get(WATERMARK, {})
            floor = max([prior.get("observed_at", 0)] + [r["observed_at"] for r in rows])
            if self.ledger_conflict(prior, rows, snapshot, q, now, floor):
                q = public_quota(None, now)
            elif prior and q["status"] == "known":
                if q["observed_at"] < prior["observed_at"]:
                    q = public_quota(prior["snapshot"], now)
                elif q["observed_at"] == prior["observed_at"]:
                    q = merge_equal(q, prior["snapshot"], now)
            return {"version": 1, "quota": q, "active_reservations":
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
    """Strict display projection; never an admission credential or private binding."""
    unknown = {"source": SOURCE, "status": UNKNOWN, "windows": []}
    if not isinstance(snapshot, dict) or snapshot.get("source") != SOURCE:
        return unknown
    raw_states = snapshot.get("classification")
    states = {k: raw_states.get(k) if isinstance(raw_states, dict)
              and raw_states.get(k) in values else UNKNOWN for k, values in CLASSIFICATIONS.items()}
    unknown["classification"] = states
    if snapshot.get("status") != "known":
        return unknown
    if not integer(snapshot.get("observed_at")) or not integer(snapshot.get("valid_until")) or not snapshot["observed_at"] <= now < snapshot["valid_until"] <= snapshot["observed_at"] + 300:
        return unknown
    topology = snapshot.get("topology")
    windows = snapshot.get("windows")
    if (topology not in (["primary"], list(KINDS)) or not isinstance(windows, list)
            or len(windows) != len(topology) or states["identity"] != "verified"
            or states["bucket"] != "coherent"
            or any(states[k] != ("valid" if k in topology else "non_applicable") for k in KINDS)
            or type(snapshot.get("ordinary_allowed")) is not bool):
        return unknown
    clean = []
    for w in windows:
        if (not isinstance(w, dict) or w.get("kind") not in topology
                or not integer(w.get("used_percent"), 0, 100)
                or not integer(w.get("reset_at"), snapshot["valid_until"])
                or not integer(w.get("duration_minutes"), 1, 525600)):
            return unknown
        clean.append({k: w[k] for k in ("kind", "used_percent", "reset_at", "duration_minutes")})
    if [w["kind"] for w in clean] != topology:
        return unknown
    allowed = snapshot["ordinary_allowed"] and all(states[k] == v for k, v in
                     (("ordinary", "allowed"), ("spend", "clear"), ("reached", "clear")))
    return {"source": SOURCE, "status": "known", "windows": clean, "topology": list(topology),
            "classification": states, "observed_at": snapshot["observed_at"],
            "valid_until": snapshot["valid_until"], "ordinary_allowed": allowed}



def merge_equal(q, previous, now):
    """Conservative same-second merge, shared by admission and read-only display."""
    q, previous = public_quota(q, now), public_quota(previous, now)
    if q["status"] != "known" or previous["status"] != "known":
        return public_quota(None, now)
    old = {w["kind"]: w for w in previous["windows"]}
    if (set(old) != {w["kind"] for w in q["windows"]}
            or any((w["reset_at"], w["duration_minutes"]) !=
                   (old[w["kind"]]["reset_at"], old[w["kind"]]["duration_minutes"])
                   for w in q["windows"])):
        return public_quota(None, now)
    q["windows"] = [{**w, "used_percent": max(w["used_percent"], old[w["kind"]]["used_percent"])}
                    for w in q["windows"]]
    q["valid_until"] = min(q["valid_until"], previous["valid_until"])
    for key in ("ordinary", "spend", "reached"):
        if q["classification"][key] != previous["classification"][key]:
            q["classification"][key] = UNKNOWN
    q["ordinary_allowed"] = q["ordinary_allowed"] and previous["ordinary_allowed"]
    return public_quota(q, now)
