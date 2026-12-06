"""Synthetic input-format contracts; no live Docker, provider or private data."""

import json
import sys

import pytest

from scripts.operations import andy_live_runtime_v3 as lifecycle
import test_andy_live_runtime_v3 as reference

# Reuse the unchanged, provider-free fixtures and helpers from the V3 contract.
scenario = reference.scenario
repin = reference.repin
configure_first_contact_pair = reference.configure_first_contact_pair


def assert_no_docker_writes(calls):
    assert not any("up" in args or "start" in args or "update" in args for args in calls)


def select_snapshot(scenario, monkeypatch):
    manifest, _, _, _, paths = scenario
    manifest["compose_input_format"] = "single-snapshot-v1"
    manifest["compose_files"] = [dict(manifest["compose_files"][0], role="snapshot")]
    monkeypatch.setenv("ATTENTION_LIVE_WORKER_COMPOSE_FILES", str(paths[0]))
    repin(scenario, monkeypatch)


@pytest.fixture
def snapshot_scenario(scenario, monkeypatch):
    select_snapshot(scenario, monkeypatch)
    return scenario


@pytest.mark.parametrize("explicit", [False, True])
def test_ordered_overlay_format_remains_backward_compatible(scenario, monkeypatch, explicit):
    manifest, _, _, calls, _ = scenario
    if explicit:
        manifest["compose_input_format"] = "ordered-overlays-v1"
        repin(scenario, monkeypatch)
    checked, _, _, command = lifecycle.preflight()
    assert tuple(row["role"] for row in checked["compose_files"]) == lifecycle.ROLES
    assert command.count("-f") == 6
    assert_no_docker_writes(calls)


def test_explicit_single_snapshot_preflight(snapshot_scenario):
    manifest, _, _, command = lifecycle.preflight()
    assert manifest["compose_input_format"] == "single-snapshot-v1"
    assert [row["role"] for row in manifest["compose_files"]] == ["snapshot"]
    assert command.count("-f") == 1
    assert_no_docker_writes(snapshot_scenario[3])


@pytest.mark.parametrize(
    "value", ["", "single-snapshot-v2", "snapshot", None, False, 1, [], {}]
)
def test_unknown_or_untyped_format_rejected_before_docker(scenario, monkeypatch, value):
    manifest, _, _, calls, _ = scenario
    manifest["compose_input_format"] = value
    repin(scenario, monkeypatch)
    with pytest.raises(lifecycle.InvariantError, match="COMPOSE_INPUT_FORMAT_INVALID"):
        lifecycle.preflight()
    assert calls == []


def test_single_input_is_not_inferred_without_explicit_format(snapshot_scenario, monkeypatch):
    manifest, _, _, calls, _ = snapshot_scenario
    manifest.pop("compose_input_format")
    repin(snapshot_scenario, monkeypatch)
    with pytest.raises(lifecycle.InvariantError, match="COMPOSE_INPUT_COUNT_INVALID"):
        lifecycle.preflight()
    assert calls == []


def test_snapshot_format_requires_v3_schema(snapshot_scenario, monkeypatch):
    manifest, _, _, calls, _ = snapshot_scenario
    manifest["schema_version"] = "andy-live-worker-lifecycle-v2"
    repin(snapshot_scenario, monkeypatch)
    with pytest.raises(lifecycle.InvariantError, match="COMPOSE_INPUT_FORMAT_SCHEMA_INVALID"):
        lifecycle.preflight()
    assert calls == []


@pytest.mark.parametrize("count", [0, 2])
def test_snapshot_requires_exactly_one_input(snapshot_scenario, monkeypatch, count):
    manifest, _, _, calls, _ = snapshot_scenario
    manifest["compose_files"] = manifest["compose_files"] * count
    repin(snapshot_scenario, monkeypatch)
    with pytest.raises(lifecycle.InvariantError, match="COMPOSE_INPUT_COUNT_INVALID"):
        lifecycle.preflight()
    assert calls == []


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("role", "COMPOSE_INPUT_ORDER_INVALID"),
        ("hash", "COMPOSE_INPUT_DRIFT"),
        ("render", "RENDER_DRIFT"),
        ("image", "IMAGE_DRIFT"),
        ("source", "SOURCE_PROVENANCE_DRIFT"),
        ("critical_environment", "CRITICAL_ENV_DRIFT"),
        ("visitor_guard", "VISITOR_GUARD_DISABLED"),
    ],
)
def test_snapshot_drift_cannot_mutate_docker(snapshot_scenario, monkeypatch, mutation, code):
    manifest, _, rendered, calls, _ = snapshot_scenario
    if mutation == "role":
        manifest["compose_files"][0]["role"] = "base"
    elif mutation == "hash":
        manifest["compose_files"][0]["sha256"] = "c" * 64
    elif mutation == "render":
        manifest["render_sha256"] = "c" * 64
    elif mutation == "image":
        manifest["image_id"] = "sha256:" + "c" * 64
    elif mutation == "source":
        manifest["source_sha"] = "c" * 40
    else:
        env = rendered["services"]["worker"]["environment"]
        env["AGENT_DECISION_DEFAULT_VISITOR_ONLY"] = "false"
        manifest["render_sha256"] = lifecycle.digest(lifecycle.canonical(rendered))
        if mutation == "visitor_guard":
            manifest["critical_environment_sha256"]["AGENT_DECISION_DEFAULT_VISITOR_ONLY"] = (
                lifecycle.digest(b"false")
            )
    repin(snapshot_scenario, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["lifecycle"])
    assert lifecycle.main() == 1
    assert_no_docker_writes(calls)
    with pytest.raises(lifecycle.InvariantError, match=code):
        lifecycle.preflight()
    assert_no_docker_writes(calls)


def test_snapshot_keeps_input_permission_guard(snapshot_scenario):
    _, _, _, calls, paths = snapshot_scenario
    paths[0].chmod(0o664)
    with pytest.raises(lifecycle.InvariantError, match="INPUT_PERMISSIONS_INVALID"):
        lifecycle.preflight()
    assert calls == []


def test_snapshot_keeps_first_contact_pair_authority(snapshot_scenario, monkeypatch):
    configure_first_contact_pair(snapshot_scenario, monkeypatch, "OPEN_INBOUND")
    lifecycle.preflight()
    transport = lifecycle.inspect("container", "synthetic-transport")
    transport["Config"]["Env"] = [
        "FIRST_CONTACT_TENANT_ID=different-synthetic-tenant"
        if row.startswith("FIRST_CONTACT_TENANT_ID=") else row
        for row in transport["Config"]["Env"]
    ]
    with pytest.raises(lifecycle.InvariantError, match="FIRST_CONTACT_PAIR_SCOPE_DRIFT"):
        lifecycle.preflight()
    assert_no_docker_writes(snapshot_scenario[3])


def test_snapshot_keeps_runtime_parity_guard(snapshot_scenario, monkeypatch):
    manifest, rendered, image, _ = lifecycle.preflight()
    worker = {
        "Config": {
            "Labels": {
                "com.docker.compose.project.config_files": manifest["compose_files"][0]["path"]
            }
        }
    }
    monkeypatch.setattr(lifecycle, "inspect", lambda *_args: worker)
    monkeypatch.setattr(lifecycle, "baseline_checks", lambda *_args, **_kwargs: {"all_match": False})
    with pytest.raises(lifecycle.InvariantError, match="RUNTIME_PARITY_FAILED"):
        lifecycle.verify(manifest, rendered, image)
    assert_no_docker_writes(snapshot_scenario[3])


def test_healthy_snapshot_reconcile_has_no_docker_writes(snapshot_scenario, monkeypatch):
    target = lifecycle.preflight()
    checks = []
    monkeypatch.setattr(lifecycle, "verify", lambda *_args, **kwargs: checks.append(kwargs))
    monkeypatch.setattr(lifecycle, "preflight", lambda **_kwargs: target)

    def reject_invoke(*_args, **_kwargs):
        pytest.fail("healthy snapshot must not issue a Docker operation")

    monkeypatch.setattr(lifecycle, "invoke", reject_invoke)
    lifecycle.reconcile(*target)
    assert checks == [{"require_running": False}, {"require_running": True}]


def test_previous_overlay_and_target_snapshot_are_checked_independently(scenario, monkeypatch):
    manifest, manifest_path, _, calls, _ = scenario
    previous = manifest_path.with_name("previous.json")
    previous.write_text(json.dumps(manifest))
    previous.chmod(0o600)
    monkeypatch.setenv("ATTENTION_LIVE_WORKER_MANIFEST_PREVIOUS", str(previous))
    monkeypatch.setenv(
        "ATTENTION_LIVE_WORKER_MANIFEST_SHA256_PREVIOUS",
        lifecycle.digest(previous.read_bytes()),
    )
    select_snapshot(scenario, monkeypatch)
    current = lifecycle.preflight()
    old = lifecycle.preflight(previous=True)
    assert len(current[0]["compose_files"]) == 1
    assert len(old[0]["compose_files"]) == 6
    assert lifecycle.same_scope(old[0], current[0])
    assert_no_docker_writes(calls)
