"""Synthetic account/usage and concurrent journal checks, no provider calls."""
import copy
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


def contract(windows=None, account="synthetic"):
    # Synthetic stand-in for private independent audit evidence, not a real policy.
    return dict(account_id=account, bucket="codex", model=b.MODEL, protocol=b.PROTOCOL,
                windows=windows or ["primary", "secondary"], reached_null_approved=True,
                evidence_sha256="a"*64)


def policy(slots=6, quota_contract=None):
    return dict(slots=slots, global_tokens=1000, task_tokens=200, epoch_start=NOW-1,
                audit_margin_percent=10, classes={"documentary": {"tokens":100, "percent":5}},
                quota_contract=quota_contract or contract(), envelope_version=1, envelope_evidence_sha256="b"*64)


def result(used=10, now=NOW):
    row = {k:{"usedPercent":used,"resetsAt":now+300,"windowDurationMins":60}
           for k in ("primary","secondary")}
    row.update(limitId="codex", spendControlReached=False, rateLimitReachedType=None)
    return {"accountId":"synthetic", "ordinaryUsageAllowed":True, "rateLimits":row,
            "rateLimitsByLimitId":{"codex":row}}


def snapshot(used=10, now=NOW):
    return b.limits(result(used, now), "synthetic", "codex", now, 20, contract=contract())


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
            " if q.get('method')=='initialize': print(json.dumps({'id':1,'result':{'codexHome':'/fixture','platformFamily':'unix','platformOs':'linux','userAgent':'fixture'}}),flush=True)\n"
            " elif q.get('method')=='initialized': pass\n"
            " elif q.get('method')=='account/read': print(json.dumps({'id':q['id'],'result':{'account':{'type':'chatgpt'},'requiresOpenaiAuth':True,'workspaceRouting':{'chatgptAccountId':'synthetic'}}}),flush=True)\n"
            " elif q.get('method')=='account/rateLimits/read':\n"
            "  assert q['params']['supportsLunaReserve'] is False\n"
            "  now=int(time.time()); w={'usedPercent':12,'resetsAt':now+60,'windowDurationMins':60}\n"
            "  row={'primary':w,'secondary':w,'limitId':'codex','spendControlReached':False,'rateLimitReachedType':None}\n"
            "  print(json.dumps({'id':3,'result':{'accountId':'synthetic','ordinaryUsageAllowed':True,'rateLimits':row,'rateLimitsByLimitId':{'codex':row},'private':'not exposed'}}),flush=True)\n"
            " else: raise AssertionError('unexpected RPC')\n")
        fake.chmod(0o700)
        q=b.read_limits(str(fake),"synthetic",timeout=2,contract=contract())
        self.assertEqual(q["status"],"known")
        self.assertNotIn("not exposed",json.dumps(q))
        fake.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(10)\n")
        start=time.monotonic()
        self.assertEqual(b.read_limits(str(fake),"synthetic",timeout=.15)["status"],"unknown")
        self.assertLess(time.monotonic()-start,2)

    def test_rpc_without_independent_workspace_identity_stays_unknown(self):
        fake=Path(self.tmp.name)/"quota-only"
        fake.write_text("#!/usr/bin/env python3\nimport json,sys,time\n"
            "for line in sys.stdin:\n"
            " q=json.loads(line)\n"
            " if q.get('method')=='initialize': print(json.dumps({'id':1,'result':{'codexHome':'/fixture','platformFamily':'unix','platformOs':'linux','userAgent':'fixture'}}),flush=True)\n"
            " elif q.get('method')=='initialized': pass\n"
            " elif q.get('method')=='account/rateLimits/read':\n"
            "  w={'usedPercent':12,'resetsAt':int(time.time())+60,'windowDurationMins':60}\n"
            "  row={'primary':w,'secondary':w,'limitId':'codex','spendControlReached':False,'rateLimitReachedType':None}\n"
            "  print(json.dumps({'id':2,'result':{'accountId':'synthetic','ordinaryUsageAllowed':True,'rateLimits':row,'rateLimitsByLimitId':{'codex':row}}}),flush=True)\n"
            " else: break\n")
        fake.chmod(0o700)
        self.assertEqual(b.read_limits(str(fake),"synthetic",timeout=1,contract=contract())["status"],"unknown")

    def test_workspace_identity_and_account_switch_are_fail_closed(self):
        fake=Path(self.tmp.name)/"identity"
        for mode, known in (("matching",True),("different_user_id",True),
                            ("missing_workspace",False),("api_account",False),
                            ("switched_workspace",False),("quota_mismatch",False)):
            with self.subTest(mode=mode):
                fake.write_text("#!/usr/bin/env python3\nimport json,sys,time\n"
                    f"mode={mode!r}\n"
                    "for line in sys.stdin:\n"
                    " q=json.loads(line); method=q['method']; ident=q.get('id')\n"
                    " if method=='initialize': print(json.dumps({'id':ident,'result':{'codexHome':'/fixture','platformFamily':'unix','platformOs':'linux','userAgent':'fixture'}}),flush=True)\n"
                    " elif method=='initialized': pass\n"
                    " elif method=='account/read':\n"
                    "  routing={} if mode=='missing_workspace' else {'chatgptAccountId':'other' if mode=='switched_workspace' and ident==4 else 'synthetic'}\n"
                    "  account={'type':'apiKey'} if mode=='api_account' else {'type':'chatgpt','userId':'other-user' if mode=='different_user_id' else 'user'}\n"
                    "  print(json.dumps({'id':ident,'result':{'account':account,'requiresOpenaiAuth':True,'workspaceRouting':routing}}),flush=True)\n"
                    " elif method=='account/rateLimits/read':\n"
                    "  w={'usedPercent':12,'resetsAt':int(time.time())+60,'windowDurationMins':60}\n"
                    "  row={'primary':w,'secondary':w,'limitId':'codex','spendControlReached':False,'rateLimitReachedType':None}\n"
                    "  print(json.dumps({'id':ident,'result':{'accountId':'other' if mode=='quota_mismatch' else 'synthetic','ordinaryUsageAllowed':True,'rateLimits':row,'rateLimitsByLimitId':{'codex':row}}}),flush=True)\n")
                fake.chmod(0o700)
                q=b.read_limits(str(fake),"synthetic",timeout=2,contract=contract())
                self.assertEqual(q["status"]=="known",known)


class TestOptionalWindows(unittest.TestCase):
    setUp = TestBudget.setUp
    ledger = TestBudget.ledger
    def test_wire_classification_matrix(self):
        cases = (
            ("secondary", "null", lambda r,w:w.update(secondary=None)),
            ("secondary", "absent", lambda r,w:w.pop("secondary")),
            ("primary", "absent", lambda r,w:w.pop("primary")),
            ("secondary", "malformed", lambda r,w:w.update(secondary=[])),
            ("secondary", "used_invalid", lambda r,w:w["secondary"].update(usedPercent=True)),
            ("secondary", "reset_missing", lambda r,w:w["secondary"].update(resetsAt=None)),
            ("secondary", "reset_invalid", lambda r,w:w["secondary"].update(resetsAt="future")),
            ("secondary", "expired", lambda r,w:w["secondary"].update(resetsAt=NOW)),
            ("secondary", "duration_missing", lambda r,w:w["secondary"].update(windowDurationMins=None)),
            ("secondary", "duration_invalid", lambda r,w:w["secondary"].update(windowDurationMins=0)),
            ("identity", "unknown", lambda r,w:r.update(accountId=None)),
            ("identity", "mismatch", lambda r,w:r.update(accountId="other")),
            ("bucket", "mismatch", lambda r,w:w.update(limitId="other")),
            ("bucket", "extra_unmapped", lambda r,w:r["rateLimitsByLimitId"].update(other={})),
            ("bucket", "conflict", lambda r,w:r.update(rateLimits={})),
            ("bucket", "missing", lambda r,w:r.update(rateLimitsByLimitId=None)),
            ("ordinary", "denied", lambda r,w:r.update(ordinaryUsageAllowed=False)),
            ("ordinary", "unknown", lambda r,w:r.update(ordinaryUsageAllowed=None)),
            ("spend", "reached", lambda r,w:w.update(spendControlReached=True)),
            ("spend", "unknown", lambda r,w:w.update(spendControlReached=None)),
            ("spend", "unknown", lambda r,w:w.update(spendControlReached="false")),
            ("spend", "unknown", lambda r,w:w.pop("spendControlReached")),
            ("spend", "unknown", lambda r,w:w.update(individualLimit={})),
            ("reached", "reached", lambda r,w:w.update(rateLimitReachedType="rate_limit_reached")),
            ("reached", "unknown", lambda r,w:w.update(rateLimitReachedType="unknown")),
            ("reached", "unknown", lambda r,w:w.pop("rateLimitReachedType")),
        )
        for key, expected, edit in cases:
            with self.subTest(key=key, expected=expected):
                r=result()
                edit(r,r["rateLimits"])
                q=b.limits(r,"synthetic","codex",NOW,20,contract=contract())
                self.assertEqual(q["classification"][key],expected)
                self.assertFalse(b.public_quota(q,NOW).get("ordinary_allowed",False))

    def test_real_shape_remains_unknown(self):
        r=result()
        r["rateLimits"]["secondary"]=None
        q=b.limits(r,None,"codex",NOW,20)
        self.assertEqual(q["classification"]["secondary"],"null")
        self.assertEqual(q["classification"]["identity"],"unknown")
        self.assertEqual(q["status"],"unknown")
        self.assertEqual(self.ledger().admit(553,"r","a","documentary",q),"quota_unknown_or_blocked")
        self.assertEqual(self.ledger().projection(q)["active_reservations"],0)

    def test_one_window_requires_private_matching_contract(self):
        c=contract(["primary"])
        r=result()
        r["rateLimits"]["secondary"]=None
        q=b.limits(r,"synthetic","codex",NOW,20,contract=c)
        self.assertEqual(q["classification"]["secondary"],"non_applicable")
        self.assertEqual(q["status"],"known")
        self.assertEqual(q["topology"],["primary"])
        self.assertEqual(self.ledger().admit(553,"r","a","documentary",q),"quota_unknown_or_blocked")
        ledger=b.Budget(self.path,m.Journal,policy(quota_contract=c),lambda:self.now)
        self.now+=1
        q=b.limits(r,"synthetic","codex",self.now,20,contract=c)
        self.assertEqual(ledger.admit(553,"r","a","documentary",q),"admitted")
        self.assertNotIn("_binding",json.dumps(ledger.projection(q)))
        self.assertNotIn("synthetic",json.dumps(ledger.projection(q)))
        self.assertEqual(ledger.revalidate(553,"r","a",q),"admitted")
        # A valid unexpected secondary is not silently removed by policy.
        self.now+=1
        extra=b.limits(result(),"synthetic","codex",self.now,20,contract=c)
        self.assertEqual(ledger.revalidate(553,"r","a",extra),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(extra)["active_reservations"],1)

    def test_policy_drift_is_sticky_with_reservations(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        c=contract(["primary"])
        r=result()
        r["rateLimits"]["secondary"]=None
        self.now+=1
        q=b.limits(r,"synthetic","codex",self.now,20,contract=c)
        new=b.Budget(self.path,m.Journal,policy(quota_contract=c),lambda:self.now)
        self.assertEqual(new.revalidate(553,"r","a",q),"quota_unknown_or_blocked")
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(snapshot(now=self.now))["active_reservations"],1)

    def test_unbound_or_malformed_public_snapshot_never_admits(self):
        for edit in (lambda q:q.pop("_binding"), lambda q:q.update(topology=["primary"]),
                     lambda q:q["windows"].pop(), lambda q:q["windows"].reverse(),
                     lambda q:q["windows"][0].update(reset_at=NOW+1),
                     lambda q:q.update(ordinary_allowed="true")):
            q=copy.deepcopy(snapshot())
            edit(q)
            self.assertEqual(self.ledger().admit(553,"r","a","documentary",q),"quota_unknown_or_blocked")

    def test_approved_topology_still_requires_margin_and_revalidation(self):
        c=contract(["primary"])
        ledger=b.Budget(self.path,m.Journal,policy(quota_contract=c),lambda:self.now)
        def obs(used):
            r=result(used,self.now)
            r["rateLimits"].pop("secondary")
            return b.limits(r,"synthetic","codex",self.now,20,contract=c)
        self.assertEqual(ledger.admit(553,"r","a","documentary",obs(10)),"admitted")
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",obs(90)),"quota_margin")
        self.assertEqual(ledger.revalidate(553,"r","a",obs(1)),"quota_margin")
        self.assertEqual(ledger.projection(obs(1))["active_reservations"],1)


    def test_duration_change_is_sticky_even_after_fresh_read(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.now+=1
        r=result(now=self.now)
        r["rateLimits"]["secondary"]["windowDurationMins"]=120
        q=b.limits(r,"synthetic","codex",self.now,20,contract=contract())
        self.assertEqual(ledger.revalidate(553,"r","a",q),"quota_unknown_or_blocked")
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(snapshot(now=self.now))["active_reservations"],1)

    def test_no_independent_policy_or_binding_cannot_open(self):
        for c in (None, {**contract(), "reached_null_approved":False},
                  {**contract(), "account_id":"other"}, {**contract(), "protocol":"wrong"},
                  {**contract(), "evidence_sha256":"unverified"}):
            q=b.limits(result(),"synthetic","codex",NOW,20,contract=c)
            self.assertEqual(q["status"],"unknown")
            self.assertFalse(q["ordinary_allowed"])
        p=policy()
        p.pop("quota_contract")
        ledger=b.Budget(self.path,m.Journal,p,lambda:self.now)
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"quota_unknown_or_blocked")

    def test_one_window_concurrent_slots_and_unknown_barrier(self):
        c=contract(["primary"])
        ledger=b.Budget(self.path,m.Journal,policy(2,c),lambda:self.now)
        r=result()
        r["rateLimits"]["secondary"]=None
        q=b.limits(r,"synthetic","codex",NOW,20,contract=c)
        with ThreadPoolExecutor(max_workers=6) as pool:
            answers=list(pool.map(lambda i:ledger.admit(553,str(i),"a","documentary",q),range(6)))
        self.assertEqual(answers.count("admitted"),2)
        self.now+=1
        self.assertEqual(ledger.admit(553,"unknown","a","documentary",None),"quota_unknown_or_blocked")
        fresh=b.limits(r,"synthetic","codex",self.now,20,contract=c)
        self.assertEqual(ledger.admit(553,"equal","a","documentary",fresh),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(fresh)["active_reservations"],2)

    def test_legacy_ledger_is_not_auto_migrated(self):
        old = m.Journal(self.path)
        try:
            old.save(b.WATERMARK, phase="observation", observed_at=NOW,
                     snapshot={"status":"known","source":b.SOURCE,"observed_at":NOW,
                               "valid_until":NOW+20,"ordinary_allowed":True,
                               "windows":snapshot()["windows"]})
        finally:
            old.close()
        self.now+=1
        self.assertEqual(self.ledger().admit(553,"r","a","documentary",snapshot(now=self.now)),
                         "quota_unknown_or_blocked")

    def test_duplicate_json_keys_refused(self):
        with self.assertRaises(ValueError):
            json.loads('{"ordinaryUsageAllowed":false,"ordinaryUsageAllowed":true}',
                       object_pairs_hook=b.strict_object)


    def test_same_second_projection_cannot_mask_new_denial(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        r=result(95)
        r["rateLimits"]["spendControlReached"]=None
        blocked=b.limits(r,"synthetic","codex",NOW,20,contract=contract())
        q=ledger.projection(blocked)["quota"]
        self.assertEqual(q["windows"][0]["used_percent"],95)
        self.assertFalse(q["ordinary_allowed"])
        conflict=snapshot()
        conflict["windows"][0]["reset_at"]+=1
        self.assertEqual(ledger.projection(conflict)["quota"]["status"],"unknown")
        self.assertEqual(ledger.projection(blocked)["active_reservations"],1)


class TestAuditContinuity(unittest.TestCase):
    setUp = TestBudget.setUp
    ledger = TestBudget.ledger

    def test_rpc_envelopes_local_fixture(self):
        start = {"codexHome":"/fixture","platformFamily":"unix","platformOs":"linux","userAgent":"fixture"}
        fake=Path(self.tmp.name)/"rpc"
        cases = [
            ("valid", {"id":1,"result":start}, {"id":3}, True),
            ("init_bool", {"id":True,"result":start}, {"id":3}, False),
            ("init_float", {"id":1.0,"result":start}, {"id":3}, False),
            ("init_string", {"id":"1","result":start}, {"id":3}, False),
            ("init_missing_fields", {"id":1,"result":{}}, {"id":3}, False),
            ("init_relative_home", {"id":1,"result":{**start,"codexHome":"relative"}}, {"id":3}, False),
            ("init_error_result", {"id":1,"result":start,"error":{"code":-1,"message":"private"}}, {"id":3}, False),
            ("quota_float", {"id":1,"result":start}, {"id":3.0}, False),
            ("quota_bool", {"id":1,"result":start}, {"id":True}, False),
            ("quota_wrong_id", {"id":1,"result":start}, {"id":5}, False),
            ("quota_error_result", {"id":1,"result":start}, {"id":3,"error":{"code":-1,"message":"private"}}, False),
            ("quota_bad_result", {"id":1,"result":start}, {"id":3,"result":[]}, False),
            ("quota_missing_result", {"id":1,"result":start}, {"id":3,"omit":True}, False),
            ("quota_mixed_method", {"id":1,"result":start}, {"id":3,"method":"notice"}, False),
            ("notification", {"id":1,"result":start}, {"id":3,"notify":True}, True),
        ]
        for name, init, quota, expected in cases:
            with self.subTest(name=name):
                fake.write_text("#!/usr/bin/env python3\nimport json,sys,time\n"
                    f"init={init!r}; quota={quota!r}\n"
                    "for line in sys.stdin:\n"
                    " q=json.loads(line); method=q['method']\n"
                    " if method=='initialize': print(json.dumps(init),flush=True)\n"
                    " elif method=='initialized': pass\n"
                    " elif method=='account/read': print(json.dumps({'id':q['id'],'result':{'account':{'type':'chatgpt'},'requiresOpenaiAuth':True,'workspaceRouting':{'chatgptAccountId':'synthetic'}}}),flush=True)\n"
                    " elif method=='account/rateLimits/read':\n"
                    "  w={'usedPercent':12,'resetsAt':int(time.time())+60,'windowDurationMins':60}\n"
                    "  row={'primary':w,'secondary':w,'limitId':'codex','spendControlReached':False,'rateLimitReachedType':None}\n"
                    "  if quota.pop('notify',False): print(json.dumps({'method':'account/rateLimits/updated','params':{}}),flush=True)\n"
                    "  if not quota.pop('omit',False): quota.setdefault('result',{'accountId':'synthetic','ordinaryUsageAllowed':True,'rateLimits':row,'rateLimitsByLimitId':{'codex':row}})\n"
                    "  print(json.dumps(quota),flush=True)\n"
                    " else: raise AssertionError('unexpected method')\n")
                fake.chmod(0o700)
                q=b.read_limits(str(fake),"synthetic",timeout=2,contract=contract())
                self.assertEqual(q["status"]=="known",expected)
                self.assertNotIn("private",json.dumps(b.public_quota(q,int(time.time()))))

    def one(self, c, secondary=None, used=10):
        r=result(used,self.now)
        if secondary is not True:
            r["rateLimits"]["secondary"]=secondary
        return b.limits(r,"synthetic","codex",self.now,20,contract=c)

    def test_positive_topology_conflict_survives_reset_and_settlement(self):
        c=contract(["primary"])
        ledger=b.Budget(self.path,m.Journal,policy(quota_contract=c),lambda:self.now)
        self.assertEqual(ledger.admit(553,"r","a","documentary",self.one(c)),"admitted")
        self.now+=1
        extra=self.one(c,True)
        self.assertEqual(extra["classification"]["secondary"],"valid")
        self.assertEqual(ledger.revalidate(553,"r","a",extra),"quota_unknown_or_blocked")
        self.assertNotIn("_topology_conflict",json.dumps(ledger.projection(extra)))
        self.now+=301
        self.assertEqual(ledger.revalidate(553,"r","a",self.one(c)),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(self.one(c))["active_reservations"],1)
        j=m.Journal(self.path)
        try:
            self.assertTrue(j.data[b.WATERMARK]["conflict"])
            self.assertEqual(j.data["553/r/a"]["phase"],"held")
        finally:
            j.close()
        # Even an exact terminal receipt does not clear the topology conflict.
        self.assertEqual(ledger.record(553,"r","a",FULL,outcome="ok",cleanup=True),"settled")
        self.assertEqual(ledger.admit(553,"r","b","documentary",self.one(c)),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(self.one(c))["measured_tokens"],40)

    def test_incomplete_or_unverified_is_not_positive_topology_conflict(self):
        c=contract(["primary"])
        ledger=b.Budget(self.path,m.Journal,policy(quota_contract=c),lambda:self.now)
        self.assertEqual(ledger.admit(553,"r","a","documentary",self.one(c)),"admitted")
        for partial in ({}, {"usedPercent":10}, []):
            self.now+=1
            self.assertEqual(ledger.revalidate(553,"r","a",self.one(c,partial)),"quota_unknown_or_blocked")
            self.now+=1
            self.assertEqual(ledger.revalidate(553,"r","a",self.one(c)),"admitted")
        self.now+=1
        r=result(now=self.now)
        r["accountId"]="other"
        unverified=b.limits(r,"synthetic","codex",self.now,20,contract=c)
        self.assertEqual(ledger.revalidate(553,"r","a",unverified),"quota_unknown_or_blocked")
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",self.one(c)),"admitted")

    def test_envelope_mutation_and_restart_require_reconciliation(self):
        p=policy()
        ledger=b.Budget(self.path,m.Journal,p,lambda:self.now)
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        p["classes"]["documentary"]["percent"]=1
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(snapshot(now=self.now))["active_reservations"],1)
        # Restoring config or using a new instance cannot clear persisted conflict.
        p["classes"]["documentary"]["percent"]=5
        self.now+=1
        self.assertEqual(self.ledger().revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.assertNotIn("envelope",json.dumps(ledger.projection(snapshot(now=self.now))))

    def test_envelope_restart_drift_and_legacy_anchor(self):
        old=self.ledger()
        self.assertEqual(old.admit(553,"r","a","documentary",snapshot()),"admitted")
        p=policy()
        p["audit_margin_percent"]=1
        new=b.Budget(self.path,m.Journal,p,lambda:self.now)
        self.now+=1
        self.assertEqual(new.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.assertEqual(new.projection(snapshot(now=self.now))["active_reservations"],1)
        # A separate synthetic ledger without any historical holds cannot admit
        # without the explicit independent envelope attestation either.
        p.pop("envelope_evidence_sha256")
        empty=b.Budget(Path(self.tmp.name)/"empty",m.Journal,p,lambda:self.now)
        self.assertEqual(empty.admit(553,"fresh","a","documentary",snapshot(now=self.now)),"quota_unknown_or_blocked")
        approved=b.Budget(Path(self.tmp.name)/"empty",m.Journal,policy(),lambda:self.now)
        self.now+=1
        self.assertEqual(approved.admit(553,"fresh","a","documentary",snapshot(now=self.now)),"admitted")

    def test_two_window_absence_is_temporary_and_keeps_hold(self):
        ledger=self.ledger()
        self.assertEqual(ledger.admit(553,"r","a","documentary",snapshot()),"admitted")
        self.now+=1
        r=result(now=self.now)
        r["rateLimits"]["secondary"]=None
        q=b.limits(r,"synthetic","codex",self.now,20,contract=contract())
        self.assertEqual(ledger.revalidate(553,"r","a",q),"quota_unknown_or_blocked")
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"admitted")
        self.assertEqual(ledger.projection(snapshot(now=self.now))["active_reservations"],1)

    def test_legacy_anchor_cannot_be_upgraded_or_released_by_reset(self):
        j=m.Journal(self.path)
        try:
            j.save(b.WATERMARK,phase="observation",observed_at=NOW,
                   binding=b.contract_binding(contract()),shape={"primary":60,"secondary":60},
                   snapshot=b.public_quota(snapshot(),NOW))
            j.save("553/r/a",phase="held",issue=553,run="r",attempt="a",task_class="documentary",
                   model=b.MODEL,effort=b.EFFORT,started_at=NOW,observed_at=NOW,reserved_tokens=100,
                   reserved_percent=5,usage={},uncertainty=True,outcome="unknown")
        finally:
            j.close()
        self.now+=301
        ledger=self.ledger()
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        self.assertEqual(ledger.projection(snapshot(now=self.now))["active_reservations"],1)
        j=m.Journal(self.path)
        try:
            self.assertEqual(j.data[b.WATERMARK]["conflict_reason"],"legacy_ledger")
            receipt=copy.deepcopy(j.data[b.WATERMARK]["conflict_receipt"])
        finally:
            j.close()
        self.now+=1
        self.assertEqual(ledger.revalidate(553,"r","a",snapshot(now=self.now)),"quota_unknown_or_blocked")
        j=m.Journal(self.path)
        try:
            self.assertEqual(j.data[b.WATERMARK]["conflict_receipt"],receipt)
            self.assertEqual(j.data["553/r/a"]["reserved_tokens"],100)
        finally:
            j.close()
