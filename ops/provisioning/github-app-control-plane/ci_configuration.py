"""Read-only configuration gate for explicit distributed CI."""
import json
import os
from pathlib import Path
import re
import sqlite3

from ci_job_lifecycle import Uncertain

CAPABILITIES = {
    ("attention-router", "python"): "ci-attention-router-python",
    ("attention-router", "transport"): "ci-attention-router-transport",
    ("attention-router", "docker"): "ci-attention-router-docker",
    ("attention-router", "postgres"): "postgres-worker",
    ("andy-android", "android"): "ci-andy-android-android",
}


def require(condition, code):
    if not condition:
        raise Uncertain(code)


def check_config(path, project, suite, workers):
    """Pure configuration preflight; no SSH, registry mutations or claims."""
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        require(len(raw) <= 1024 * 1024, "CI_CONFIG_SIZE")
        config = json.loads(raw)
        require(bool(workers) and len(set(workers)) == len(workers), "CI_CONFIG_WORKERS")
        for host in workers:
            worker = config["workers"][host]
            require(bool(re.fullmatch(r"[0-9a-f]{64}", worker["runner_sha256"])), "CI_CONFIG_RUNNER")
            if suite == "transport":
                node = worker["node_bin_dir"]
                require(node.startswith("/") and not any(c in node for c in "\n\r:"), "CI_CONFIG_NODE")
            if host in {"ci03", "ci04"}:
                parent = config["notebook_capacity_host"]
                require(bool(parent) and parent not in {"ci03", "ci04"}, "CI_CONFIG_PARENT")
                policy = config["notebook_budget"]
                profile = policy["suites"][f"{project}:{suite}"]
                values = (profile["memory_kib"], profile["disk_kib"],
                          policy["max_reserved_memory_kib"], policy["max_reserved_disk_kib"],
                          policy["min_unreserved_memory_kib"])
                require(all(type(v) is int and v > 0 for v in values), "CI_CONFIG_PROFILE")
                memory, disk, max_memory, max_disk, unreserved = values
                require(memory <= max_memory and disk <= max_disk and unreserved >= 1024**2,
                        "CI_CONFIG_BUDGET")
        require(suite != "postgres" or tuple(workers) == ("ci03",), "CI_CONFIG_POSTGRES")
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise Uncertain("CI_CONFIG_INVALID_OR_UNAVAILABLE") from None



def effective_preflight(manager, repository, suite):
    """No claims, check creation, intents, SSH or registry writes.

    Legacy mode retains existing behavior. The explicit gate checks every
    enabled worker profile, independently of transient readiness.
    """
    try:
        explicit = manager.explicit_policy()
    except (OSError, sqlite3.Error):
        raise Uncertain("CI_CONFIG_REGISTRY_UNAVAILABLE") from None
    if not explicit:
        return
    project = repository.removeprefix("escossio/")
    require(repository == "escossio/" + project, "CI_CONFIG_REPOSITORY")
    capability = CAPABILITIES.get((project, suite))
    require(capability is not None, "CI_CONFIG_SUITE")
    try:
        with sqlite3.connect(manager.registry_path().resolve().as_uri() + "?mode=ro",
                             uri=True, timeout=1) as db:
            workers = [row[0] for row in db.execute(
                "SELECT h.host_id FROM hosts h JOIN host_capabilities c ON h.host_id=c.host_id "
                "WHERE h.enabled=1 AND c.capability=? ORDER BY h.host_id", (capability,))]
    except (OSError, sqlite3.Error):
        raise Uncertain("CI_CONFIG_REGISTRY_UNAVAILABLE") from None
    check_config(os.getenv("ANDY_CI_SUITE_CONFIG", ""), project, suite, workers)


def bind_provisioned_config(path):
    """Manual CLI may name the same provisioned profile used by the daemon.

    Never override a configured context, infer a path, or synthesize a profile.
    Deployment must provide this path through its approved configuration.
    """
    if path is None:
        return
    configured = os.getenv("ANDY_CI_SUITE_CONFIG")
    candidate = Path(path)
    require(candidate.is_absolute(), "CI_CONFIG_PATH_NOT_ABSOLUTE")
    if configured:
        require(Path(configured).resolve() == candidate.resolve(), "CI_CONFIG_CONTEXT_MISMATCH")
    os.environ["ANDY_CI_SUITE_CONFIG"] = str(candidate)
