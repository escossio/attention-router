"""Restore exactly one private backup on an existing CI worker; no network ingress.

Called only inside the authorized intervention. Receives paths, never credentials
on argv. PostgreSQL diagnostics and application rows never leave the private job.
"""

import argparse
from datetime import UTC, datetime
import fcntl
from hashlib import file_digest
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess

PG_IMAGE = "pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"


def require(value):
    if not value:
        raise ValueError("RESTORE_WORKER_REFUSED")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def command(args, *, data=None, env=None):
    result = subprocess.run(args, input=data, env=env, capture_output=True, timeout=900)
    require(result.returncode == 0)
    return result.stdout


# The official image starts a temporary Unix-socket-only server for initdb.
# Wait for the final postgres PID 1 and an authenticated query against the
# actual control database. Both checks remain inside the isolated container.
FINAL_SERVER_READY = """for n in $(seq 1 60); do
    if [ "$(cat /proc/1/comm)" = postgres ] &&
        PGCONNECT_TIMEOUT=2 PGOPTIONS='-c statement_timeout=2000' PGPASSWORD="$POSTGRES_PASSWORD" \\
        psql -X -w -h 127.0.0.1 -p 5432 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \\
        -Atqc 'SELECT 1' >/dev/null 2>&1; then
        exit 0
    fi
    sleep 1
done
exit 1"""


def wait_for_final_server(identifier):
    command(["docker", "exec", identifier, "sh", "-c", FINAL_SERVER_READY])


def restore(directory):
    require(socket.gethostname().split(".")[0] in {"ci01", "ci02", "ci03"}
            and not Path("/usr/local/bin/andy-ci-distributed").exists())
    directory = Path(directory)
    require(directory.is_absolute() and directory.resolve() == directory
            and directory.is_relative_to("/srv/andy-ci/work")
            and directory.stat().st_mode & 0o777 == 0o700)
    for name in ("backup.dump", "roles.sql", "expected.json"):
        path = directory / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.geteuid()
                and path.stat().st_mode & 0o777 == 0o600)
    expected = json.loads((directory / "expected.json").read_bytes())
    require(set(expected) == {"backup_sha256", "roles_sha256", "database", "revision", "counts_sql", "counts"}
            and expected["database"] not in {"postgres", "template0", "template1"}
            and digest(directory / "backup.dump") == expected["backup_sha256"]
            and digest(directory / "roles.sql") == expected["roles_sha256"])
    with Path("/srv/andy-ci/worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        token = secrets.token_hex(12)
        name, user = "andy-restore-" + token, "restore_" + token
        env = dict(os.environ, POSTGRES_USER=user, POSTGRES_PASSWORD=secrets.token_hex(32),
                   POSTGRES_DB="andy_restore_control")
        identifier = None
        try:
            identifier = command(["docker", "run", "-d", "--pull", "never", "--network", "none",
                "--name", name, "--label", "andy.existing-backup=" + token, "--cpus", "2",
                "--memory", "6g", "--memory-swap", "6g", "-e", "POSTGRES_USER", "-e", "POSTGRES_PASSWORD",
                "-e", "POSTGRES_DB", PG_IMAGE], env=env).decode().strip()
            # Poll inside the network-none fixture; no external listener,
            # production DSN or host port.
            wait_for_final_server(identifier)
            command(["docker", "exec", "-i", identifier, "psql", "-X", "-v", "ON_ERROR_STOP=1",
                     "-U", user, "-d", "andy_restore_control"], data=(directory / "roles.sql").read_bytes())
            # Stream the archive: never load a potentially large production dump in RAM.
            with (directory / "backup.dump").open("rb") as stream:
                result = subprocess.run(["docker", "exec", "-i", identifier, "pg_restore", "--exit-on-error",
                    "--create", "-U", user, "-d", "andy_restore_control"], stdin=stream,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900)
            require(result.returncode == 0)
            def query(sql):
                return command(["docker", "exec", "-i", identifier, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                    "-U", user, "-d", expected["database"]], data=sql.encode()).decode().strip()
            require(query("SELECT version_num FROM alembic_version;") == expected["revision"])
            require(query(expected["counts_sql"]) == expected["counts"])
            return {"status": "RESTORE_VERIFIED", "backup_sha256": expected["backup_sha256"],
                    "roles_sha256": expected["roles_sha256"], "revision": expected["revision"],
                    "verified_at_utc": datetime.now(UTC).isoformat()}
        finally:
            if identifier:
                actual = command(["docker", "inspect", "--format", '{{index .Config.Labels "andy.existing-backup"}}', identifier]).decode().strip()
                require(actual == token)
                command(["docker", "rm", "-f", "-v", identifier])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(restore(args.directory), sort_keys=True))
    except Exception:
        raise SystemExit("RESTORE_WORKER_REFUSED") from None
