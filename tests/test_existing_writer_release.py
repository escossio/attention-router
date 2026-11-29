"""Bootstrap pre-freeze races and private package lifecycle; no Docker writes."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "existing_writer_release", ROOT / "ops/context-canary/existing_writer_release.py",
)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


def instance(name):
    return {"Id": name, "Name": "/" + name, "Image": "sha256:" + "b" * 64,
            "State": {"Running": True, "Paused": False, "StartedAt": "synthetic"},
            "RestartCount": 0, "Mounts": [],
            "Config": {"Labels": {"com.docker.compose.project": "synthetic",
                                   "com.docker.compose.service": name}},
            "HostConfig": {"NetworkMode": "existing"},
            "NetworkSettings": {"Networks": {"existing": {}}}}


def fake_pool(monkeypatch):
    live = {name: instance(name) for name in ("one", "two")}
    commands = []

    def command(args):
        commands.append(args)
        if args[:2] == ["docker", "pause"]:
            live[args[-1]]["State"]["Paused"] = True
        elif args[:2] == ["docker", "unpause"]:
            live[args[-1]]["State"]["Paused"] = False
        elif args[:2] == ["docker", "inspect"]:
            return json.dumps([live[args[-1]]]).encode()
        return b""

    monkeypatch.setattr(release, "command", command)
    monkeypatch.setattr(release.runtime, "inspect_container", lambda name: deepcopy(live[name]))
    package = {"components": [{"component": name, "identity": release.runtime.identity(value),
                                "baseline_image": value["Image"]} for name, value in live.items()],
               "current_instance_ids": {name: name for name in live}, "package_sha256": "a" * 64}
    return live, commands, package


def test_custody_probe_runs_only_after_all_instances_frozen(monkeypatch):
    live, commands, package = fake_pool(monkeypatch)

    def probe(spec, snapshots):
        assert all(v["State"]["Paused"] for v in live.values())
        assert all(v["State"]["Paused"] for v in snapshots)
        return {"safe": True, "container_ids": ["one", "two"], "package_sha256": spec["package_sha256"]}

    inspections, proof = release.freeze_and_prove(package, custody_probe=probe)
    assert proof["safe"] and len(inspections) == 2
    assert commands == [["docker", "pause", "one"], ["docker", "pause", "two"]]


def test_claim_racing_prefreeze_idle_check_refuses_and_restores_originals(monkeypatch):
    live, commands, package = fake_pool(monkeypatch)
    before_idle = True

    def probe(_spec, _snapshots):
        assert before_idle
        # A claim made after the old idle sample but before the freeze remains
        # visible to the real custody probe. It must block bootstrap.
        return {"safe": False, "active_claims": 1}

    with pytest.raises(ValueError, match="CUSTODY_PROOF_REFUSED"):
        release.freeze_and_prove(package, custody_probe=probe)
    assert all(v["State"]["Running"] and not v["State"]["Paused"] for v in live.values())
    assert not any("kill" in command or "compose" in command for command in commands)


def test_replaced_instance_is_not_paused_or_promoted(monkeypatch):
    live, commands, package = fake_pool(monkeypatch)
    live["two"]["Id"] = "unexpected"
    with pytest.raises(ValueError, match="CHANGED_BEFORE_FREEZE"):
        release.freeze_and_prove(package, custody_probe=lambda *_: pytest.fail("probe reached"))
    assert commands == [["docker", "pause", "one"], ["docker", "unpause", "one"]]


def test_old_custody_receipt_cannot_authorize_other_package(monkeypatch):
    live, _, package = fake_pool(monkeypatch)
    with pytest.raises(ValueError, match="CUSTODY_PROOF_REFUSED"):
        release.freeze_and_prove(package, custody_probe=lambda *_: {
            "safe": True, "container_ids": ["one", "two"], "package_sha256": "c" * 64,
        })
    assert all(not v["State"]["Paused"] for v in live.values())


def test_term_is_sent_while_frozen_and_no_forced_kill_on_timeout(monkeypatch):
    live, commands, _ = fake_pool(monkeypatch)
    for value in live.values():
        value["State"]["Paused"] = True
    with pytest.raises(ValueError, match="GRACEFUL_STOP_TIMEOUT"):
        release.worker_stop.terminate({"stop_evidence": {"signals": []}}, list(live.values()),
            command=release.command, inspect=lambda ids: [deepcopy(live[i]) for i in ids],
            transition_probe=lambda *_: None, persist=lambda _: None,
            monotonic=lambda: 0, sleep=lambda _: None, timeout=0)
    signals = [c for c in commands if c[:2] == ["docker", "kill"]]
    assert signals == [["docker", "kill", "--signal", "TERM", "one"]]
    assert not any(c[:2] in (["docker", "unpause"], ["docker", "stop"]) for c in commands)


def test_unknown_stop_signal_refuses_before_any_signal(monkeypatch):
    live, commands, _ = fake_pool(monkeypatch)
    for row in live.values():
        row["State"]["Paused"] = True
    live["two"]["Config"]["StopSignal"] = "SIGUSR1"
    with pytest.raises(ValueError, match="STOP_SIGNAL_UNSUPPORTED"):
        release.worker_stop.terminate({"stop_evidence": {"signals": []}}, list(live.values()),
            command=release.command, inspect=lambda ids: [deepcopy(live[i]) for i in ids],
            transition_probe=lambda *_: None, persist=lambda _: None,
            monotonic=lambda: 0, sleep=lambda _: None, timeout=0)
    assert commands == []
