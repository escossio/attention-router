"""Bounded PostgreSQL/legacy-image validation on an existing CI worker only.

The caller copies the reviewed source to /srv/andy-ci/work and verifies its
manifest first. No GitHub check is published by this directed regression runner.
It owns the standard worker lock and removes only its labelled test container.
"""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
PG_IMAGE = "pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
LABEL = "andy.existing-runtime.validation"


def command(args, *, env=None, capture=False):
    return subprocess.run(args, check=True, env=env, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None)


def main(targets, images, legacy_only=False):
    if (socket.gethostname().split(".")[0] not in {"ci01", "ci02", "ci03"}
            or not ROOT.is_relative_to("/srv/andy-ci/work")
            or Path("/usr/local/bin/andy-ci-distributed").exists()):
        raise ValueError("DISTRIBUTED_WORKER_REQUIRED")
    if not ((legacy_only and images and not targets) or (not legacy_only and targets)):
        raise ValueError("TARGETED_VALIDATION_SELECTION_REQUIRED")
    for target in targets:
        path = ROOT / target
        if (not re.fullmatch(r"tests/(?:integration/)?test_[A-Za-z0-9_]+\.py", target)
                or not path.is_file() or path.resolve() != path):
            raise ValueError("TARGETED_VALIDATION_PATH_INVALID")
    if any(not re.fullmatch(r"sha256:[0-9a-f]{64}", image) for image in images):
        raise ValueError("IMMUTABLE_LEGACY_IMAGE_REQUIRED")
    with Path("/srv/andy-ci/worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("CI_WORKER_BUSY") from None
        version = command(["python3", "-V"], capture=True).stdout.encode()
        dependency = sha256(version + (ROOT / "pyproject.toml").read_bytes()).hexdigest()[:16]
        interpreter = command(["python3", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
                              capture=True).stdout.strip()
        venv = Path(f"/srv/andy-ci/envs/py{interpreter}-{dependency}")
        if not (venv / ".ready").is_file():
            raise ValueError("CI_CACHED_ENVIRONMENT_REQUIRED")
        for image in [PG_IMAGE, *images]:
            command(["docker", "image", "inspect", image], capture=True)
        token = secrets.token_hex(8)
        name = "andy-operational-validation-" + token
        identifier = None
        env = dict(os.environ, POSTGRES_USER="ar_test", POSTGRES_DB="attention_router_test",
                   POSTGRES_PASSWORD=secrets.token_hex(24))
        try:
            identifier = command([
                "docker", "run", "-d", "--pull", "never", "--name", name,
                "--label", LABEL + "=" + token,
                "--memory", "3g", "--memory-swap", "3g", "--cpus", "2",
                "--tmpfs", "/var/lib/postgresql/data:rw,size=2048m",
                "-e", "POSTGRES_USER", "-e", "POSTGRES_DB", "-e", "POSTGRES_PASSWORD",
                "-p", "127.0.0.1::5432", PG_IMAGE,
            ], env=env, capture=True).stdout.strip()
            for _ in range(60):
                result = subprocess.run(["docker", "exec", identifier, "pg_isready", "-U", "ar_test",
                                         "-d", "attention_router_test"],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if result.returncode == 0:
                    break
                time.sleep(1)
            else:
                raise ValueError("CI_POSTGRES_NOT_READY")
            port = command(["docker", "port", identifier, "5432/tcp"], capture=True).stdout.strip().rsplit(":", 1)[-1]
            if not port.isdecimal():
                raise ValueError("CI_POSTGRES_PORT_INVALID")
            url = f"postgresql+psycopg://ar_test:{env['POSTGRES_PASSWORD']}@127.0.0.1:{port}/attention_router_test"
            testenv = {
                "PATH": str(venv / "bin") + ":/usr/bin:/bin", "HOME": str(ROOT.parent),
                "APP_ENV": "test", "DATABASE_URL": url, "PUBLIC_POSTGRES_TEST_URL": url,
                "ADMIN_AUTH_ENABLED": "false", "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
                "INTERNAL_INGRESS_HMAC_SECRET": "synthetic-validation-only-never-production-0123456789",
            }
            # The fixture provisions its own random database; the base below is
            # reserved for the old-image probe and never receives application data.
            if not legacy_only:
                command([str(venv / "bin/python"), "-B", "-m", "pytest", "-p", "no:cacheprovider",
                         "-m", "postgres", "-q", "--disable-warnings", *targets], env=testenv)
            if images:
                command([str(venv / "bin/python"), "-B", "-m", "alembic", "upgrade", "head"], env=testenv)
                container_url = f"postgresql+psycopg://ar_test:{env['POSTGRES_PASSWORD']}@127.0.0.1:5432/attention_router_test"
                oldenv = dict(testenv, DATABASE_URL=container_url, PUBLIC_POSTGRES_TEST_URL=container_url)
                for image in images:
                    command([
                        "docker", "run", "--rm", "--pull", "never", "--read-only",
                        "--network", "container:" + identifier, "--cap-drop", "ALL",
                        "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,size=64m",
                        "--mount", "type=bind,source=" + str(ROOT / "ops/context-canary/validation_legacy_image.py")
                        + ",target=/validation.py,readonly",
                        "-e", "APP_ENV", "-e", "DATABASE_URL", "-e", "PUBLIC_POSTGRES_TEST_URL",
                        "-e", "ADMIN_AUTH_ENABLED", "-e", "PYTHONDONTWRITEBYTECODE",
                        "-e", "INTERNAL_INGRESS_HMAC_SECRET",
                        "--entrypoint", "python", image, "/validation.py",
                    ], env=oldenv)
            print(json.dumps({"status": "PASS", "targets": targets, "legacy_images": images}))
        finally:
            if identifier:
                actual = command(["docker", "inspect", "--format", '{{index .Config.Labels "' + LABEL + '"}}',
                                  identifier], capture=True).stdout.strip()
                if actual != token:
                    raise ValueError("CI_CLEANUP_IDENTITY_MISMATCH")
                command(["docker", "rm", "-f", "-v", identifier], capture=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", nargs="*", help="Explicit new PostgreSQL test file paths")
    parser.add_argument("--legacy-image", action="append", default=[])
    parser.add_argument("--legacy-only", action="store_true")
    args = parser.parse_args()
    try:
        os.chdir(ROOT)
        main(args.targets, args.legacy_image, args.legacy_only)
    except subprocess.CalledProcessError as error:
        # Docker/driver errors can contain connection material; never echo argv.
        print("TARGETED_WORKER_VALIDATION_FAILED", file=sys.stderr)
        raise SystemExit(error.returncode or 1) from None
    except ValueError:
        raise SystemExit("TARGETED_WORKER_VALIDATION_CONFIGURATION_REFUSED") from None
