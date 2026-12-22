"""Opt-in root/systemd synthetic tests; never invoke a provider."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/github-orchestrator"))
import native_containment as n  # noqa: E402
from native_harness import PIVOT_COMMAND  # noqa: E402


@unittest.skipUnless(os.environ.get("ANDY535_SYSTEMD_TESTS") == "1", "explicit systemd fixture host only")
class Containment(unittest.TestCase):
    def setUp(self):
        self.parent = tempfile.TemporaryDirectory(prefix="andy535-fixture-")
        self.root = Path(self.parent.name) / ("andy-doc-" + uuid.uuid4().hex)
        self.root.mkdir(mode=0o700)

    def tearDown(self):
        if (self.root / "unit-intent.json").exists():
            n.reconcile(self.root, wait=8)
        self.parent.cleanup()

    def ready(self, phase, seconds=14):
        bound = n.start(self.root, seconds, {"mode": "synthetic", "phase": phase})
        n.renew(self.root, bound)
        until = time.monotonic()+3
        while time.monotonic() < until:
            if (self.root / "fixture-ready.json").exists():
                pids = (n.CGROOT / n.cg_for(self.root).lstrip("/") / "cgroup.procs")
                if phase == "cleanup":
                    if (self.root / "fixture-cleanup.json").exists() and len(pids.read_text().split()) >= 2:
                        return bound
                elif len(pids.read_text().split()) >= 3:
                    return bound
            time.sleep(.05)
        self.fail("real descendant tree not observed")

    def kill_supervisor(self, bound):
        info = n.show(self.root)
        n.verify_bound(self.root, bound, info)
        pid = int(info["MainPID"])
        with_pidfd = os.pidfd_open(pid)
        try:
            self.assertEqual(Path(f"/proc/{pid}/cgroup").read_text().strip(), "0::"+n.cg_for(self.root))
            signal.pidfd_send_signal(with_pidfd, signal.SIGKILL)
        finally:
            os.close(with_pidfd)

    def await_absent(self, deadline):
        while time.monotonic() < deadline:
            if n.clean(self.root):
                n.reconcile(self.root)
                self.assertTrue(n.load(self.root / "unit-clean.json")["clean"])
                return
            time.sleep(.1)
        self.fail("unit/cgroup survived finite deadline")

    def test_bootstrap_sigkill(self):
        bound = n.start(self.root, 12, {"mode": "synthetic", "phase": "bootstrap"})
        self.kill_supervisor(bound)
        self.await_absent(bound["intent"]["deadline"]+2)
        self.assertFalse((self.root / "fixture-ready.json").exists())

    def test_turn_sigkill(self):
        bound = self.ready("turn")
        self.kill_supervisor(bound)
        self.await_absent(bound["intent"]["deadline"]+2)

    def test_cleanup_sigkill(self):
        bound = self.ready("cleanup")
        self.kill_supervisor(bound)
        self.await_absent(bound["intent"]["deadline"]+2)

    def test_external_deadline_without_renewal(self):
        bound = self.ready("timeout", 8)
        self.await_absent(bound["intent"]["deadline"]+2)

    def test_controller_sigkill_independent_deadline(self):
        pid = os.fork()
        if pid == 0:
            try:
                self.ready("timeout", 9)
                time.sleep(300)
            finally:
                os._exit(1)
        fd = os.pidfd_open(pid)
        try:
            until = time.monotonic()+5
            while not (self.root / "fixture-ready.json").exists():
                self.assertLess(time.monotonic(), until)
                time.sleep(.05)
            bound = n.load(self.root / "unit-bound.json")
            signal.pidfd_send_signal(fd, signal.SIGKILL)
            os.waitpid(pid, 0)
            self.await_absent(bound["intent"]["deadline"]+2)
        finally:
            os.close(fd)

    def test_revoke_reconcile_restart_and_reuse(self):
        bound = self.ready("turn")
        stale = {**bound, "invocation": "0"*32}
        n.atomic(self.root / "unit-bound.json", stale)
        try:
            with self.assertRaises(n.ContainmentError):
                n.reconcile(self.root)
            self.assertIsNotNone(n.show(self.root))
        finally:
            n.atomic(self.root / "unit-bound.json", bound)
        # Recovery uses only durable identity; no in-memory runner.
        n.reconcile(self.root)
        self.assertTrue(n.clean(self.root))
        with self.assertRaises(n.ContainmentError):
            n.start(self.root, 12, {"mode": "synthetic"})

    def test_real_tree_guard_failure_reconciled(self):
        from unittest.mock import patch
        from controller import Blocked
        start = n.start
        def synthetic_start(root, window, job):
            return start(root, window, {"mode": "synthetic", "phase": "turn"})
        observed = []
        def guard():
            if (self.root / "fixture-ready.json").exists():
                pids = n.CGROOT / n.cg_for(self.root).lstrip("/") / "cgroup.procs"
                observed.extend(pids.read_text().split())
                raise Blocked("synthetic_control_plane_unavailable")
        with patch.object(n, "start", side_effect=synthetic_start):
            with self.assertRaises(Blocked):
                n.run_unit(self.root, "/unused", {}, 12, guard)
        self.assertGreaterEqual(len(observed), 2)
        self.assertTrue(n.clean(self.root))
        self.assertTrue(n.load(self.root / "unit-clean.json")["clean"])
        self.assertFalse((self.root / "unit-result.json").exists())

    def test_sterile_path_pivot_no_auth(self):
        jail = self.root / "jail"
        jail.mkdir()
        setup = """mount -t tmpfs -o size=16m,nosuid,nodev tmpfs "$1"
mkdir "$1/usr" "$1/.oldroot" "$1/proc"
mount -t proc -o nosuid,nodev,noexec proc "$1/proc"
mount --bind /usr "$1/usr"
for p in bin sbin lib lib64; do
    if [ -L "/$p" ]; then ln -s "$(readlink "/$p")" "$1/$p"; fi
done
exec /bin/sh -ec "$2" pivot535 "$1" /usr/bin/python3 -c 'import os; assert not os.path.exists("/root"); print("sterile_pivot_PASS")'
"""
        result = subprocess.run(["/usr/bin/unshare", "--mount", "--propagation", "private",
                                 "/bin/sh", "-ec", setup, "setup", str(jail), PIVOT_COMMAND],
                                env={"PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=5,
                                capture_output=True, text=True, check=True)
        self.assertIn("sterile_pivot_PASS", result.stdout)

    def test_unknown_unbound_refuses_signal(self):
        with self.assertRaises(FileNotFoundError):
            n.reconcile(self.root)


if __name__ == "__main__":
    unittest.main()
