"""Offline synthetic acceptance: no GitHub, systemd launch or provider calls."""
import copy
import datetime as dt
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/github-orchestrator"))
from execution_health import classify, project, alert_transition, progress_evidence, unbound_rows  # noqa: E402
from linux_processes import process_rows, process_identity  # noqa: E402
import native_containment  # noqa: E402

BINDING = {"host": "host-fixture", "boot": "boot-fixture", "pid": 123,
           "start_ticks": 100, "session": 17, "unit": "fixture.service",
           "invocation": "a"*32, "kernel": [1, 2]}
ATTEMPT = "a"*32
NOW = 30000.0  # >6 hours since synthetic boot


class HealthTests(unittest.TestCase):
    def state(self, *, binding=BINDING, present="present", sample_at=NOW,
              heartbeat=NOW-1, phase="running", identity=("host-fixture","boot-fixture"),
              active=True, sampled_binding=BINDING, **kwargs):
        return classify(binding, {"binding":sampled_binding,"presence":present,"at":sample_at},
                        heartbeat, phase, now=NOW, host_boot=identity,
                        controller_active=active, **kwargs)[0]

    def test_active_wait_and_unknown(self):
        self.assertEqual(self.state(), "active")
        self.assertEqual(self.state(phase="waiting_ci"), "waiting")
        self.assertEqual(self.state(phase="waiting_dependency"), "waiting")
        self.assertEqual(self.state(phase="unclassified"), "unknown")
        self.assertEqual(self.state(heartbeat=None), "unknown")
        self.assertEqual(self.state(heartbeat=NOW+1), "unknown")
        self.assertEqual(self.state(heartbeat=NOW-13), "suspect_inactive")
        self.assertEqual(self.state(phase="waiting_ci", heartbeat=NOW-13), "suspect_inactive")

    def test_identity_reuse_stale_unit_reboot(self):
        for field, val in (("start_ticks",101),("invocation","b"*32),("kernel",[1,3]),
                           ("session",18),("pid",124),("unit","other.service")):
            with self.subTest(field=field):
                self.assertEqual(self.state(sampled_binding=dict(BINDING, **{field:val})), "unknown")
        self.assertEqual(self.state(identity=("host-fixture","new-boot")), "unknown")
        self.assertEqual(self.state(identity=("other-host","boot-fixture")), "unknown")

    def test_absence_not_success_orphan_and_bad_collection(self):
        self.assertEqual(self.state(present="absent"), "terminated_without_return")
        self.assertEqual(self.state(present="absent", return_confirmed=True), "unknown")
        self.assertEqual(self.state(present="unknown"), "unknown")
        self.assertEqual(self.state(sample_at=NOW-9), "unknown")
        self.assertEqual(self.state(sample_at=NOW+1), "unknown")
        self.assertEqual(self.state(active=False), "orphan")
        self.assertEqual(self.state(queue_state="Fila de auditoria"), "orphan")
        self.assertEqual(self.state(present="absent",sampled_binding=None), "unknown")

    def test_multi_attempts_without_display_cutoff(self):
        records = []
        for n in range(11):
            binding = dict(BINDING, pid=123+n, start_ticks=100+n)
            records.append({"number":900000+n,"phase":"launch_attempted",
                "execution_observation":{"attempt":f"{n:032x}","run":f"{n+100:032x}","binding":binding,
                    "sample":{"binding":binding,"presence":"present","at":NOW},
                    "heartbeat":NOW-1,"phase":"running","secret":"never expose"}})
        rows = project(records,now=NOW,host_boot=("host-fixture","boot-fixture"),
                       active_attempts={"00000000000000000000000000000000","00000000000000000000000000000001"},queue={})
        self.assertEqual(len(rows),11)
        self.assertEqual(rows[0]["state"],"active")
        self.assertEqual(rows[1]["state"],"active")
        self.assertEqual(rows[2]["state"],"orphan")
        self.assertNotIn("secret",json.dumps(rows))
        self.assertNotIn("boot-fixture",json.dumps(rows))
        self.assertIsNone(project(records*24,now=NOW,host_boot=("host-fixture","boot-fixture"),
                                 active_attempts=set(),queue={}))

    def test_dedup_and_unknown_never_completed(self):
        sig, alert = alert_transition(None,"suspect_inactive","heartbeat_expired")
        self.assertTrue(alert)
        self.assertEqual(alert_transition(sig,"suspect_inactive","heartbeat_expired"),(sig,False))
        restored, alert = alert_transition(sig,"active","verified_checkpoint")
        self.assertFalse(alert)
        self.assertTrue(alert_transition(restored,"suspect_inactive","heartbeat_expired")[1])
        self.assertFalse(alert_transition(None,"unknown","evidence_unavailable")[1])

    def test_shared_process_rows_failure_and_no_visual_limit(self):
        from subprocess import CompletedProcess, TimeoutExpired
        rows = "\n".join(f"{n} 1 25000 fixture" for n in range(10,22))
        with patch("linux_processes.subprocess.run", return_value=CompletedProcess([],0,stdout=rows)):
            self.assertEqual(len(process_rows()),12)
            self.assertEqual(process_rows()[10][1],25000)
        with patch("linux_processes.subprocess.run", side_effect=TimeoutExpired("ps",1)):
            self.assertIsNone(process_rows())


    def test_process_identity_real_current_process_no_argv(self):
        import os
        ident=process_identity(os.getpid())
        self.assertEqual(ident["pid"],os.getpid())
        self.assertGreater(ident["start_ticks"],0)
        self.assertNotIn("args",ident)
        self.assertEqual(process_identity(os.getpid()),ident)

    def test_observation_only_on_controller_publish_and_persistence(self):
        import controller as ctl
        import linux_processes
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as target:
            journal=ctl.Journal(d)
            try:
                tick=time.monotonic()
                obs={"attempt":ATTEMPT,"run":"b"*32,"binding":BINDING,
                     "sample":{"binding":BINDING,"presence":"present","at":tick},
                     "heartbeat":tick-13,"phase":"running"}
                journal.save("synthetic",phase="launch_attempted",number=900001,
                             worker_name="andy-doc-"+"a"*32,execution_observation=obs)
                c=ctl.Controller(None,journal,{"pilots":{}},None,
                                 projection=ctl.Projection(target,journal.root))
                c.health_attempt=ATTEMPT
                c.active={"issue":900001,"sha":"a"*40,"started_at":ctl.now().isoformat(),"tokens":None}
                with patch.object(linux_processes,"host_boot",return_value=("host-fixture","boot-fixture")):
                    c.publish("running")
                    saved=json.loads(journal.path.read_text())["synthetic"]
                    self.assertEqual(saved["health_signature"],["suspect_inactive","heartbeat_expired"])
                    self.assertTrue(saved["health_alert_pending"])
                    self.assertEqual(len(saved["health_alerts"]),1)
                    history_count=len(saved["history"])
                    c.publish("running")
                    self.assertEqual(len(json.loads(journal.path.read_text())["synthetic"]["history"]),history_count)
                    self.assertEqual(len(json.loads(journal.path.read_text())["synthetic"]["health_alerts"]),1)
                result=json.loads(c.projection.path.read_text())
                self.assertEqual(result["execution_health"][0]["state"],"suspect_inactive")
                self.assertEqual(journal.data["synthetic"]["phase"],"launch_attempted")
                self.assertNotIn("host-fixture",json.dumps(result))
            finally:
                journal.close()


    def test_native_observation_reuses_verified_unit_and_checks_process(self):
        identity={key:BINDING[key] for key in ("host","boot","pid","start_ticks","session")}
        bound={"intent":{"unit":BINDING["unit"],"boot":BINDING["boot"],"cgroup":"/fixture"},
               "invocation":BINDING["invocation"],"kernel":BINDING["kernel"]}
        info={"MainPID":str(BINDING["pid"])}
        with patch.object(native_containment,"verify_bound") as verify, \
             patch("linux_processes.process_identity",return_value=identity), \
             patch.object(Path,"read_text",return_value="0::/fixture"):
            self.assertEqual(native_containment.observe_binding(Path("/fixture"),bound,info),BINDING)
            verify.assert_called_once_with(Path("/fixture"),bound,info)
        with patch.object(native_containment,"verify_bound",side_effect=native_containment.ContainmentError("stale")), \
             patch("linux_processes.process_identity") as proc:
            self.assertIsNone(native_containment.observe_binding(Path("/fixture"),bound,info))
            proc.assert_not_called()
        with patch.object(native_containment,"verify_bound"), \
             patch("linux_processes.process_identity",side_effect=[identity,dict(identity,start_ticks=101)]), \
             patch.object(Path,"read_text",return_value="0::/fixture"):
            self.assertIsNone(native_containment.observe_binding(Path("/fixture"),bound,info))


    def test_remote_empty_console_and_recent_workspace_are_not_heartbeat(self):
        queue={900001:"Em execução",900002:"Em execução",900003:"Planejado"}
        rows=unbound_rows(queue)
        self.assertEqual([r["issue"] for r in rows],[900001,900002])
        self.assertTrue(all(r["state"]=="unknown" and r["terminal_activity"]=="unknown" for r in rows))
        progress=progress_evidence({"attempt":ATTEMPT,"source":"workspace_checkpoint","at":NOW-1,
                                    "phase":"turn_open"},now=NOW,attempt=ATTEMPT)
        self.assertEqual(progress["progress_source"],"workspace_checkpoint")
        self.assertEqual(progress["agent_phase"],"unknown")
        self.assertEqual(self.state(heartbeat=None), "unknown")
        self.assertEqual(progress_evidence({"attempt":"other","source":"workspace_checkpoint","at":NOW},
                                           now=NOW,attempt=ATTEMPT)["progress_source"],"none")
        self.assertEqual(progress_evidence({"attempt":ATTEMPT,"source":"terminal","at":NOW-31},
                                           now=NOW,attempt=ATTEMPT)["progress_source"],"none")

    def test_event_prefix_does_not_imply_reasoning_or_success(self):
        import os
        if os.geteuid() != 0:
            self.skipTest("private root-owned native log fixture; pure source tests remain portable")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            log=root/"smoke.stdout"
            events=[{"type":"thread.started","thread_id":"00000000-0000-4000-8000-000000000001"},
                    {"type":"turn.started"},
                    {"type":"item.completed","item":{"id":"item_0","type":"reasoning","text":"PRIVATE"}}]
            log.write_text("\n".join(json.dumps(x) for x in events)+"\n")
            data=native_containment.progress_from_log(root)
            self.assertEqual(data["phase"],"turn_open")
            self.assertEqual(data["count"],3)
            self.assertNotIn("PRIVATE",json.dumps(data))
            with log.open("a") as f:
                f.write('{"type":"turn.completed"') # incomplete
            self.assertEqual(native_containment.progress_from_log(root)["phase"],"turn_open")
            os.utime(log,(time.time()-31,time.time()-31))
            self.assertIsNone(native_containment.progress_from_log(root))

    def test_queue_projection_unbound_unknown_only(self):
        import controller as ctl
        class GH:
            def items(self):
                return {900001:("private-item","Em execução")}
        class P:
            def publish(self,value):
                self.value=value
        p=P()
        now=dt.datetime.fromisoformat("2030-01-01T12:01:00+00:00")
        self.assertEqual(ctl.observe_queue_once(GH(),p,{"poll_seconds":60,"pilots":{}},clock=lambda:now),0)
        self.assertIsNone(p.value["running_count"])
        self.assertNotIn("private-item",json.dumps(p.value))
        spec=importlib.util.spec_from_file_location("unbound_mgmt",ROOT/"ops/provisioning/andy-ops-panel/orchestrator_observability.py")
        mgmt=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mgmt)
        actual=mgmt.sanitize(p.value,now)
        self.assertEqual(actual["execution_health"][0]["state"],"unknown")
        self.assertIsNone(actual["execution_health"][0]["attempt"])

    def test_chat_recent_unrelated_tool_is_not_terminal_evidence(self):
        from test_tcpbrain_mgmt_http import load_panel
        panel=load_panel()
        stamp=dt.datetime.now(dt.timezone.utc).isoformat()
        with patch.object(panel,"_desktop_commander_pid",return_value=3), \
             patch.object(panel,"_active_console_sessions",return_value=[]), \
             patch.object(panel,"_recent_tool_calls",return_value=[{"tool":"list_devices","timestamp":stamp}]):
            self.assertEqual(panel._chat_status()["terminal_activity"],"unknown")
            self.assertEqual(panel._chat_status()["agent_activity"],"unknown")
        with patch.object(panel,"_desktop_commander_pid",return_value=3), \
             patch.object(panel,"_active_console_sessions",return_value=[]), \
             patch.object(panel,"_recent_tool_calls",return_value=[{"tool":"start_process","timestamp":stamp}]):
            self.assertEqual(panel._chat_status()["terminal_activity"],"observed")
            self.assertEqual(panel._chat_status()["agent_activity"],"unknown")

    def test_mgmt_projection_ignores_hostile_fields(self):
        spec=importlib.util.spec_from_file_location("health_mgmt", ROOT/"ops/provisioning/andy-ops-panel/orchestrator_observability.py")
        mgmt=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mgmt)
        raw=json.loads((ROOT/"tests/fixtures/orchestrator-mgmt-state-v1.json").read_text())
        raw["execution_health"]=[{"issue":900001,"run":"b"*32,"attempt":ATTEMPT,"state":"unknown",
                                 "reason":"identity_mismatch","heartbeat_age_seconds":None,"valid_for_seconds":0,
                                 "pid":123,"raw":"secret-value"}]
        out=mgmt.sanitize(raw,dt.datetime.fromisoformat("2030-01-01T12:01:00+00:00"))
        self.assertEqual(out["execution_health"][0]["state"],"unknown")
        self.assertNotIn("secret-value",json.dumps(out))
        raw["execution_health"][0].update(state="active",reason="verified_checkpoint",valid_for_seconds=8,
                                          heartbeat_age_seconds=1)
        observed=dt.datetime.fromisoformat(raw["observed_at"])
        self.assertEqual(mgmt.sanitize(raw,observed+dt.timedelta(seconds=1))["execution_health"][0]["state"],"active")
        self.assertEqual(mgmt.sanitize(raw,observed+dt.timedelta(seconds=9))["execution_health"][0]["state"],"unknown")
        bad=copy.deepcopy(raw)
        bad["execution_health"].append(raw["execution_health"][0])
        with self.assertRaises(ValueError):
            mgmt.sanitize(bad,dt.datetime.fromisoformat("2030-01-01T12:01:00+00:00"))


if __name__ == "__main__":
    unittest.main()
