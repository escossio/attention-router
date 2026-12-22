"""Synthetic registry/SSH tests; no real SSH, worker or publisher."""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
BIN = ROOT / "ops/provisioning/distributed-ci-lab/control-plane"
REGISTRY = BIN / "host-registry.py"
SHA = "a" * 40
DIGEST = "b" * 64


class SuiteAdmission(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.db = self.root / "registry.sqlite"
        self.config = self.root / "config.json"
        self.ssh = self.root / "ssh"
        self.trace = self.root / "trace"
        self.config.write_text(json.dumps({
            "notebook_capacity_host": "note",
            "workers": {
                host: {"runner_sha256": DIGEST, "node_bin_dir": "/synthetic/node/bin"}
                for host in ("ci01", "ci02", "ci03", "ci04")
            },
        }))
        self.ssh.write_text("""#!/usr/bin/env python3
import os,sys,time
target,command=sys.argv[-2:]
trace=os.environ['TRACE']
with open(trace,'a') as f: f.write(target+' '+command+'\\n')
if 'test -x' in command:
    sys.exit(1 if os.environ.get('FAKE_PREFLIGHT_FAIL')==target else 0)
if '/srv/andy-ci/bin/andy-ci-run' not in command:
    sys.exit(1 if os.environ.get('FAKE_BUDGET_FAIL')==target else 0)
mode=os.environ.get('FAKE_MODE','pass')
if mode=='hold':
    open(os.environ['MARKER'],'w').close()
    while not os.path.exists(os.environ['RELEASE']): time.sleep(.01)
if mode=='lost': sys.exit(255)
if mode=='busy':
    print('CI_WORKER_BUSY')
    sys.exit(75)
repo='attention-router'
suite=command.rsplit(' ',1)[-1].rstrip(')')
print('CI_HOST='+target)
print('CI_REPOSITORY='+repo)
print('CI_SHA='+'a'*40)
print('CI_SUITE='+suite)
print('CI_STATUS='+('FAIL' if mode=='fail' else 'PASS'))
if mode!='partial': print('CI_RESULT=/srv/andy-ci/results/synthetic.json')
sys.exit(1 if mode=='fail' else 0)
""")
        self.ssh.chmod(0o755)
        for host in ("ci01", "ci02", "ci03", "ci04", "note"):
            self.reg("upsert-host", "--host-id", host, "--canonical-name", host,
                     "--role", "synthetic", "--access-target", host,
                     "--expected-identity", host, "--no-enabled" if host=="ci02" else "--enabled")
        for host, caps in {
            "ci01": ["ci-attention-router-transport", "ci-worker"],
            "ci02": ["ci-attention-router-python"],
            "ci03": ["postgres-worker", "ci-worker"],
            "ci04": ["ci-attention-router-python", "ci-attention-router-transport"],
        }.items():
            for cap in caps:
                self.reg("set-capability", "--host-id", host, "--capability", cap)

        self.reg("set-selection-policy", "--mode", "explicit")

    def reg(self, *args, env=None, check=True):
        return subprocess.run([sys.executable, str(REGISTRY), "--db", str(self.db), *args],
                              text=True, capture_output=True, check=check, env=env)

    def args(self, host, suite, command=None):
        repo = "attention-router"
        command = command or (
            f"/srv/andy-ci/bin/andy-ci-run {SHA} postgres"
            if suite=="postgres" else f"/srv/andy-ci/bin/andy-ci-run {repo} {SHA} {suite}"
        )
        return ("dispatch-suite", "--host-id", host, "--repository", repo,
                "--suite", suite, "--sha", SHA, "--config", str(self.config),
                "--ssh-bin", str(self.ssh), "--remote-command", command)

    def dispatch(self, host, suite, mode="pass", **extra):
        env = dict(os.environ, TRACE=str(self.trace), FAKE_MODE=mode, **extra)
        return self.reg(*self.args(host,suite), env=env, check=False)

    def leases(self):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT group_id,host_id FROM ci_group_admissions").fetchall()

    def test_explicit_selection_and_no_legacy_fallback(self):
        for suite, expected in (("python","ci04"),("transport","ci01\nci04"),
                                ("docker",""),("postgres","ci03")):
            result=self.reg("list-suite-workers","--repository","attention-router","--suite",suite)
            self.assertEqual(result.stdout.strip(),expected)
        unknown=self.reg("list-suite-workers","--repository","attention-router",
                         "--suite","unknown",check=False)
        self.assertNotEqual(unknown.returncode,0)
        self.assertNotEqual(self.dispatch("ci04","docker").returncode,0)
        self.assertFalse(self.trace.exists())

    def test_transport_path_and_receipt_release(self):
        result=self.dispatch("ci04","transport")
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertEqual(self.leases(),[])
        trace=self.trace.read_text()
        self.assertIn("/synthetic/node/bin",trace)
        self.assertIn("node -e",trace)
        self.assertIn("command -v node",trace)
        self.assertIn("command -v npm",trace)
        self.assertIn("test",trace)
        self.assertIn("note ",trace)

    def test_failed_preflight_never_dispatches(self):
        result=self.dispatch("ci04","python",FAKE_PREFLIGHT_FAIL="ci04")
        self.assertEqual(result.returncode,70)
        self.assertEqual(self.leases(),[])
        self.assertNotIn("andy-ci-run attention-router",self.trace.read_text())

    def test_budget_blocks_and_releases_without_dispatch(self):
        result=self.dispatch("ci04","python",FAKE_BUDGET_FAIL="note")
        self.assertEqual(result.returncode,75)
        self.assertEqual(self.leases(),[])
        self.assertNotIn("ci04 ",self.trace.read_text())

    def test_group_shared_with_postgres_and_persistent_on_ambiguity(self):
        first=self.dispatch("ci04","python",mode="lost")
        self.assertEqual(first.returncode,70)
        self.assertIn("CI_GROUP_UNRECONCILED",first.stdout)
        self.assertEqual(self.leases(),[("notebook","ci04")])
        count=len(self.trace.read_text().splitlines())
        second=self.dispatch("ci03","postgres")
        self.assertEqual(second.returncode,75)
        self.assertEqual(len(self.trace.read_text().splitlines()),count)

    def test_busy_and_terminal_failure_release(self):
        self.assertEqual(self.dispatch("ci04","python",mode="busy").returncode,75)
        self.assertEqual(self.leases(),[])
        self.assertEqual(self.dispatch("ci04","python",mode="fail").returncode,1)
        self.assertEqual(self.leases(),[])

    def test_policy_cannot_rollback_while_group_quarantined(self):
        self.assertEqual(self.dispatch("ci04","python",mode="lost").returncode,70)
        result=self.reg("set-selection-policy","--mode","legacy",check=False)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(self.reg("selection-policy").stdout.strip(),"explicit")

    def test_partial_receipt_retains_group(self):
        self.assertEqual(self.dispatch("ci04","python",mode="partial").returncode,70)
        self.assertEqual(self.leases(),[("notebook","ci04")])

    def test_concurrent_admission_two_guests(self):
        marker=self.root/"mark"
        release=self.root/"release"
        env=dict(os.environ, TRACE=str(self.trace), FAKE_MODE="hold",
                 MARKER=str(marker), RELEASE=str(release))
        proc=subprocess.Popen([sys.executable,str(REGISTRY),"--db",str(self.db),
                               *self.args("ci04","python")],
                              env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            for _ in range(300):
                if marker.exists():
                    break
                if proc.poll() is not None:
                    break
                time.sleep(.01)
            self.assertTrue(marker.exists())
            second=self.dispatch("ci03","postgres")
            self.assertEqual(second.returncode,75)
        finally:
            release.touch()
            out,err=proc.communicate(timeout=10)
        self.assertEqual(proc.returncode,0,out+err)
        self.assertEqual(self.leases(),[])
        self.assertEqual(self.dispatch("ci03","postgres").returncode,0)

    def test_command_cannot_change_repository_or_run_other_command(self):
        result=self.reg(*self.args("ci04","python","echo unauthorized"),
                        env=dict(os.environ,TRACE=str(self.trace)),check=False)
        self.assertEqual(result.returncode,70)
        self.assertFalse(self.trace.exists())

    def scheduler_env(self):
        capacity=self.root/"capacity.json"
        capacity.write_text(json.dumps({"pytest_full_seconds":{"ci03":1,"ci04":1}}))
        replan=self.root/"replan.py"
        replan.touch()
        return dict(os.environ,TRACE=str(self.trace),ANDY_CI_SUITE_CONFIG=str(self.config),
                    ANDY_CI_HOST_REGISTRY_CLI=str(REGISTRY),
                    ANDY_CI_HOST_REGISTRY_DB=str(self.db),ANDY_CI_CAPACITY_FILE=str(capacity),
                    ANDY_CI_LOG_ROOT=str(self.root/"logs"),ANDY_CI_SSH_BIN=str(self.ssh),
                    ANDY_CI_REPLAN_POSTGRES=str(replan),
                    ANDY_CI_PROFILE_ROOT=str(self.root/"profiles"),ANDY_CI_PERSISTENT_JOB="1")

    def test_real_generic_scheduler_dispatches_only_explicit_candidate(self):
        result=subprocess.run(["bash",str(BIN/"andy-ci-distributed-suite"),SHA,"python"],
                              env=self.scheduler_env(),text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        trace=self.trace.read_text()
        self.assertIn("ci04 ",trace)
        self.assertNotIn("ci03 ",trace)
        self.assertEqual(self.leases(),[])

    def test_shadow_does_not_dispatch(self):
        env=self.scheduler_env()
        env["ANDY_CI_SELECTION_MODE"]="shadow"
        result=subprocess.run(["bash",str(BIN/"andy-ci-distributed-suite"),SHA,"python"],
                              env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,69)
        self.assertIn("CI_SELECTION_SHADOW_NO_DISPATCH",result.stdout)
        self.assertFalse(self.trace.exists())

    def test_real_postgres_scheduler_quarantines_discovery_loss(self):
        env=self.scheduler_env()
        env["FAKE_MODE"]="lost"
        result=subprocess.run(["bash",str(BIN/"andy-ci-distributed"),SHA,"postgres"],
                              env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,70,result.stdout+result.stderr)
        self.assertIn("GROUP_UNRECONCILED",result.stdout)
        self.assertEqual(self.leases(),[("notebook","ci03")])

    def test_real_reprofile_quarantines_discovery_loss(self):
        env=self.scheduler_env()
        env["FAKE_MODE"]="lost"
        result=subprocess.run(["bash",str(BIN/"andy-ci-reprofile"),SHA],
                              env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,70,result.stdout+result.stderr)
        self.assertIn("GROUP_UNRECONCILED",result.stdout)
        self.assertEqual(self.leases(),[("notebook","ci03")])

    def test_real_generic_scheduler_explicit_empty_pool_no_dispatch(self):
        capacity=self.root/"capacity.json"
        capacity.write_text(json.dumps({"pytest_full_seconds":{"ci03":1}}))
        env=dict(os.environ,TRACE=str(self.trace),ANDY_CI_SELECTION_MODE="explicit",
                 ANDY_CI_SUITE_CONFIG=str(self.config),ANDY_CI_HOST_REGISTRY_CLI=str(REGISTRY),
                 ANDY_CI_HOST_REGISTRY_DB=str(self.db),ANDY_CI_CAPACITY_FILE=str(capacity),
                 ANDY_CI_LOG_ROOT=str(self.root/"logs"),ANDY_CI_SSH_BIN=str(self.ssh),
                 ANDY_CI_PERSISTENT_JOB="1")
        result=subprocess.run(["bash",str(BIN/"andy-ci-distributed-suite"),SHA,"docker"],
                              env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,69,result.stdout+result.stderr)
        self.assertIn("NO_CONFIGURED_WORKERS",result.stdout)
        self.assertFalse(self.trace.exists())
        env["ANDY_CI_SELECTION_MODE"]="legacy"
        attempt=subprocess.run(["bash",str(BIN/"andy-ci-distributed-suite"),SHA,"docker"],
                               env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(attempt.returncode,70)
        self.assertIn("CI_SELECTION_POLICY_MISMATCH",attempt.stdout)
        self.assertFalse(self.trace.exists())


if __name__ == "__main__":
    unittest.main()
