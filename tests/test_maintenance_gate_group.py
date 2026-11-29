"""Synthetic shared-group gate contracts; no runtime identities or paths."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading

import pytest

from attention_router.infrastructure import maintenance_gate as module
from attention_router.infrastructure.maintenance_gate import GateError, MaintenanceGate


def shared_gate(tmp_path, participants=("worker", "api-http")):
    return MaintenanceGate.initialize(
        tmp_path / "gate", list(participants), owner_uid=os.geteuid(),
        group_gid=os.getegid(), allowed_uids=[os.geteuid()],
    )


def reopen(gate):
    return MaintenanceGate(gate.directory, owner_uid=gate.owner_uid,
                           group_gid=gate.group_gid, allowed_uids=gate.allowed_uids)


def binding(gate, window, hold):
    return {"gate_id": gate.status()["gate_id"], "window": window, "hold": hold,
            "participants": gate.status()["participants"]}


def test_shared_group_complete_gate_cycle(tmp_path):
    gate = shared_gate(tmp_path)
    locks = {name: (gate.directory / name).stat().st_ino
             for name in ("control.lock", "execution.lock")}
    gate.observe("worker")
    with gate.admission("api-http") as admitted:
        assert admitted
        assert gate.status()["active"] == 1
        window = gate.request_drain()["window"]
        with reopen(gate).admission("worker") as denied:
            assert not denied
        with pytest.raises(GateError, match="GATE_NOT_DRAINED"):
            gate.claim_maintenance(window)
    assert gate.wait_drained(window, 0)["active"] == 0
    hold = gate.claim_maintenance(window)
    receipt = binding(gate, window, hold)
    with gate.verify_maintenance_hold(receipt) as check:
        check()
        assert reopen(gate).status()["maintenance_held"]
        with pytest.raises(GateError, match="GATE_EXECUTION_BUSY"):
            reopen(gate).release_maintenance(window, hold)
    with gate.execute_maintenance(receipt, operation="schema_apply",
                                  approval_ref="a" * 64, comment_id=17) as check:
        check()
    assert gate.status()["execution_state"] == "COMPLETED"
    with pytest.raises(GateError, match="GATE_RECONCILIATION_REQUIRED"):
        gate.release_maintenance(window, hold)
    gate.release_maintenance(window, hold, reconciled=True)
    gate.resume(window)
    with reopen(gate).admission("worker") as admitted:
        assert admitted
    assert gate.status()["active"] == 0
    assert stat.S_IMODE(gate.directory.stat().st_mode) == 0o2770
    for name in ("state.json", *locks):
        info = (gate.directory / name).stat()
        assert stat.S_IMODE(info.st_mode) == 0o660
        assert info.st_gid == os.getegid()
        assert info.st_uid == os.geteuid()
    assert {name: (gate.directory / name).stat().st_ino for name in locks} == locks


def test_shared_writes_use_sgid_and_creator_not_foreign_chown(tmp_path, monkeypatch):
    gate = shared_gate(tmp_path)
    old = (gate.directory / "state.json").open("rb")
    old_ino = os.fstat(old.fileno()).st_ino
    monkeypatch.setattr(module.os, "fchown", lambda *_: pytest.fail("writer attempted chown"))
    try:
        gate.observe("worker")
        assert (gate.directory / "state.json").stat().st_ino != old_ino
        assert json.load(old)["seen"] == []
        assert gate.status()["missing"] == ["api-http"]
        assert not list(gate.directory.glob(".state-*"))
    finally:
        old.close()


def test_shared_atomic_failure_preserves_previous_ledger(tmp_path, monkeypatch):
    gate = shared_gate(tmp_path)
    prior = (gate.directory / "state.json").read_bytes()

    def fail_replace(*_):
        raise OSError("synthetic pre-replace failure")

    monkeypatch.setattr(module.os, "replace", fail_replace)
    with pytest.raises(GateError, match="GATE_STORAGE_UNAVAILABLE"):
        gate.observe("worker")
    assert (gate.directory / "state.json").read_bytes() == prior
    assert not list(gate.directory.glob(".state-*"))


def test_shared_failed_temporary_file_validation_closes_descriptor(tmp_path, monkeypatch):
    gate = shared_gate(tmp_path)
    descriptors = []

    def fail_mode(fd, _mode):
        descriptors.append(fd)
        raise OSError("synthetic temporary permissions refusal")

    monkeypatch.setattr(module.os, "fchmod", fail_mode)
    with pytest.raises(GateError, match="GATE_STORAGE_UNAVAILABLE"):
        gate.observe("worker")
    assert len(descriptors) == 1
    with pytest.raises(OSError):
        os.fstat(descriptors[0])
    assert not list(gate.directory.glob(".state-*"))
    assert gate.status()["missing"] == ["api-http", "worker"]


def test_shared_concurrent_participants_are_not_lost(tmp_path):
    participants = [f"writer-{n}" for n in range(7)]
    gate = shared_gate(tmp_path, participants)
    barrier = threading.Barrier(8)
    release = threading.Event()

    def work(name):
        other = reopen(gate)
        with other.admission(name) as admitted:
            assert admitted
            barrier.wait(timeout=5)
            assert release.wait(5)

    with ThreadPoolExecutor(max_workers=7) as pool:
        jobs = [pool.submit(work, name) for name in participants]
        try:
            barrier.wait(timeout=5)
            assert gate.status()["active"] == 7
            assert gate.status()["missing"] == []
            window = gate.request_drain()["window"]
            with pytest.raises(GateError, match="GATE_NOT_DRAINED"):
                gate.claim_maintenance(window)
        finally:
            release.set()
        for job in jobs:
            job.result(timeout=5)
    assert gate.wait_drained(window, 0)["active"] == 0


def test_shared_restart_and_thread_error_preserve_uncertainty(tmp_path):
    gate = shared_gate(tmp_path, ("worker",))

    def fail():
        with reopen(gate).admission("worker") as admitted:
            assert admitted
            raise RuntimeError("synthetic incomplete work")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(RuntimeError, match="synthetic incomplete work"):
            pool.submit(fail).result(timeout=5)
    restarted = reopen(gate)
    window = restarted.request_drain()["window"]
    assert restarted.status()["uncertain"] == 1
    with pytest.raises(GateError, match="GATE_NOT_DRAINED"):
        restarted.claim_maintenance(window)
    with pytest.raises(GateError, match="GATE_RESUME_BLOCKED"):
        restarted.resume(window)
    with pytest.raises(FileExistsError):
        MaintenanceGate.initialize(gate.directory, ["worker"], owner_uid=gate.owner_uid,
                                   group_gid=gate.group_gid, allowed_uids=gate.allowed_uids)


def test_shared_mode_requires_explicit_uid_and_group_membership(tmp_path, monkeypatch):
    uid, gid = os.geteuid(), os.getegid()
    monkeypatch.setattr(module.os, "getegid", lambda: gid + 1)
    monkeypatch.setattr(module.os, "getgroups", lambda: [])
    with pytest.raises(GateError, match="GATE_CALLER_GROUP_REQUIRED"):
        MaintenanceGate(tmp_path / "gate", owner_uid=uid, group_gid=gid, allowed_uids=[uid])
    monkeypatch.setattr(module.os, "getgroups", lambda: [gid])
    monkeypatch.setattr(module.os, "geteuid", lambda: uid + 1)
    with pytest.raises(GateError, match="GATE_CALLER_UID_INVALID"):
        MaintenanceGate(tmp_path / "gate", owner_uid=uid, group_gid=gid, allowed_uids=[uid])


@pytest.mark.parametrize("params", [
    {"group_gid": 1}, {"allowed_uids": [0]}, {"group_gid": -1, "allowed_uids": [0]},
    {"group_gid": True, "allowed_uids": [0]}, {"group_gid": 2 ** 31, "allowed_uids": [0]},
    {"group_gid": 1, "allowed_uids": []}, {"group_gid": 1, "allowed_uids": [0, 0]},
    {"group_gid": 1, "allowed_uids": [1, 0]}, {"group_gid": 1, "allowed_uids": [True]},
    {"group_gid": 1, "allowed_uids": [0, 2 ** 31]},
])
def test_shared_partial_or_invalid_configuration_is_refused(tmp_path, params):
    with pytest.raises(GateError):
        MaintenanceGate(tmp_path / "gate", owner_uid=0, **params)


@pytest.mark.parametrize("group,uids", [
    (None, "0"), ("0", None), ("", "0"), ("00", "0"), ("+1", "0"),
    ("1", ""), ("1", "0,0"), ("1", "1,0"), ("1", "0, 1"), ("1", "00"),
])
def test_shared_environment_is_explicit_canonical_and_closed(tmp_path, monkeypatch, group, uids):
    monkeypatch.setenv(module.ENV, str(tmp_path / "gate"))
    monkeypatch.setenv(module.OWNER_ENV, "0")
    for key, value in ((module.GROUP_ENV, group), (module.ALLOWED_UIDS_ENV, uids)):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    with pytest.raises(GateError):
        module.configured_gate()


def test_shared_environment_and_orphan_configuration(tmp_path, monkeypatch):
    gate = shared_gate(tmp_path)
    monkeypatch.setenv(module.ENV, str(gate.directory))
    monkeypatch.setenv(module.OWNER_ENV, str(gate.owner_uid))
    monkeypatch.setenv(module.GROUP_ENV, str(gate.group_gid))
    monkeypatch.setenv(module.ALLOWED_UIDS_ENV, str(os.geteuid()))
    module.observe_runtime("worker")
    assert module.configured_gate().status()["missing"] == ["api-http"]
    monkeypatch.delenv(module.ENV)
    with pytest.raises(GateError, match="GATE_GROUP_CONFIGURATION_INVALID"):
        with module.runtime_admission("worker"):
            pytest.fail("partial configuration admitted work")


@pytest.mark.parametrize("target,change", [
    (".", "mode"), ("state.json", "mode"), ("control.lock", "mode"),
    ("execution.lock", "mode"), ("state.json", "symlink"),
    ("control.lock", "symlink"), ("execution.lock", "symlink"),
    ("control.lock", "inode"), ("execution.lock", "inode"),
    ("state.json", "hardlink"), ("control.lock", "hardlink"),
    ("state.json", "fifo"), ("control.lock", "fifo"), ("execution.lock", "fifo"),
])
def test_shared_storage_tampering_refuses_access(tmp_path, target, change):
    gate = shared_gate(tmp_path, ("worker",))
    gate.observe("worker")
    window = gate.request_drain()["window"]
    hold = gate.claim_maintenance(window)
    path = gate.directory / target
    if change == "mode":
        path.chmod(0o777 if target == "." else 0o666)
    elif change == "hardlink":
        os.link(path, gate.directory / "alias")
    elif change == "fifo":
        path.unlink()
        os.mkfifo(path, 0o660)
    else:
        previous = gate.directory / (target + ".old")
        path.rename(previous)
        if change == "symlink":
            path.symlink_to(previous)
        else:
            path.touch(mode=0o660)
            path.chmod(0o660)
    with pytest.raises(GateError):
        if target == "execution.lock":
            gate.release_maintenance(window, hold)
        else:
            gate.status()


@pytest.mark.skipif(os.geteuid() != 0, reason="ownership mutation requires privileged synthetic fixture")
@pytest.mark.parametrize("target,attribute", [
    (".", "gid"), (".", "uid"), ("control.lock", "gid"), ("control.lock", "uid"),
    ("execution.lock", "gid"), ("execution.lock", "uid"),
    ("state.json", "gid"), ("state.json", "uid"),
])
def test_shared_ownership_tampering_refuses_access(tmp_path, target, attribute):
    gate = shared_gate(tmp_path, ("worker",))
    gate.observe("worker")
    window = gate.request_drain()["window"]
    hold = gate.claim_maintenance(window)
    path = gate.directory / target
    info = path.stat()
    os.chown(path, info.st_uid + 1 if attribute == "uid" else -1,
             info.st_gid + 1 if attribute == "gid" else -1)
    with pytest.raises(GateError):
        if target == "execution.lock":
            gate.release_maintenance(window, hold)
        else:
            gate.status()


@pytest.mark.skipif(os.geteuid() != 0, reason="different-UID child requires privileged synthetic fixture")
def test_shared_state_owner_alternates_between_real_uids_without_chown():
    # Root's primary group is used only by this disposable unit fixture. The
    # operational package separately proves a dedicated, exclusive unused GID.
    uid, gid = 23117, os.getegid()
    with tempfile.TemporaryDirectory(prefix="andy-gate-unit-") as directory:
        root = Path(directory)
        root.chmod(0o755)
        gate = MaintenanceGate.initialize(root / "gate", ["worker", "api-http"],
            owner_uid=uid, group_gid=gid, allowed_uids=[0, uid])
        control = (gate.directory / "control.lock").stat().st_ino
        code = """
import runpy, sys
module = runpy.run_path(sys.argv[1])
gate = module['MaintenanceGate'](sys.argv[2], owner_uid=int(sys.argv[3]),
    group_gid=int(sys.argv[4]), allowed_uids=[0, int(sys.argv[3])])
gate.observe('worker')
with gate.admission('worker') as admitted:
    assert admitted
"""
        child = subprocess.run([sys.executable, "-B", "-c", code, module.__file__,
            str(gate.directory), str(uid), str(gid)], user=uid, group=uid,
            extra_groups=[gid], capture_output=True, timeout=5, check=False)
        assert child.returncode == 0, child.stderr.decode()
        assert (gate.directory / "state.json").stat().st_uid == uid
        gate.observe("api-http")
        assert (gate.directory / "state.json").stat().st_uid == 0
        assert (gate.directory / "control.lock").stat().st_uid == uid
        assert (gate.directory / "control.lock").stat().st_ino == control
        assert gate.status()["missing"] == [] and gate.status()["active"] == 0
