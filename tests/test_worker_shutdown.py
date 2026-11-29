import os
import signal
import threading
import ast
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

from attention_router.infrastructure.worker_shutdown import WorkerShutdown


def test_term_closes_admission_and_wakes_wait_without_interrupting_cycle():
    actions = []
    with WorkerShutdown() as shutdown:
        with shutdown.admission("worker") as admitted:
            assert admitted
            actions.append("claim")
            os.kill(os.getpid(), signal.SIGTERM)
            actions.append("commit")
        assert shutdown.wait(60)
        with shutdown.admission("worker") as admitted:
            assert not admitted
    assert actions == ["claim", "commit"]


def test_auxiliary_thread_is_joined_and_no_thread_starts_after_stop():
    stopped = threading.Event()
    with WorkerShutdown() as shutdown:
        thread = shutdown.start_thread(lambda: (shutdown.wait(60), stopped.set()), "synthetic")
        assert not thread.daemon
        shutdown.request_stop()
        assert shutdown.start_thread(lambda: pytest.fail("new admission"), "late") is None
    assert stopped.is_set() and not thread.is_alive()


def test_incomplete_auxiliary_shutdown_is_explicit_failure():
    release = threading.Event()
    shutdown = WorkerShutdown(join_timeout=0.01)
    try:
        with pytest.raises(RuntimeError, match="WORKER_SHUTDOWN_INCOMPLETE"):
            with shutdown:
                thread = shutdown.start_thread(release.wait, "stuck")
                shutdown.request_stop()
        assert thread.is_alive() and not thread.daemon
    finally:
        release.set()
        thread.join(1)


def test_signal_handlers_restored_after_draining():
    previous = signal.getsignal(signal.SIGTERM)
    with WorkerShutdown() as shutdown:
        os.kill(os.getpid(), signal.SIGINT)
        assert shutdown.stopping
    assert signal.getsignal(signal.SIGTERM) == previous


def test_term_interrupting_the_wait_lock_cannot_deadlock(monkeypatch):
    def interrupted_wait(_condition, timeout=None):
        # Condition.wait is entered with its lock held. A real signal can
        # arrive here, before the wait releases that lock.
        os.kill(os.getpid(), signal.SIGTERM)
        return True
    def deadline(*_):
        raise AssertionError("SIGNAL_HANDLER_DEADLOCK")
    previous = signal.signal(signal.SIGALRM, deadline)
    try:
        with WorkerShutdown() as shutdown:
            monkeypatch.setattr(threading.Condition, "wait", interrupted_wait)
            signal.setitimer(signal.ITIMER_REAL, 0.2)
            assert shutdown.wait(60)
            signal.setitimer(signal.ITIMER_REAL, 0)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def extracted(source, name, namespace):
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<synthetic>", "exec"), namespace)
    return namespace[name]


def test_current_worker_stops_from_closed_gate_without_new_cycle(tmp_path, monkeypatch):
    from attention_router.infrastructure.maintenance_gate import MaintenanceGate, observe_runtime
    gate = MaintenanceGate.initialize(tmp_path / "gate", ["worker"])
    monkeypatch.setenv("ANDY_MAINTENANCE_GATE_DIR", str(gate.directory))
    gate.request_drain()
    monkeypatch.setitem(sys.modules, "attention_router.application.voice_backfill",
                        SimpleNamespace(start_voice_backfill=lambda shutdown: None))
    source = (Path(__file__).resolve().parents[1] / "attention_router/infrastructure/worker.py").read_text()
    with WorkerShutdown() as shutdown:
        waits = []
        def wait(_):
            waits.append(1)
            assert len(waits) == 1, "worker admitted a second loop after stop"
            os.kill(os.getpid(), signal.SIGTERM)
        shutdown.wait = wait
        run = extracted(source, "_run_forever", {
            "socket": SimpleNamespace(gethostname=lambda: "synthetic"), "new_id": lambda: "synthetic",
            "observe_runtime": observe_runtime, "logger": SimpleNamespace(info=lambda *_: None),
            "settings": SimpleNamespace(worker_poll_interval_seconds=1),
            "probe_transport_ready": lambda: pytest.fail("probe after closed admission"),
        })
        run(shutdown)
    assert waits == [1] and gate.status()["active"] == 0


def test_real_backfill_drains_admitted_session_before_join(monkeypatch):
    from contextlib import contextmanager
    source = (Path(__file__).resolve().parents[1] / "attention_router/application/voice_backfill.py").read_text()
    entered, release = threading.Event(), threading.Event()
    actions = []
    @contextmanager
    def session():
        actions.append("open")
        yield None
        actions.append("close")
    def cycle(_):
        actions.append("cycle")
        entered.set()
        assert release.wait(2)
        actions.append("commit")
    monkeypatch.setenv("WHATSAPP_VOICE_BACKFILL_ENABLED", "true")
    monkeypatch.setitem(sys.modules, "attention_router.infrastructure.db", SimpleNamespace(SessionLocal=session))
    start = extracted(source, "start_voice_backfill", {"os": os, "cycle": cycle,
                      "history_interval_seconds": lambda: 60,
                      "LOG": SimpleNamespace(warning=lambda *_: pytest.fail("cycle failed"))})
    try:
        with WorkerShutdown() as shutdown:
            thread = start(shutdown)
            assert entered.wait(2)
            os.kill(os.getpid(), signal.SIGTERM)
            release.set()
        assert not thread.is_alive()
        assert actions == ["open", "cycle", "commit", "close"]
    finally:
        release.set()
