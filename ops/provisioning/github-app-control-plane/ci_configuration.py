"""Read-only configuration gate for explicit distributed CI."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess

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


MAX_CONFIG = 1024 * 1024
DAEMONS = ("andy-github-distributed-postgres", "andy-github-distributed-shadow-ci")


def read_profile(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_CONFIG + 1)
    require(len(raw) <= MAX_CONFIG, "CI_CONFIG_SIZE")
    return raw


def profile_identity(path):
    try:
        resolved = Path(path).resolve(strict=True)
        require(resolved.is_absolute() and resolved.is_file(), "CI_CONFIG_PATH_NOT_ABSOLUTE")
        return str(resolved), hashlib.sha256(read_profile(resolved)).hexdigest()
    except (OSError, RuntimeError, ValueError):
        raise Uncertain("CI_CONFIG_IDENTITY_UNAVAILABLE") from None


def daemon_profile_identity():
    """Read only the single required key; never emit private path or environment."""
    def pid(unit):
        result = subprocess.run(
            ["systemctl", "show", "--property=MainPID", "--value", unit],
            capture_output=True, text=True, timeout=2, check=True,
        )
        value = int(result.stdout.strip())
        require(value > 1, "CI_CONFIG_DAEMON_UNAVAILABLE")
        return value

    try:
        observed = []
        for unit in DAEMONS:
            first = pid(unit)
            stat = Path(f"/proc/{first}/stat").read_bytes()
            with Path(f"/proc/{first}/environ").open("rb") as stream:
                raw = stream.read(MAX_CONFIG + 1)
            require(len(raw) <= MAX_CONFIG, "CI_CONFIG_DAEMON_UNAVAILABLE")
            key = b"ANDY_CI_SUITE_CONFIG="
            values = [item[len(key):] for item in raw.split(b"\0") if item.startswith(key)]
            require(len(values) == 1 and values[0].startswith(b"/"), "CI_CONFIG_DAEMON_UNAVAILABLE")
            identity = profile_identity(os.fsdecode(values[0]))
            # Start time is stable even if mutable process accounting changes.
            start = stat.rsplit(b")", 1)[1].split()[19]
            require(pid(unit) == first and
                    Path(f"/proc/{first}/stat").read_bytes().rsplit(b")", 1)[1].split()[19] == start,
                    "CI_CONFIG_DAEMON_DRIFT")
            observed.append(identity)
        require(observed[0] == observed[1], "CI_CONFIG_DAEMON_DRIFT")
        require(profile_identity(observed[0][0]) == observed[0], "CI_CONFIG_DAEMON_DRIFT")
        return observed[0]
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        raise Uncertain("CI_CONFIG_DAEMON_UNAVAILABLE") from None


def check_config(path, project, suite, workers):
    """Pure configuration preflight; no SSH, registry mutations or claims."""
    try:
        raw = read_profile(path)
        expected = os.getenv("ANDY_CI_VERIFIED_PROFILE_SHA256")
        if expected:
            require(hashlib.sha256(raw).hexdigest() == expected, "CI_CONFIG_CONTEXT_MISMATCH")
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


def bind_provisioned_config(path, *, source=daemon_profile_identity):
    """Bind the manual context to both active, independently observed daemons.

    Caller-selected valid JSON is not an authority. No configured path is
    guessed or silently replaced. The digest is checked again during preflight.
    """
    configured = os.getenv("ANDY_CI_SUITE_CONFIG")
    observed = source()
    candidate = path or configured or observed[0]
    require(candidate and Path(candidate).is_absolute(), "CI_CONFIG_PATH_NOT_ABSOLUTE")
    supplied = profile_identity(candidate)
    if configured:
        require(profile_identity(configured) == supplied, "CI_CONFIG_CONTEXT_MISMATCH")
    require(supplied == observed, "CI_CONFIG_CONTEXT_MISMATCH")
    os.environ["ANDY_CI_SUITE_CONFIG"] = supplied[0]
    os.environ["ANDY_CI_VERIFIED_PROFILE_SHA256"] = supplied[1]


def manual_context(manager, path=None):
    """Preserve genuinely legacy deployments; fail closed on explicit mode."""
    try:
        explicit = manager.explicit_policy()
    except (OSError, sqlite3.Error):
        raise Uncertain("CI_CONFIG_REGISTRY_UNAVAILABLE") from None
    if explicit:
        bind_provisioned_config(path)
    elif path is not None:
        raise Uncertain("CI_CONFIG_UNEXPECTED_LEGACY_OVERRIDE")
