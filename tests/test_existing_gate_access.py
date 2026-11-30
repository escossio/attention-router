"""Sealed group propagation and denials; synthetic fixtures, no Docker writes."""

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from test_existing_runtime_release import config, live, release

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("gate_access_test", ROOT / "ops/context-canary/existing_gate_access.py")
access = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(access)
POLICY = {"gate_directory": "/synthetic/gate", "gate_uid": 10001,
          "gate_gid": 28428, "gate_allowed_uids": [0, 10001]}


def test_policy_roundtrip_does_not_add_ambient_uids():
    env = access.environment(POLICY)
    assert env[access.UIDS_ENV] == "0,10001"
    assert access.policy(access.from_environment(env)) == {
        "owner_uid": 10001, "group_gid": 28428, "allowed_uids": [0, 10001]}
    assert access.policy({"gate_uid": 123}) == {"owner_uid": 123}


@pytest.mark.parametrize("change", [
    {"gate_gid": None}, {"gate_allowed_uids": None}, {"gate_gid": 0},
    {"gate_allowed_uids": [10001, 0]}, {"gate_allowed_uids": [0, 0, 10001]},
    {"gate_allowed_uids": [0]}, {"gate_allowed_uids": [10001]},
])
def test_incomplete_or_unbound_group_policy_refuses(change):
    with pytest.raises(ValueError):
        access.policy({**POLICY, **change})


def test_operator_membership_preserves_existing_ids_and_groups(monkeypatch):
    current = [4, 19]
    calls = []
    monkeypatch.setattr(access.os, "geteuid", lambda: 0)
    monkeypatch.setattr(access.os, "getegid", lambda: 7)
    monkeypatch.setattr(access.os, "getgroups", lambda: list(current))
    def setgroups(values):
        current[:] = values
        calls.append(values)
    monkeypatch.setattr(access.os, "setgroups", setgroups)
    access.join_operator_group(POLICY)
    access.join_operator_group(POLICY)
    assert current == [4, 19, 28428] and calls == [[4, 19, 28428]]
    monkeypatch.setattr(access.os, "geteuid", lambda: 10001)
    with pytest.raises(ValueError, match="ROOT_OPERATOR_REQUIRED"):
        access.join_operator_group(POLICY)


@pytest.mark.skipif(os.geteuid() != 0, reason="Root operational CLI membership fixture")
def test_operational_child_inherits_only_process_local_extra_group():
    baseline = os.getgroups()
    script = """import json,os,runpy,subprocess,sys
module=runpy.run_path(sys.argv[1])
before=os.getgroups()
module['join_operator_group'](json.loads(sys.argv[2]))
child=json.loads(subprocess.check_output([sys.executable,'-c','import os,json; print(json.dumps(os.getgroups()))']))
assert set(child)==set(before)|{28428}
print(json.dumps({'child_inherited':True,'primary_unchanged':os.getegid()==int(sys.argv[3])}))
"""
    result = subprocess.run([sys.executable, "-B", "-c", script, str(ROOT / "ops/context-canary/existing_gate_access.py"),
                             json.dumps(POLICY), str(os.getegid())], capture_output=True, check=True)
    assert json.loads(result.stdout) == {"child_inherited": True, "primary_unchanged": True}
    assert os.getgroups() == baseline


@pytest.mark.parametrize("conflict", ["registry", "user", "process", "container", "container-primary", "none"])
def test_allocation_is_read_only_and_refuses_existing_membership(tmp_path, monkeypatch, conflict):
    monkeypatch.setattr(access.grp, "getgrall", lambda: [SimpleNamespace(gr_gid=28428)] if conflict == "registry" else [])
    monkeypatch.setattr(access.pwd, "getpwall", lambda: [SimpleNamespace(pw_gid=28428)] if conflict == "user" else [])
    proc = tmp_path / "proc"
    (proc / "123").mkdir(parents=True)
    (proc / "123/status").write_text("Gid:\t0 0 0 0\nGroups:\t" + ("28428" if conflict == "process" else "0") + "\n")
    cid = "a" * 64
    row = {"Id": cid, "HostConfig": {"GroupAdd": ["28428"] if conflict == "container" else []},
           "Config": {"User": "0:28428" if conflict == "container-primary" else "0"}}
    calls = []
    def command(args):
        calls.append(args)
        if args[1] == "ps":
            return cid.encode()
        assert args == ["docker", "inspect", cid]
        return json.dumps([row]).encode()
    if conflict == "none":
        assert access.validate_allocation(28428, command, proc=proc)["status"] == "UNALLOCATED"
    else:
        with pytest.raises(ValueError, match="GID_"):
            access.validate_allocation(28428, command, proc=proc)
    assert all(args[1] in ("ps", "inspect") for args in calls)


def test_shared_gate_target_never_relaxes_other_private_mounts(tmp_path):
    gate = tmp_path / "gate"
    gate.mkdir()
    gate.chmod(0o2770)
    policy = {**POLICY, "gate_uid": os.geteuid(), "gate_gid": os.getegid() or 28428,
              "gate_allowed_uids": sorted({0, os.geteuid()})}
    if os.geteuid() == 0:
        os.chown(gate, os.geteuid(), policy["gate_gid"])
    elif os.getegid() == 0:
        pytest.skip("Fixture needs an existing nonzero group or root")
    env = access.environment(policy, directory="/run/andy-maintenance")
    changes = {"environment": env, "volumes": [{"source": str(gate), "target": "/run/andy-maintenance", "read_only": False}]}
    result = release.overlay(config(), changes, "sha256:" + "2" * 64)
    assert result["services"]["api"]["group_add"] == [str(policy["gate_gid"])]
    with pytest.raises(ValueError, match="PRIVATE_MODE"):
        release.private(gate, directory=True)
    for target in ("/run/context-epoch", "/run/secrets/context_reader_dsn"):
        denied = deepcopy(changes)
        denied["volumes"].append({"source": str(gate), "target": target, "read_only": True})
        with pytest.raises(ValueError, match="PRIVATE_MODE"):
            release.overlay(config(), denied, "sha256:" + "2" * 64)


@pytest.mark.parametrize("field,value", [("GroupAdd", ["28428", "28429"]), ("GroupAdd", []), ("CapAdd", ["CHOWN"]), ("CapDrop", ["ALL"])])
def test_service_verification_refuses_extra_group_or_capability_changes(field, value):
    model = config()
    model["services"]["api"]["group_add"] = ["28428"]
    observed = live(model)
    observed["HostConfig"]["GroupAdd"] = ["28428"]
    release.verify_service(observed, model, "api")
    observed["HostConfig"][field] = value
    with pytest.raises(ValueError, match="LIVE_"):
        release.verify_service(observed, model, "api")


def test_service_verification_pins_original_uid():
    model = config()
    model["services"]["api"]["user"] = "10001:10001"
    observed = live(model)
    observed["Config"]["User"] = "0"
    with pytest.raises(ValueError, match="LIVE_USER_CHANGED"):
        release.verify_service(observed, model, "api")


def test_runtime_overlay_cannot_change_installed_group_policy():
    before = config()
    service = before["services"]["api"]
    service["environment"].update(access.environment(POLICY, directory="/run/andy-maintenance"))
    service["group_add"] = ["28428"]
    service["volumes"] = [{"target": "/run/andy-maintenance"}]
    for key, value in ((access.GID_ENV, "28429"), (access.UIDS_ENV, "0,10001,10002"), (access.OWNER_ENV, "0")):
        with pytest.raises(ValueError, match="GATE_POLICY_CHANGED"):
            release.overlay(before, {"environment": {key: value}, "volumes": []}, "sha256:" + "2" * 64)


def test_writer_preparation_seals_only_the_dedicated_extra_group(tmp_path, monkeypatch):
    from test_existing_writer_release import release as writers
    names = sorted(writers.writers.COMPONENTS)
    original = tmp_path / "compose.json"
    original.write_text("{}")
    events = []
    instances, models = {}, {}
    for index, name in enumerate(names):
        user = "10001:10001" if name == "maestro" else "0"
        service = {"command": ["python", "original.py"], "user": user, "environment": {},
                   "group_add": ["12"], "networks": {"existing": {}}}
        if name in ("maestro", "vector", "neutral-ingress"):
            service["cap_drop"] = ["ALL"]
        models[name] = {"services": {name: service}, "networks": {"existing": {"name": "existing_network"}}}
        instances[name] = {"Id": f"{index + 1:064x}", "Name": "/" + name, "Image": "sha256:" + "b" * 64,
            "Config": {"User": user, "Cmd": service["command"], "Env": [], "Labels": {
                "com.docker.compose.project": name, "com.docker.compose.service": name,
                "com.docker.compose.project.config_files": str(original),
                "com.docker.compose.project.working_dir": str(tmp_path)}},
            "State": {"Running": True, "Paused": False}, "Mounts": [],
            "HostConfig": {"GroupAdd": ["12"], "CapDrop": service.get("cap_drop"), "NetworkMode": "existing_network"},
            "NetworkSettings": {"Networks": {"existing_network": {}}}}
    def inspect(name):
        events.append("inspect:" + name)
        if name == "db":
            return {"Id": "d" * 64}
        return deepcopy(instances[name])
    def command(args):
        if args[0] == "git":
            return ("a" * 40).encode()
        if args[:2] == ["docker", "exec"]:
            return b"# original synthetic source\n"
        if args[:2] == ["docker", "compose"]:
            return json.dumps(models[args[args.index("--project-name") + 1]]).encode()
        pytest.fail("unexpected command")
    def overlay(**kwargs):
        output = kwargs["output"]
        output.mkdir(mode=0o700)
        name = next(iter(kwargs["expected_hashes"]))
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"# synthetic maintenance overlay\n")
        return {"files": {name: {"before": kwargs["expected_hashes"][name], "after": writers.runtime.digest(target)}}}
    def available(gid, command):
        assert gid == 28428 and not events
        events.append("allocation")
    monkeypatch.setattr(writers.gate_access, "validate_allocation", available)
    monkeypatch.setattr(writers.runtime, "inspect_container", inspect)
    monkeypatch.setattr(writers, "command", command)
    monkeypatch.setattr(writers, "_maestro_config", lambda *a: models["maestro"])
    monkeypatch.setattr(writers.writers, "build_overlay", overlay)
    out = tmp_path / "package"
    result = writers.prepare(root=ROOT, inventory={name: name for name in names},
        gate_directory=tmp_path / "new-gate", output=out, database_container="db", gate_gid=28428)
    assert result["status"] == "PREPARED" and events[0] == "allocation"
    assert not (tmp_path / "new-gate").exists()
    package = writers.read(out / "package.json")
    assert package["gate_allowed_uids"] == [0, 10001] and package["gate_gid"] == 28428
    for name in names:
        before = writers.read(out / name / "before.json")["services"][name]
        after = writers.read(out / name / "after.json")["services"][name]
        assert before["group_add"] == ["12"] and after["group_add"] == ["12", "28428"]
        assert before["user"] == after["user"]
        assert before.get("cap_drop") == after.get("cap_drop")
        assert after["environment"][access.GID_ENV] == "28428"
        assert after["environment"][access.UIDS_ENV] == "0,10001"


def test_operator_group_failure_refuses_before_any_writer_freeze(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from test_existing_writer_release import release as writers
    calls = []
    failures = []
    package = {**POLICY, "sha": "a" * 40, "source_digest": "b" * 64}
    state = {"state": "PREPARED", "attempts": [], "package_sha256": "d" * 64}
    recorder = SimpleNamespace(enter=lambda *a: None, record=failures.append)
    monkeypatch.setattr(writers.failure_receipt.Recorder, "from_context", lambda *a, **k: recorder)
    monkeypatch.setattr(writers.runtime, "locked", lambda _: nullcontext())
    monkeypatch.setattr(writers, "check", lambda _: (package, state))
    monkeypatch.setattr(writers, "approval_ref", lambda *a: "c" * 64)
    monkeypatch.setattr(writers, "source_digest", lambda _: "b" * 64)
    monkeypatch.setattr(writers.runpy, "run_path", lambda _: {"verify": lambda *a, **k: {"sha": "a" * 40}})
    monkeypatch.setattr(writers.gate_access, "validate_allocation", lambda *a: calls.append("allocation"))
    def denied(_):
        calls.append("join")
        raise PermissionError("synthetic SETGID denied")
    monkeypatch.setattr(writers.gate_access, "join_operator_group", denied)
    monkeypatch.setattr(writers, "freeze_and_prove", lambda *a, **k: pytest.fail("must not freeze"))
    with pytest.raises(PermissionError):
        writers.execute("maintenance_apply", directory=tmp_path, root=ROOT, comment_id=123)
    assert calls == ["allocation", "join"]
    assert state == {"state": "PREPARED", "attempts": [], "package_sha256": "d" * 64}
    assert len(failures) == 1 and isinstance(failures[0], PermissionError)
