"""Offline contract checks for the exact forced-command worker artifact."""
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

PANEL = Path(__file__).resolve().parents[1] / "ops/provisioning/andy-ops-panel"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(PANEL))
try:
    panel = load("wrapper_panel_test", PANEL / "server.py")
    wrapper = load("restricted_snapshot_test", PANEL / "worker/restricted_snapshot.py")
finally:
    sys.path.remove(str(PANEL))


class RestrictedSnapshotTest(unittest.TestCase):
    def test_exact_request_and_metrics_prefix(self):
        req = panel.REMOTE_SNAPSHOT
        self.assertEqual(hashlib.sha256(req.encode()).hexdigest(), wrapper.EXPECTED)
        metrics, marker, _ = req.partition("ps -eo ")
        self.assertTrue(marker)
        self.assertEqual(wrapper.METRICS, metrics)

    def test_wrong_request_or_tty_never_executes(self):
        for req, tty in (("", ""), ("id", ""), (panel.REMOTE_SNAPSHOT + "; id", ""),
                         (panel.REMOTE_SNAPSHOT, "/dev/pts/1")):
            with self.subTest(req=req[:12], tty=tty):
                with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": req, "SSH_TTY": tty}, clear=True):
                    with patch.object(wrapper.subprocess, "run") as run:
                        self.assertEqual(wrapper.main(), 126)
                        run.assert_not_called()

    def test_task_allowlist_drops_original_arguments(self):
        sha = "a" * 40
        good = {
            f"12 7 /bin/bash /opt/andy-ci-run attention-router {sha} transport secret=PRIVATE":
                f"12 7 andy-ci-run attention-router {sha} transport",
            f"12 8 /opt/andy-ci-run {sha} python --token PRIVATE":
                f"12 8 andy-ci-run attention-router {sha} python",
            "13 1 /venv/bin/python3 -m pytest --token PRIVATE": "13 1 python -m pytest",
            "14 1 /usr/bin/node --test --token=PRIVATE": "14 1 node --test",
        }
        for line, expected in good.items():
            self.assertEqual(wrapper.project(line), expected)
        for line in (
            "14 1 curl https://PRIVATE", f"14 1 andy-ci-run {sha} PRIVATE",
            f"14 1 bash -c 'andy-ci-run {sha} python'",
            "x 1 pytest", "14 x pytest", "14 1", f"14 1 andy-ci-run bogus {sha} python",
            "14 1 andy-ci-run abcdef fast",
        ):
            self.assertIsNone(wrapper.project(line), line)

    def test_exact_command_executes_only_fixed_metrics_and_worker_ps(self):
        sha = "a" * 40
        stdout = "\n".join([f"12 7 /opt/andy-ci-run {sha} fast SECRET"] * 25)
        results = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0, stdout)]
        with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": panel.REMOTE_SNAPSHOT,
                                     "PATH": "/untrusted", "BASH_ENV": "/untrusted"}, clear=True):
            with patch.object(wrapper.subprocess, "run", side_effect=results) as run:
                with patch("builtins.print") as output:
                    self.assertEqual(wrapper.main(), 0)
        self.assertEqual(run.call_count, 2)
        args, kwargs = run.call_args_list[0]
        self.assertEqual(args[0], ["/bin/bash", "--noprofile", "--norc", "-c", wrapper.METRICS])
        self.assertEqual(kwargs, {"env": wrapper.ENV, "check": True, "timeout": 3})
        args, kwargs = run.call_args_list[1]
        self.assertEqual(args[0], ["/usr/bin/ps", "-u", "andy-ci", "-o", "pid=,etimes=,args="])
        self.assertEqual(kwargs["env"], wrapper.ENV)
        self.assertEqual(kwargs["timeout"], 2)
        self.assertEqual(output.call_count, 20)
        for call in output.call_args_list:
            self.assertEqual(call.args, (f"12 7 andy-ci-run attention-router {sha} fast",))

    def test_unexpected_ps_failure_is_not_reported_as_success(self):
        with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": panel.REMOTE_SNAPSHOT}, clear=True):
            with patch.object(wrapper.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 2, "")
            ]):
                with patch("builtins.print") as output:
                    self.assertEqual(wrapper.main(), 1)
                    output.assert_not_called()


if __name__ == "__main__":
    unittest.main()
