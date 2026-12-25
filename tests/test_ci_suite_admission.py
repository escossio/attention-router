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
            "notebook_budget": {
                "max_reserved_memory_kib": 524288,
                "min_unreserved_memory_kib": 5 * 1024**2,
                "max_reserved_disk_kib": 1048576,
                "suites": {
                    f"attention-router:{suite}": {"memory_kib": 262144, "disk_kib": 524288}
                    for suite in ("python", "transport", "postgres")
                },
            },
            "workers": {
                host: {"runner_sha256": DIGEST, "node_bin_dir": "/synthetic/node/bin"}
                for host in ("ci01", "ci02", "ci03", "ci04")
            },
        }))
        self.ssh.write_text("""#!/usr/bin/env python3
import os,sys,time,re
target,command=sys.argv[-2:]
trace=os.environ['TRACE']
with open(trace,'a') as f: f.write(target+' '+command+'\\n')
if 'test -x' in command:
    sys.exit(1 if os.environ.get('FAKE_PREFLIGHT_FAIL')==target else 0)
if '/srv/andy-ci/bin/andy-ci-run' not in command:
    if target=='note' and os.environ.get('FAKE_NOTE_AVAILABLE_KIB'):
        threshold=re.search(r'-ge ([0-9]+)',command)
        if threshold and int(threshold.group(1))>int(os.environ['FAKE_NOTE_AVAILABLE_KIB']): sys.exit(1)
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
print('CI_SHA='+re.search(r'(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])',command).group())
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

    def args(self, host, suite, command=None, sha=SHA):
        repo = "attention-router"
        command = command or (
            f"/srv/andy-ci/bin/andy-ci-run {sha} postgres"
            if suite=="postgres" else f"/srv/andy-ci/bin/andy-ci-run {repo} {sha} {suite}"
        )
        return ("dispatch-suite", "--host-id", host, "--repository", repo,
                "--suite", suite, "--sha", sha, "--config", str(self.config),
                "--ssh-bin", str(self.ssh), "--remote-command", command)

    def dispatch(self, host, suite, mode="pass", sha=SHA, **extra):
        env = dict(os.environ, TRACE=str(self.trace), FAKE_MODE=mode, **extra)
        return self.reg(*self.args(host,suite,sha=sha), env=env, check=False)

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

    def hold(self, host, suite, marker, release, sha=SHA):
        env = dict(os.environ, TRACE=str(self.trace), FAKE_MODE="hold",
                   MARKER=str(marker), RELEASE=str(release))
        proc = subprocess.Popen([sys.executable, str(REGISTRY), "--db", str(self.db),
                                 *self.args(host, suite, sha=sha)],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(300):
            if marker.exists() or proc.poll() is not None:
                break
            time.sleep(.01)
        if not marker.exists():
            proc.terminate()
            out, err = proc.communicate(timeout=10)
            self.fail(out+err)
        return proc

    def test_concurrent_admission_two_guests(self):
        marker, release = self.root/"mark", self.root/"release"
        proc = self.hold("ci04", "python", marker, release)
        second_release = self.root/"release2"
        second = None
        try:
            second = self.hold("ci03", "postgres", self.root/"mark2", second_release)
            self.assertCountEqual(self.leases(), [("notebook","ci04"),("notebook","ci03")])
            self.assertEqual(self.dispatch("ci04","transport").returncode,75)
            self.assertEqual(self.dispatch("ci03","postgres").returncode,75)
            trace = self.trace.read_text()
            self.assertIn("5767168", trace)  # 5 GiB + two 256 MiB reservations.
            self.assertIn("27262976", trace)  # 25 GiB + two 512 MiB reservations.
        finally:
            release.touch()
            second_release.touch()
            out,err=proc.communicate(timeout=10)
            if second:
                out2,err2=second.communicate(timeout=10)
                self.assertEqual(second.returncode,0,out2+err2)
        self.assertEqual(proc.returncode,0,out+err)
        self.assertEqual(self.leases(),[])

    def test_four_gib_physical_floor_with_full_three_gib_reservation(self):
        from unittest.mock import patch
        config=json.loads(self.config.read_text())
        policy=config["notebook_budget"]
        policy["max_reserved_memory_kib"]=3*1024**2
        policy["min_unreserved_memory_kib"]=1024**2
        policy["suites"]["attention-router:python"]["memory_kib"]=1024**2
        policy["suites"]["attention-router:postgres"]["memory_kib"]=2*1024**2
        self.config.write_text(json.dumps(config))
        release1,release2=self.root/"release1",self.root/"release2"
        first=second=None
        try:
            with patch.dict(os.environ,{"FAKE_NOTE_AVAILABLE_KIB":str(int(4.98*1024**2))}):
                first=self.hold("ci04","python",self.root/"mark1",release1)
                second=self.hold("ci03","postgres",self.root/"mark2",release2)
                self.assertCountEqual(self.leases(),[("notebook","ci04"),("notebook","ci03")])
                physical=[line for line in self.trace.read_text().splitlines() if line.startswith("note ")]
                self.assertTrue(any("4194304" in line for line in physical),physical)
                self.assertFalse(any("5242880" in line for line in physical),physical)
        finally:
            release1.touch()
            release2.touch()
            for process in (first,second):
                if process is not None:
                    out,err=process.communicate(timeout=10)
                    self.assertEqual(process.returncode,0,out+err)
        self.assertEqual(self.leases(),[])

    def announce(self, suite, sha=SHA, *, stale=False):
        pid = os.getpid()
        start = pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        boot = pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO ci_main_intents VALUES(?,?,?,?,?,?)",
                       ("attention-router", suite, sha, pid, "stale" if stale else start, boot))

    def test_stale_main_intent_cannot_dispatch_same_identity(self):
        self.announce("postgres", stale=True)
        self.assertEqual(self.dispatch("ci03", "postgres").returncode, 75)
        self.assertEqual(self.dispatch("ci01", "transport").returncode, 0)

    def test_main_postgres_and_two_python_workers_overlap(self):
        self.reg("set-capability", "--host-id", "ci01", "--capability", "ci-attention-router-python")
        self.announce("postgres")
        a, b, c = (self.root/name for name in ("release1", "release2", "release3"))
        procs = []
        try:
            # A main declaration must not idle CI01 while PG waits to start.
            procs.append(self.hold("ci01", "python", self.root/"mark1", a, sha="b"*40))
            self.assertEqual(self.dispatch("ci03", "postgres", sha="c"*40).returncode,75)
            procs.append(self.hold("ci03", "postgres", self.root/"mark2", b))
            procs.append(self.hold("ci04", "python", self.root/"mark3", c, sha="c"*40))
            self.assertCountEqual(self.leases(), [("ci01","ci01"),("notebook","ci03"),("notebook","ci04")])
            self.assertEqual(self.dispatch("ci04","transport").returncode,75)
        finally:
            for release in (a,b,c):
                release.touch()
            for proc in procs:
                out,err=proc.communicate(timeout=10)
                self.assertEqual(proc.returncode,0,out+err)
        self.assertEqual(self.leases(),[])

    def test_main_python_running_allows_other_python_and_postgres(self):
        self.reg("set-capability", "--host-id", "ci01", "--capability", "ci-attention-router-python")
        self.announce("python")
        self.assertEqual(self.dispatch("ci04","python",sha="b"*40).returncode,75)
        release=self.root/"released"
        proc=self.hold("ci01","python",self.root/"marker",release)
        try:
            self.assertEqual(self.dispatch("ci03","postgres",sha="c"*40).returncode,0)
            self.assertEqual(self.dispatch("ci04","python",sha="b"*40).returncode,0)
            self.assertEqual(self.dispatch("ci04","python").returncode,75)
        finally:
            release.touch()
            out,err=proc.communicate(timeout=10)
            self.assertEqual(proc.returncode,0,out+err)

    def test_pending_main_notebook_budget_is_preserved(self):
        config=json.loads(self.config.read_text())
        config["notebook_budget"]["max_reserved_memory_kib"]=262144
        self.config.write_text(json.dumps(config))
        self.announce("postgres")
        self.assertEqual(self.dispatch("ci04","python").returncode,75)
        self.assertEqual(self.dispatch("ci01","transport").returncode,0)
        self.assertNotEqual(self.reg("set-selection-policy","--mode","legacy",check=False).returncode,0)

    def test_physical_floor_not_counted_twice(self):
        config=json.loads(self.config.read_text())
        config["notebook_budget"]["min_unreserved_memory_kib"]=3 * 1024**2
        self.config.write_text(json.dumps(config))
        release=self.root/"release"
        proc=self.hold("ci04","python",self.root/"mark",release)
        try:
            self.assertEqual(self.dispatch("ci03","postgres").returncode,0)
            trace=self.trace.read_text()
            self.assertIn("5242880",trace)
            self.assertNotIn("5767168",trace)
        finally:
            release.touch()
            proc.communicate(timeout=10)
        self.assertEqual(self.leases(),[])

    def test_combined_budget_rejects_second_without_dispatch(self):
        config=json.loads(self.config.read_text())
        config["notebook_budget"]["max_reserved_memory_kib"]=262144
        self.config.write_text(json.dumps(config))
        release=self.root/"release"
        proc=self.hold("ci04","python",self.root/"mark",release)
        try:
            trace=self.trace.read_text()
            self.assertEqual(self.dispatch("ci03","postgres").returncode,75)
            self.assertEqual(self.trace.read_text(),trace)
        finally:
            release.touch()
            proc.communicate(timeout=10)
        self.assertEqual(self.leases(),[])

    def test_different_budget_policy_blocks_sibling(self):
        release=self.root/"release"
        proc=self.hold("ci04","python",self.root/"mark",release)
        try:
            config=json.loads(self.config.read_text())
            config["notebook_budget"]["max_reserved_disk_kib"] += 1024
            self.config.write_text(json.dumps(config))
            self.assertEqual(self.dispatch("ci03","postgres").returncode,75)
        finally:
            release.touch()
            proc.communicate(timeout=10)
        self.assertEqual(self.leases(),[])

    def test_disk_budget_rejects_second(self):
        config=json.loads(self.config.read_text())
        config["notebook_budget"]["max_reserved_disk_kib"]=524288
        self.config.write_text(json.dumps(config))
        release=self.root/"release"
        proc=self.hold("ci04","python",self.root/"mark",release)
        try:
            self.assertEqual(self.dispatch("ci03","postgres").returncode,75)
        finally:
            release.touch()
            proc.communicate(timeout=10)
        self.assertEqual(self.leases(),[])

    def test_same_sha_suite_other_group_rejected(self):
        release=self.root/"release"
        proc=self.hold("ci04","transport",self.root/"mark",release)
        try:
            self.assertEqual(self.dispatch("ci01","transport").returncode,75)
        finally:
            release.touch()
            proc.communicate(timeout=10)
        self.assertEqual(self.leases(),[])

    def test_missing_reservation_fail_closed(self):
        config=json.loads(self.config.read_text())
        del config["notebook_budget"]
        self.config.write_text(json.dumps(config))
        self.assertEqual(self.dispatch("ci04","python").returncode,70)
        self.assertFalse(self.trace.exists())

    def test_stale_owner_blocks_sibling(self):
        # Simulate a lost owner while the durable record survives.
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO ci_group_admissions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ("notebook","stale","ci04","attention-router","python",SHA,"now",
                        262144,524288,999999999,"0","old-boot","old-policy","active"))
        self.assertEqual(self.dispatch("ci03","postgres").returncode,75)
        self.assertEqual(self.leases(),[("notebook","ci04")])
        self.assertFalse(self.trace.exists())

    def test_old_serial_schema_migration_only_empty(self):
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TABLE ci_group_admissions")
            db.execute("""CREATE TABLE ci_group_admissions
                (group_id TEXT PRIMARY KEY, owner TEXT, host_id TEXT, repository TEXT,
                 suite TEXT, sha TEXT, admitted_at TEXT)""")
            db.execute("INSERT INTO ci_group_admissions VALUES(?,?,?,?,?,?,?)",
                       ("notebook","old","ci04","attention-router","python",SHA,"now"))
        result=self.reg("selection-policy",check=False)
        self.assertNotEqual(result.returncode,0)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM ci_group_admissions").fetchone()[0],1)
            db.execute("DELETE FROM ci_group_admissions")
        self.assertEqual(self.reg("selection-policy").stdout.strip(),"explicit")
        self.assertEqual(self.dispatch("ci04","python").returncode,0)
        self.assertEqual(self.leases(),[])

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
