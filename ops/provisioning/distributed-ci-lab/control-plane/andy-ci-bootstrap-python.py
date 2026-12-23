"""Temporary single-admission Python bootstrap; official publisher remains the authority."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

CAPABILITY = "ci-attention-router-python"
RUNNER = "/srv/andy-ci/bin/andy-ci-run"
FIELDS = {"repository", "suite", "sha", "worker_id", "identity", "runner_sha256", "expires_at"}


class Refused(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def load_config(path, repository, sha, suite, now):
    parent = path.parent
    info = parent.stat()
    require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700, "private_directory")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 8192, "private_config")
        raw = f.read(8193)
    require(len(raw) <= 8192, "config_size")
    config = json.loads(raw)
    require(isinstance(config, dict) and set(config) == FIELDS, "config_shape")
    require(repository == "attention-router" and suite == "python"
            and re.fullmatch(r"[0-9a-f]{40}", sha) is not None, "requested_scope")
    require((config["repository"], config["sha"], config["suite"]) ==
            (repository, sha, suite), "scope_mismatch")
    for key in ("worker_id", "identity"):
        require(isinstance(config[key], str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", config[key]),
                "identity_format")
    require(isinstance(config["runner_sha256"], str)
            and re.fullmatch(r"[0-9a-f]{64}", config["runner_sha256"]), "digest_format")
    require(type(config["expires_at"]) is int and now < config["expires_at"] <= now + 7200, "expiry")
    return config


def eligibility(registry, config):
    # Read the existing registry only. A disabled host or generic pool cannot grant authority.
    with sqlite3.connect(Path(registry).resolve().as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("""SELECT h.host_id,h.expected_identity,h.access_target
            FROM hosts h JOIN host_capabilities c USING(host_id)
            WHERE h.enabled=1 AND h.role='worker' AND c.capability=?""", (CAPABILITY,)).fetchall()
        require(len(rows) == 1, "pool_not_singular")
        worker, identity, target = rows[0]
        require(worker == config["worker_id"] and identity == config["identity"], "registry_identity")
        require(db.execute("SELECT COUNT(*) FROM host_capabilities WHERE host_id=? "
                           "AND capability IN ('ci-worker','postgres-worker')", (worker,)).fetchone()[0]
                == 0, "generic_authority_present")
        require(isinstance(target, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,254}", target),
                "target_format")
        # The approved configuration must name an independently certified physical worker.
        # No gateway dependency is admitted; this check alone does not prove physical isolation.
        require(db.execute("SELECT COUNT(*) FROM host_dependencies WHERE host_id=?", (worker,)).fetchone()[0]
                == 0, "dependent_worker")
    return target


def check_receipt(output, config, rc):
    expected = {"CI_HOST": config["identity"], "CI_REPOSITORY": config["repository"],
                "CI_SHA": config["sha"], "CI_SUITE": config["suite"], "CI_STATUS": "PASS"}
    for key, value in expected.items():
        require(re.findall(rf"^{key}=(.*)$", output, re.M) == [value], "receipt_" + key)
    duration = re.findall(r"^CI_DURATION_SECONDS=([0-9]+)$", output, re.M)
    require(rc == 0 and len(duration) == 1, "receipt_terminal")
    return int(duration[0])


def remote_command(config):
    q = shlex.quote
    identity, digest = q(config["identity"]), q(config["runner_sha256"])
    return (
        f"set -eu; test \"$(hostname)\" = {identity}; "
        f"test \"$(sha256sum {RUNNER} | cut -d ' ' -f1)\" = {digest}; "
        "test -x /srv/andy-ci/bin/andy-ci-run; "
        "command -v python3.12 >/dev/null; python3.12 -c 'import venv'; "
        "command -v ffmpeg >/dev/null; command -v ffprobe >/dev/null; "
        "test \"$(awk '/MemAvailable:/{print $2}' /proc/meminfo)\" -ge 3145728; "
        "test \"$(df -Pk / | awk 'NR==2{print $4}')\" -ge 5242880; "
        "flock -n /srv/andy-ci/worker.lock -c true; "
        # The production worker runner separately acquires its own authoritative lock.
        f"exec {RUNNER} {q(config['repository'])} {q(config['sha'])} {q(config['suite'])}"
    )


def run(config_path, registry, repository, sha, suite, execute=subprocess.run, now=time.time):
    config_path = Path(config_path)
    config = load_config(config_path, repository, sha, suite, now())
    target = eligibility(registry, config)
    # The durable token is written before any remote attempt. Uncertainty is not retryable.
    # SHA/suite key prevents re-use through a differently named config in this private directory.
    key = hashlib.sha256(f"{repository}\0{sha}\0{suite}".encode()).hexdigest()
    marker = config_path.parent / ("admission-" + key)
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"sha": sha, "suite": suite, "worker": config["worker_id"]}, f)
        f.flush()
        os.fsync(f.fileno())
    dirfd = os.open(config_path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)
    run_dir = Path(tempfile.mkdtemp(prefix="bootstrap-", dir=config_path.parent))
    start = time.monotonic()
    result = execute(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                      "-o", "ConnectTimeout=5", "-o", "ConnectionAttempts=1", target, remote_command(config)],
                     text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1700, check=False)
    log = result.stdout
    (run_dir / "worker.log").write_text(log)
    duration = check_receipt(log, config, result.returncode)
    summary = {"schema_version": 1, "repository": repository, "sha": sha, "suite": suite,
               "status": "PASS", "wall_seconds": int(time.monotonic() - start),
               "selected_worker": config["worker_id"], "failure_class": None, "capability": CAPABILITY,
               "attempts": [{"attempt": 1, "worker": config["worker_id"], "classification": "PASS",
                             "rc": 0, "duration_seconds": duration}]}
    path = run_dir / "summary.json"
    with path.open("w") as f:
        json.dump(summary, f)
        f.flush()
        os.fsync(f.fileno())
    print(f"CI_DISTRIBUTED_SUMMARY={path}")
    print("CI_DISTRIBUTED_STATUS=PASS")
    return summary


def main():
    parser = argparse.ArgumentParser()
    for field in ("config", "registry", "repository", "sha", "suite"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    try:
        run(args.config, args.registry, args.repository, args.sha, args.suite)
    except (Refused, OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        # Do not print remote bodies/private paths or expose connection parameters.
        reason = str(error) if isinstance(error, Refused) else type(error).__name__
        print(f"CI_BOOTSTRAP_REFUSED={reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
