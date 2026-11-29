"""Behavior of source-only maintenance overlays; synthetic inputs only."""

import ast
from contextlib import contextmanager
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from attention_router.infrastructure.maintenance_gate import (
    ENV, OWNER_ENV, GateError, MaintenanceGate, configured_gate, observe_runtime, runtime_admission,
)

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "existing_writers", ROOT / "ops/context-canary/existing_writers.py",
)
overlay = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(overlay)


class EndCycle(Exception):
    pass


def stopped(_seconds):
    raise EndCycle


def function(source, name, namespace):
    item = next(node for node in ast.parse(source).body
                if isinstance(node, ast.FunctionDef) and node.name == name)
    item.decorator_list = []
    exec(compile(ast.Module(body=[item], type_ignores=[]), "<synthetic>", "exec"), namespace)
    return namespace[name]


def test_vector_overlay_preserves_legacy_retrieval_and_carries_lease_guards():
    legacy = '''from sqlalchemy import text
def sources(session, tenant, account, conversation):
    return ["legacy source"]
def cycle(session_factory, provider=None, batch_size=4):
    return "legacy cycle"
def search(session, query):
    return "legacy search"
'''
    result = overlay.transform(overlay.VECTOR_MODULE, legacy)
    before = {node.name: ast.get_source_segment(legacy, node)
              for node in ast.parse(legacy).body if isinstance(node, ast.FunctionDef)}
    after = {node.name: ast.get_source_segment(result, node)
             for node in ast.parse(result).body if isinstance(node, ast.FunctionDef)}
    assert after["sources"] == before["sources"]
    assert after["search"] == before["search"]
    assert "fence_index_writer_if_installed" in after["cycle"]
    assert "claimed = dict(payload)" in after["cycle"]
    assert "_owns_vector_claim(current, claimed)" in after["cycle"]
    assert "_owns_vector_claim" in after
    assert "_retry_fence_contended_job" in after


def test_vector_failed_final_commit_uses_immutable_claim(monkeypatch):
    import json
    import time
    from sqlalchemy.exc import DBAPIError

    payload = dict(tenant_id="t", source_account="a", conversation_id="c", generation=1,
                   attempts=0, lease_until=0, next_at=0)
    committed = {"id": "job", "status": "PENDING", "payload": payload}
    commits = []
    counters = []

    class Session:
        def __enter__(self):
            self.pending = None
            return self

        def __exit__(self, *args):
            pass

        def rollback(self):
            self.pending = None

        def commit(self):
            commits.append(self.pending)
            if len(commits) == 3:
                raise RuntimeError("synthetic final commit failure")
            if self.pending is not None:
                committed.update(self.pending)

    def sql(session, statement, **params):
        row = dict(committed)
        scalar = None
        if statement.startswith("UPDATE queue"):
            session.pending = {"status": params.get("state", "PROCESSING"),
                               "payload": json.loads(params["p"])}
        elif statement.startswith("SELECT count(*)"):
            scalar = 0
        return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: row, all=lambda: []),
                               scalar=lambda: scalar)

    namespace = dict(sql=sql, time=time, json=json, DBAPIError=DBAPIError, DIMENSIONS=384,
                     KIND="kind", sources=lambda *args: [], segment_messages=lambda *args: [],
                     fence_index_writer_if_installed=lambda *args: None, scope=lambda *args: None,
                     stat=lambda session, name, *args: counters.append(name))
    source = (ROOT / overlay.VECTOR_MODULE).read_text()
    function(source, "_owns_vector_claim", namespace)
    cycle = function(source, "cycle", namespace)
    with pytest.raises(RuntimeError, match="synthetic final commit failure"):
        cycle(Session, SimpleNamespace(dimensions=384))
    assert committed["status"] == "PENDING"
    assert committed["payload"]["attempts"] == 1
    assert committed["payload"]["lease_until"] == 0
    assert committed["payload"]["error"] == "RuntimeError"
    assert counters[-1] == "failures"


def gate(tmp_path, monkeypatch, participants):
    value = MaintenanceGate.initialize(tmp_path / "gate", participants)
    monkeypatch.setenv(ENV, str(value.directory))
    return value


WORKER = '''from attention_router.infrastructure.db import SessionLocal
def run_forever():
    start_voice_backfill()
    logger.info("started")
    while True:
        transport_ready = probe_transport_ready()
        with SessionLocal() as session:
            claim(session)
            dispatch(session)
            commit(session)
        time.sleep(settings.worker_poll_interval_seconds)
'''


def test_legacy_cycle_drains_before_claim_and_never_consumes_attempt(tmp_path, monkeypatch):
    value = gate(tmp_path, monkeypatch, ["worker"])
    source = overlay.transform(overlay.INFRA + "worker.py", WORKER)
    actions = []

    @contextmanager
    def session():
        actions.append("open")
        yield object()
        actions.append("closed")

    def claim(_):
        actions.append("claim")
        # The drain request occurs after the claim, before dispatch/commit.
        value.request_drain()
        assert value.status()["active"] == 1

    run = function(source, "_run_forever", dict(
        start_voice_backfill=lambda shutdown: None, logger=SimpleNamespace(info=lambda _: None),
        probe_transport_ready=lambda: actions.append("probe"), SessionLocal=session,
        claim=claim, dispatch=lambda _: actions.append("dispatch"),
        commit=lambda _: actions.append("commit"), observe_runtime=observe_runtime,
        runtime_admission=runtime_admission, time=SimpleNamespace(sleep=stopped),
        settings=SimpleNamespace(worker_poll_interval_seconds=1),
    ))
    with pytest.raises(EndCycle):
        run(SimpleNamespace(stopping=False, admission=runtime_admission, wait=stopped))
    assert actions == ["probe", "open", "claim", "dispatch", "commit", "closed"]
    assert value.status()["state"] == "DRAINED"
    with pytest.raises(EndCycle):
        run(SimpleNamespace(stopping=False, admission=runtime_admission, wait=stopped))
    assert actions == ["probe", "open", "claim", "dispatch", "commit", "closed"]


def test_failed_cycle_cannot_be_reaped_or_claimed_for_migration(tmp_path, monkeypatch):
    value = gate(tmp_path, monkeypatch, ["worker"])

    @contextmanager
    def session():
        yield object()

    def unknown(_):
        raise OSError("synthetic lost delivery acknowledgement")

    run = function(overlay.transform(overlay.INFRA + "worker.py", WORKER), "_run_forever", dict(
        start_voice_backfill=lambda shutdown: None, logger=SimpleNamespace(info=lambda _: None),
        probe_transport_ready=lambda: True, SessionLocal=session, claim=lambda _: None,
        dispatch=unknown, commit=lambda _: pytest.fail("committed after failed effect"),
        observe_runtime=observe_runtime, runtime_admission=runtime_admission,
        time=SimpleNamespace(sleep=stopped), settings=SimpleNamespace(worker_poll_interval_seconds=1),
    ))
    with pytest.raises(OSError):
        run(SimpleNamespace(stopping=False, admission=runtime_admission, wait=stopped))
    window = value.request_drain()["window"]
    assert value.status()["uncertain"] == 1
    with pytest.raises(GateError, match="NOT_DRAINED"):
        value.claim_maintenance(window)
    assert MaintenanceGate(value.directory).status()["uncertain"] == 1


def test_new_api_startup_observes_without_seed_or_session_while_held(tmp_path, monkeypatch):
    value = gate(tmp_path, monkeypatch, ["api-http"])
    value.observe("api-http")
    value.request_drain()
    run = function((ROOT / "attention_router/web/app.py").read_text(), "startup", dict(
        runtime_admission=runtime_admission,
        SessionLocal=lambda: pytest.fail("database opened during maintenance"),
        seed_policies=lambda _: pytest.fail("policy seeded during maintenance"),
    ))
    run()
    assert value.status()["missing"] == []
    assert value.status()["active"] == 0


def test_runtime_hold_blocks_release_and_unknown_schema_outcome(tmp_path):
    value = MaintenanceGate.initialize(tmp_path / "gate", ["api-http"])
    value.observe("api-http")
    window = value.request_drain()["window"]
    hold = value.claim_maintenance(window)
    binding = {"gate_id": value.status()["gate_id"], "window": window,
               "hold": hold, "participants": ["api-http"]}
    with value.verify_maintenance_hold(binding) as check:
        check()
        with pytest.raises(GateError, match="EXECUTION_BUSY"):
            value.release_maintenance(window, hold)
    with pytest.raises(OSError):
        with value.execute_maintenance(binding, operation="schema_apply", approval_ref="a" * 64,
                                       comment_id=1):
            raise OSError("synthetic uncertain commit")
    with pytest.raises(GateError, match="RECONCILIATION_REQUIRED"):
        with value.verify_maintenance_hold(binding):
            pytest.fail("runtime entered after uncertain schema")


def test_committed_schema_hold_allows_runtime_but_does_not_release(tmp_path):
    value = MaintenanceGate.initialize(tmp_path / "gate", ["api-http"])
    value.observe("api-http")
    window = value.request_drain()["window"]
    hold = value.claim_maintenance(window)
    binding = {"gate_id": value.status()["gate_id"], "window": window,
               "hold": hold, "participants": ["api-http"]}
    with value.execute_maintenance(binding, operation="schema_apply", approval_ref="a" * 64,
                                   comment_id=1):
        pass
    with value.verify_maintenance_hold(binding) as check:
        check()
    assert value.status()["maintenance_held"]
    assert value.status()["execution_state"] == "COMPLETED"


def test_shared_launcher_lifespan_is_enabled_without_splitting_servers():
    source = '''def build_servers():
    legacy = Config(create_ingress_app(), lifespan="off")
    secure = HardenedTLSConfig(create_maestro_tls_app(), proxy_headers=False, lifespan="off")
    return legacy, secure
'''
    changed = overlay.transform(overlay.WEB + "dual_ingress_server.py", source)
    assert changed.replace('lifespan="on"', 'lifespan="off"') == source


def test_maestro_remains_same_app_and_refuses_inside_shared_gate(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    value = gate(tmp_path, monkeypatch, ["neutral-ingress-http"])
    source = '''def create_maestro_tls_app():
    app = FastAPI()
    app.include_router(build_maestro_relay_router())
    return app
'''
    from fastapi import APIRouter
    router = APIRouter()
    calls = []

    @router.post("/receipt")
    def receipt():
        calls.append(True)
        return {"status": "ACCEPTED"}

    build = function(overlay.transform(overlay.WEB + "maestro_relay_ingress.py", source),
                     "create_maestro_tls_app", dict(
                         FastAPI=FastAPI, build_maestro_relay_router=lambda: router,
                         _response=lambda code, status: JSONResponse({"status": code}, status_code=status),
                     ))
    with TestClient(build()) as client:
        assert value.status()["missing"] == []
        assert client.post("/receipt").status_code == 200
        value.request_drain()
        response = client.post("/receipt")
        assert response.status_code == 503
        assert response.json() == {"status": "UNAVAILABLE"}
    assert calls == [True]


def test_overlay_refuses_hash_drift_without_writing_partial_output(tmp_path):
    sources = tmp_path / "source"
    name = overlay.WEB + "internal_ingress_app.py"
    p = sources / name
    p.parent.mkdir(parents=True)
    p.write_text("pass\n")
    with pytest.raises(ValueError, match="HASH_MISMATCH"):
        overlay.build_overlay(component="internal-ingress", sources=sources,
                              expected_hashes={name: "a" * 64}, output=tmp_path / "output")
    assert not (tmp_path / "output").exists()
    assert sha256(p.read_bytes()).hexdigest() != "a" * 64


def test_overlay_rejects_existing_hooks_and_unknown_layout():
    with pytest.raises(ValueError, match="ALREADY_INSTRUMENTED"):
        overlay.transform(overlay.INFRA + "worker.py", "import attention_router.infrastructure.maintenance_gate")
    with pytest.raises(ValueError, match="LAYOUT_CHANGED"):
        overlay.transform(overlay.WEB + "maestro_standalone_server.py", "pass")


def test_artifact_overlay_retains_unknown_effect_after_legacy_rollback(tmp_path, monkeypatch):
    value = gate(tmp_path, monkeypatch, ["artifact-worker"])
    value.observe("artifact-worker")
    source = '''from attention_router.infrastructure.db import SessionLocal
print("ARTIFACT_UNDERSTANDING_WORKER=STARTED", flush=True)
while RUNNING:
    processed = 0
    with SessionLocal() as session:
        try:
            processed = process_artifact_understandings(session, WORKER_ID)
        except Exception as exc:
            session.rollback()
            print("ARTIFACT_UNDERSTANDING_CYCLE=FAILED TYPE=" + type(exc).__name__, flush=True)
    if processed:
        print(processed)
    time.sleep(2 if processed else 5)
'''
    changed = ast.parse(overlay.transform("runner.py", source))
    loop = next(item for item in changed.body if isinstance(item, ast.While))
    actions = []

    @contextmanager
    def session():
        yield SimpleNamespace(rollback=lambda: actions.append("rollback"))

    def failure(*_):
        raise OSError("synthetic unknown effect")

    with pytest.raises(EndCycle):
        exec(compile(ast.Module(body=[loop], type_ignores=[]), "<synthetic>", "exec"), {
            "RUNNING": True, "WORKER_ID": "synthetic", "SessionLocal": session,
            "runtime_admission": runtime_admission, "process_artifact_understandings": failure,
            "time": SimpleNamespace(sleep=stopped), "print": lambda *_a, **_kw: None,
        })
    assert actions == ["rollback"]
    assert value.status()["uncertain"] == 1


def test_legacy_api_startup_overlay_skips_database_during_drain(tmp_path, monkeypatch):
    value = gate(tmp_path, monkeypatch, ["api-http"])
    value.request_drain()
    source = '''from attention_router.infrastructure.db import SessionLocal
app = FastAPI(title="Attention Router", version="0.1.0")
def startup() -> None:
    with SessionLocal() as session:
        seed_policies(session)
        session.commit()
'''
    run = function(overlay.transform(overlay.WEB + "app.py", source), "startup", {
        "runtime_admission": runtime_admission,
        "SessionLocal": lambda: pytest.fail("legacy API seeded while draining"),
    })
    run()
    assert value.status()["missing"] == []
    assert value.status()["active"] == 0


def test_configured_gate_owner_is_explicit_and_never_world_readable(tmp_path, monkeypatch):
    owner = os.geteuid()
    # On root CI exercise the actual production mixed-UID ownership; on a
    # non-root developer machine exercise the same explicit-owner contract.
    if owner == 0:
        owner = 10001
    value = MaintenanceGate.initialize(tmp_path / "gate", ["worker"], owner_uid=owner)
    monkeypatch.setenv(ENV, str(value.directory))
    monkeypatch.setenv(OWNER_ENV, str(owner))
    configured_gate().observe("worker")
    assert value.status()["missing"] == []
    assert value.directory.stat().st_uid == owner
    assert value.directory.stat().st_mode & 0o777 == 0o700
    for name in ("state.json", "control.lock", "execution.lock"):
        assert (value.directory / name).stat().st_uid == owner
        assert (value.directory / name).stat().st_mode & 0o777 == 0o600
    if owner != os.geteuid():
        with pytest.raises(GateError, match="DIRECTORY_INVALID"):
            MaintenanceGate(value.directory).status()


@pytest.mark.parametrize("value", ["", "-1", "root", "001", "2147483648"])
def test_malformed_gate_owner_never_disables_admission(tmp_path, monkeypatch, value):
    monkeypatch.setenv(ENV, str(tmp_path / "gate"))
    monkeypatch.setenv(OWNER_ENV, value)
    with pytest.raises(GateError, match="OWNER_INVALID"):
        configured_gate()
