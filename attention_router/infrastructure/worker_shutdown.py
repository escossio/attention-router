"""Cooperative worker lifetime; admitted work drains, new cycles stay closed."""

from contextlib import contextmanager
import signal
import threading
import time

from attention_router.infrastructure.maintenance_gate import runtime_admission


class WorkerShutdown:
    def __init__(self, *, join_timeout=20):
        # A signal may interrupt the main thread while it owns the wait lock.
        # Event uses a non-reentrant lock and set() would deadlock there.
        self._condition = threading.Condition(threading.RLock())
        self._stopping = False
        self._threads = []
        self._handlers = {}
        self._join_timeout = join_timeout

    @property
    def stopping(self):
        with self._condition:
            return self._stopping

    def request_stop(self, *_args):
        # Never raise inside a transaction or a maintenance reservation.
        with self._condition:
            self._stopping = True
            self._condition.notify_all()

    def wait(self, seconds):
        with self._condition:
            return self._condition.wait_for(lambda: self._stopping, timeout=seconds)

    @contextmanager
    def admission(self, participant):
        if self.stopping:
            yield False
            return
        with runtime_admission(participant) as admitted:
            yield admitted and not self.stopping

    def start_thread(self, target, name):
        if self.stopping:
            return None
        thread = threading.Thread(target=target, name=name, daemon=False)
        self._threads.append(thread)
        thread.start()
        return thread

    def __enter__(self):
        for signum in (signal.SIGTERM, signal.SIGINT):
            self._handlers[signum] = signal.signal(signum, self.request_stop)
        return self

    def __exit__(self, *_exc):
        self.request_stop()
        deadline = time.monotonic() + self._join_timeout
        try:
            for thread in self._threads:
                thread.join(max(0, deadline - time.monotonic()))
            if any(thread.is_alive() for thread in self._threads):
                # Non-daemon threads remain alive: never report a clean exit or
                # abandon their admitted work when the drain deadline expires.
                raise RuntimeError("WORKER_SHUTDOWN_INCOMPLETE")
        finally:
            for signum, handler in self._handlers.items():
                signal.signal(signum, handler)
