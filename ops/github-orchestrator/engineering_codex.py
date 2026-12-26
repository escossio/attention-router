"""Codex app-server turn adapter for a separately confined engineering worker.

This module performs the real RPC sequence. It does not launch itself from the
controller: the caller must supply the approved prompt, isolated cwd, process
boundary, lease guard and durable evidence writer. No retry is made after an
ambiguous thread/turn start.
"""

import json
import os
import selectors
import signal
import subprocess
import time
import uuid


MAX_LINE = 262144
USAGE = {"inputTokens": "input_tokens", "cachedInputTokens": "cached_input_tokens",
         "outputTokens": "output_tokens", "reasoningOutputTokens": "reasoning_output_tokens"}


class CodexProtocolError(RuntimeError):
    pass


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _pairs(values):
    result = {}
    for key, value in values:
        if key in result:
            raise CodexProtocolError("duplicate_json_key")
        result[key] = value
    return result


def _usage(value):
    if not isinstance(value, dict) or not set(USAGE) <= set(value):
        raise CodexProtocolError("usage_missing")
    counters = {target: value[source] for source, target in USAGE.items()}
    if (any(type(v) is not int or v < 0 for v in counters.values())
            or counters["cached_input_tokens"] > counters["input_tokens"]
            or counters["reasoning_output_tokens"] > counters["output_tokens"]):
        raise CodexProtocolError("usage_invalid")
    return counters


def _effective_thread(started, thread, cwd, model, effort):
    """Reject an effective thread that differs from the approved turn envelope."""
    sandbox = started.get("sandbox")
    profile = started.get("activePermissionProfile")
    checks = {
        "cwd": started.get("cwd") == cwd,
        "model": started.get("model") == model,
        "provider": started.get("modelProvider") == "openai",
        "effort": started.get("reasoningEffort") == effort,
        "approval": started.get("approvalPolicy") == "never",
        "profile": isinstance(profile, dict) and profile.get("id") == "engineering",
        "sandbox": isinstance(sandbox, dict) and sandbox.get("type") == "workspaceWrite",
        "network": isinstance(sandbox, dict) and sandbox.get("networkAccess") is False,
        "roots": isinstance(sandbox, dict) and sandbox.get("writableRoots") == [],
        "thread_cwd": thread.get("cwd") == cwd,
        "thread_model": thread.get("model") == model,
        "thread_provider": thread.get("modelProvider") == "openai",
        "ephemeral": thread.get("ephemeral") is True,
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        # Field names are fixed labels; no raw account, path or model is logged.
        raise CodexProtocolError("thread_effective_mismatch:" + ",".join(failed))


class CodexTurn:
    """Single-use RPC bridge; all metadata emitted to evidence is sanitized."""

    def __init__(self, process, guard, evidence, *, clock=time.monotonic,
                 max_gross_tokens=None):
        self.process, self.guard, self.evidence, self.clock = process, guard, evidence, clock
        self.selector = selectors.DefaultSelector()
        self.selector.register(process.stdout, selectors.EVENT_READ)
        self.pending = bytearray()
        self.session = self.thread = self.turn = None
        self.started = self.completed = False
        self.usage = None
        self.progress = 0
        self.deferred = []
        self.max_gross_tokens = max_gross_tokens

    def send(self, value):
        self.guard()
        data = json.dumps(value, allow_nan=False, separators=(",", ":")).encode() + b"\n"
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def receive(self, deadline):
        while self.clock() < deadline:
            self.guard()
            if b"\n" in self.pending:
                line, _, rest = self.pending.partition(b"\n")
                self.pending = bytearray(rest)
                try:
                    return json.loads(line, object_pairs_hook=_pairs,
                                      parse_constant=lambda _: (_ for _ in ()).throw(CodexProtocolError("constant")))
                except (ValueError, UnicodeError) as exc:
                    raise CodexProtocolError("rpc_json_invalid") from exc
            if self.process.poll() is not None:
                raise CodexProtocolError("app_server_exited")
            if not self.selector.select(min(.1, max(0, deadline-self.clock()))):
                continue
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk or len(self.pending) + len(chunk) > MAX_LINE:
                raise CodexProtocolError("rpc_stream_invalid")
            self.pending.extend(chunk)
        raise CodexProtocolError("rpc_timeout")

    def request(self, number, method, params, deadline):
        self.send({"id": number, "method": method, "params": params})
        while True:
            row = self.receive(deadline)
            if not isinstance(row, dict) or row.get("jsonrpc", "2.0") != "2.0":
                raise CodexProtocolError("rpc_object_invalid")
            if "method" in row and "id" not in row:
                if number == 3 and row["method"].startswith(("turn/", "item/", "thread/tokenUsage/")):
                    self.deferred.append(row)
                else:
                    self.notification(row)
                continue
            if (type(row.get("id")) is not int or row["id"] != number
                    or "error" in row or not isinstance(row.get("result"), dict)):
                raise CodexProtocolError("rpc_response_invalid")
            return row["result"]

    def notification(self, row):
        method, params = row.get("method"), row.get("params")
        if not isinstance(method, str) or not isinstance(params, dict):
            raise CodexProtocolError("notification_invalid")
        if method in ("thread/started", "thread/status/changed"):
            return
        # Any server request, including command/file/network approval, must
        # fail closed. No auto-approval channel exists in this adapter.
        if method.endswith("/requestApproval") or method.endswith("/requestPermissions"):
            raise CodexProtocolError("approval_requested")
        if method == "turn/started":
            turn = params.get("turn")
            if (params.get("threadId") != self.thread or not isinstance(turn, dict)
                    or turn.get("id") != self.turn or self.started):
                raise CodexProtocolError("turn_start_identity")
            self.started = True
            self.evidence({"kind": "turn_started", "session": self.session,
                           "thread": self.thread, "turn": self.turn})
        elif method == "thread/tokenUsage/updated":
            if (not self.started or params.get("threadId") != self.thread
                    or params.get("turnId") != self.turn):
                raise CodexProtocolError("usage_identity")
            value = params.get("tokenUsage")
            counters = _usage(value.get("total") if isinstance(value, dict) else None)
            if self.usage is not None and any(counters[k] < self.usage[k] for k in USAGE.values()):
                raise CodexProtocolError("usage_regression")
            self.usage = counters
            self.evidence({"kind": "usage", "session": self.session,
                           "thread": self.thread, "turn": self.turn, "usage": counters})
            # Provider notifications are asynchronous. This cancels on the
            # first observed limit, while preserving the measured counters;
            # in-flight tokens remain uncertain and the Budget hold remains.
            if (self.max_gross_tokens is not None
                    and counters["input_tokens"] + counters["output_tokens"]
                    >= self.max_gross_tokens):
                raise CodexProtocolError("usage_budget_exceeded")
        elif method in ("item/started", "item/completed", "turn/diff/updated"):
            if (not self.started or params.get("threadId") != self.thread
                    or params.get("turnId") != self.turn):
                raise CodexProtocolError("progress_identity")
            self.progress += 1
            self.evidence({"kind": "progress", "session": self.session,
                           "thread": self.thread, "turn": self.turn,
                           "count": self.progress})
        elif method == "turn/completed":
            turn = params.get("turn")
            if (params.get("threadId") != self.thread or not isinstance(turn, dict)
                    or turn.get("id") != self.turn or not self.started or self.completed):
                raise CodexProtocolError("turn_complete_identity")
            self.completed = True
            self.status = turn.get("status")
            self.evidence({"kind": "turn_completed", "session": self.session,
                           "thread": self.thread, "turn": self.turn,
                           "status": self.status})
        elif method in ("error", "turn/failed"):
            raise CodexProtocolError("codex_error")
        # Other notifications are ignored; they cannot prove completion or
        # progress. In particular, assistant text is never copied to evidence.

    def start_thread(self, *, cwd, model, effort, deadline):
        if (not isinstance(cwd, str) or not os.path.isabs(cwd)
                or not isinstance(model, str) or not model
                or not isinstance(effort, str) or not effort):
            raise CodexProtocolError("turn_parameters_invalid")
        init = self.request(1, "initialize", {"clientInfo":
                            {"name": "andy-engineering-worker", "version": "1"},
                            "capabilities": {"experimentalApi": True}}, deadline)
        if not all(isinstance(init.get(k), str) and init[k]
                   for k in ("codexHome", "platformFamily", "platformOs", "userAgent")):
            raise CodexProtocolError("initialize_invalid")
        self.send({"method": "initialized"})
        started = self.request(2, "thread/start", {"cwd": cwd, "model": model,
                               "modelProvider": "openai", "approvalPolicy": "never",
                               "permissions": "engineering", "ephemeral": True,
                               "allowProviderModelFallback": False,
                               "config": {"model_reasoning_effort": effort}}, deadline)
        thread = started.get("thread")
        if not isinstance(thread, dict) or not _uuid(thread.get("id")) or not _uuid(thread.get("sessionId")):
            raise CodexProtocolError("thread_identity_invalid")
        _effective_thread(started, thread, cwd, model, effort)
        self.thread, self.session = thread["id"], thread["sessionId"]
        self.evidence({"kind": "thread_started", "session": self.session,
                       "thread": self.thread})

    def run(self, *, prompt, cwd, model, effort, deadline):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 16384:
            raise CodexProtocolError("turn_parameters_invalid")
        self.start_thread(cwd=cwd, model=model, effort=effort, deadline=deadline)
        turn = self.request(3, "turn/start", {"threadId": self.thread,
                            "input": [{"type": "text", "text": prompt}],
                            "model": model, "effort": effort, "cwd": cwd}, deadline).get("turn")
        if not isinstance(turn, dict) or not _uuid(turn.get("id")):
            raise CodexProtocolError("turn_identity_invalid")
        self.turn = turn["id"]
        self.evidence({"kind": "turn_bound", "session": self.session,
                       "thread": self.thread, "turn": self.turn})
        for row in self.deferred:
            self.notification(row)
        self.deferred.clear()
        while not self.completed:
            self.notification(self.receive(deadline))
        if self.status != "completed" or self.usage is None:
            raise CodexProtocolError("terminal_or_usage_unconfirmed")
        return {"session": self.session, "thread": self.thread, "turn": self.turn,
                "thread_started": True, "turn_started": self.started,
                "turn_completed": True, "usage": self.usage, "outcome": "ok",
                "progress_count": self.progress}

    def close(self):
        self.selector.close()


def terminate(process):
    """Stop this app-server process group; outer cgroup cleanup remains required."""
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)


def run_codex_turn(codex, prompt, cwd, model, effort, guard, evidence, *,
                   seconds=120, max_gross_tokens=None, factory=subprocess.Popen):
    """Execute one real turn. Caller owns isolated process/cgroup and evidence."""
    if (not os.path.isabs(codex) or not os.path.isfile(codex)
            or type(seconds) is not int or not 1 <= seconds <= 120
            or (max_gross_tokens is not None and
                (type(max_gross_tokens) is not int or not 1 <= max_gross_tokens <= 2**53 - 1))):
        raise CodexProtocolError("client_or_window_invalid")
    process = factory([codex, "app-server", "--listen", "stdio://", "--strict-config"],
                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=subprocess.DEVNULL, bufsize=0, cwd=cwd,
                      start_new_session=True)
    bridge = CodexTurn(process, guard, evidence,
                       max_gross_tokens=max_gross_tokens)
    try:
        return bridge.run(prompt=prompt, cwd=cwd, model=model, effort=effort,
                          deadline=time.monotonic()+seconds)
    finally:
        bridge.close()
        terminate(process)
        process.stdin.close()
        process.stdout.close()


def probe_codex_thread(codex, cwd, model, effort, guard, *, seconds=15,
                       factory=subprocess.Popen):
    """Check effective app-server settings without starting a turn or inference."""
    if (not os.path.isabs(codex) or not os.path.isfile(codex)
            or type(seconds) is not int or not 1 <= seconds <= 15):
        raise CodexProtocolError("client_or_window_invalid")
    process = factory([codex, "app-server", "--listen", "stdio://", "--strict-config"],
                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=subprocess.DEVNULL, bufsize=0, cwd=cwd,
                      start_new_session=True)
    bridge = CodexTurn(process, guard, lambda _: None)
    try:
        bridge.start_thread(cwd=cwd, model=model, effort=effort,
                            deadline=time.monotonic()+seconds)
        return {"effective": True, "turn_started": False}
    finally:
        bridge.close()
        terminate(process)
        process.stdin.close()
        process.stdout.close()
