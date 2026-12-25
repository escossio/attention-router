from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sqlite3
import subprocess
import time
from threading import Thread

import pytest

from test_distributed_shadow_checks import (
    POSTGRES_REPROFILE,
    POSTGRES_SCHEDULER,
    PUBLISHER,
    SCHEDULER,
    init_deliveries,
    load_publisher,
)


SHA = "a" * 40


@pytest.mark.parametrize("suite", ["postgres", "python", "transport", "docker"])
def test_publishers_reconcile_real_http_payload_after_lost_replies(tmp_path, monkeypatch, suite):
    import probe

    path = PUBLISHER.with_name("distributed_postgres_check.py") if suite == "postgres" else PUBLISHER
    module = load_publisher(path)
    module.DB_PATH = tmp_path / "wire.sqlite3"
    module.DEBOUNCE_SECONDS = 0
    init_deliveries(module.DB_PATH)
    module.ensure_tables()
    repo = "escossio/attention-router"
    remote = {}
    wire = []

    class API(BaseHTTPRequestHandler):
        def respond(self, status, payload):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def do_GET(self):
            if self.path == f"/repos/{repo}/pulls/17":
                self.respond(200, {"state": "open", "head": {"sha": SHA}})
            elif self.path == f"/repos/{repo}/commits/{SHA}/check-runs?filter=all&per_page=100&page=1":
                self.respond(200, {"total_count": int(bool(remote)), "check_runs": [remote] if remote else []})
            elif self.path == f"/repos/{repo}/check-runs/42":
                self.respond(200, remote)
            else:
                self.respond(404, {})

        def capture(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with sqlite3.connect(module.DB_PATH) as db:
                phase, check, publication = db.execute(
                    f"SELECT phase, check_run_id, publication FROM {module.QUEUE_TABLE} WHERE id=1"
                ).fetchone()
            wire.append((self.command, self.path, payload, phase, check, publication))
            return payload

        def do_POST(self):
            remote.update(self.capture(), app={"id": 4982054}, id=42)
            self.respond(503, {})

        def do_PATCH(self):
            remote.update(self.capture())
            self.respond(503, {})

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), API) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        worker.start()
        try:
            monkeypatch.setattr(probe, "API", f"http://127.0.0.1:{server.server_port}")
            monkeypatch.setattr(module, "request_json", probe.request_json)
            monkeypatch.setattr(module, "installation_token", lambda: "test-token")
            executions = []

            def execute(*args, queued):
                executions.append((args, queued[1]))
                queued[2]("success", "Verified", "receipt")
                return "PASS", "receipt", queued[1]

            monkeypatch.setattr(module, "execute_exact_sha", execute)
            with sqlite3.connect(module.DB_PATH) as db:
                columns = "repository,pr_number,head_sha,state,created_at,updated_at"
                fields = [repo, 17, SHA, "PENDING", module.now_iso(), module.now_iso()]
                if suite != "postgres":
                    columns += ",suite"
                    fields.append(suite)
                params = ",".join("?" for _ in fields)
                db.execute(f"INSERT INTO {module.QUEUE_TABLE} ({columns}) VALUES ({params})", fields)
            job, = module.lifecycle().claim(1)
            module.run_job(job)
        finally:
            server.shutdown()
            worker.join()

    create, publish = wire
    assert create[:2] == ("POST", f"/repos/{repo}/check-runs")
    assert create[3:] == ("creating", None, None)
    assert {k: create[2][k] for k in ("head_sha", "name", "external_id", "status")} == {
        "head_sha": SHA, "name": f"distributed-{suite}",
        "external_id": f"andy-ci:17:{SHA}:{suite}", "status": "queued",
    }
    assert publish[:2] == ("PATCH", f"/repos/{repo}/check-runs/42")
    assert publish[3:5] == ("publication", 42)
    assert json.loads(publish[5])["conclusion"] == publish[2]["conclusion"] == "success"
    assert publish[2]["status"] == "completed"
    assert executions == [((repo, 17, SHA) if suite == "postgres" else (repo, 17, SHA, suite), 42)]
    with sqlite3.connect(module.DB_PATH) as db:
        assert db.execute(f"SELECT state,check_run_id,phase,publication FROM {module.QUEUE_TABLE}").fetchall() == [
            ("PASS", 42, None, None),
        ]


class GitHub:
    def __init__(self):
        self.checks = {}
        self.creates = 0
        self.completions = 0
        self.current = True
        self.create_loss = None
        self.complete_loss = None

    def request(self, path, token):
        assert token == "test-token"
        if "/commits/" in path:
            return 200, {"total_count": len(self.checks), "check_runs": list(self.checks.values())}
        check = self.checks.get(int(path.rsplit("/", 1)[1]))
        return (200, check.copy()) if check else (404, {})

    def create(self, token, external_id):
        assert token == "test-token"
        self.creates += 1
        check_id = self.creates
        if self.create_loss != "before":
            self.checks[check_id] = {
                "id": check_id,
                "name": "distributed-python",
                "head_sha": SHA,
                "external_id": external_id,
                "app": {"id": 4982054},
                "status": "queued",
            }
        if self.create_loss:
            raise OSError("response lost")
        return check_id

    def complete(self, token, _id, conclusion, title, detail):
        assert token == "test-token"
        self.completions += 1
        if self.complete_loss != "before":
            self.checks[_id].update(
                status="completed",
                conclusion=conclusion,
                output={"title": title, "summary": detail},
            )
        if self.complete_loss:
            raise OSError("response lost")


@pytest.fixture
def staging(tmp_path):
    module = load_publisher()
    module.DB_PATH = tmp_path / "events.sqlite3"
    init_deliveries(module.DB_PATH)
    github = GitHub()
    module.request_json = github.request
    module.ensure_tables()
    now = [time.time()]
    manager = module.lifecycle()
    manager.clock = lambda: now[0]
    return module, github, now, manager


def enqueue(staging, pr=17, suite="python", *, created=None, state="PENDING"):
    module, _, now, manager = staging
    at = datetime.fromtimestamp(now[0] if created is None else created, timezone.utc).isoformat()
    with sqlite3.connect(module.DB_PATH) as db:
        return db.execute(
            f"""INSERT INTO {manager.table}
            (repository,pr_number,head_sha,suite,state,created_at,updated_at) VALUES (?,?,?,?,?,?,?)""",
            (module.TARGET_REPO, pr, SHA, suite, state, at, at),
        ).lastrowid


def read(staging, _id):
    module, _, _, manager = staging
    with sqlite3.connect(module.DB_PATH) as db:
        db.row_factory = sqlite3.Row
        return dict(db.execute(f"SELECT * FROM {manager.table} WHERE id=?", (_id,)).fetchone())


def drive(staging, result="PASS", *, execute=None):
    _, github, _, manager = staging
    [job] = manager.claim(1)

    def simulate(token, check_id, stage):
        if execute is not None:
            execute(job)
        if result == "WAITING_CAPACITY":
            return result, "no admitted worker", check_id
        conclusion = "success" if result == "PASS" else "failure"
        stage(conclusion, result, "verified result")
        return result, "verified result", check_id

    manager.run(
        job,
        name="distributed-python",
        authenticate=lambda: "test-token",
        current=lambda _: github.current,
        create=github.create,
        complete=github.complete,
        execute=simulate,
    )
    return job


def test_capacity_past_original_window_releases_executor_and_uses_same_check(staging):
    _, github, clock, manager = staging
    job_id = enqueue(staging)
    original = clock[0]
    for offset in (0, 5, 15, 35, 75, 135, 195, 255, 315):
        clock[0] = original + offset
        job = drive(staging, "WAITING_CAPACITY")
        assert job["id"] == job_id
        assert read(staging, job_id)["state"] == "PENDING"
        assert github.checks[1]["status"] == "queued"
        assert manager.claim(1) == []
    clock[0] += 65
    assert drive(staging)["state"] == "PASS"
    assert github.creates == github.completions == 1
    assert read(staging, job_id)["check_run_id"] == 1


@pytest.mark.parametrize(
    "result,expected", [("FAIL", "failure"), ("WAITING_CAPACITY", "action_required")]
)
def test_failure_is_distinct_from_capacity_deadline(staging, result, expected):
    _, github, clock, _ = staging
    job_id = enqueue(staging, created=clock[0] - 3601 if result == "WAITING_CAPACITY" else None)
    seen = []
    drive(staging, result, execute=seen.append)
    row = read(staging, job_id)
    assert github.checks[1]["conclusion"] == expected
    assert row["state"] == ("FAIL" if expected == "failure" else "INFRA_EXHAUSTED")
    assert len(seen) == (1 if expected == "failure" else 0)


def test_fair_claims_and_one_execution_per_pr(staging):
    _, _, _, manager = staging
    for suite in ("transport", "docker", "python"):
        enqueue(staging, 17, suite)
    enqueue(staging, 18)
    enqueue(staging, 19)
    with ThreadPoolExecutor(max_workers=2) as pool:
        claimed = [job for batch in pool.map(manager.claim, (3, 3)) for job in batch]
    assert [j["pr_number"] for j in claimed] == [17, 18, 19]
    assert claimed[0]["suite"] == "python"
    assert manager.claim(3) == []


def test_explicit_admits_distinct_suites_same_pr_without_duplicate(staging, tmp_path, monkeypatch):
    _, _, _, manager = staging
    registry = tmp_path / "registry.sqlite3"
    with sqlite3.connect(registry) as db:
        db.execute("CREATE TABLE registry_meta(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO registry_meta VALUES('ci_selection_policy','explicit')")
    monkeypatch.setenv("ANDY_CI_HOST_REGISTRY_DB", str(registry))
    for suite in ("transport", "docker", "python"):
        enqueue(staging, 17, suite)
    enqueue(staging, 18, "python")  # same SHA/suite, not another certification
    picked = manager.claim(3)
    assert {job["suite"] for job in picked} == {"python", "transport", "docker"}
    assert len(picked) == 3
    assert manager.claim(3) == []


def test_deferred_job_superseded_closes_only_its_exact_check(staging):
    _, github, clock, _ = staging
    job_id = enqueue(staging)
    drive(staging, "WAITING_CAPACITY")
    github.current = False
    clock[0] += 6
    drive(staging, execute=lambda _: pytest.fail("superseded job must never dispatch"))
    assert read(staging, job_id)["state"] == "STALE"
    assert github.checks[1]["conclusion"] == "cancelled"


@pytest.mark.parametrize("loss", ["before", "after"])
def test_create_response_loss_is_never_reposted(staging, loss):
    _, github, clock, _ = staging
    job_id = enqueue(staging)
    github.create_loss = loss
    drive(staging)
    if loss == "before":
        assert read(staging, job_id)["phase"] == "creating"
        clock[0] += 3601
        drive(staging, execute=lambda _: pytest.fail("no check identity"))
        assert read(staging, job_id)["state"] == "UNRECONCILED"
    else:
        assert read(staging, job_id)["state"] == "PASS"
    assert github.creates == 1


@pytest.mark.parametrize("loss", ["before", "after"])
def test_publish_response_loss_reconciles_without_reexecution(staging, loss):
    _, github, clock, manager = staging
    job_id = enqueue(staging)
    github.complete_loss = loss
    seen = []
    drive(staging, execute=seen.append)
    if loss == "before":
        assert read(staging, job_id)["state"] == "FINALIZING"
        github.complete_loss = None
        clock[0] += 6
        manager.recover(restart=True)
        drive(staging, execute=lambda _: pytest.fail("publication retry must not dispatch"))
    assert read(staging, job_id)["state"] == "PASS"
    assert len(seen) == 1 and github.creates == 1
    assert github.completions == (2 if loss == "before" else 1)


def test_persisted_result_remains_claimed_during_github_patch(staging, monkeypatch):
    _, github, _, manager = staging
    job_id = enqueue(staging)
    complete = github.complete

    def racing_claim(*args):
        assert read(staging, job_id)["publication"] is not None
        assert manager.claim(3) == []
        complete(*args)

    monkeypatch.setattr(github, "complete", racing_claim)
    assert drive(staging)["state"] == "PASS"
    assert github.completions == 1


def test_recovery_resumes_safe_claim_but_quarantines_expired_dispatch(staging):
    _, github, clock, manager = staging
    job_id = enqueue(staging)
    old_id = enqueue(staging, 123, state="RUNNING")
    [job] = manager.claim(1)
    manager.recover(restart=True)
    assert read(staging, job_id)["state"] == "PENDING"
    [job] = manager.claim(1)
    remote = manager.ensure_check(
        job, "distributed-python", "test-token", lambda x: github.create("test-token", x)
    )
    assert remote["id"] == 1
    manager.begin_dispatch(job)
    manager.recover(restart=True)
    assert manager.claim(1) == []
    clock[0] += 2101
    manager.recover(active=[job_id])
    assert read(staging, job_id)["state"] == "RUNNING"
    manager.recover()
    assert manager.claim(1) == []  # ambiguous SSH dispatch must not repeat
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert github.checks[1].get("conclusion") is None
    assert github.completions == 0
    manager.recover(restart=True)
    manager.recover(restart=True)
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert github.completions == 0
    assert read(staging, old_id)["state"] == "RUNNING"


@pytest.mark.parametrize("failure", [OSError("ssh lost"), RuntimeError("partial receipt")])
def test_dispatch_loss_keeps_check_unpublished_and_never_retries(staging, failure):
    _, github, _, manager = staging
    job_id = enqueue(staging)

    def lost(_job):
        raise failure

    drive(staging, execute=lost)
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert read(staging, job_id)["publication"] is None
    assert manager.claim(1) == []
    manager.recover(restart=True)
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert github.checks[1].get("conclusion") is None
    assert github.completions == 0


def test_operator_hold_is_exact_auditable_and_idempotent(staging):
    _, github, _, manager = staging
    job_id = enqueue(staging)
    [job] = manager.claim(1)
    manager.ensure_check(job, "distributed-python", "test-token",
                         lambda external: github.create("test-token", external))
    manager.begin_dispatch(job)
    kwargs = dict(repository="escossio/attention-router", pr_number=17,
                  sha=SHA, suite="python", check_run_id=1,
                  reason="TERMINAL_PROOF_INCOMPLETE", evidence_sha256="b" * 64)
    with pytest.raises(RuntimeError, match="DISPOSITION_IDENTITY_MISMATCH"):
        manager.hold_unreconciled(job_id, **{**kwargs, "sha": "c" * 40})
    with manager.lock("daemon") as acquired:
        assert acquired
        with pytest.raises(RuntimeError, match="DISPOSITION_PUBLISHER_ACTIVE"):
            manager.hold_unreconciled(job_id, **kwargs)
    assert manager.hold_unreconciled(job_id, **kwargs) is True
    assert manager.hold_unreconciled(job_id, **kwargs) is False
    with pytest.raises(RuntimeError, match="DISPOSITION_EVIDENCE_CONFLICT"):
        manager.hold_unreconciled(job_id, **{**kwargs, "evidence_sha256": "d" * 64})
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert manager.claim(1) == []
    with sqlite3.connect(manager.path) as db:
        rows = db.execute("SELECT reason,evidence_sha256 FROM ci_dispatch_dispositions").fetchall()
    assert rows == [("TERMINAL_PROOF_INCOMPLETE", "b" * 64)]
    assert github.completions == 0


def test_operator_hold_rolls_back_if_queue_update_fails(staging):
    _, github, _, manager = staging
    job_id = enqueue(staging)
    [job] = manager.claim(1)
    manager.ensure_check(job, "distributed-python", "test-token",
                         lambda external: github.create("test-token", external))
    manager.begin_dispatch(job)
    with sqlite3.connect(manager.path) as db:
        db.execute(f"""CREATE TRIGGER reject_hold BEFORE UPDATE ON {manager.table}
            BEGIN SELECT RAISE(ABORT, 'test update failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="test update failure"):
        manager.hold_unreconciled(
            job_id, repository="escossio/attention-router", pr_number=17,
            sha=SHA, suite="python", check_run_id=1,
            reason="NO_TERMINAL_EVIDENCE", evidence_sha256="c" * 64,
        )
    with sqlite3.connect(manager.path) as db:
        assert db.execute("SELECT count(*) FROM ci_dispatch_dispositions").fetchone()[0] == 0
    assert read(staging, job_id)["state"] == "RUNNING"


def test_main_priority_does_not_take_worker_or_queue_lease(staging):
    _, _, clock, manager = staging
    job_id = enqueue(staging)
    with manager.main_priority():
        drive(staging, execute=lambda _: pytest.fail("main priority blocks new candidate dispatch"))
    assert read(staging, job_id)["state"] == "PENDING"
    clock[0] += 6
    assert drive(staging)["state"] == "PASS"
    # The abandoned inode, with no owner, is safe for the next daemon.
    with manager.lock("daemon") as acquired:
        assert acquired
        with manager.lock("daemon") as duplicate:
            assert not duplicate
    with manager.lock("daemon") as recovered:
        assert recovered


def test_main_priority_also_protects_shared_capacity_from_the_other_queue(staging):
    _, _, _, manager = staging
    other = type(manager)(manager.path, "distributed_postgres_jobs", manager.request)
    with manager.main_priority(), other.main_priority(), manager.candidate_admission() as allowed:
        assert not allowed
    with other.main_priority(), manager.candidate_admission() as allowed:
        assert not allowed
    with manager.candidate_admission() as allowed:
        assert allowed


@pytest.mark.parametrize(
    "suite, scheduler",
    [("python", SCHEDULER), ("postgres", POSTGRES_SCHEDULER), ("reprofile", POSTGRES_REPROFILE)],
)
@pytest.mark.parametrize("busy", ["before_probe", "after_probe"])
def test_real_scheduler_reports_pre_execution_worker_contention(tmp_path, suite, scheduler, busy):
    env = scheduler_environment(tmp_path, busy)
    args = [SHA] if suite == "reprofile" else [SHA, suite]
    result = subprocess.run(
        ["bash", str(scheduler), *args], env=env, capture_output=True, text=True, timeout=15
    )
    assert result.returncode == 75, result.stdout + result.stderr
    assert result.stdout.splitlines().count("CI_DISTRIBUTED_ADMISSION=WAITING_CAPACITY") == 1
    assert "CI_STATUS=PASS" not in result.stdout


def scheduler_environment(tmp_path, busy):
    registry = tmp_path / "registry.py"
    registry.write_text("""import sys
cmd=sys.argv[3]
if cmd=='selection-policy':
    print('legacy')
elif cmd in ('list-workers','field'):
    print('ci03')
elif cmd=='snapshot':
    print('{"hosts": []}')
""")
    capacity = tmp_path / "capacity.json"
    capacity.write_text(json.dumps({"pytest_full_seconds": {"ci03": 1}}))
    replan = tmp_path / "replan.py"
    replan.touch()
    ssh = tmp_path / "ssh"
    ssh.write_text("""#!/usr/bin/env bash
set -eu
command=${!#}
if [[ "$command" == 'test -x '* ]]; then exit 0; fi
if [[ "$command" == 'flock '* ]]; then
  if [[ "$TEST_BUSY" == before_probe ]]; then exit 1; fi
  if [[ "$TEST_BUSY" == kernel ]]; then
    if [[ -n "${TEST_PROBE_BARRIER:-}" ]]; then
      # Serialize the tiny probe critical sections in the harness, then
      # release both schedulers into the same real, nonblocking admission.
      flock -w 1 "$TEST_WORKER_LOCK" -c true
      touch "$TEST_PROBE_BARRIER/$$"
      for step in {1..100}; do
        count=$(find "$TEST_PROBE_BARRIER" -type f | wc -l)
        if (( count >= 2 )); then break; fi
        sleep .02
      done
      (( count >= 2 ))
    else
      flock -n "$TEST_WORKER_LOCK" -c true
    fi
  fi
  exit 0
fi
if [[ "$TEST_BUSY" == kernel ]]; then
  if flock -n "$TEST_WORKER_LOCK" -c 'echo CI_RUN_ADMITTED; sleep 1; echo CI_STATUS=PASS'; then exit 0; fi
  echo CI_WORKER_BUSY
  exit 75
fi
if [[ "$TEST_BUSY" == lost ]]; then exit 255; fi
if [[ "$TEST_BUSY" == test_failure ]]; then echo CI_STATUS=FAIL; exit 1; fi
echo CI_WORKER_BUSY
exit 75
""")
    ssh.chmod(0o755)
    return dict(
        os.environ,
        ANDY_CI_PERSISTENT_JOB="1",
        ANDY_CI_SSH_BIN=str(ssh),
        ANDY_CI_HOST_REGISTRY_CLI=str(registry),
        ANDY_CI_CAPACITY_FILE=str(capacity),
        ANDY_CI_HOST_REGISTRY_DB=str(tmp_path / "registry.sqlite3"),
        ANDY_CI_LOG_ROOT=str(tmp_path / "logs"),
        ANDY_CI_PROFILE_ROOT=str(tmp_path / "profiles"),
        ANDY_CI_REPLAN_POSTGRES=str(replan),
        TEST_BUSY=busy,
    )


@pytest.mark.parametrize(
    "mode,expected", [("lost", "WORKER_LOST"), ("test_failure", "TEST_FAILURE")]
)
def test_generic_scheduler_never_defers_a_started_or_ambiguous_execution(tmp_path, mode, expected):
    result = subprocess.run(
        ["bash", str(SCHEDULER), SHA, "python"],
        env=scheduler_environment(tmp_path, mode),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 1
    assert "CI_DISTRIBUTED_ADMISSION=WAITING_CAPACITY" not in result.stdout
    [summary] = list((tmp_path / "logs").glob("*/summary.json"))
    assert json.loads(summary.read_text())["failure_class"] == expected


def test_two_real_probes_race_one_actual_worker_lock(tmp_path):
    barrier = tmp_path / "probes"
    barrier.mkdir()
    env = scheduler_environment(tmp_path, "kernel")
    env.update(TEST_WORKER_LOCK=str(tmp_path / "worker.lock"), TEST_PROBE_BARRIER=str(barrier))

    def run(lane):
        return subprocess.run(
            ["bash", str(SCHEDULER), SHA, lane], env=env, capture_output=True, text=True, timeout=15
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ("python", "transport")))
    assert sorted(result.returncode for result in results) == [0, 75]
    assert sum("CI_DISTRIBUTED_ADMISSION=WAITING_CAPACITY" in r.stdout for r in results) == 1
    logs = [path.read_text() for path in (tmp_path / "logs").glob("*/*ci03.log")]
    assert sum("CI_RUN_ADMITTED" in log for log in logs) == 1
    assert sum("CI_WORKER_BUSY" in log for log in logs) == 1


def test_priority_rotates_in_old_waiting_work(staging):
    _, _, clock, manager = staging
    manager.priority_prs = (455,)  # simulates an approved service configuration
    enqueue(staging, 123, created=clock[0] - 5)
    enqueue(staging, 124, created=clock[0] - 901)
    enqueue(staging, 455)
    assert [job["pr_number"] for job in manager.claim(3)] == [124, 455, 123]


@pytest.mark.parametrize("postgres", [False, True])
def test_publishers_run_nonblocking_capacity_contract_for_queued_jobs(monkeypatch, postgres):
    from test_distributed_shadow_checks import PUBLISHER

    module = (
        load_publisher(PUBLISHER.with_name("distributed_postgres_check.py"))
        if postgres
        else load_publisher()
    )

    class Impact:
        def required(self, suite):
            return True

    seen = []

    def run(command, *, persistent):
        seen.append((command, persistent))
        return subprocess.CompletedProcess(
            command, 75, "CI_DISTRIBUTED_ADMISSION=WAITING_CAPACITY\n"
        )

    monkeypatch.setattr(module, "get_pr_impact", lambda *_args: Impact())
    monkeypatch.setattr(module, "run_command", run)
    monkeypatch.setattr(
        module, "create_check", lambda *_args: pytest.fail("queue owns check identity")
    )
    args = (module.TARGET_REPO, 17, SHA) if postgres else (module.TARGET_REPO, 17, SHA, "python")
    state, _, check = module.execute_exact_sha(
        *args, queued=("synthetic", 42, lambda *_: pytest.fail("must stay pending"))
    )
    assert (state, check) == ("WAITING_CAPACITY", 42) and len(seen) == 1 and seen[0][1]


def test_controller_outage_does_not_exhaust_pending_admission(staging):
    _, github, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging, created=wall[0] - 120)
    manager.controller_heartbeat(resume=True)
    wall[0] += 4 * 3600
    uptime[0] += 4 * 3600
    manager.controller_heartbeat(resume=True)
    manager.controller_heartbeat(resume=True)  # successive restart is a no-op
    with sqlite3.connect(manager.path) as db:
        rows = db.execute("SELECT credit_seconds,basis FROM ci_controller_outages").fetchall()
    assert rows == [(4 * 3600 - 5, "SAME_BOOT")]
    assert manager.expired(read(staging, job_id)) is False
    assert drive(staging)["state"] == "PASS"
    assert github.checks[1]["conclusion"] == "success"


@pytest.mark.parametrize("delay", [5.01, 6, 10, 60])
def test_healthy_daemon_heartbeat_delay_never_earns_outage_credit(staging, delay):
    _, _, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    wall[0] += delay
    uptime[0] += delay
    manager.controller_heartbeat()  # capacity wait or slow loop, daemon still alive
    with sqlite3.connect(manager.path) as db:
        assert db.execute("SELECT count(*) FROM ci_controller_outages").fetchone()[0] == 0
    assert manager.expired(read(staging, job_id)) is False


def test_healthy_loop_cannot_extend_sixty_minute_admission(staging):
    _, _, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    for delay in (6, 10, 3601 - 16):
        wall[0] += delay
        uptime[0] += delay
        manager.controller_heartbeat()
    assert manager.expired(read(staging, job_id)) is True


def test_outage_does_not_revive_already_expired_job(staging):
    _, _, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging, created=wall[0] - 3700)
    manager.controller_heartbeat(resume=True)
    wall[0] += 4 * 3600
    uptime[0] += 4 * 3600
    manager.controller_heartbeat(resume=True)
    assert manager.expired(read(staging, job_id)) is True


def test_cross_boot_requires_synchronized_clock_and_holds_uncertainty(staging):
    _, github, wall, manager = staging
    uptime = [1000.0]
    boot = ["boot-a"]
    trusted = [True]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: boot[0]
    manager.clock_trusted = lambda: trusted[0]
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    wall[0] += 4 * 3600
    uptime[0] = 100.0
    boot[0] = "boot-b"
    trusted[0] = False
    manager.controller_heartbeat(resume=True)
    drive(staging)
    row = read(staging, job_id)
    assert row["state"] == "UNRECONCILED"
    assert row["detail"] == "ADMISSION_OUTAGE_UNVERIFIED"
    assert github.checks[1]["status"] == "queued"


def test_outage_credit_is_bounded_and_never_extends_worker_lease(staging):
    _, _, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    wall[0] += 13 * 3600
    uptime[0] += 13 * 3600
    manager.controller_heartbeat(resume=True)
    with sqlite3.connect(manager.path) as db:
        assert db.execute("SELECT credit_seconds,basis FROM ci_controller_outages").fetchone() == (
            0, "OUTAGE_EXCEEDS_BOUND"
        )
    drive(staging)
    assert read(staging, job_id)["state"] == "UNRECONCILED"


def test_two_verified_outages_have_finite_cumulative_credit(staging):
    _, _, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    for _ in range(2):
        wall[0] += 3 * 3600
        uptime[0] += 3 * 3600
        manager.controller_heartbeat(resume=True)
        wall[0] += 10
        uptime[0] += 10
        manager.controller_heartbeat()
    assert manager.expired(read(staging, job_id)) is False
    wall[0] += 3600
    assert manager.expired(read(staging, job_id)) is True


def test_clock_jump_does_not_create_admission_credit(staging):
    _, github, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    wall[0] += 4 * 3600
    uptime[0] += 10  # UTC jumped forward; boot clock did not.
    manager.controller_heartbeat(resume=True)
    drive(staging)
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert github.checks[1]["status"] == "queued"


def test_admission_clock_uncertain_after_auth_error_is_held(staging):
    _, github, wall, manager = staging
    uptime = [1000.0]
    manager.boottime = lambda: uptime[0]
    manager.boot_id = lambda: "boot-a"
    manager.clock_trusted = lambda: True
    job_id = enqueue(staging)
    manager.controller_heartbeat(resume=True)
    wall[0] += 4 * 3600
    uptime[0] += 10
    manager.controller_heartbeat(resume=True)
    [job] = manager.claim(1)
    manager.run(
        job, name="distributed-python",
        authenticate=lambda: (_ for _ in ()).throw(OSError("offline")),
        current=lambda _: True, create=github.create,
        complete=github.complete, execute=lambda *_: None,
    )
    assert read(staging, job_id)["state"] == "UNRECONCILED"
    assert github.creates == 0
