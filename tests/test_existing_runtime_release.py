"""Operational package tests: no production Docker, secrets or database."""

from contextlib import contextmanager
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import runpy
import subprocess
import tarfile
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("existing_release", ROOT / "ops/context-canary/existing_runtime_release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
OLD, NEW = "sha256:" + "1" * 64, "sha256:" + "2" * 64
SHA = "a" * 40


def save(path, value):
    release.write(path, value)
    return path


def config():
    return {"services": {"api": {"image": OLD, "command": ["uvicorn", "attention_router.web.app:app",
            "--host", "0.0.0.0", "--port", "18100"], "environment": {
                "APP_ENV": "production", "CLIENT_SESSION_ENABLED": "true",
                "DATABASE_URL": "synthetic-private-value$with-dollar"},
            "networks": {"existing": {"ipv4_address": "192.0.2.20"}}}},
            "networks": {"existing": {"name": "existing_network"}}}


def live(model=None, image=OLD):
    service = (model or config())["services"]["api"]
    return {"Id": "b" * 64, "Name": "/existing-api", "Image": image,
            "State": {"Running": True}, "Mounts": [],
            "Config": {"Labels": {"com.docker.compose.project": "existing-project",
                                   "com.docker.compose.service": "api"},
                       "Cmd": service["command"],
                       "Env": [f"{k}={v}" for k, v in service["environment"].items()]},
            "HostConfig": {"NetworkMode": "existing_network"},
            "NetworkSettings": {"Networks": {"existing_network": {}}}}


def test_package_does_not_create_network_or_volume_or_modify_identity():
    model = config()
    before = release.single_service(model, "api", live())
    assert before["networks"] == {"existing": {"name": "existing_network", "external": True}}
    change = {"environment": {"OWNER_DIRECT_TEXT_QUERY_ENABLED": "true",
                                "OWNER_DIRECT_TEXT_INGRESS_PROFILE": "existing_api"}, "volumes": []}
    after = release.overlay(before, change, NEW)
    target = after["services"]["api"]
    assert target["environment"]["DATABASE_URL"] == "synthetic-private-value$with-dollar"
    assert target["networks"] == model["services"]["api"]["networks"]
    assert target["command"][-1] == "--no-proxy-headers"
    assert model["services"]["api"]["image"] == OLD


@pytest.mark.parametrize("field", ["DATABASE_URL", "GOOGLE_IDENTITY_AUDIENCE", "CLIENT_SESSION_ENABLED", "ADMIN_TOKEN"])
def test_overlay_cannot_replace_existing_identity_or_credentials(field):
    before = release.single_service(config(), "api", live())
    with pytest.raises(ValueError, match="ENVIRONMENT_DENIED"):
        release.overlay(before, {"environment": {field: "replacement"}, "volumes": []}, NEW)


def test_overlay_cannot_replace_existing_mount_or_install_executable(tmp_path):
    value = tmp_path / "secret"
    value.write_text("synthetic")
    value.chmod(0o600)
    before = release.single_service(config(), "api", live())
    for target in ("/app/attention_router/web/app.py", "/var/run/docker.sock", "/run/secrets/context_reader_dsn/../arbitrary"):
        with pytest.raises(ValueError, match="MOUNT_DESTINATION"):
            release.overlay(before, {"environment": {}, "volumes": [
                {"source": str(value), "target": target, "read_only": True}]}, NEW)


def test_gateway_syntax_failure_restores_exact_bytes_without_reload(monkeypatch, tmp_path):
    source = tmp_path / "current.conf"
    source.write_bytes(b"original bytes\n")
    candidate = tmp_path / "gateway-on.conf"
    candidate.write_bytes(b"invalid synthetic bytes\n")
    package = {"directory": str(tmp_path), "gateway": {"source": str(source),
        "baseline_sha256": release.digest(source), "candidate_sha256": release.digest(candidate)}}
    calls = []
    def denied(args):
        calls.append(args)
        raise ValueError("EXISTING_RUNTIME_COMMAND_REFUSED")
    monkeypatch.setattr(release, "command", denied)
    with pytest.raises(ValueError):
        release.gateway_replace(package, "gateway-on.conf")
    assert source.read_bytes() == b"original bytes\n"
    assert calls == [["apachectl", "configtest"]]


@pytest.fixture()
def package(monkeypatch, tmp_path):
    tmp_path.chmod(0o700)
    original = tmp_path / "base-compose.json"
    original.write_text(json.dumps(config()))
    container = live()
    container["Config"]["Labels"]["com.docker.compose.project.config_files"] = str(original)
    vhost = tmp_path / "current.conf"
    vhost.write_text("original")
    candidate = tmp_path / "candidate.conf"
    candidate.write_text("candidate")
    candidate.chmod(0o600)
    changes = save(tmp_path / "changes.json", {"environment": {
        **dict.fromkeys(release.FLAGS, "true"), "OWNER_DIRECT_TEXT_INGRESS_PROFILE": "existing_api"}, "volumes": []})
    gateway = save(tmp_path / "gateway.json", {"source": str(vhost), "candidate": str(candidate)})
    evidence = tmp_path / "rollback.log"
    evidence.write_bytes(b"Synthetic worker compatibility receipt\n")
    evidence.chmod(0o600)
    compatibility = save(tmp_path / "compatibility.json", {"version": 1, "baseline_image": OLD,
        "schema": "0072_context_index_fence", "status": "PASS", "source_sha": SHA,
        "evidence_file": str(evidence), "evidence_sha256": release.digest(evidence)})
    archive = tmp_path / "image.tar"
    archive.write_bytes(b"synthetic archive (inspector tested separately)")
    operations = []
    def command(args):
        operations.append([str(x) for x in args])
        if args[:3] == ["docker", "container", "inspect"]:
            return json.dumps([container]).encode()
        if "--format" in args:
            return json.dumps(config()).encode()
        if args[0] == "git":
            return SHA.encode()
        return b""
    monkeypatch.setattr(release, "command", command)
    def inspector(*args, **kwargs):
        assert kwargs == {"profile": "existing-api", "with_config": True}
        return "sha256:" + "3" * 64, NEW
    def verified(*args, **kwargs):
        operations.append(["verified", args[1]])
        assert kwargs["runtime_profile"] == "existing-api"
        assert len(kwargs["approval_ref"]) == 64
        return {"sha": SHA, "oci_image_id": NEW}
    monkeypatch.setattr(release, "runpy", SimpleNamespace(run_path=lambda path:
        {"inspect_image": inspector} if str(path).endswith("build_private_oci.py") else {"verify": verified}))
    directory = tmp_path / "package"
    result = release.prepare(root=ROOT, container="existing-api", changes=changes,
        artifact="ghcr.io/escossio/attention-router@sha256:" + "3" * 64,
        archive=archive, output=directory, compatibility=compatibility, gateway=gateway)
    assert result["status"] == "PREPARED"
    binding = save(tmp_path / "binding.json", {"gate_id": "d" * 32})
    return directory, container, operations, command, binding


def test_preparation_is_read_only_and_seals_private_inputs(package):
    directory, _, operations, _, _ = package
    assert all("up" not in args and "graceful" not in args for args in operations)
    metadata, state = release.check(directory)
    assert state["state"] == "PREPARED"
    assert metadata["identity"]["project"] == "existing-project"
    assert directory.stat().st_mode & 0o777 == 0o700
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in directory.iterdir())
    assert "$with-dollar" in (directory / "before.json").read_text()
    assert "$$with-dollar" in (directory / "before.json").read_text()


@pytest.mark.parametrize("flag", sorted(release.FLAGS))
def test_preparation_refuses_an_on_package_with_any_required_flag_off(package, flag):
    directory, _, _, _, _ = package
    parent = directory.parent
    changes = release.read(parent / "changes.json")
    changes["environment"][flag] = "false"
    save(parent / "changes.json", changes)
    metadata = release.read(directory / "package.json")
    with pytest.raises(ValueError, match="ACTIVE_CONFIGURATION_REQUIRED"):
        release.prepare(root=ROOT, container="existing-api", changes=parent / "changes.json",
            artifact=metadata["artifact"], archive=parent / "image.tar", output=parent / "refused",
            compatibility=parent / "compatibility.json", gateway=parent / "gateway.json")
    assert not (parent / "refused").exists()


def test_package_refuses_tampering_and_live_recreation(package):
    directory, container, _, _, _ = package
    container["Id"] = "e" * 64
    with pytest.raises(ValueError, match="BASELINE_CHANGED"):
        release.check(directory)
    container["Id"] = "b" * 64
    (directory / "off.json").write_text("{}")
    with pytest.raises(ValueError, match="FILE_CHANGED"):
        release.check(directory)


@pytest.mark.parametrize("shared_group", [False, True])
def test_prepared_runtime_binds_deterministic_maintenance_config_and_install_receipt(package, tmp_path, shared_group):
    directory, container, _, _, _ = package
    original_manifest = release.read(directory / "package.json")
    maintenance = tmp_path / "maintenance"
    maintenance.mkdir(mode=0o700)
    (maintenance / "api").mkdir(mode=0o700)
    before = release.read(directory / "before.json")
    after = json.loads(json.dumps(before))
    service = after["services"]["api"]
    service["environment"]["ANDY_MAINTENANCE_GATE_DIR"] = "/run/andy-maintenance"
    if shared_group:
        service["group_add"] = ["28428"]
        service["environment"].update({"ANDY_MAINTENANCE_GATE_UID": "10001",
            "ANDY_MAINTENANCE_GATE_GID": "28428", "ANDY_MAINTENANCE_GATE_ALLOWED_UIDS": "0,10001"})
    source = tmp_path / "maintenance-app.py"
    source.write_text("# synthetic old API with maintenance only\n")
    source.chmod(0o600)
    service["volumes"] = [
        {"type": "bind", "source": str(source), "target": "/app/attention_router/web/app.py", "read_only": True},
        {"type": "bind", "source": str(tmp_path / "future-gate"), "target": "/run/andy-maintenance", "read_only": False},
    ]
    save(maintenance / "api/before.json", before)
    save(maintenance / "api/after.json", after)
    item = {"component": "api", "baseline_id": container["Id"], "baseline_image": OLD,
            "identity": original_manifest["identity"], "outputs": {"attention_router/web/app.py": {}}}
    save(maintenance / "package.json", {"components": [item], "files": {
        "api/before.json": release.digest(maintenance / "api/before.json"),
        "api/after.json": release.digest(maintenance / "api/after.json")}})
    maintenance_hash = release.digest(maintenance / "package.json")
    save(maintenance / "state.json", {"package_sha256": maintenance_hash, "state": "PREPARED", "attempts": []})
    second = tmp_path / "integrated"
    release.prepare(root=ROOT, container="existing-api", changes=tmp_path / "changes.json",
        artifact=original_manifest["artifact"], archive=tmp_path / "image.tar", output=second,
        compatibility=tmp_path / "compatibility.json", gateway=tmp_path / "gateway.json",
        maintenance_package=maintenance)
    release.check(second)  # Accepted PREPARED while unchanged original is live.
    target = release.read(second / "on.json")["services"]["api"]
    assert [v["target"] for v in target["volumes"]] == ["/run/andy-maintenance"]
    assert len(release.read(second / "before.json")["services"]["api"]["volumes"]) == 2
    if shared_group:
        for name in ("before.json", "off.json", "on.json"):
            candidate = release.read(second / name)["services"]["api"]
            assert candidate["group_add"] == ["28428"]
            assert candidate["user"] == "0"
            assert candidate["environment"]["ANDY_MAINTENANCE_GATE_GID"] == "28428"
            assert candidate["environment"]["ANDY_MAINTENANCE_GATE_ALLOWED_UIDS"] == "0,10001"
    installed_id = "f" * 64
    receipt = {"version": 1, "package_sha256": maintenance_hash, "operation": "maintenance_apply",
               "comment_id": 8, "instances": {"api": {"id": installed_id, "image": OLD,
                                                        "identity": original_manifest["identity"]}}}
    save(maintenance / "installed-receipt.json", receipt)
    save(maintenance / "state.json", {"package_sha256": maintenance_hash, "state": "APPLIED",
        "installed_receipt_sha256": release.digest(maintenance / "installed-receipt.json"),
        "attempts": [{"operation": "maintenance_apply", "status": "COMPLETED", "comment_id": 8}]})
    with pytest.raises(ValueError, match="BASELINE_CHANGED"):
        release.check(second)  # Never just accept arbitrary recreation.
    container["Id"] = installed_id
    container["Config"]["Env"].append("ANDY_MAINTENANCE_GATE_DIR=/run/andy-maintenance")
    if shared_group:
        container["HostConfig"]["GroupAdd"] = ["28428"]
        container["Config"]["Env"] += [f"{key}={value}" for key, value in service["environment"].items()
                                      if key.startswith("ANDY_MAINTENANCE_GATE_") and not key.endswith("DIR")]
    container["Mounts"] = [{"Destination": v["target"], "Type": "bind", "RW": not v["read_only"],
                            "Source": v["source"]} for v in service["volumes"]]
    release.check(second)


def test_runtime_environment_drift_refuses_before_command(package):
    directory, container, _, _, _ = package
    container["Config"]["Env"].append("CLIENT_SESSION_ENABLED=false")
    with pytest.raises(ValueError, match="LIVE_ENVIRONMENT_CHANGED"):
        release.check(directory)


def test_apply_and_disable_keep_same_service_and_held_admission(monkeypatch, package):
    directory, container, operations, read_command, binding = package
    from attention_router.infrastructure import maintenance_gate
    holds = []
    class Gate:
        @contextmanager
        def verify_maintenance_hold(self, value):
            holds.append(value)
            yield lambda: holds.append("checked")
    monkeypatch.setattr(maintenance_gate, "configured_gate", lambda: Gate())
    def execute(args):
        if "up" in args:
            assert holds and "--no-deps" in args and "--pull" in args and args[-1] == "api"
            name = Path(args[args.index("-f") + 1]).name
            expected = release.read(directory / name)
            service = expected["services"]["api"]
            fresh = live(expected, service["image"])
            fresh["Config"]["Env"] = [x.replace("$$", "$") for x in fresh["Config"]["Env"]]
            container.update(fresh)
        return read_command(args)
    monkeypatch.setattr(release, "command", execute)
    assert release.execute("runtime_apply", directory=directory, root=ROOT, comment_id=1, binding=binding)["status"] == "OFF"
    with pytest.raises(ValueError, match="AUTHORITY_REQUIRED"):
        release.execute("canary_enable", directory=directory, root=ROOT, comment_id=2, binding=binding)
    save(directory / "authority-state.json", {"state": "PROVISIONED",
        "package_sha256": release.digest(directory / "package.json")})
    assert release.execute("canary_enable", directory=directory, root=ROOT, comment_id=2, binding=binding)["status"] == "ON"
    assert release.execute("canary_disable", directory=directory, root=ROOT, comment_id=3, binding=binding)["status"] == "OFF"
    with pytest.raises(ValueError, match="DISABLE_AUTHORITY_FIRST"):
        release.execute("runtime_rollback", directory=directory, root=ROOT, comment_id=4, binding=binding)
    save(directory / "authority-state.json", {"state": "DISABLED",
        "package_sha256": release.digest(directory / "package.json")})
    assert release.execute("runtime_rollback", directory=directory, root=ROOT, comment_id=4, binding=binding)["status"] == "ROLLED_BACK"
    assert len(release.read(directory / "state.json")["attempts"]) == 4
    assert container["Image"] == OLD
    assert not any(any(x in args for x in ("down", "rm", "alembic")) for args in operations)


def test_no_runtime_mutation_without_maintenance(monkeypatch, package):
    directory, _, operations, _, binding = package
    from attention_router.infrastructure import maintenance_gate
    monkeypatch.setattr(maintenance_gate, "configured_gate", lambda: None)
    with pytest.raises(ValueError, match="MAINTENANCE_REQUIRED"):
        release.execute("runtime_apply", directory=directory, root=ROOT, comment_id=1, binding=binding)
    assert not any("up" in args for args in operations)


def test_interrupted_operation_remains_unconfirmed(monkeypatch, package):
    directory, _, _, read_command, binding = package
    from attention_router.infrastructure import maintenance_gate
    class Gate:
        @contextmanager
        def verify_maintenance_hold(self, value):
            yield lambda: None
    monkeypatch.setattr(maintenance_gate, "configured_gate", lambda: Gate())
    def execute(args):
        if "up" in args:
            raise KeyboardInterrupt()
        return read_command(args)
    monkeypatch.setattr(release, "command", execute)
    with pytest.raises(KeyboardInterrupt):
        release.execute("runtime_apply", directory=directory, root=ROOT, comment_id=1, binding=binding)
    state = release.read(directory / "state.json")
    assert state["state"] == "FAILED" and state["attempts"][-1]["status"] == "UNCONFIRMED"


def test_cli_does_not_echo_private_failure(tmp_path):
    result = subprocess.run(["python3", str(ROOT / "ops/context-canary/existing_runtime_release.py"),
                             "check", str(tmp_path / "synthetic-secret")], capture_output=True)
    assert result.returncode == 1 and result.stdout == b""
    assert result.stderr == b"EXISTING_RUNTIME_REFUSED\n"


def test_existing_api_oci_profile_is_explicit_and_keeps_private_default(tmp_path):
    inspector = runpy.run_path(str(ROOT / "ops/context-canary/build_private_oci.py"))["inspect_image"]
    objects = {}
    def blob(value):
        data = json.dumps(value).encode()
        hash_value = sha256(data).hexdigest()
        objects["blobs/sha256/" + hash_value] = data
        return {"digest": "sha256:" + hash_value, "size": len(data)}
    image = blob({"os": "linux", "architecture": "amd64", "config": {
        "Labels": {"org.opencontainers.image.revision": SHA, "io.andy.runtime.profile": "existing-api",
                   "org.opencontainers.image.source": "https://github.com/escossio/attention-router"},
        "Env": [], "Entrypoint": None}})
    manifest = blob({"config": image, "layers": []})
    objects["index.json"] = json.dumps({"manifests": [manifest]}).encode()
    archive = tmp_path / "image.tar"
    with tarfile.open(archive, "w") as stream:
        for name, data in objects.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            stream.addfile(entry, io.BytesIO(data))
    assert inspector(archive, SHA, profile="existing-api", with_config=True) == (manifest["digest"], image["digest"])
    with pytest.raises(ValueError, match="unexpected"):
        inspector(archive, SHA)


def test_maintenance_operations_reuse_schema_authority_contract():
    operations = runpy.run_path(str(ROOT / "ops/context-canary/verify_github_promotion.py"))["OPERATIONS"]
    assert operations["maintenance_apply"] == operations["maintenance_rollback"] == "G3"


def test_static_package_check_never_inspects_runtime(package):
    directory, _, operations, _, _ = package
    operations.clear()
    metadata, state = release.check_package(directory)
    assert state["state"] == "PREPARED"
    assert metadata["maintenance"] is None
    assert operations == []
    (directory / "off.json").write_text("{}")
    with pytest.raises(ValueError, match="FILE_CHANGED"):
        release.check_package(directory)
    assert operations == []


@pytest.mark.parametrize("kind", ["state", "binding", "authority"])
def test_runtime_refuses_input_drift_between_v2_verification_and_hold(monkeypatch, package, kind):
    directory, _, operations, _, binding = package
    from attention_router.infrastructure import maintenance_gate

    class Gate:
        @contextmanager
        def verify_maintenance_hold(self, value):
            if kind == "state":
                state = release.read(directory / "state.json")
                state["attempts"].append({"operation": "runtime_apply", "comment_id": 999,
                                          "status": "STARTED"})
                save(directory / "state.json", state)
            elif kind == "binding":
                save(binding, {"gate_id": "e" * 32})
            else:
                save(directory / "authority-state.json", {"state": "PROVISIONED",
                     "package_sha256": release.digest(directory / "package.json")})
            yield lambda: None

    monkeypatch.setattr(maintenance_gate, "configured_gate", lambda: Gate())
    with pytest.raises(ValueError, match="TRANSITION_"):
        release.execute("runtime_apply", directory=directory, root=ROOT, comment_id=1, binding=binding)
    assert not any("up" in args or "graceful" in args for args in operations)
    assert release.read(directory / "state.json")["state"] == "PREPARED"


def test_static_package_refuses_gateway_inconsistent_with_stable_state(package):
    directory, _, operations, _, _ = package
    metadata, _ = release.check_package(directory)
    Path(metadata["gateway"]["source"]).write_bytes((directory / "gateway-on.conf").read_bytes())
    operations.clear()
    with pytest.raises(ValueError, match="GATEWAY_STATE_MISMATCH"):
        release.check_package(directory)
    assert operations == []


@pytest.mark.parametrize("drift", [None, "running", "configuration", "package_identity"])
def test_offline_stopped_baseline_uses_original_stop_proof(package, tmp_path, monkeypatch, drift):
    from datetime import UTC, datetime, timedelta

    directory, container, operations, _, _ = package
    database_dir = tmp_path / "offline"
    database_dir.mkdir(mode=0o700)
    backup = runpy.run_path(str(ROOT / "ops/context-canary/offline_backup_evidence.py"))
    executor = runpy.run_path(str(ROOT / "ops/context-canary/execute_offline_database.py"))
    now = datetime.now(UTC)
    container["State"].update(Running=False, StartedAt=(now - timedelta(hours=1)).isoformat(),
                              FinishedAt=now.isoformat(), ExitCode=0)
    container["RestartCount"] = 0
    db = live()
    db["Id"] = "d" * 64
    db["State"]["StartedAt"] = (now - timedelta(hours=1)).isoformat()
    db["RestartCount"] = 0
    inspected = {container["Id"]: container, db["Id"]: db}
    calls = []
    def inspect(ids):
        calls.append(list(ids))
        return [inspected[key] for key in ids]
    monkeypatch.setitem(backup["CUSTODY"], "inspect", inspect)
    metadata, _ = release.check_package(directory)
    spec = {"package_sha256": "a" * 64, "database_container_id": db["Id"],
            "components": [{"component": "api", "baseline_id": metadata["baseline_id"],
                            "baseline_image": metadata["baseline_image"], "identity": metadata["identity"]}],
            "stop_authority": {"comment_id": 1, "attempt_id": "b" * 32},
            "stop_evidence": {"package_sha256": "a" * 64, "comment_id": 1, "attempt_id": "b" * 32,
                              "signals": [{"identity": backup["STOP"]["identity"](container),
                                           "signal": "TERM", "status": "SENT",
                                           "sent_at": (now - timedelta(seconds=1)).isoformat()}]}}
    if drift == "package_identity":
        spec["components"][0]["identity"] = {**metadata["identity"], "service": "other"}
    stopped = backup["stopped_inventory"](spec)
    snapshot = {"database": {"system_id": "123", "database": "fixture", "oid": 42},
                "revision": "0067_vector_lock_order", "admission_open": True,
                "snapshot": "500:500:", "claims": dict.fromkeys(backup["CLAIMS"], 0),
                "counts_sql": "SELECT 'fixture'", "counts": '{"fixture":1}'}
    save(database_dir / "stop-spec.json", spec)
    save(database_dir / "custody.json", {"version": 1, "stopped": stopped, "snapshot": snapshot})
    for name in ("backup.dump", "roles.sql"):
        path = database_dir / name
        path.write_bytes(b"synthetic")
        path.chmod(0o600)
    hashes = {"backup_sha256": release.digest(database_dir / "backup.dump"),
              "roles_sha256": release.digest(database_dir / "roles.sql")}
    save(database_dir / "expected.json", {**hashes, "database": "fixture",
        "revision": snapshot["revision"], "counts_sql": snapshot["counts_sql"], "counts": snapshot["counts"]})
    save(database_dir / "restore-receipt.json", {**hashes, "status": "RESTORE_VERIFIED",
        "revision": snapshot["revision"], "verified_at_utc": datetime.now(UTC).isoformat()})
    facts, _ = backup["verify_artifacts"](database_dir, helpers=executor)
    save(database_dir / "evidence.json", facts)
    monkeypatch.setattr(release, "runpy", SimpleNamespace(run_path=lambda path:
        backup if str(path).endswith("offline_backup_evidence.py") else executor))
    if drift == "running":
        container["State"]["Running"] = True
    elif drift == "configuration":
        container["Config"]["Cmd"] = ["changed"]
    operations.clear()
    def review():
        return release.review_offline_stopped_baseline(directory, database_directory=database_dir,
            evidence_sha256=release.digest(database_dir / "evidence.json"))
    if drift is None:
        result = review()
        assert result["status"] == "STOPPED_BASELINE_REVIEW_ONLY"
        assert result["stopped_inventory_sha256"] == stopped["stopped_sha256"]
        assert result["live_admission_verified"] is False
        assert result["production_authorization"] is False
        assert result["runtime_authorized"] is False
        assert [container["Id"]] in calls
    else:
        with pytest.raises((RuntimeError, ValueError)):
            review()
    assert not operations
    assert release.read(directory / "state.json")["state"] == "PREPARED"


def test_named_volumes_must_match_exact_destinations_during_prepare_and_review():
    model = config()
    model["services"]["api"]["volumes"] = [
        {"type": "volume", "source": "history", "target": "/history"},
        {"type": "volume", "source": "state", "target": "/state"},
    ]
    model["volumes"] = {"history": {"name": "existing_history"},
                        "state": {"name": "existing_state"}}
    container = live(model)
    container["Mounts"] = [
        {"Type": "volume", "Name": "existing_history", "Destination": "/history", "RW": True},
        {"Type": "volume", "Name": "existing_state", "Destination": "/state", "RW": True},
    ]
    sealed = release.single_service(model, "api", container)
    release.verify_service(container, release.escape_interpolation(sealed), "api")
    container["Mounts"][0]["Name"], container["Mounts"][1]["Name"] = (
        container["Mounts"][1]["Name"], container["Mounts"][0]["Name"])
    with pytest.raises(ValueError, match="VOLUME_MISMATCH"):
        release.single_service(model, "api", container)
    with pytest.raises(ValueError, match="LIVE_NAMED_VOLUME_CHANGED"):
        release.verify_service(container, release.escape_interpolation(sealed), "api")
