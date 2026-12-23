"""Synthetic account/usage and concurrent journal checks, no provider calls."""
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time
import unittest
from test_github_orchestrator import m, GH, Runner, OWNER, approval

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("token_budget", ROOT / "ops/github-orchestrator/token_budget.py")
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
NOW = 1893456000
FULL = dict(input_tokens=30, output_tokens=10, cached_input_tokens=8, reasoning_output_tokens=3)


def policy(slots=6):
    return dict(slots=slots, global_tokens=1000, task_tokens=200, epoch_start=NOW-1,
                audit_margin_percent=10, classes={"documentary": {"tokens":100, "percent":5}})


def result(used=10, now=NOW):
    return {"accountId":"synthetic", "ordinaryUsageAllowed":True,
            "rateLimitsByLimitId":{"codex": {k:{"usedPercent":used,"resetsAt":now+300,
                 "windowDurationMins":60} for k in ("primary","secondary")}}}


def snapshot(used=10, now=NOW):
    return b.limits(result(used, now), "synthetic", "codex", now, 20)


class TestBudget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = NOW
        self.path = Path(self.tmp.name) / "budget"

    def ledger(self, slots=6):
        return b.Budget(self.path, m.Journal, policy(slots), lambda:self.now)

    def test_counter_subset_and_unknown(self):
        self.assertEqual(b.gross(b.usage(FULL)),40)
        self.assertIsNone(b.gross(b.usage({"input_tokens":10})))
        self.assertNotIn("cached_input_tokens", b.usage({**FULL, "cached_input_tokens":31}))
        self.assertNotIn("output_tokens", b.usage({"output_tokens":True}))
        self.assertEqual(b.app_server_total({"method":"thread/tokenUsage/updated",
            "params":{"tokenUsage":{"total":{"inputTokens":30,"outputTokens":10,
            "cachedInputTokens":8,"reasoningOutputTokens":3},"last":{"inputTokens":20}}}}),FULL)

    def test_unknown_and_reset(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",None),"quota_unknown_or_blocked")
        self.assertEqual(b.limits(result(),"wrong","codex",NOW,20)["status"],"unknown")
        self.now=NOW+20
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"quota_unknown_or_blocked")
        self.now=NOW+301
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot(now=self.now)),"admitted")

    def test_external_use_and_model(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot(),effort="high"),"budget_identity_or_model")
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(90)),"quota_margin")
        self.assertEqual(ledger.admit(553,"r","b","documentary",snapshot(90)),"quota_margin")
        self.assertEqual(ledger.admit(553,"r","b","unknown",snapshot()),"estimate_unknown")

    def test_concurrent_1_to_6(self):
        for slots in range(1,7):
            self.path=Path(self.tmp.name)/str(slots)
            ledger=self.ledger(slots)
            def admit(i):
                return ledger.admit(553, str(i), "1","documentary",snapshot())
            with ThreadPoolExecutor(max_workers=8) as pool:
                answers=list(pool.map(admit,range(12)))
            self.assertEqual(answers.count("admitted"),slots)
            self.assertEqual(ledger.projection(snapshot())["active_reservations"],slots)

    def test_duplicate_partial_and_reconciliation(self):
        ledger=self.ledger(1)
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"duplicate_attempt")
        self.assertEqual(ledger.record(553,"r","a",{"input_tokens":30},cumulative=True),"held")
        self.assertEqual(ledger.record(553,"r","a",{"input_tokens":30},cumulative=True),"duplicate_or_old_event")
        self.assertEqual(ledger.record(553,"r","a",FULL,outcome="failed",cleanup=False),"held")
        self.assertEqual(ledger.admit(553,"r","b","documentary",snapshot()),"slot_limit")
        self.assertEqual(ledger.record(553,"r","a",FULL,outcome="failed",cleanup=True),"settled")
        self.assertEqual(ledger.record(553,"r","a",FULL,outcome="failed",cleanup=True),"already_settled")
        v=self.ledger(1).projection(snapshot())
        self.assertEqual(v["active_reservations"],0)
        self.assertEqual(v["measured_tokens"],40)
        self.assertEqual(ledger.admit(553,"r","b","documentary",snapshot()),"admitted")

    def test_event_identity_and_cumulative_dedup(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.assertEqual(ledger.bind_thread(553,"r","a","synthetic-thread"),"bound")
        total={"inputTokens":30,"outputTokens":10,"cachedInputTokens":8,"reasoningOutputTokens":3}
        event={"method":"thread/tokenUsage/updated","params":{"threadId":"wrong","tokenUsage":{"total":total}}}
        self.assertEqual(ledger.record_event(553,"r","a",event),"thread_conflict")
        event["params"]["threadId"]="synthetic-thread"
        self.assertEqual(ledger.record_event(553,"r","a",event),"held")
        self.assertEqual(ledger.record_event(553,"r","a",event),"duplicate_or_old_event")
        self.assertEqual(ledger.projection(snapshot())["measured_tokens"],40)

    def test_local_budget_and_no_secrets(self):
        p=policy()
        p["global_tokens"]=150
        p["task_tokens"]=150
        ledger=b.Budget(self.path,m.Journal,p,lambda:self.now)
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.assertEqual(ledger.admit(553,"r","b","documentary",snapshot()),"global_budget")
        q=snapshot()
        q["private"]="DO_NOT_EXPOSE"
        self.assertNotIn("DO_NOT_EXPOSE",json.dumps(ledger.projection(q)))
        self.assertNotIn("synthetic", json.dumps(ledger.projection(q)))

    def test_controller_denies_before_write_and_launch(self):
        gh,runner=GH(),Runner()
        c={"repo":"escossio/attention-router","authority":OWNER,"pilots":{
          str(n):{"repo":"escossio/attention-router","comment_id":n,
          "body_sha256":m.digest(approval(n)["body"]),"max_seconds":30,
          "synthetic_id":"ANDY-PILOTO-TEST-"+str(n)} for n in gh.rows}}
        path=Path(self.tmp.name)/"control"
        j=m.Journal(path)
        try:
            ctl=m.Controller(gh,j,c,runner,budget=self.ledger(),quota_reader=lambda:None)
            self.assertEqual(ctl.tick(True),"quota_unknown_or_blocked")
            self.assertFalse(gh.writes)
            self.assertEqual(runner.calls,0)
            observations=iter([snapshot(),snapshot(95)])
            ctl.quota_reader=lambda:next(observations)
            with self.assertRaisesRegex(m.Blocked,"quota_margin"):
                ctl.tick(True)
            self.assertEqual(runner.calls,0)
        finally:
            j.close()

    def test_mock_rpc_and_timeout(self):
        fake=Path(self.tmp.name)/"fake"
        fake.write_text("#!/usr/bin/env python3\nimport json,sys,time\n"
            "for line in sys.stdin:\n"
            " q=json.loads(line)\n"
            " if q.get('method')=='initialize': print(json.dumps({'id':1,'result':{}}),flush=True)\n"
            " elif q.get('method')=='initialized': pass\n"
            " elif q.get('method')=='account/rateLimits/read':\n"
            "  assert q['params']['supportsLunaReserve'] is False\n"
            "  now=int(time.time()); w={'usedPercent':12,'resetsAt':now+60,'windowDurationMins':60}\n"
            "  print(json.dumps({'id':2,'result':{'accountId':'synthetic','ordinaryUsageAllowed':True,'rateLimitsByLimitId':{'codex':{'primary':w,'secondary':w}},'private':'not exposed'}}),flush=True)\n"
            " else: raise AssertionError('unexpected RPC')\n")
        fake.chmod(0o700)
        q=b.read_limits(str(fake),"synthetic",timeout=2)
        self.assertEqual(q["status"],"known")
        self.assertNotIn("not exposed",json.dumps(q))
        fake.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(10)\n")
        start=time.monotonic()
        self.assertEqual(b.read_limits(str(fake),"synthetic",timeout=.15)["status"],"unknown")
        self.assertLess(time.monotonic()-start,2)
