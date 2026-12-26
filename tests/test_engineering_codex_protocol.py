"""RPC contract tests with a disposable app-server wire, without inference."""

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/github-orchestrator"))
from engineering_codex import CodexProtocolError, probe_codex_thread, run_codex_turn


THREAD = "00000000-0000-4000-8000-000000000001"
SESSION = "00000000-0000-4000-8000-000000000002"
TURN = "00000000-0000-4000-8000-000000000003"


class Wire(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        script = textwrap.dedent('''
            import json, os, sys, time
            thread = "00000000-0000-4000-8000-000000000001"
            session = "00000000-0000-4000-8000-000000000002"
            turn = "00000000-0000-4000-8000-000000000003"
            def emit(x): print(json.dumps(x), flush=True)
            for line in sys.stdin:
                x = json.loads(line)
                if x.get("method") == "initialize":
                    emit({"id":1,"result":{"codexHome":"/tmp/codex","platformFamily":"unix","platformOs":"linux","userAgent":"test"}})
                elif x.get("method") == "thread/start":
                    assert x["params"]["ephemeral"] is True
                    assert x["params"]["approvalPolicy"] == "never"
                    assert x["params"]["permissions"] == "engineering"
                    assert "sandbox" not in x["params"]
                    if os.environ.get("FAULT") == "require_no_fallback":
                        assert x["params"].get("allowProviderModelFallback") is False
                    cwd = x["params"]["cwd"]
                    model = x["params"]["model"]
                    effective = {"cwd":cwd,"model":model,"modelProvider":"openai",
                                 "approvalPolicy":"never","reasoningEffort":"low",
                                 "activePermissionProfile":{"id":"engineering"},
                                 "sandbox":{"type":"workspaceWrite","networkAccess":False,
                                            "writableRoots":[]},
                                 "thread":{"id":thread,"sessionId":session,"cwd":cwd,"ephemeral":True,
                                           "model":model,"modelProvider":"openai"}}
                    fault = os.environ.get("FAULT")
                    if fault == "fallback_model": effective["model"] = "other-model"
                    if fault == "wrong_provider": effective["modelProvider"] = "other"
                    if fault == "wrong_cwd": effective["cwd"] = "/tmp/other"
                    if fault == "danger_sandbox": effective["sandbox"] = {"type":"dangerFullAccess"}
                    if fault == "network_sandbox": effective["sandbox"]["networkAccess"] = True
                    if fault == "wrong_profile": effective["activePermissionProfile"]["id"] = "documentary"
                    if fault == "wrong_effort": effective["reasoningEffort"] = "high"
                    emit({"id":2,"result":effective})
                elif x.get("method") == "turn/start":
                    if os.environ.get("PROBE_MARKER"):
                        open(os.environ["PROBE_MARKER"], "w").write("turn-started")
                    assert x["params"]["threadId"] == thread
                    assert x["params"]["input"] == [{"type":"text","text":"offline task"}]
                    # Notifications before the response are legal and must keep
                    # their exact identity/order when replayed by the bridge.
                    if os.environ.get("FAULT") != "early_progress":
                        emit({"method":"turn/started","params":{"threadId":thread,"turn":{"id":turn}}})
                    emit({"id":3,"result":{"turn":{"id":turn}}})
                    if os.environ.get("FAULT") == "wrong_turn": turn = "00000000-0000-4000-8000-000000000004"
                    emit({"method":"item/started","params":{"threadId":thread,"turnId":turn,"item":{"id":"x"}}})
                    if os.environ.get("FAULT") != "no_usage":
                        emit({"method":"thread/tokenUsage/updated","params":{"threadId":thread,"turnId":turn,"tokenUsage":{"total":{"inputTokens":12,"cachedInputTokens":2,"outputTokens":4,"reasoningOutputTokens":1,"totalTokens":16}}}})
                    if os.environ.get("FAULT") == "slow_after_usage": time.sleep(5)
                    emit({"method":"turn/completed","params":{"threadId":thread,"turn":{"id":turn,"status":"completed"}}})
        ''')
        self.fake = self.path / "fake.py"
        self.fake.write_text(script)

    def run_wire(self, fault=None, max_gross_tokens=None, processes=None):
        events = []
        def factory(args, **kwargs):
            process = subprocess.Popen([sys.executable, str(self.fake)],
                                       env={**os.environ, "FAULT": fault or ""}, **kwargs)
            if processes is not None:
                processes.append(process)
            return process
        options = {"max_gross_tokens": max_gross_tokens} if max_gross_tokens is not None else {}
        result = run_codex_turn(str(self.fake), "offline task", str(self.path),
                                "model", "low", lambda: None, events.append,
                                seconds=3, factory=factory, **options)
        return result, events

    def test_real_rpc_sequence_and_ids(self):
        receipt, events = self.run_wire()
        self.assertEqual((receipt["session"], receipt["thread"], receipt["turn"]),
                         (SESSION, THREAD, TURN))
        self.assertEqual(receipt["usage"], {"input_tokens":12,"cached_input_tokens":2,
                                            "output_tokens":4,"reasoning_output_tokens":1})
        self.assertEqual([e["kind"] for e in events],
                         ["thread_started", "turn_bound", "turn_started", "progress", "usage", "turn_completed"])
        self.assertNotIn("offline task", str(events))

    def test_mismatched_turn_is_rejected(self):
        with self.assertRaisesRegex(CodexProtocolError, "progress_identity"):
            self.run_wire("wrong_turn")

    def test_missing_usage_is_not_zero(self):
        with self.assertRaisesRegex(CodexProtocolError, "terminal_or_usage_unconfirmed"):
            self.run_wire("no_usage")

    def test_observed_gross_limit_cancels_turn(self):
        processes = []
        started = time.monotonic()
        with self.assertRaisesRegex(CodexProtocolError, "usage_budget_exceeded"):
            self.run_wire("slow_after_usage", max_gross_tokens=15, processes=processes)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].poll())

    def test_progress_before_turn_start_is_rejected(self):
        with self.assertRaisesRegex(CodexProtocolError, "progress_identity"):
            self.run_wire("early_progress")

    def test_effective_thread_drift_blocks_turn(self):
        for fault in ("fallback_model", "wrong_provider", "wrong_cwd",
                      "danger_sandbox", "network_sandbox", "wrong_profile",
                      "wrong_effort"):
            with self.subTest(fault=fault):
                with self.assertRaisesRegex(CodexProtocolError, "thread_effective_mismatch"):
                    self.run_wire(fault)

    def test_provider_fallback_must_be_disabled_explicitly(self):
        receipt, _ = self.run_wire("require_no_fallback")
        self.assertEqual(receipt["outcome"], "ok")

    def test_real_wire_probe_stops_before_turn(self):
        marker = self.path / "turn-attempted"
        def factory(args, **kwargs):
            return subprocess.Popen([sys.executable, str(self.fake)],
                                    env={**os.environ, "PROBE_MARKER": str(marker)}, **kwargs)
        receipt = probe_codex_thread(str(self.fake), str(self.path), "model", "low",
                                     lambda: None, factory=factory)
        self.assertEqual(receipt, {"effective": True, "turn_started": False})
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
