"""Prepare and execute a sealed replacement of one EXISTING Compose API service.

Preparation captures private resolved configuration, never credentials in output.
Each mutation needs the existing GitHub promotion gate and an attested, drained
MaintenanceGate hold. No SQL, new project/network/volume, shell command, pruning,
automatic rollback, or reopening of admission is performed by this executor.
"""

import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime
import fcntl
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import tempfile

GATE_ACCESS = runpy.run_path(str(Path(__file__).with_name("existing_gate_access.py")))
IMAGE = re.compile(r"sha256:[0-9a-f]{64}\Z")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}\Z")
FLAGS = {"OWNER_DIRECT_TEXT_QUERY_ENABLED", "STAGED_CONTEXT_PRIVATE_CANARY_ENABLED",
         "CONTEXT_SOURCE_CONSENT_API_ENABLED", "CONTEXT_EPOCH_AUTHORITY_CANARY_ENABLED"}
ENVIRONMENT = FLAGS | {
    "APP_ENV",
    "COGNITIVE_RUNTIME_CANARY_TENANT_ID", "PERSISTENT_MEMORY_CANARY_BINDING_ID",
    "STAGED_CONTEXT_CANARY_OWNER_ID", "STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT",
    "CONTEXT_EPOCH_AUTHORITY_ID", "CONTEXT_EPOCH_ENVIRONMENT", "OWNER_DIRECT_TEXT_START_AT",
    "ANDY_MAINTENANCE_GATE_DIR", "ANDY_MAINTENANCE_GATE_UID",
    "ANDY_MAINTENANCE_GATE_GID", "ANDY_MAINTENANCE_GATE_ALLOWED_UIDS",
    "OWNER_DIRECT_TEXT_INGRESS_PROFILE",
}
STATES = {"runtime_apply": ({"PREPARED"}, "OFF", "off.json"),
          "canary_enable": ({"OFF"}, "ON", "on.json"),
          "canary_disable": ({"ON", "FAILED"}, "OFF", "off.json"),
          "runtime_rollback": ({"OFF", "FAILED"}, "ROLLED_BACK", "before.json")}


def require(condition, reason):
    if not condition:
        raise ValueError("EXISTING_RUNTIME_" + reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def private(path, *, directory=False, owner_uid=None):
    path = Path(path)
    info = path.lstat()
    require(path.is_absolute() and path == path.resolve(), "PATH_INVALID")
    require(info.st_uid == (os.geteuid() if owner_uid is None else owner_uid)
            and stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600)
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)), "PRIVATE_MODE")
    return path


def read(path):
    path = private(path)
    require(path.stat().st_size <= 16 * 1024 * 1024, "FILE_TOO_LARGE")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "DUPLICATE_FIELD")
            result[key] = value
        return result
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def write(path, value):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


class CommandRefused(ValueError):
    """Keep the bounded process result without retaining arguments or streams."""

    def __init__(self, returncode):
        super().__init__("EXISTING_RUNTIME_COMMAND_REFUSED")
        self.returncode = (returncode if type(returncode) is int
                           and -255 <= returncode <= 255 else None)


def command(arguments):
    # Capture both streams. Docker/Compose may include environment values on
    # failure; never pass their diagnostics through the operator CLI.
    result = subprocess.run([str(x) for x in arguments], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, check=False, timeout=180)
    if result.returncode != 0:
        raise CommandRefused(result.returncode)
    return result.stdout


def inspect_container(container):
    require(isinstance(container, str) and NAME.fullmatch(container), "CONTAINER_INVALID")
    rows = json.loads(command(["docker", "container", "inspect", container]))
    require(len(rows) == 1 and rows[0]["State"]["Running"], "EXISTING_CONTAINER_REQUIRED")
    return rows[0]


def identity(container):
    labels = container["Config"].get("Labels") or {}
    project = labels.get("com.docker.compose.project", "")
    service = labels.get("com.docker.compose.service", "")
    require(NAME.fullmatch(project) and NAME.fullmatch(service), "COMPOSE_IDENTITY_REQUIRED")
    return {"project": project, "service": service,
            "name": container["Name"].lstrip("/"),
            "networks": sorted(container["NetworkSettings"]["Networks"]),
            "network_mode": container["HostConfig"]["NetworkMode"]}


def compose_prefix(package, name):
    return ["docker", "compose", "--project-name", package["identity"]["project"],
            "--env-file", os.devnull, "-f", package["directory"] + "/" + name]


def escape_interpolation(value):
    if isinstance(value, str):
        return value.replace("$", "$$")
    if isinstance(value, list):
        return [escape_interpolation(x) for x in value]
    if isinstance(value, dict):
        return {k: escape_interpolation(v) for k, v in value.items()}
    return value


def unescape_interpolation(value):
    if isinstance(value, str):
        return value.replace("$$", "$")
    if isinstance(value, list):
        return [unescape_interpolation(x) for x in value]
    if isinstance(value, dict):
        return {k: unescape_interpolation(v) for k, v in value.items()}
    return value


def single_service(model, target, live):
    """Freeze existing external resource names; Compose cannot create resources."""
    service = deepcopy(model["services"][target])
    require(not service.get("secrets") and not service.get("configs"), "USE_EXPLICIT_BINDS")
    service.pop("build", None)
    service.pop("depends_on", None)
    service.pop("profiles", None)
    service.pop("env_file", None)
    service["container_name"] = live["Name"].lstrip("/")
    service["image"] = live["Image"]
    # Pin the effective image identity too, so a replacement image cannot
    # silently change the existing runtime UID through its Dockerfile default.
    service["user"] = live["Config"].get("User") or "0"
    service["pull_policy"] = "never"
    result = {"services": {target: service}, "networks": {}, "volumes": {}}
    for key in service.get("networks", {}):
        spec = model["networks"][key]
        name = spec["name"]
        require(name in live["NetworkSettings"]["Networks"], "NETWORK_MISMATCH")
        result["networks"][key] = {"name": name, "external": True}
    for volume in service.get("volumes", []):
        require(volume.get("type") in {"bind", "volume", "tmpfs"}, "VOLUME_TYPE")
        if volume["type"] == "volume":
            source = volume["source"]
            name = model["volumes"][source]["name"]
            matches = [m for m in live["Mounts"] if m.get("Destination") == volume["target"]]
            require(len(matches) == 1 and matches[0].get("Type") == "volume"
                    and matches[0].get("Name") == name, "VOLUME_MISMATCH")
            result["volumes"][source] = {"name": name, "external": True}
        elif volume["type"] == "bind":
            volume["bind"] = {**volume.get("bind", {}), "create_host_path": False}
    return result


def overlay(before, changes, image):
    require(set(changes) == {"environment", "volumes"}, "OVERLAY_FIELDS")
    require(isinstance(changes["environment"], dict)
            and set(changes["environment"]) <= ENVIRONMENT, "ENVIRONMENT_DENIED")
    require(all(isinstance(v, str) for v in changes["environment"].values()), "ENVIRONMENT_VALUE")
    result = deepcopy(before)
    service, = result["services"].values()
    service["image"] = image
    environment = service.setdefault("environment", {})
    # Existing authentication/identity/origin/transport settings are immutable.
    environment.update(changes["environment"])
    gate_policy = None
    if any(key in environment for key in (GATE_ACCESS["GID_ENV"], GATE_ACCESS["UIDS_ENV"])):
        gate_policy = GATE_ACCESS["policy"](GATE_ACCESS["from_environment"](environment))
        require(environment.get("ANDY_MAINTENANCE_GATE_DIR") == "/run/andy-maintenance", "GATE_PATH_INVALID")
        old_env = next(iter(before["services"].values())).get("environment", {})
        if GATE_ACCESS["GID_ENV"] in old_env:
            require(all(environment.get(key) == old_env.get(key) for key in
                        (GATE_ACCESS["OWNER_ENV"], GATE_ACCESS["GID_ENV"], GATE_ACCESS["UIDS_ENV"])),
                    "GATE_POLICY_CHANGED")
            require(gate_policy["group_gid"] in GATE_ACCESS["groups"](service.get("group_add", [])),
                    "GATE_GROUP_NOT_INSTALLED")
        else:
            old_groups = GATE_ACCESS["groups"](service.get("group_add", []))
            require(gate_policy["group_gid"] not in old_groups, "GATE_GROUP_COLLISION")
            service["group_add"] = [str(gid) for gid in sorted([*old_groups, gate_policy["group_gid"]])]
    require(environment.get("APP_ENV") == "production"
            and str(environment.get("CLIENT_SESSION_ENABLED", "")).lower() == "true", "IDENTITY_NOT_ACTIVE")
    previous = {v["target"] for v in service.get("volumes", [])}
    for mount in changes["volumes"]:
        require(isinstance(mount, dict) and set(mount) == {"source", "target", "read_only"}
                and type(mount["read_only"]) is bool, "MOUNT_INVALID")
        target = mount["target"]
        require(target not in previous and (target in {"/run/context-epoch", "/run/andy-maintenance"}
                or re.fullmatch(r"/run/secrets/context_[a-z_]+", target)), "MOUNT_DESTINATION")
        owner_uid = None
        if target == "/run/andy-maintenance":
            owner_uid = int(environment.get("ANDY_MAINTENANCE_GATE_UID", os.geteuid()))
        source = (GATE_ACCESS["validate_directory"](mount["source"], gate_policy)
                  if target == "/run/andy-maintenance" and gate_policy is not None else
                  private(mount["source"], directory=target in {"/run/context-epoch", "/run/andy-maintenance"}, owner_uid=owner_uid))
        require(not target.startswith("/run/secrets/") or mount["read_only"], "SECRET_MUST_BE_READ_ONLY")
        service.setdefault("volumes", []).append({"type": "bind", "source": str(source),
            "target": target, "read_only": mount["read_only"], "bind": {"create_host_path": False}})
        previous.add(target)
    require(gate_policy is None or "/run/andy-maintenance" in previous, "GATE_MOUNT_REQUIRED")
    cmd = service.get("command")
    require(isinstance(cmd, list) and cmd[:2] == ["uvicorn", "attention_router.web.app:app"]
            and "--proxy-headers" not in cmd, "API_COMMAND_INVALID")
    if "--no-proxy-headers" not in cmd:
        cmd.append("--no-proxy-headers")
    return result


def copy_private(source, destination):
    with Path(source).open("rb") as stream:
        data = stream.read(16 * 1024 * 1024 + 1)
    require(len(data) <= 16 * 1024 * 1024, "FILE_TOO_LARGE")
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def require_active_configuration(config, target):
    environment = config["services"][target]["environment"]
    require(all(str(environment.get(key, "")).lower() == "true" for key in FLAGS)
            and environment.get("OWNER_DIRECT_TEXT_INGRESS_PROFILE") == "existing_api",
            "ACTIVE_CONFIGURATION_REQUIRED")


def prepare(*, root, container, changes, artifact, archive, output, compatibility, gateway,
            maintenance_package=None):
    require(re.fullmatch(r"ghcr\.io/escossio/attention-router@sha256:[0-9a-f]{64}", artifact), "IMAGE_IMMUTABLE_REQUIRED")
    require(not output.exists() and output.is_absolute() and output.parent == output.parent.resolve(), "NEW_PACKAGE_REQUIRED")
    live = inspect_container(container)
    target = identity(live)
    labels = live["Config"]["Labels"]
    files = labels["com.docker.compose.project.config_files"].split(",")
    require(files and all(Path(p).is_absolute() and Path(p).is_file()
            and Path(p) == Path(p).resolve() for p in files), "COMPOSE_FILES_INVALID")
    args = ["docker", "compose", "--project-name", target["project"]]
    for file in files:
        args += ["-f", file]
    model = json.loads(command([*args, "config", "--format", "json"]))
    before = single_service(model, target["service"], live)
    maintenance = None
    overlay_sources = set()
    if maintenance_package is not None:
        private(maintenance_package, directory=True)
        prepared = read(maintenance_package / "package.json")
        maintenance_state = read(maintenance_package / "state.json")
        require(maintenance_state["package_sha256"] == digest(maintenance_package / "package.json")
                and maintenance_state["state"] == "PREPARED", "MAINTENANCE_PACKAGE_NOT_PREPARED")
        item, = [entry for entry in prepared["components"] if entry["component"] == "api"]
        require(item["baseline_id"] == live["Id"] and item["baseline_image"] == live["Image"]
                and item["identity"] == target, "MAINTENANCE_BASELINE_MISMATCH")
        for variant in ("before", "after"):
            path = maintenance_package / "api" / (variant + ".json")
            require(digest(path) == prepared["files"]["api/" + variant + ".json"], "MAINTENANCE_CONFIG_CHANGED")
        verify_service(live, read(maintenance_package / "api/before.json"), target["service"])
        # This is the deterministic, sealed post-bootstrap baseline. Its new
        # container ID is later bound by the install receipt, never guessed.
        before = unescape_interpolation(read(maintenance_package / "api/after.json"))
        overlay_sources = {"/app/" + name for name in item["outputs"]}
        maintenance = {"directory": str(maintenance_package),
                       "package_sha256": maintenance_state["package_sha256"]}
    source_sha = command(["git", "-C", root, "rev-parse", "HEAD"]).decode().strip()
    require(re.fullmatch(r"[0-9a-f]{40}", source_sha), "SOURCE_SHA_INVALID")
    inspector = runpy.run_path(str(root / "ops/context-canary/build_private_oci.py"))["inspect_image"]
    manifest, image = inspector(archive, source_sha, profile="existing-api", with_config=True)
    require(artifact.endswith("@" + manifest), "ARCHIVE_MISMATCH")
    compat = read(compatibility)
    require(compat.get("version") == 1 and compat.get("baseline_image") == live["Image"]
            and compat.get("schema") == "0072_context_index_fence"
            and compat.get("status") == "PASS"
            and compat.get("source_sha") == source_sha
            and re.fullmatch(r"[0-9a-f]{64}", compat.get("evidence_sha256", "")), "ROLLBACK_PROOF_REQUIRED")
    evidence = private(compat.get("evidence_file", ""))
    require(digest(evidence) == compat["evidence_sha256"], "ROLLBACK_PROOF_CHANGED")
    active = overlay(before, read(changes), image)
    require_active_configuration(active, target["service"])
    if maintenance is not None:
        # The new image already includes these hooks. Keeping the old API
        # source mount would hide the newly installed contextual composition.
        api = active["services"][target["service"]]
        api["volumes"] = [mount for mount in api.get("volumes", []) if mount["target"] not in overlay_sources]
    gateway_spec = read(gateway)
    require(set(gateway_spec) == {"source", "candidate"}, "GATEWAY_FIELDS")
    gateway_source = Path(gateway_spec["source"])
    require(gateway_source.is_absolute() and gateway_source == gateway_source.resolve()
            and gateway_source.is_file(), "GATEWAY_SOURCE_INVALID")
    private(gateway_spec["candidate"])
    off = deepcopy(active)
    for key in FLAGS:
        off["services"][target["service"]]["environment"][key] = "false"
    output.mkdir(mode=0o700)
    for name, config in (("before.json", before), ("off.json", off), ("on.json", active)):
        write(output / name, escape_interpolation(config))
    write(output / "rollback-evidence.json", compat)
    copy_private(evidence, output / "rollback-evidence.log")
    copy_private(gateway_source, output / "gateway-before.conf")
    copy_private(gateway_spec["candidate"], output / "gateway-on.conf")
    package = {"version": 1, "directory": str(output), "identity": target,
        "baseline_id": live["Id"], "baseline_image": live["Image"], "candidate_image": image,
        "sha": source_sha, "artifact": artifact, "archive": str(Path(archive).resolve()),
        "archive_sha256": digest(archive), "created_at": datetime.now(UTC).isoformat(),
        "base_files": {str(p): digest(p) for p in files},
        "gateway": {"source": str(gateway_source), "baseline_sha256": digest(gateway_source),
                    "candidate_sha256": digest(gateway_spec["candidate"])},
        "maintenance": maintenance,
        "files": {p.name: digest(p) for p in output.iterdir()},
        "secrets": {m["source"]: digest(m["source"]) for m in read(changes)["volumes"]
                    if m["target"].startswith("/run/secrets/")}}
    write(output / "package.json", package)
    write(output / "state.json", {"state": "PREPARED", "attempts": [], "package_sha256": digest(output / "package.json")})
    return {"status": "PREPARED", "package_sha256": digest(output / "package.json")}


@contextmanager
def locked(directory):
    private(directory, directory=True)
    path = directory / "operation.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        require(stat.S_IMODE(os.fstat(fd).st_mode) == 0o600, "LOCK_MODE")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("EXISTING_RUNTIME_BUSY") from None
        yield
    finally:
        os.close(fd)


def check_package(directory):
    """Verify sealed runtime artifacts without inspecting or starting services."""
    private(directory, directory=True)
    package = read(directory / "package.json")
    state = read(directory / "state.json")
    require(package["version"] == 1 and package["directory"] == str(directory), "PACKAGE_INVALID")
    require(state["package_sha256"] == digest(directory / "package.json"), "PACKAGE_CHANGED")
    for name, expected in package["files"].items():
        require(Path(name).name == name and digest(private(directory / name)) == expected, "FILE_CHANGED")
    require_active_configuration(read(directory / "on.json"), package["identity"]["service"])
    for name, expected in package["base_files"].items():
        path = Path(name)
        require(path == path.resolve() and digest(path) == expected, "INPUT_CHANGED")
    for name, expected in package["secrets"].items():
        require(digest(private(name)) == expected, "INPUT_CHANGED")
    require(digest(package["archive"]) == package["archive_sha256"], "ARCHIVE_CHANGED")
    gateway = package["gateway"]
    gateway_hash = digest(gateway["source"])
    require(gateway_hash in {gateway["baseline_sha256"], gateway["candidate_sha256"]}, "GATEWAY_CHANGED")
    # A stable OFF/PREPARED/ROLLED_BACK state must not expose the candidate
    # routes. FAILED remains ambiguous and is handled by the existing rollback.
    expected_gateway = {"PREPARED": "baseline_sha256", "OFF": "baseline_sha256",
                        "ROLLED_BACK": "baseline_sha256", "ON": "candidate_sha256"}.get(state["state"])
    if expected_gateway is not None:
        require(gateway_hash == gateway[expected_gateway], "GATEWAY_STATE_MISMATCH")
    return package, state


def review_offline_stopped_baseline(directory, *, database_directory, evidence_sha256):
    """Observe the original stopped API and custody; never start a service.

    The live container must be the exact instance from the sealed stop proof.
    This review does not prove reopened PostgreSQL admission or authorize an
    operation. The cooperative executor is intentionally unchanged.
    """
    root = Path(__file__).resolve().parents[2]
    backup = runpy.run_path(str(root / "ops/context-canary/offline_backup_evidence.py"))
    executor = runpy.run_path(str(root / "ops/context-canary/execute_offline_database.py"))
    database_directory = executor["sealed"](database_directory, directory=True)
    evidence = database_directory / "evidence.json"
    require(executor["is_digest"](evidence_sha256) and executor["digest"](evidence) == evidence_sha256,
            "OFFLINE_EVIDENCE_CHANGED")
    package, state = check_package(directory)
    require(package.get("maintenance") is None and state["state"] == "PREPARED"
            and state["attempts"] == [], "OFFLINE_RUNTIME_NOT_PREPARED")
    facts, before = backup["verify_bundle"](database_directory, helpers=executor)
    require(json.loads(executor["private_bytes"](evidence), object_pairs_hook=executor["unique_pairs"]) == facts,
            "OFFLINE_EVIDENCE_CHANGED")
    spec = backup["read_json"](database_directory / "stop-spec.json", executor)
    apis = [item for item in spec["components"] if item["component"] == "api"]
    require(len(apis) == 1, "OFFLINE_API_NOT_IN_CUSTODY")
    api = apis[0]
    require(api["baseline_id"] == package["baseline_id"]
            and api["baseline_image"] == package["baseline_image"]
            and api["identity"] == package["identity"], "OFFLINE_API_BASELINE_CHANGED")
    live, = backup["CUSTODY"]["inspect"]([api["baseline_id"]])
    stopped = backup["STOP"]["stopped_identity"](spec, live)
    require(live["Id"] == package["baseline_id"] and live["Image"] == package["baseline_image"]
            and identity(live) == package["identity"], "OFFLINE_API_IDENTITY_CHANGED")
    verify_service(live, read(directory / "before.json"), package["identity"]["service"])
    require(backup["stopped_inventory"](spec) == before["stopped"], "OFFLINE_CUSTODY_CHANGED")
    require(executor["digest"](evidence) == evidence_sha256
            and executor["digest"](database_directory / "stop-spec.json") == facts["stop_spec_sha256"]
            and executor["digest"](database_directory / "custody.json") == facts["custody_sha256"]
            and check_package(directory) == (package, state), "OFFLINE_BASELINE_INPUT_CHANGED")
    return {"status": "STOPPED_BASELINE_REVIEW_ONLY", "evidence_sha256": evidence_sha256,
            "runtime_package_sha256": state["package_sha256"],
            "stopped_api_sha256": backup["seal"](stopped),
            "stopped_inventory_sha256": before["stopped"]["stopped_sha256"],
            "database_sha256": backup["seal"](before["snapshot"]["database"]),
            "live_admission_verified": False, "runtime_authorized": False,
            "production_authorization": False}


def review_offline_fixture_handoff(directory, *, database_directory, journal_sha256):
    """Check the CI handoff against the prepared API package; no runtime action.

    A complete fixture journal cannot replace a real maintenance hold,
    operational authorization or a fresh observation of database admission.
    """
    root = Path(__file__).resolve().parents[2]
    preflight = runpy.run_path(str(root / "ops/context-canary/offline_v2_preflight.py"))
    executor = preflight["HELPERS"]
    handoff = executor["inspect_fixture_handoff"](database_directory, journal_sha256=journal_sha256)
    bound_runtime = "bound_runtime_inputs_sha256" in handoff
    prepared = preflight["prepared_inputs"](database_directory, directory,
                                            require_empty_anchor=not bound_runtime)
    if bound_runtime:
        require(handoff["bound_runtime_inputs_sha256"] == prepared["inputs_sha256"],
                "OFFLINE_HANDOFF_RUNTIME_CHANGED")
        authority = runpy.run_path(str(root / "ops/context-canary/existing_context_authority.py"))
        package, _ = check_package(directory)
        material = authority["authority_inputs"](globals(), directory, package)
        anchor = executor["sealed"](material["anchor_path"])
        require(digest(anchor) == handoff["anchor_sha256"], "OFFLINE_HANDOFF_ANCHOR_CHANGED")
    require(handoff["database_inputs_sha256"] == prepared["database_inputs_sha256"],
            "OFFLINE_HANDOFF_INPUTS_CHANGED")
    return {**handoff, "status": "OFFLINE_FIXTURE_PACKAGE_REVIEW_ONLY",
            "runtime_inputs_sha256": prepared["inputs_sha256"],
            "source_sha": prepared["source_sha"], "artifact": prepared["artifact"],
            "runtime_authority_bound": bound_runtime,
            "runtime_authorized": False, "production_authorization": False}


def check(directory):
    package, state = check_package(directory)
    live = inspect_container(package["identity"]["name"])
    require(identity(live) == package["identity"], "LIVE_IDENTITY_CHANGED")
    require(live["Image"] in {package["baseline_image"], package["candidate_image"]}, "LIVE_IMAGE_CHANGED")
    bootstrap_pending = False
    if state["state"] == "PREPARED":
        expected_id = package["baseline_id"]
        if package.get("maintenance"):
            maintenance_state, receipt = maintenance_receipt(package)
            bootstrap_pending = maintenance_state["state"] == "PREPARED"
            if not bootstrap_pending:
                expected_id = receipt["instances"]["api"]["id"]
        require(live["Id"] == expected_id and live["Image"] == package["baseline_image"], "BASELINE_CHANGED")
    expected_config = {"PREPARED": "before.json", "ROLLED_BACK": "before.json",
                       "OFF": "off.json", "ON": "on.json"}.get(state["state"])
    if expected_config:
        source = directory / expected_config
        if bootstrap_pending:
            source = Path(package["maintenance"]["directory"]) / "api/before.json"
        verify_service(live, read(source), package["identity"]["service"])
    for name in ("before.json", "off.json", "on.json"):
        command([*compose_prefix(package, name), "config", "--quiet"])
    return package, state


def maintenance_receipt(package):
    reference = package["maintenance"]
    directory = private(reference["directory"], directory=True)
    manifest, state = read(directory / "package.json"), read(directory / "state.json")
    require(digest(directory / "package.json") == reference["package_sha256"]
            == state["package_sha256"], "MAINTENANCE_PACKAGE_CHANGED")
    for name, value in manifest["files"].items():
        path = directory / name
        require(path.resolve().is_relative_to(directory) and not path.is_symlink()
                and digest(path) == value, "MAINTENANCE_INPUT_CHANGED")
    require(state["state"] in {"PREPARED", "APPLIED"}, "MAINTENANCE_NOT_INSTALLED")
    if state["state"] == "PREPARED":
        return state, None
    receipt = read(directory / "installed-receipt.json")
    require(digest(directory / "installed-receipt.json") == state.get("installed_receipt_sha256")
            and receipt["package_sha256"] == reference["package_sha256"]
            and receipt["operation"] == "maintenance_apply"
            and any(row["operation"] == "maintenance_apply" and row["status"] == "COMPLETED"
                    and row["comment_id"] == receipt["comment_id"] for row in state["attempts"]), "MAINTENANCE_RECEIPT_INVALID")
    actual = receipt["instances"]["api"]
    require(actual["image"] == package["baseline_image"] and actual["identity"] == package["identity"], "MAINTENANCE_RECEIPT_MISMATCH")
    return state, receipt


def verify_service(live, sealed, service_name):
    # The file escapes dollars for Compose; compare its resolved scalar values.
    def unescape(value):
        return value.replace("$$", "$") if isinstance(value, str) else value
    expected = sealed["services"][service_name]
    require(GATE_ACCESS["groups"](live["HostConfig"].get("GroupAdd") or [])
            == GATE_ACCESS["groups"](expected.get("group_add", [])), "LIVE_SUPPLEMENTAL_GROUPS_CHANGED")
    for source, target in (("cap_add", "CapAdd"), ("cap_drop", "CapDrop")):
        require(sorted(live["HostConfig"].get(target) or []) == sorted(expected.get(source) or []),
                "LIVE_CAPABILITIES_CHANGED")
    if "user" in expected:
        require((live["Config"].get("User") or "0") == str(expected["user"]), "LIVE_USER_CHANGED")
    current_env = dict(v.split("=", 1) for v in live["Config"].get("Env", []) if "=" in v)
    require(all(current_env.get(k) == unescape(str(v)) for k, v in expected.get("environment", {}).items()), "LIVE_ENVIRONMENT_CHANGED")
    require(live["Config"].get("Cmd") == [unescape(v) for v in expected.get("command", [])], "LIVE_COMMAND_CHANGED")
    mounts = {m["Destination"]: m for m in live.get("Mounts", [])}
    volumes = expected.get("volumes", [])
    require(set(mounts) == {m["target"] for m in volumes}, "LIVE_MOUNTS_CHANGED")
    for volume in volumes:
        actual = mounts[volume["target"]]
        require(actual["Type"] == volume["type"]
                and actual["RW"] is not bool(volume.get("read_only", False)), "LIVE_MOUNT_MODE_CHANGED")
        if volume["type"] == "bind":
            require(actual["Source"] == unescape(volume["source"]), "LIVE_MOUNT_SOURCE_CHANGED")
        elif volume["type"] == "volume":
            named = sealed.get("volumes", {}).get(volume["source"])
            require(isinstance(named, dict) and named.get("external") is True
                    and actual.get("Name") == unescape(named.get("name")),
                    "LIVE_NAMED_VOLUME_CHANGED")


def gateway_replace(package, name):
    """Replace only a sealed existing vhost; failed syntax never reaches reload."""
    source = Path(package["gateway"]["source"])
    require(digest(source) in {package["gateway"]["baseline_sha256"],
                              package["gateway"]["candidate_sha256"]}, "GATEWAY_CHANGED")
    replacement = Path(package["directory"]) / name
    previous = source.read_bytes()

    def replace(data):
        fd, temporary = tempfile.mkstemp(prefix=".andy-vhost-", dir=source.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, source)
        finally:
            Path(temporary).unlink(missing_ok=True)

    replace(replacement.read_bytes())
    try:
        command(["apachectl", "configtest"])
    except BaseException:
        replace(previous)
        raise
    command(["apachectl", "graceful"])


def authorization_ref(directory, operation, binding):
    require(operation in STATES, "OPERATION_INVALID")
    return sha256(canonical({"package": digest(directory / "package.json"), "operation": operation,
                            "maintenance": read(binding)})).hexdigest()


def join_runtime_gate(package):
    """Bind direct operational consumers to the same sealed host gate policy."""
    if not package.get("maintenance"):
        return
    reference = package["maintenance"]
    path = Path(reference["directory"]) / "package.json"
    require(digest(private(path)) == reference["package_sha256"], "MAINTENANCE_PACKAGE_CHANGED")
    maintenance = read(path)
    if maintenance.get("gate_gid") is not None:
        require(all(os.environ.get(key) == value for key, value in
                    GATE_ACCESS["environment"](maintenance).items()), "OPERATOR_GATE_CONFIGURATION_CHANGED")
        GATE_ACCESS["join_operator_group"](maintenance)


def transition_inputs(directory, state, operation):
    """Read the same state and authority prerequisites at both boundaries."""
    allowed, completed, config = STATES[operation]
    require(state["state"] in allowed, "STATE_REFUSED")
    authority_path = directory / "authority-state.json"
    authority = read(authority_path) if authority_path.exists() else None
    if operation == "canary_enable":
        require(authority is not None and authority.get("state") == "PROVISIONED"
                and authority.get("package_sha256") == state["package_sha256"], "AUTHORITY_REQUIRED")
    if operation == "runtime_rollback" and authority is not None:
        require(authority.get("state") == "DISABLED"
                and authority.get("package_sha256") == state["package_sha256"], "DISABLE_AUTHORITY_FIRST")
    return completed, config, authority


def execute(operation, *, directory, root, comment_id, binding):
    require(operation in STATES, "OPERATION_INVALID")
    with locked(directory):
        package, state = check(directory)
        if package.get("maintenance"):
            installed, _ = maintenance_receipt(package)
            require(installed["state"] == "APPLIED", "MAINTENANCE_NOT_INSTALLED")
        completed, config, authority_snapshot = transition_inputs(directory, state, operation)
        approval_ref = authorization_ref(directory, operation, binding)
        verifier = runpy.run_path(str(root / "ops/context-canary/verify_github_promotion.py"))["verify"]
        verified = verifier(comment_id, operation, root, package["artifact"],
                            archive=Path(package["archive"]), approval_ref=approval_ref,
                            return_record=True, runtime_profile="existing-api")
        require(verified["sha"] == package["sha"] and verified["oci_image_id"] == package["candidate_image"], "PROMOTION_MISMATCH")
        join_runtime_gate(package)
        from attention_router.infrastructure.maintenance_gate import configured_gate
        gate = configured_gate()
        require(gate is not None, "MAINTENANCE_REQUIRED")
        with gate.verify_maintenance_hold(read(binding)) as held:
            held()
            # Refuse stale input even if GitHub verification took a long time.
            current_package, current_state = check(directory)
            require(current_package == package and current_state == state, "TRANSITION_INPUT_CHANGED")
            require(transition_inputs(directory, current_state, operation) ==
                    (completed, config, authority_snapshot), "TRANSITION_AUTHORITY_CHANGED")
            require(authorization_ref(directory, operation, binding) == approval_ref,
                    "TRANSITION_BINDING_CHANGED")
            held()
            if operation == "canary_enable" and authority_snapshot is not None:
                receipt = authority_snapshot.get("receipt")
                if isinstance(receipt, dict) and receipt.get("status") == "OFFLINE_PROVISION_ADOPTED":
                    authority = runpy.run_path(str(root / "ops/context-canary/existing_context_authority.py"))
                    proof = authority["verify_offline_provision"](
                        directory, Path(authority_snapshot["offline_database_directory"]),
                        receipt["journal_sha256"], held=held)
                    require(all(proof[k] == receipt[k] for k in (
                        "attempt_id", "plan_sha256", "database_sha256",
                        "authority_receipt_sha256", "anchor_sha256", "custody_sha256",
                        "reopened_observation_sha256")),
                        "OFFLINE_AUTHORITY_CHANGED")
                    require(read(directory / "authority-state.json") == authority_snapshot,
                            "TRANSITION_AUTHORITY_CHANGED")
            require(not any(a["comment_id"] == comment_id for a in state["attempts"]), "APPROVAL_ALREADY_USED")
            state["state"] = "IN_PROGRESS"
            state["attempts"].append({"operation": operation, "comment_id": comment_id,
                                      "approval_ref": approval_ref, "status": "STARTED"})
            write(directory / "state.json", state)
            try:
                if operation == "runtime_rollback":
                    # Reversal preserves schema/authority/history. There is no
                    # downgrade/delete operation anywhere in this executor.
                    require(read(directory / "rollback-evidence.json")["status"] == "PASS", "ROLLBACK_PROOF_REQUIRED")
                    live = inspect_container(package["identity"]["name"])
                    env = dict(v.split("=", 1) for v in live["Config"].get("Env", []) if "=" in v)
                    require(env.get("OWNER_DIRECT_TEXT_QUERY_ENABLED", "false").lower() == "false", "DISABLE_CANARY_FIRST")
                    require(digest(package["gateway"]["source"]) == package["gateway"]["baseline_sha256"], "CLOSE_GATEWAY_FIRST")
                if operation == "canary_disable":
                    gateway_replace(package, "gateway-before.conf")
                command([*compose_prefix(package, config), "up", "-d", "--no-deps", "--no-build",
                         "--pull", "never", package["identity"]["service"]])
                held()
                live = inspect_container(package["identity"]["name"])
                expected = package["baseline_image"] if operation == "runtime_rollback" else package["candidate_image"]
                require(live["Image"] == expected and identity(live) == package["identity"], "POSTCONDITION_FAILED")
                verify_service(live, read(directory / config), package["identity"]["service"])
                if operation == "canary_enable":
                    gateway_replace(package, "gateway-on.conf")
                    held()
                state["state"] = completed
                state["attempts"][-1]["status"] = "COMPLETED"
            except BaseException:
                state["state"] = "FAILED"
                state["attempts"][-1]["status"] = "UNCONFIRMED"
                write(directory / "state.json", state)
                raise
            write(directory / "state.json", state)
    return {"status": completed, "admission": "HELD", "schema": "UNCHANGED"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("prepare")
    for name in ("container", "artifact"):
        make.add_argument("--" + name, required=True)
    for name in ("changes", "archive", "output", "compatibility", "gateway"):
        make.add_argument("--" + name, required=True, type=Path)
    make.add_argument("--maintenance-package", type=Path)
    probe = commands.add_parser("check")
    probe.add_argument("directory", type=Path)
    ref = commands.add_parser("authorization-ref")
    ref.add_argument("operation", choices=STATES)
    ref.add_argument("directory", type=Path)
    ref.add_argument("--binding", type=Path, required=True)
    for action in STATES:
        item = commands.add_parser(action)
        item.add_argument("directory", type=Path)
        item.add_argument("--comment-id", type=int, required=True)
        item.add_argument("--binding", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    try:
        if args.action == "prepare":
            result = prepare(root=root, **{k: v for k, v in vars(args).items() if k != "action"})
        elif args.action == "check":
            _, state = check(args.directory)
            result = {"status": "CHECK_ONLY", "state": state["state"], "authorized": False}
        elif args.action == "authorization-ref":
            check(args.directory)
            result = {"approval_ref": authorization_ref(args.directory, args.operation, args.binding)}
        else:
            result = execute(args.action, directory=args.directory, root=root,
                             comment_id=args.comment_id, binding=args.binding)
        print(json.dumps(result, sort_keys=True))
    except Exception:
        # Even driver/Compose/JSON exceptions can include credentials.
        parser.exit(1, "EXISTING_RUNTIME_REFUSED\n")


if __name__ == "__main__":
    main()
