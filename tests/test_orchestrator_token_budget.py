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
            self.now += 1
            observations=iter([snapshot(now=self.now),snapshot(95,self.now)])
            ctl.quota_reader=lambda:next(observations)
            with self.assertRaisesRegex(m.Blocked,"quota_margin"):
                ctl.tick(True)
            self.assertEqual(runner.calls,0)
        finally:
            j.close()

    def test_terminal_cannot_reduce_cumulative_usage(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        higher={**FULL, "input_tokens":80}
        self.assertEqual(ledger.record(553,"r","a",higher,cumulative=True),"held")
        self.assertEqual(ledger.record(553,"r","a",FULL,outcome="ok",cleanup=True),"counter_regression_reconcile")
        view=ledger.projection(snapshot())
        self.assertEqual(view["measured_tokens"],90)
        self.assertEqual(view["active_reservations"],1)
        self.assertEqual(ledger.record(553,"r","a",FULL,outcome="ok",cleanup=True),"counter_regression_reconcile")

    def test_watermark_persists_across_denied_revalidation_and_reset(self):
        ledger=self.ledger()
        old=snapshot()
        self.assertEqual(ledger.admit(553,"r","a","documentary",old),"admitted")
        self.now+=5
        new=snapshot(95,self.now)
        self.assertEqual(ledger.revalidate(553,"r","a",new),"quota_margin")
        self.assertEqual(self.ledger().revalidate(553,"r","a",old),"quota_observation_regressed")
        self.assertEqual(self.ledger().admit(553,"r","b","documentary",old),"quota_observation_regressed")
        self.now=NOW+301
        self.assertEqual(self.ledger().revalidate(553,"r","a",snapshot(0,self.now)),"admitted")
        self.now+=1
        self.assertEqual(self.ledger().admit(553,"r","b","documentary",snapshot(0,NOW+300)),"quota_observation_regressed")

    def test_controller_failed_accounting_is_not_success(self):
        gh,runner=GH(),Runner()
        runner.result.update(usage=FULL,cleanup_confirmed=True)
        c={"repo":"escossio/attention-router","authority":OWNER,"pilots":{
          str(n):{"repo":"escossio/attention-router","comment_id":n,
          "body_sha256":m.digest(approval(n)["body"]),"max_seconds":30,
          "synthetic_id":"ANDY-PILOTO-TEST-"+str(n)} for n in gh.rows}}
        j=m.Journal(Path(self.tmp.name)/"control")
        try:
            ledger=self.ledger()
            record = ledger.record
            ledger.record=lambda *a,**kw:"budget_lock_unavailable"
            ctl=m.Controller(gh,j,c,runner,budget=ledger,quota_reader=snapshot)
            self.assertEqual(ctl.tick(True),"budget_reconciliation_required")
            row=next(iter(j.data.values()))
            self.assertEqual(row["outcome"],"ok")
            self.assertEqual(row["usage"],FULL)
            self.assertEqual(row["budget_status"],"budget_lock_unavailable")
            self.assertEqual(gh.rows[536][1],m.AUDIT)
            self.assertIn("budget_lock_unavailable",gh.comments[536][-1]["body"])
            self.assertEqual(ctl.tick(True),"budget_reconciliation_required")
            self.assertEqual(runner.calls,1)
            old_writes=list(gh.writes)
            ledger.record=record
            key=next(iter(j.data))
            self.assertEqual(ctl.reconcile_budget_receipt(key),"settled")
            self.assertEqual(ctl.reconcile_budget_receipt(key),"settled")
            self.assertEqual(gh.writes,old_writes)
            self.assertEqual(runner.calls,1)
            self.assertEqual(ledger.projection(snapshot())["measured_tokens"],40)
        finally:
            j.close()

    def test_denied_new_admit_blocks_old_reservations_concurrently(self):
        ledger=self.ledger()
        old=snapshot()
        self.now+=2
        with ThreadPoolExecutor(max_workers=6) as pool:
            newer=pool.submit(ledger.admit,553,"new","a","documentary",snapshot(95,self.now))
            self.assertEqual(newer.result(),"quota_margin")
            answers=list(pool.map(lambda n:self.ledger().admit(553,str(n),"a","documentary",old),range(6)))
        self.assertEqual(answers,["quota_observation_regressed"]*6)
        self.assertEqual(ledger.projection(old)["active_reservations"],0)

    def test_acquisition_failure_barrier_across_slots_and_reset(self):
        failures = (None, {}, {"source": "invalid", "observed_at": NOW},
                    {**snapshot(), "windows": []},
                    {**snapshot(), "ordinary_allowed": None},
                    {**snapshot(), "observed_at": NOW + 100},
                    b.limits(result(), "wrong", "codex", NOW, 20))
        for i, failure in enumerate(failures):
            with self.subTest(i=i):
                self.path = Path(self.tmp.name) / str(i)
                self.now = NOW
                ledger = self.ledger()
                old = snapshot()
                self.assertEqual(ledger.admit(553,"r","a","documentary",old),"admitted")
                self.now += 2
                equal = snapshot(now=self.now)
                with ThreadPoolExecutor(max_workers=6) as pool:
                    self.assertEqual(pool.submit(ledger.revalidate,553,"r","a",failure).result(),
                                     "quota_unknown_or_blocked")
                    answers = list(pool.map(lambda n: self.ledger().admit(
                        553,str(n),"a","documentary",old),range(4)))
                self.assertEqual(answers, ["quota_observation_regressed"] * 4)
                self.assertEqual(ledger.revalidate(553,"r","a",equal),"quota_unknown_or_blocked")
                self.assertEqual(ledger.projection(old)["quota"]["status"],"unknown")
                self.assertEqual(ledger.projection(equal)["quota"]["status"],"unknown")
                self.assertEqual(ledger.projection(old)["active_reservations"],1)
                self.now += 1
                self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"admitted")
                self.now = NOW + 301
                self.assertEqual(ledger.admit(553,"reset","a","documentary",None),
                                 "quota_unknown_or_blocked")
                self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),
                                 "quota_unknown_or_blocked")
                self.now += 1
                self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"admitted")

    def test_acquisition_barrier_survives_clock_rollback(self):
        ledger = self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.now += 5
        self.assertEqual(ledger.revalidate(553,"r","a",None),"quota_unknown_or_blocked")
        self.now -= 2
        self.assertEqual(ledger.revalidate(553,"r","a",None),"quota_unknown_or_blocked")
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_observation_regressed")
        self.now = NOW + 5
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.now += 1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"admitted")

    def test_controller_reader_exception_is_unknown_and_durable(self):
        gh, runner = GH(), Runner()
        c = {"repo":"escossio/attention-router","authority":OWNER,"pilots":{
            str(n):{"repo":"escossio/attention-router","comment_id":n,
            "body_sha256":m.digest(approval(n)["body"]),"max_seconds":30,
            "synthetic_id":"ANDY-PILOTO-TEST-"+str(n)} for n in gh.rows}}
        j = m.Journal(Path(self.tmp.name)/"control")
        ledger = self.ledger()
        def unavailable():
            raise OSError("PRIVATE_READER_DETAIL")
        try:
            self.assertEqual(ledger.admit(553,"old","a","documentary",snapshot()),"admitted")
            self.now += 1
            ctl = m.Controller(gh,j,c,runner,budget=ledger,quota_reader=unavailable)
            self.assertEqual(ctl.tick(True),"quota_unknown_or_blocked")
            self.assertEqual(ledger.revalidate(553,"old","a",snapshot()),"quota_observation_regressed")
            self.assertNotIn("PRIVATE_READER_DETAIL",json.dumps(ledger.projection(snapshot())))
            self.assertEqual(ledger.projection(snapshot())["quota"]["status"],"unknown")
            self.assertEqual(runner.calls,0)
            self.assertFalse(gh.writes)
        finally:
            j.close()

    def test_equal_timestamp_never_reopens_quota(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(95)),"quota_margin")
        self.assertEqual(self.ledger().revalidate(553,"r","a",snapshot(1)),"quota_margin")
        self.assertEqual(ledger.projection(snapshot(1))["quota"]["windows"][0]["used_percent"],95)
        self.assertEqual(ledger.projection(None)["quota"]["status"],"unknown")
        conflicting=snapshot(1)
        conflicting["windows"][0]["reset_at"]+=1
        self.assertEqual(ledger.revalidate(553,"r","a",conflicting),"quota_unknown_or_blocked")
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(1)),"quota_unknown_or_blocked")
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(1,self.now)),"admitted")

    def test_failed_terminal_persistence_ack_is_idempotent(self):
        gh,runner=GH(),Runner()
        runner.result.update(usage=FULL,cleanup_confirmed=True)
        c={"repo":"escossio/attention-router","authority":OWNER,"pilots":{
          str(n):{"repo":"escossio/attention-router","comment_id":n,
          "body_sha256":m.digest(approval(n)["body"]),"max_seconds":30,
          "synthetic_id":"ANDY-PILOTO-TEST-"+str(n)} for n in gh.rows}}
        path=Path(self.tmp.name)/"control"
        j=m.Journal(path)
        ledger=self.ledger()
        save=j.save
        def fail_ack(key, **kwargs):
            if kwargs.get("budget_status") == "settled":
                raise OSError("synthetic control journal failure after budget commit")
            save(key, **kwargs)
        j.save=fail_ack
        ctl=m.Controller(gh,j,c,runner,budget=ledger,quota_reader=snapshot)
        try:
            with self.assertRaisesRegex(OSError,"synthetic control journal"):
                ctl.tick(True)
            self.assertEqual(runner.calls,1)
            self.assertEqual(gh.rows[536][1],m.RUN)
            self.assertEqual(ledger.projection(snapshot())["measured_tokens"],40)
            self.assertEqual(ledger.projection(snapshot())["active_reservations"],0)
        finally:
            j.close()
        j=m.Journal(path)
        try:
            resumed=m.Controller(gh,j,c,runner,budget=self.ledger(),quota_reader=snapshot)
            self.assertEqual(resumed.tick(True),"reconciled")
            self.assertEqual(gh.rows[536][1],m.AUDIT)
            self.assertEqual(runner.calls,1)
            self.assertEqual(len([x for x in gh.comments[536] if "AGUARDANDO AUDITORIA" in x["body"]]),1)
            self.assertEqual(next(iter(j.data.values()))["budget_status"],"settled")
            self.assertEqual(ledger.projection(snapshot())["measured_tokens"],40)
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
