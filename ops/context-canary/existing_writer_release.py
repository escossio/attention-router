"""Authorized maintenance bootstrap on the existing seven Compose writer services.

Preparation is read-only against Docker and writes a sealed private package.
Apply freezes the exact old instances before an independent custody probe,
then uses bound graceful signals and the same images with maintenance overlays.
No database mutation, kill fallback, lease reset, forced retry or new network.
"""

import argparse
import ast
from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import time

import yaml


ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("existing_runtime_release")
writers = load("existing_writers")
worker_stop = load("existing_worker_stop")
gate_access = load("existing_gate_access")
failure_receipt = load("existing_failure_receipt")
require = runtime.require
read, write, command = runtime.read, runtime.write, runtime.command
GATE_TARGET = "/run/andy-maintenance"


def source_digest(root):
    # Read the existing runner's literal manifest without importing application
    # settings, opening its DB machinery, or inventing test credentials.
    tree = ast.parse((root / "ops/context-canary/release_schema.py").read_text())
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == "FILES" for t in node.targets))
    files = ast.literal_eval(assignment.value)
    result = sha256()
    for name in files:
        result.update(name.encode())
        result.update(bytes.fromhex(runtime.digest(root / name)))
    return result.hexdigest()


def _uid(live):
    raw = live["Config"].get("User") or "0"
    require(re.fullmatch(r"[0-9]+(?::[0-9]+)?", raw), "NUMERIC_RUNTIME_UID_REQUIRED")
    return int(raw.split(":")[0])


def _prefix(package, item, variant):
    return ["docker", "compose", "--project-name", item["identity"]["project"],
            "--env-file", os.devnull, "-f",
            str(Path(package["directory"]) / item["component"] / (variant + ".json"))]


def _mount(model, target, source, *, read_only):
    service, = model["services"].values()
    volumes = service.setdefault("volumes", [])
    volumes[:] = [v for v in volumes if v["target"] != target]
    volumes.append({"type": "bind", "source": str(source), "target": target,
                    "read_only": read_only, "bind": {"create_host_path": False}})


def _maestro_config(config_files, live, folder):
    """Resolve the existing parameterized template from its actual instance.

    No address allocation or new secret file: mount sources and allocated
    network identity come from Docker, and effective environment stays private.
    """
    require(len(config_files) == 1, "MAESTRO_COMPOSE_LAYOUT_CHANGED")
    model = yaml.safe_load(Path(config_files[0]).read_text())
    service_name = runtime.identity(live)["service"]
    require(set(model["services"]) == {service_name}, "MAESTRO_SERVICE_LAYOUT_CHANGED")
    networks = live["NetworkSettings"]["Networks"]
    require(len(networks) == 1, "MAESTRO_NETWORK_LAYOUT_CHANGED")
    network, network_state = next(iter(networks.items()))
    mounts = {v["Destination"]: v["Source"] for v in live["Mounts"] if v["Type"] == "bind"}
    values = {"MAESTRO_IMAGE": live["Image"], "MAESTRO_NETWORK_NAME": network,
              "MAESTRO_RESERVED_IP": network_state["IPAddress"],
              "MAESTRO_CERT_HOST_FILE": mounts["/run/tls/server.crt"],
              "MAESTRO_KEY_HOST_FILE": mounts["/run/tls/server.key"],
              "MAESTRO_DATABASE_URL_HOST_FILE": mounts["/run/secrets/database_url"]}
    service = model["services"][service_name]
    service.pop("env_file", None)
    service["environment"] = dict(value.split("=", 1) for value in live["Config"]["Env"])

    def resolve(value):
        if isinstance(value, str):
            def replace(match):
                require(match[1] in values, "MAESTRO_TEMPLATE_UNKNOWN_INPUT")
                return values[match[1]]
            return re.sub(r"\$\{([A-Z_]+)(?::\?[^}]*)?\}", replace, value)
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        return value

    resolved = folder / "effective-source.json"
    write(resolved, runtime.escape_interpolation(resolve(model)))
    return json.loads(command(["docker", "compose", "--project-name",
        runtime.identity(live)["project"], "--env-file", os.devnull,
        "-f", resolved, "config", "--format", "json"]))


def prepare(*, root, inventory, gate_directory, output, database_container, legacy_worker_id=None, gate_gid=None):
    """Inventory is a private component→existing-container mapping, never printed."""
    require(set(inventory) == set(writers.COMPONENTS), "WRITER_INVENTORY_INCOMPLETE")
    require(len(set(inventory.values())) == len(inventory), "WRITER_INSTANCE_DUPLICATED")
    require(output.is_absolute() and not output.exists(), "NEW_PACKAGE_REQUIRED")
    require(gate_directory.is_absolute() and not gate_directory.exists(), "NEW_GATE_REQUIRED")
    if gate_gid is not None:
        gate_access.validate_allocation(gate_gid, command)
    output.mkdir(mode=0o700)
    sha = command(["git", "-C", root, "rev-parse", "HEAD"]).decode().strip()
    package = {"version": 1, "directory": str(output), "sha": sha,
               "source_digest": source_digest(root), "gate_directory": str(gate_directory),
               "gate_uid": None, "components": [], "files": {}, "participants": []}
    database = runtime.inspect_container(database_container)
    package["database_container_id"] = database["Id"]
    uids = set()
    for component, container in sorted(inventory.items()):
        live = runtime.inspect_container(container)
        require(not live["State"].get("Paused"), "BASELINE_ALREADY_PAUSED")
        ident = runtime.identity(live)
        folder = output / component
        folder.mkdir(mode=0o700)
        labels = live["Config"]["Labels"]
        config_files = labels["com.docker.compose.project.config_files"].split(",")
        args = ["docker", "compose", "--project-name", ident["project"],
                "--project-directory", labels["com.docker.compose.project.working_dir"]]
        for name in config_files:
            require(Path(name).is_absolute() and Path(name).is_file(), "COMPOSE_SOURCE_MISSING")
            args += ["-f", name]
        model = (_maestro_config(config_files, live, folder) if component == "maestro"
                 else json.loads(command([*args, "config", "--format", "json"])))
        before = runtime.single_service(model, ident["service"], live)
        if before["services"][ident["service"]].get("command") is None:
            # Pin the image's effective default instead of treating null as an
            # empty command when recreating the same immutable image.
            before["services"][ident["service"]]["command"] = live["Config"]["Cmd"]
        # Compare resolved configuration before recording any operational action.
        runtime.verify_service(live, runtime.escape_interpolation(before), ident["service"])
        sources = folder / "sources"
        hashes = {}
        for name in writers.COMPONENTS[component]:
            destination = "/runner.py" if name == "runner.py" else "/app/" + name
            data = command(["docker", "exec", live["Id"], "cat", destination])
            path = sources / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o600)
            hashes[name] = sha256(data).hexdigest()
        uid = _uid(live)
        uids.add(uid)
        manifest = writers.build_overlay(component=component, sources=sources,
            expected_hashes=hashes, output=folder / "overlay", root=root, runtime_uid=uid)
        after = deepcopy(before)
        service = after["services"][ident["service"]]
        require("ANDY_MAINTENANCE_GATE_DIR" not in service.get("environment", {}), "BASELINE_ALREADY_ENROLLED")
        require(GATE_TARGET not in {volume["target"] for volume in service.get("volumes", [])},
                "MAINTENANCE_MOUNT_COLLISION")
        for name in manifest["files"]:
            destination = "/runner.py" if name == "runner.py" else "/app/" + name
            _mount(after, destination, folder / "overlay" / name, read_only=True)
        _mount(after, GATE_TARGET, gate_directory, read_only=False)
        env = service.setdefault("environment", {})
        env["ANDY_MAINTENANCE_GATE_DIR"] = GATE_TARGET
        active = set(writers.PARTICIPANTS[component])
        for key, participant in (("WHATSAPP_VOICE_BACKFILL_ENABLED", "voice-backfill"),
                                 ("GOOGLE_CONTACTS_ENABLED", "contacts-cycle"),
                                 ("CONVERSATION_CONTEXT_ENABLED", "conversation-context-cycle")):
            if str(env.get(key, "false")).lower() == "true":
                active.add(participant)
        package["participants"] += sorted(active)
        item = {"component": component, "identity": ident, "baseline_id": live["Id"],
                "baseline_image": live["Image"], "runtime_uid": uid,
                "sources": hashes, "outputs": manifest["files"],
                "compose_inputs": {name: runtime.digest(name) for name in config_files}}
        if component == "worker" and legacy_worker_id is not None:
            package["legacy_worker_transition"] = worker_stop.legacy_profile(
                live, hashes[worker_stop.SOURCE], legacy_worker_id)
        package["components"].append(item)
        write(folder / "inspect-before.json", live)
        write(folder / "before.json", runtime.escape_interpolation(before))
        write(folder / "after.json", runtime.escape_interpolation(after))
    require(len(uids - {0}) <= 1, "SHARED_GATE_UID_UNSUPPORTED")
    package["gate_uid"] = next(iter(uids - {0}), 0)
    package["participants"] = sorted(set(package["participants"]))
    if gate_gid is not None:
        package.update(gate_gid=gate_gid, gate_allowed_uids=sorted(uids | {0}))
    gate_environment = gate_access.environment(package, directory=GATE_TARGET)
    for item in package["components"]:
        path = output / item["component"] / "after.json"
        after = read(path)
        service = after["services"][item["identity"]["service"]]
        service["environment"].update(gate_environment)
        if gate_gid is not None:
            current = gate_access.groups(service.get("group_add", []))
            require(gate_gid not in current, "GATE_GROUP_ALREADY_ASSIGNED")
            service["group_add"] = [str(gid) for gid in sorted([*current, gate_gid])]
        write(path, after)
    for path in sorted(output.rglob("*")):
        if path.is_file():
            package["files"][str(path.relative_to(output))] = runtime.digest(path)
    write(output / "package.json", package)
    write(output / "state.json", {"state": "PREPARED", "package_sha256": runtime.digest(output / "package.json"), "attempts": []})
    return {"status": "PREPARED", "instances": len(package["components"]),
            "package_sha256": runtime.digest(output / "package.json")}


def check(directory):
    runtime.private(directory, directory=True)
    package, state = read(directory / "package.json"), read(directory / "state.json")
    require(package["version"] == 1 and package["directory"] == str(directory), "PACKAGE_INVALID")
    require(state["package_sha256"] == runtime.digest(directory / "package.json"), "PACKAGE_CHANGED")
    gate_access.policy(package)
    database = runtime.inspect_container(package["database_container_id"])
    require(database["Id"] == package["database_container_id"], "DATABASE_IDENTITY_CHANGED")
    for name, expected in package["files"].items():
        path = directory / name
        require(path.resolve().is_relative_to(directory) and not path.is_symlink()
                and runtime.digest(path) == expected, "WRITER_PACKAGE_CHANGED")
    installed = None
    if state["state"] == "APPLIED":
        receipt_path = directory / "installed-receipt.json"
        require(runtime.digest(receipt_path) == state.get("installed_receipt_sha256"), "INSTALL_RECEIPT_CHANGED")
        installed = read(receipt_path)
        require(installed["package_sha256"] == state["package_sha256"], "INSTALL_RECEIPT_MISMATCH")
    for item in package["components"]:
        for path, expected in item["compose_inputs"].items():
            require(runtime.digest(path) == expected, "WRITER_COMPOSE_INPUT_CHANGED")
        live = runtime.inspect_container(item["identity"]["name"])
        require(runtime.identity(live) == item["identity"]
                and live["Image"] == item["baseline_image"], "WRITER_IDENTITY_CHANGED")
        if state["state"] == "PREPARED":
            require(live["Id"] == item["baseline_id"], "WRITER_BASELINE_CHANGED")
            if item["component"] == "worker" and package.get("legacy_worker_transition"):
                worker_stop.validate_legacy(package, live)
            variant = "before"
        elif state["state"] == "APPLIED":
            require(live["Id"] == installed["instances"][item["component"]]["id"], "INSTALLED_INSTANCE_CHANGED")
            variant = "after"
        else:
            continue
        runtime.verify_service(live, read(directory / item["component"] / (variant + ".json")), item["identity"]["service"])
        expected_sources = (item["sources"] if variant == "before" else
                            {name: hashes["after"] for name, hashes in item["outputs"].items()})
        for name, expected in expected_sources.items():
            target = "/runner.py" if name == "runner.py" else "/app/" + name
            require(command(["docker", "exec", live["Id"], "sha256sum", target]).decode().split()[0]
                    == expected, "WRITER_LIVE_SOURCE_CHANGED")
        command([*_prefix(package, item, variant), "config", "--quiet"])
    return package, state


def approval_ref(directory, operation):
    require(operation in {"maintenance_apply", "maintenance_rollback"}, "OPERATION_INVALID")
    return sha256(runtime.canonical({"package": runtime.digest(directory / "package.json"),
                                    "operation": operation})).hexdigest()


def custody(package, inspections, *, recorder=None):
    probe_path = ROOT / "ops/context-canary/existing_writer_custody.py"
    require(probe_path.is_file(), "CUSTODY_IMPLEMENTATION_REQUIRED")
    return runpy.run_path(str(probe_path))["probe"](package, inspections, recorder=recorder)


def custody_stopped(package, inspections, *, recorder=None):
    probe_path = ROOT / "ops/context-canary/existing_writer_custody.py"
    require(probe_path.is_file(), "CUSTODY_IMPLEMENTATION_REQUIRED")
    return runpy.run_path(str(probe_path))["probe_stopped"](package, inspections, recorder=recorder)


def freeze_and_prove(package, *, custody_probe=custody, recorder=None):
    """Freeze first; a pre-freeze idle sample is never sufficient custody proof."""
    frozen = []
    if recorder is not None:
        recorder.enter("freeze")
    try:
        for item in package["components"]:
            live = runtime.inspect_container(item["identity"]["name"])
            if recorder is not None:
                recorder.observe(rows=[live])
            require(not live["State"].get("Paused"), "WRITER_ALREADY_PAUSED")
            require(live["Id"] == package["current_instance_ids"][item["component"]]
                    and runtime.identity(live) == item["identity"]
                    and live["Image"] == item["baseline_image"], "WRITER_CHANGED_BEFORE_FREEZE")
            command(["docker", "pause", live["Id"]])
            frozen.append(live["Id"])
        inspections = [runtime.inspect_container(cid) for cid in frozen]
        require(all(v["State"].get("Paused") for v in inspections), "WRITER_FREEZE_FAILED")
        if recorder is not None:
            recorder.enter("initial_custody")
            recorder.observe(rows=inspections)
        proof = (custody_probe(package, inspections, recorder=recorder) if custody_probe is custody
                 else custody_probe(package, inspections))
        require(isinstance(proof, dict) and proof.get("safe") is True
                and proof.get("container_ids") == sorted(frozen)
                and proof.get("package_sha256") == package["package_sha256"], "CUSTODY_PROOF_REFUSED")
        # A separate producer or transaction can invalidate a precheck. The
        # probe owns PostgreSQL exclusion/custody through the freeze boundary.
        return inspections, proof
    except BaseException as exc:
        if recorder is not None:
            recorder.record(exc)
        for cid in reversed(frozen):
            try:
                command(["docker", "unpause", cid])
            except Exception:
                # Continue restoring other unchanged instances; caller records
                # uncertainty and never replaces any service after this error.
                pass
        raise


def _terminate_frozen(inspections, *, package, directory, comment_id, timeout=30, recorder=None):
    probe = runpy.run_path(str(ROOT / "ops/context-canary/existing_writer_custody.py"))
    path = directory / "stop-attempt.json"
    require(not path.exists(), "STOP_ATTEMPT_ALREADY_EXISTS")
    package["stop_authority"] = {"comment_id": comment_id,
        "attempt_id": recorder.context["attempt_id"] if recorder is not None else secrets.token_hex(16)}
    package["stop_evidence"] = {"package_sha256": package["package_sha256"],
                                **package["stop_authority"], "signals": []}
    def transition(spec, before, after):
        write(directory / "worker-transition-custody.json", probe["probe_worker_stopped"](spec, before, after, recorder=recorder))
    return worker_stop.terminate(package, inspections, command=command, inspect=lambda ids: probe["inspect"](ids, recorder=recorder),
        transition_probe=transition, persist=lambda receipt: write(path, receipt),
        monotonic=time.monotonic, sleep=time.sleep, timeout=timeout, recorder=recorder)


def execute(operation, *, directory, root, comment_id, custody_probe=custody,
            stopped_probe=custody_stopped):
    require(operation in {"maintenance_apply", "maintenance_rollback"}, "OPERATION_INVALID")
    with runtime.locked(directory):
        package, state = check(directory)
        require(state["state"] == ("PREPARED" if operation == "maintenance_apply" else "APPLIED"), "STATE_REFUSED")
        require(not any(x["comment_id"] == comment_id for x in state["attempts"]), "APPROVAL_ALREADY_USED")
        verified = runpy.run_path(str(root / "ops/context-canary/verify_github_promotion.py"))["verify"](
            comment_id, operation, root, package["source_digest"],
            approval_ref=approval_ref(directory, operation), return_record=True)
        require(verified["sha"] == package["sha"] and source_digest(root) == package["source_digest"], "PROMOTION_MISMATCH")
        check(directory)
        recorder = failure_receipt.Recorder.from_context(directory, phase=operation,
            package_sha256=state["package_sha256"], comment_id=comment_id)
        return _execute_prepared_transition(operation, package=package, state=state,
            directory=directory, comment_id=comment_id, recorder=recorder,
            custody_probe=custody_probe, stopped_probe=stopped_probe)


def _gate_action(gate, recorder, action):
    try:
        return action()
    except BaseException as exc:
        # This fresh read is diagnostic only: never retry the refused action.
        # If unavailable, preserve the original guard without fabricated counts.
        try:
            observed = gate.status()
            recorder.observe(counts={"active": observed["active"], "uncertain": observed["uncertain"],
                                     "missing": len(observed["missing"])},
                             observation_basis="AFTER_GATE_REFUSAL")
        except Exception:
            pass
        recorder.record(exc)
        raise


def _persist_transition_state(directory, state, recorder):
    """A failed journal write cannot return operational success or be retried."""
    try:
        write(directory / "state.json", state)
    except BaseException as exc:
        recorder.enter("journal")
        try:
            recorder.record(exc)
        finally:
            raise failure_receipt.ReceiptError() from None


def _execute_prepared_transition(operation, *, package, state, directory, comment_id,
                                 recorder, custody_probe=custody, stopped_probe=custody_stopped):
    """Mechanism shared with isolated CI; public execute retains real approval.

    This internal seam neither verifies nor grants production authorization.
    Its caller must hold the package lock and finish the approval boundary.
    """
    recorder.enter("preflight")
    try:
        if operation == "maintenance_apply" and package.get("gate_gid") is not None:
            gate_access.validate_allocation(package["gate_gid"], command)
        # Prove process membership before freezing or stopping any writer. The
        # unused-GID check must precede this process-local membership change.
        gate_access.join_operator_group(package)
        package = {**package, "package_sha256": state["package_sha256"],
                   "current_instance_ids": {item["component"]:
                       runtime.inspect_container(item["identity"]["name"])["Id"]
                       for item in package["components"]}}
        package["components"] = [{**item, "baseline_id": package["current_instance_ids"][item["component"]]}
                                 for item in package["components"]]
    except BaseException as exc:
        recorder.record(exc)
        raise
    state["state"] = "IN_PROGRESS"
    state["attempts"].append({"operation": operation, "comment_id": comment_id,
                              "status": "STARTED", "attempt_id": recorder.context["attempt_id"], "started_at": datetime.now(UTC).isoformat()})
    _persist_transition_state(directory, state, recorder)
    try:
        inspections, proof = freeze_and_prove(package, custody_probe=custody_probe, recorder=recorder)
        write(directory / "custody-proof.json", proof)
        if proof.get("schema") != "0067_vector_lock_order":
            # Uninstalling maintenance after authority/fence activation is
            # not operational rollback. Keep those hooks with schema0072;
            # the separate API rollback turns its query OFF and retains data.
            recorder.record(ValueError("EXISTING_RUNTIME_MAINTENANCE_REQUIRES_BASELINE_SCHEMA"))
            for live in inspections:
                command(["docker", "unpause", live["Id"]])
            raise ValueError("EXISTING_RUNTIME_MAINTENANCE_REQUIRES_BASELINE_SCHEMA")
        _terminate_frozen(inspections, package=package, directory=directory, comment_id=comment_id, recorder=recorder)
        recorder.enter("final_custody")
        stopped = [json.loads(command(["docker", "inspect", v["Id"]]))[0] for v in inspections]
        recorder.observe(rows=stopped)
        proof = (stopped_probe(package, stopped, recorder=recorder) if stopped_probe is custody_stopped
                 else stopped_probe(package, stopped))
        require(proof.get("safe") is True and proof.get("package_sha256") == package["package_sha256"]
                and proof.get("container_ids") == sorted(v["Id"] for v in inspections),
                "POST_STOP_CUSTODY_REFUSED")
        write(directory / "stopped-custody-proof.json", proof)
        from attention_router.infrastructure.maintenance_gate import MaintenanceGate
        recorder.enter("gate_initialize")
        gate_policy = gate_access.policy(package)
        gate = MaintenanceGate(package["gate_directory"], **gate_policy)
        if operation == "maintenance_apply":
            gate = MaintenanceGate.initialize(package["gate_directory"], package["participants"],
                                              **gate_policy)
            # Closed BEFORE instrumented instances start. No new claim can
            # be made while the remaining services are being replaced.
            window = gate.request_drain()["window"]
        else:
            require(gate.status()["active"] == 0 and gate.status()["uncertain"] == 0,
                    "MAINTENANCE_NOT_DRAINED")
            window = gate.status()["window"]
        variant = "after" if operation == "maintenance_apply" else "before"
        for item in package["components"]:
            recorder.enter("overlay_install", item["component"])
            command([*_prefix(package, item, variant), "up", "-d", "--no-deps", "--no-build",
                     "--pull", "never", item["identity"]["service"]])
            live = runtime.inspect_container(item["identity"]["name"])
            require(live["Image"] == item["baseline_image"] and runtime.identity(live) == item["identity"], "WRITER_POSTCONDITION_FAILED")
            runtime.verify_service(live, read(directory / item["component"] / (variant + ".json")), item["identity"]["service"])
        if operation == "maintenance_apply":
            recorder.enter("gate_drain")
            _gate_action(gate, recorder, lambda: gate.wait_drained(window, 30))
            recorder.enter("gate_hold")
            hold = _gate_action(gate, recorder, lambda: gate.claim_maintenance(window))
            write(directory / "maintenance-binding.json", {
                "gate_id": gate.status()["gate_id"], "window": window, "hold": hold,
                "participants": package["participants"],
            })
            receipt_path = directory / "installed-receipt.json"
            require(not receipt_path.exists(), "INSTALL_RECEIPT_ALREADY_EXISTS")
            instances = {}
            for item in package["components"]:
                current = runtime.inspect_container(item["identity"]["name"])
                instances[item["component"]] = {"id": current["Id"], "image": current["Image"],
                                                 "identity": runtime.identity(current)}
            write(receipt_path, {"version": 1, "package_sha256": state["package_sha256"],
                "operation": operation, "comment_id": comment_id, "instances": instances})
            state["installed_receipt_sha256"] = runtime.digest(receipt_path)
        state["state"] = "APPLIED" if operation == "maintenance_apply" else "ROLLED_BACK"
        state["attempts"][-1]["status"] = "COMPLETED"
    except BaseException as exc:
        # Persist the origin before journaling or any recovery; storage refusal
        # retains FAILED and cannot become an invitation to retry.
        try:
            reference = recorder.record(exc)
            state["attempts"][-1]["failure_ref"] = reference
        finally:
            state["state"] = "FAILED"
            state["attempts"][-1]["status"] = "UNCONFIRMED"
            _persist_transition_state(directory, state, recorder)
        raise
    else:
        _persist_transition_state(directory, state, recorder)
    return {"status": state["state"], "schema": "UNCHANGED"}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "check", "maintenance_apply", "maintenance_rollback"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--gate-directory", type=Path)
    parser.add_argument("--database-container")
    parser.add_argument("--legacy-worker-id", help="Explicit sealed legacy instance for the certified INT transition")
    parser.add_argument("--gate-gid", type=int, help="Explicit unused numeric group, sealed for all gate consumers")
    parser.add_argument("--github-comment-id", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "prepare":
            require(args.inventory is not None and args.gate_directory is not None
                    and args.database_container is not None, "PREPARE_INPUTS_REQUIRED")
            result = prepare(root=args.root, inventory=read(args.inventory),
                             gate_directory=args.gate_directory, output=args.package,
                             database_container=args.database_container, legacy_worker_id=args.legacy_worker_id,
                             gate_gid=args.gate_gid)
        elif args.action == "check":
            check(args.package)
            result = {"status": "CHECK_ONLY_NO_MUTATION"}
        else:
            require(args.github_comment_id is not None, "APPROVAL_REQUIRED")
            result = execute(args.action, directory=args.package, root=args.root,
                             comment_id=args.github_comment_id)
    except failure_receipt.ReceiptError:
        raise SystemExit(failure_receipt.PERSISTENCE_EXIT) from None
    except Exception:
        raise SystemExit("EXISTING_WRITER_RELEASE_REFUSED") from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
