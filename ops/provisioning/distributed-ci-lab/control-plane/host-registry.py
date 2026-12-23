#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import ipaddress
import json
import os
import pathlib
import re
import sqlite3
import shlex
import subprocess
import uuid

SCHEMA_VERSION = 1
HOST_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
STATES = {"UNKNOWN", "READY", "DEGRADED", "UNAVAILABLE"}
ENDPOINT_STATES = {"VALID", "STALE", "CONFLICT", "UNREACHABLE"}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def connect(path: pathlib.Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    # A single physical host probe can keep the transaction open for 10s.
    db.execute("PRAGMA busy_timeout=15000")
    return db
def ensure_schema(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS registry_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS hosts (
            host_id TEXT PRIMARY KEY,
            canonical_name TEXT NOT NULL UNIQUE,
            role TEXT NOT NULL,
            access_method TEXT NOT NULL,
            access_target TEXT NOT NULL,
            expected_identity TEXT,
            enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS host_capabilities (
            host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
            capability TEXT NOT NULL,
            PRIMARY KEY(host_id, capability)
        );
        CREATE TABLE IF NOT EXISTS host_dependencies (
            host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
            dependency_host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE RESTRICT,
            dependency_kind TEXT NOT NULL DEFAULT 'access',
            PRIMARY KEY(host_id, dependency_host_id, dependency_kind),
            CHECK(host_id <> dependency_host_id)
        );
        CREATE TABLE IF NOT EXISTS host_endpoints (
            endpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
            host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
            address_family TEXT NOT NULL,
            address TEXT NOT NULL,
            source TEXT NOT NULL,
            state TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            expires_at TEXT,
            UNIQUE(host_id, address_family, address, source)
        );
        CREATE TABLE IF NOT EXISTS ci_group_admissions (
            group_id TEXT NOT NULL,
            owner TEXT NOT NULL UNIQUE,
            host_id TEXT NOT NULL,
            repository TEXT NOT NULL,
            suite TEXT NOT NULL,
            sha TEXT NOT NULL,
            admitted_at TEXT NOT NULL,
            memory_kib INTEGER NOT NULL CHECK(memory_kib >= 0),
            disk_kib INTEGER NOT NULL CHECK(disk_kib >= 0),
            owner_pid INTEGER NOT NULL,
            owner_start TEXT NOT NULL,
            owner_boot TEXT NOT NULL,
            budget_fingerprint TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('active','quarantined')),
            PRIMARY KEY(group_id,host_id)
        );
        CREATE TABLE IF NOT EXISTS ci_main_intents (
            repository TEXT NOT NULL, suite TEXT NOT NULL, sha TEXT NOT NULL,
            owner_pid INTEGER NOT NULL, owner_start TEXT NOT NULL,
            owner_boot TEXT NOT NULL,
            PRIMARY KEY(repository,suite,sha)
        );
        CREATE TABLE IF NOT EXISTS host_health (
            host_id TEXT PRIMARY KEY REFERENCES hosts(host_id) ON DELETE CASCADE,
            state TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            observed_at TEXT NOT NULL
        );
        """
    )
    row = db.execute(
        "SELECT value FROM registry_meta WHERE key='schema_version'"
    ).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO registry_meta(key,value) VALUES('schema_version',?)",
            (str(SCHEMA_VERSION),),
        )
    elif int(row["value"]) != SCHEMA_VERSION:
        raise SystemExit("HOST_REGISTRY_SCHEMA_MISMATCH")
    db.commit()
    # The serial candidate was never activated. An older isolated registry may
    # contain its schema; only an empty table is safe to migrate.
    db.execute("BEGIN IMMEDIATE")
    try:
        columns = {row["name"] for row in db.execute("PRAGMA table_info(ci_group_admissions)")}
        if "budget_fingerprint" not in columns:
            if db.execute("SELECT 1 FROM ci_group_admissions LIMIT 1").fetchone():
                raise SystemExit("CI_GROUP_ADMISSION_PENDING_RECONCILIATION")
            db.execute("DROP TABLE ci_group_admissions")
            db.execute("""CREATE TABLE ci_group_admissions (
                group_id TEXT NOT NULL, owner TEXT NOT NULL UNIQUE, host_id TEXT NOT NULL,
                repository TEXT NOT NULL, suite TEXT NOT NULL, sha TEXT NOT NULL,
                admitted_at TEXT NOT NULL, memory_kib INTEGER NOT NULL CHECK(memory_kib >= 0),
                disk_kib INTEGER NOT NULL CHECK(disk_kib >= 0),
                owner_pid INTEGER NOT NULL, owner_start TEXT NOT NULL, owner_boot TEXT NOT NULL, budget_fingerprint TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('active','quarantined')),
                PRIMARY KEY(group_id,host_id))""")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def validate_host_id(value: str) -> str:
    if not HOST_ID.fullmatch(value):
        raise SystemExit(f"invalid host id: {value}")
    return value
def upsert_host(db: sqlite3.Connection, args: argparse.Namespace) -> None:
    host_id = validate_host_id(args.host_id)
    stamp = now_iso()
    db.execute(
        """
        INSERT INTO hosts(
            host_id, canonical_name, role, access_method, access_target,
            expected_identity, enabled, created_at, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(host_id) DO UPDATE SET
            canonical_name=excluded.canonical_name,
            role=excluded.role,
            access_method=excluded.access_method,
            access_target=excluded.access_target,
            expected_identity=excluded.expected_identity,
            enabled=excluded.enabled,
            updated_at=excluded.updated_at
        """,
        (
            host_id,
            args.canonical_name,
            args.role,
            args.access_method,
            args.access_target,
            args.expected_identity,
            1 if args.enabled else 0,
            stamp,
            stamp,
        ),
    )
    db.execute(
        """
        INSERT INTO host_health(host_id,state,reason,observed_at)
        VALUES(?,?,?,?)
        ON CONFLICT(host_id) DO NOTHING
        """,
        (host_id, "UNKNOWN", "not yet probed", stamp),
    )
    db.commit()
def set_capability(db: sqlite3.Connection, args: argparse.Namespace) -> None:
    db.execute(
        "INSERT OR IGNORE INTO host_capabilities(host_id,capability) VALUES(?,?)",
        (validate_host_id(args.host_id), args.capability),
    )
    db.commit()


def add_dependency(db: sqlite3.Connection, args: argparse.Namespace) -> None:
    host_id = validate_host_id(args.host_id)
    dependency = validate_host_id(args.depends_on)
    db.execute(
        """
        INSERT OR IGNORE INTO host_dependencies(
            host_id,dependency_host_id,dependency_kind
        ) VALUES(?,?,?)
        """,
        (host_id, dependency, args.kind),
    )
    db.commit()


def set_health(db: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.state not in STATES:
        raise SystemExit(f"invalid health state: {args.state}")
    db.execute(
        """
        INSERT INTO host_health(host_id,state,reason,observed_at)
        VALUES(?,?,?,?)
        ON CONFLICT(host_id) DO UPDATE SET
            state=excluded.state,
            reason=excluded.reason,
            observed_at=excluded.observed_at
        """,
        (validate_host_id(args.host_id), args.state, args.reason, now_iso()),
    )
    db.commit()
def observe_endpoint(db: sqlite3.Connection, args: argparse.Namespace) -> None:
    family = args.family.lower()
    if family in {"ipv4", "ipv6"}:
        parsed = ipaddress.ip_address(args.address)
        if (family == "ipv4" and parsed.version != 4) or (
            family == "ipv6" and parsed.version != 6
        ):
            raise SystemExit("address family mismatch")
    elif family != "dns":
        raise SystemExit("family must be ipv4, ipv6, or dns")
    if args.state not in ENDPOINT_STATES:
        raise SystemExit(f"invalid endpoint state: {args.state}")

    stamp = dt.datetime.now(dt.timezone.utc)
    expires = (
        stamp + dt.timedelta(seconds=args.ttl_seconds)
        if args.ttl_seconds is not None
        else None
    )
    db.execute(
        """
        INSERT INTO host_endpoints(
            host_id,address_family,address,source,state,observed_at,expires_at
        ) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(host_id,address_family,address,source) DO UPDATE SET
            state=excluded.state,
            observed_at=excluded.observed_at,
            expires_at=excluded.expires_at
        """,
        (
            validate_host_id(args.host_id),
            family,
            args.address,
            args.source,
            args.state,
            stamp.isoformat(),
            expires.isoformat() if expires else None,
        ),
    )
    db.commit()
def list_workers(db: sqlite3.Connection, capability: str) -> None:
    rows = db.execute(
        """
        SELECT h.host_id
        FROM hosts h
        JOIN host_capabilities c ON c.host_id=h.host_id
        WHERE h.enabled=1 AND c.capability=?
        ORDER BY h.host_id
        """,
        (capability,),
    ).fetchall()
    for row in rows:
        print(row["host_id"])


def field(db: sqlite3.Connection, host_id: str, name: str) -> None:
    allowed = {
        "canonical_name",
        "role",
        "access_method",
        "access_target",
        "expected_identity",
        "enabled",
    }
    if name not in allowed:
        raise SystemExit(f"unsupported field: {name}")
    row = db.execute(
        f"SELECT {name} AS value FROM hosts WHERE host_id=?",
        (validate_host_id(host_id),),
    ).fetchone()
    if row is None:
        raise SystemExit("HOST_NOT_FOUND")
    value = row["value"]
    if value is not None:
        print(value)
def dependencies(db: sqlite3.Connection, host_id: str) -> None:
    rows = db.execute(
        """
        SELECT dependency_host_id
        FROM host_dependencies
        WHERE host_id=?
        ORDER BY dependency_host_id
        """,
        (validate_host_id(host_id),),
    ).fetchall()
    for row in rows:
        print(row["dependency_host_id"])


def snapshot(db: sqlite3.Connection, capability: str | None) -> None:
    where = ""
    params: tuple[object, ...] = ()
    if capability:
        where = (
            "WHERE EXISTS (SELECT 1 FROM host_capabilities c "
            "WHERE c.host_id=h.host_id AND c.capability=?)"
        )
        params = (capability,)
    hosts = []
    for row in db.execute(
        f"""
        SELECT h.*, hh.state AS health_state, hh.reason AS health_reason,
               hh.observed_at AS health_observed_at
        FROM hosts h
        LEFT JOIN host_health hh ON hh.host_id=h.host_id
        {where}
        ORDER BY h.host_id
        """,
        params,
    ):
        host = dict(row)
        host["enabled"] = bool(host["enabled"])
        host["capabilities"] = [
            r["capability"]
            for r in db.execute(
                "SELECT capability FROM host_capabilities WHERE host_id=? ORDER BY capability",
                (row["host_id"],),
            )
        ]
        host["dependencies"] = [
            dict(r)
            for r in db.execute(
                """
                SELECT dependency_host_id,dependency_kind
                FROM host_dependencies WHERE host_id=?
                ORDER BY dependency_host_id,dependency_kind
                """,
                (row["host_id"],),
            )
        ]
        host["endpoints"] = [
            dict(r)
            for r in db.execute(
                """
                SELECT address_family,address,source,state,observed_at,expires_at
                FROM host_endpoints WHERE host_id=?
                ORDER BY address_family,address,source
                """,
                (row["host_id"],),
            )
        ]
        hosts.append(host)
    print(json.dumps({"schema_version": SCHEMA_VERSION, "hosts": hosts}, indent=2))



# Candidate, explicitly selected only after coordinated migration. The
# existing registry remains the authority; benchmarks never grant eligibility.
SUITE_CAPABILITIES = {
    ("attention-router", "python"): "ci-attention-router-python",
    ("attention-router", "transport"): "ci-attention-router-transport",
    ("attention-router", "docker"): "ci-attention-router-docker",
    ("andy-android", "android"): "ci-andy-android-android",
    ("attention-router", "postgres"): "postgres-worker",
}


def suite_capability(repository: str, suite: str) -> str:
    try:
        return SUITE_CAPABILITIES[repository, suite]
    except KeyError:
        raise SystemExit("CI_UNKNOWN_REPOSITORY_SUITE") from None


def eligible(db: sqlite3.Connection, host: str, repository: str, suite: str) -> bool:
    capability = suite_capability(repository, suite)
    return db.execute(
        """SELECT 1 FROM hosts h JOIN host_capabilities c ON h.host_id=c.host_id
           WHERE h.host_id=? AND h.enabled=1 AND c.capability=?""",
        (host, capability),
    ).fetchone() is not None


def selection_policy(db: sqlite3.Connection) -> str:
    row = db.execute("SELECT value FROM registry_meta WHERE key='ci_selection_policy'").fetchone()
    mode = row[0] if row else "legacy"
    if mode not in {"legacy", "explicit"}:
        raise SystemExit("CI_INVALID_SELECTION_POLICY")
    return mode


def set_selection_policy(db: sqlite3.Connection, mode: str) -> None:
    # Deployment must drain legacy dispatchers before the transition.
    db.execute("BEGIN IMMEDIATE")
    try:
        if (db.execute("SELECT 1 FROM ci_group_admissions LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM ci_main_intents LIMIT 1").fetchone()):
            raise SystemExit("CI_GROUP_ADMISSION_PENDING_RECONCILIATION")
        db.execute(
            """INSERT INTO registry_meta(key,value) VALUES('ci_selection_policy',?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (mode,),
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise


def group_for(host: str) -> str:
    if host in {"ci03", "ci04"}:
        return "notebook"
    if host in {"ci01", "ci02"}:
        return host
    raise SystemExit("CI_UNKNOWN_CAPACITY_GROUP")


def process_identity(pid: int) -> tuple[str, str]:
    boot = pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    fields = pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    if fields[0] == "Z":
        raise ValueError("zombie admission owner")
    return fields[19], boot


def owner_alive(row: sqlite3.Row) -> bool:
    if row["state"] != "active":
        return False
    try:
        return process_identity(row["owner_pid"]) == (row["owner_start"], row["owner_boot"])
    except (OSError, IndexError, ValueError):
        return False


def notebook_reservation(config: dict, args: argparse.Namespace) -> tuple[int, int, int, int, int]:
    policy = config["notebook_budget"]
    profile = policy["suites"][f"{args.repository}:{args.suite}"]
    values = (profile["memory_kib"], profile["disk_kib"],
              policy["max_reserved_memory_kib"], policy["max_reserved_disk_kib"],
              policy["min_unreserved_memory_kib"])
    if any(type(value) is not int or value <= 0 for value in values):
        raise ValueError("invalid notebook reservation")
    memory, disk, max_memory, max_disk, unreserved = values
    if memory > max_memory or disk > max_disk or unreserved < 1024**2:
        raise ValueError("suite exceeds notebook budget")
    return memory, disk, max_memory, max_disk, unreserved


def main_priority_reservations(db: sqlite3.Connection, args: argparse.Namespace,
                               config: dict, group: str) -> tuple[int, int] | None:
    """Only pending main work that can contend for this resource has priority.

    A main suite already admitted has its own accounted reservation. Pending
    main work reserves its eligible workers, and on the notebook its aggregate
    budget. An unrelated group remains available. Stale intents fail closed
    for their relevant resources until operator reconciliation.
    """
    memory = disk = 0
    own = db.execute("SELECT * FROM ci_main_intents WHERE repository=? AND suite=? AND sha=?",
                     (args.repository, args.suite, args.sha)).fetchone()
    if own:
        try:
            alive = process_identity(own["owner_pid"]) == (own["owner_start"], own["owner_boot"])
        except (OSError, IndexError, ValueError):
            alive = False
        # A stale declaration must not grant main priority to an unrelated
        # process replaying the same SHA. Keep it for reconciliation.
        return (memory, disk) if alive else None
    for intent in db.execute("SELECT * FROM ci_main_intents").fetchall():
        key = (intent["repository"], intent["suite"], intent["sha"])
        if db.execute("""SELECT 1 FROM ci_group_admissions
                         WHERE repository=? AND suite=? AND sha=?""", key).fetchone():
            continue
        capability = suite_capability(intent["repository"], intent["suite"])
        workers = [row[0] for row in db.execute("""SELECT h.host_id FROM hosts h
                    JOIN host_capabilities c ON h.host_id=c.host_id
                    WHERE h.enabled=1 AND c.capability=?""", (capability,))]
        if intent["suite"] == "postgres":
            workers = [host for host in workers if host == args.postgres_worker]
        if args.host_id in workers:
            return None
        if group == "notebook" and any(group_for(host) == group for host in workers):
            # A pending main suite may need the notebook's remaining physical
            # budget even if its VM differs. Never reserve nominal guest RAM.
            try:
                reserved_ram, reserved_disk, *_ = notebook_reservation(
                    config, argparse.Namespace(repository=key[0], suite=key[1]))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("invalid pending main reservation") from exc
            memory += reserved_ram
            disk += reserved_disk
    return memory, disk


def acquire_group(db: sqlite3.Connection, args: argparse.Namespace, owner: str,
                  config: dict, parent: str | None) -> bool:
    group = group_for(args.host_id)
    memory, disk, max_memory, max_disk, unreserved = (0, 0, 0, 0, 0)
    if group == "notebook":
        memory, disk, max_memory, max_disk, unreserved = notebook_reservation(config, args)
    fingerprint = ""
    if group == "notebook":
        fingerprint = hashlib.sha256(json.dumps(
            {"parent": parent, "policy": config["notebook_budget"]},
            sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
    pid = os.getpid()
    start, boot = process_identity(pid)
    # Reservation + resource observation + duplicate-check are atomic against
    # other admissions in this registry; stale/ambiguous rows block the group.
    db.execute("BEGIN IMMEDIATE")
    try:
        if selection_policy(db) != "explicit":
            raise SystemExit("CI_EXPLICIT_POLICY_NOT_ACTIVE")
        if not eligible(db, args.host_id, args.repository, args.suite):
            raise SystemExit("CI_SUITE_NOT_AUTHORIZED")
        if args.suite == "postgres" and args.host_id != args.postgres_worker:
            raise SystemExit("CI_POSTGRES_WORKER_NOT_AUTHORIZED")
        rows = db.execute("SELECT * FROM ci_group_admissions WHERE group_id=?", (group,)).fetchall()
        if (any(not owner_alive(row) for row in rows)
            or any(row["host_id"] == args.host_id for row in rows)
            or any(row["budget_fingerprint"] != fingerprint for row in rows)
            or len(rows) >= (2 if group == "notebook" else 1)):
            db.rollback()
            return False
        # Do not duplicate the same repo/SHA/suite on a sibling or other group.
        if db.execute("""SELECT 1 FROM ci_group_admissions
                          WHERE repository=? AND sha=? AND suite=?""",
                      (args.repository, args.sha, args.suite)).fetchone():
            db.rollback()
            return False
        priority = main_priority_reservations(db, args, config, group)
        if priority is None:
            db.rollback()
            return False
        if group == "notebook":
            total_memory = memory + sum(row["memory_kib"] for row in rows) + priority[0]
            total_disk = disk + sum(row["disk_kib"] for row in rows) + priority[1]
            if total_memory > max_memory or total_disk > max_disk:
                db.rollback()
                return False
            # Preserve the physical admission floor, and independently
            # protect configured unreserved RAM after all pending reservations.
            # Do not count the existing admission margin twice.
            if ssh_command(db, args, parent, budget_command(
                max(5 * 1024**2, unreserved + total_memory), 25 * 1024**2 + total_disk
            ), timeout=10).returncode:
                db.rollback()
                return False
        db.execute("""INSERT INTO ci_group_admissions
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (group, owner, args.host_id, args.repository, args.suite, args.sha, now_iso(),
                    memory, disk, pid, start, boot, fingerprint, "active"))
        db.commit()
        return True
    except BaseException:
        db.rollback()
        raise


def release_group(db: sqlite3.Connection, host: str, owner: str) -> None:
    db.execute("DELETE FROM ci_group_admissions WHERE group_id=? AND host_id=? AND owner=?",
               (group_for(host), host, owner))
    db.commit()


def quarantine_group(db: sqlite3.Connection, host: str, owner: str) -> None:
    db.execute("UPDATE ci_group_admissions SET state='quarantined' WHERE group_id=? AND host_id=? AND owner=?",
               (group_for(host), host, owner))
    db.commit()


def ssh_command(db: sqlite3.Connection, args: argparse.Namespace, host: str, command: str, timeout=None):
    row = db.execute(
        "SELECT access_target, expected_identity FROM hosts WHERE host_id=?", (host,)
    ).fetchone()
    if not row or not row["expected_identity"] or not row["access_target"]:
        raise ValueError("missing identity or endpoint")
    target = row["access_target"]
    if target.startswith("-"):
        raise ValueError("invalid SSH target")
    identity = shlex.quote(row["expected_identity"])
    prefix = f'test "$(hostname)" = {identity} && '
    return subprocess.run(
        [args.ssh_bin, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
         "-o", "ConnectTimeout=5", target, prefix + "(" + command + ")"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False, timeout=timeout,
    )


def budget_command(memory_kib: int, disk_kib: int) -> str:
    return (
        """test "$(awk '/MemAvailable:/{print $2}' /proc/meminfo)" -ge """
        f"{memory_kib} && "
        """test "$(df -Pk / | awk 'NR==2{print $4}')" -ge """
        f"{disk_kib}"
    )


def runner_command(args: argparse.Namespace) -> str:
    tokens = shlex.split(args.remote_command)
    runner = "/srv/andy-ci/bin/andy-ci-run"
    if args.suite != "postgres":
        if tokens != [runner, args.repository, args.sha, args.suite]:
            raise ValueError("invalid runner command")
        return shlex.join(tokens)
    if tokens[-3:] != [runner, args.sha, "postgres"]:
        raise ValueError("invalid postgres command")
    flags = tokens[:-3]
    allowed = {
        "ANDY_CI_DISCOVER_POSTGRES": r"1",
        "ANDY_CI_PROFILE_DURATIONS": r"1",
        "ANDY_CI_POSTGRES_SELECTION_SHA256": r"[0-9a-f]{64}",
        "ANDY_CI_PYTEST_TARGETS_FILE": r"/srv/andy-ci/shards/[a-zA-Z0-9._-]+[.]txt",
    }
    seen = set()
    for flag in flags:
        name, sep, value = flag.partition("=")
        if not sep or name in seen or name not in allowed or not re.fullmatch(allowed[name], value):
            raise ValueError("invalid postgres flag")
        seen.add(name)
    return shlex.join(["env", *tokens]) if flags else shlex.join(tokens)


def terminal_receipt(output: str, rc: int, args: argparse.Namespace, identity: str) -> bool:
    lines = output.splitlines()
    if rc == 75 and "CI_WORKER_BUSY" in lines and not any(
        line.startswith(("CI_STARTED_AT=", "CI_STATUS=", "CI_RESULT=")) for line in lines
    ):
        return True
    expected = [
        f"CI_HOST={identity}", f"CI_REPOSITORY={args.repository}",
        f"CI_SHA={args.sha}", f"CI_SUITE={args.suite}",
        f"CI_STATUS={'PASS' if rc == 0 else 'FAIL'}",
    ]
    # An SSH-level loss is not a terminal runner result even with partial output.
    singleton_prefixes = ("CI_HOST=", "CI_REPOSITORY=", "CI_SHA=", "CI_SUITE=", "CI_STATUS=")
    return rc != 255 and all(lines.count(item) == 1 for item in expected) and all(
        sum(line.startswith(prefix) for line in lines) == 1 for prefix in singleton_prefixes
    ) and sum(
        line.startswith("CI_RESULT=/srv/andy-ci/results/") for line in lines
    ) == 1


def dispatch_suite(db: sqlite3.Connection, args: argparse.Namespace) -> int:
    if not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        raise SystemExit("CI_INVALID_SHA")
    host = validate_host_id(args.host_id)
    # Private configuration is not certification by itself. It is additionally
    # bound to an explicitly enabled suite capability and verified at dispatch.
    try:
        command = runner_command(args)
        config = json.loads(pathlib.Path(args.config).read_text())
        worker = config["workers"][host]
        digest = worker["runner_sha256"]
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("invalid runner digest")
        node_dir = worker.get("node_bin_dir", "")
        if args.suite == "transport" and (
            not isinstance(node_dir, str) or not node_dir.startswith("/")
            or any(c in node_dir for c in "\n\r:")
        ):
            raise ValueError("missing isolated node PATH")
        parent = config.get("notebook_capacity_host")
        if group_for(host) == "notebook" and (not parent or parent in {"ci03", "ci04"}):
            raise ValueError("missing independent notebook capacity endpoint")
        if group_for(host) == "notebook":
            notebook_reservation(config, args)
    except (OSError, AttributeError, KeyError, TypeError, ValueError):
        print("CI_CAPABILITY_PREFLIGHT_FAILED")
        return 70
    owner = uuid.uuid4().hex
    try:
        admitted = acquire_group(db, args, owner, config, parent)
    except (OSError, ValueError, sqlite3.OperationalError, subprocess.TimeoutExpired):
        print("CI_WORKER_BUSY")
        return 75
    if not admitted:
        print("CI_WORKER_BUSY")
        return 75
    dispatched = False
    safe_release = False
    try:
        path_prefix = ""
        if args.suite == "transport":
            path_prefix = f'export PATH={shlex.quote(node_dir)}:"$PATH"; '
        preflight = (
            path_prefix + "test -x /srv/andy-ci/bin/andy-ci-run && "
            + """test "$(sha256sum /srv/andy-ci/bin/andy-ci-run | cut -d' ' -f1)" = """
            + digest + " && " + budget_command(3 * 1024**2, 5 * 1024**2)
        )
        if args.suite == "python":
            preflight += (
                " && python3 -c 'import sys,venv; assert sys.version_info[:2] == (3,12)'"
                " && ffmpeg -version >/dev/null && ffprobe -version >/dev/null"
            )
        elif args.suite == "transport":
            node = shlex.quote(str(pathlib.PurePosixPath(node_dir) / "node"))
            npm = shlex.quote(str(pathlib.PurePosixPath(node_dir) / "npm"))
            preflight += (
                f' && test -x {node} && test -x {npm}'
                f' && test "$(command -v node)" = {node}'
                f' && test "$(command -v npm)" = {npm}'
                """ && node -e 'let [a,b]=process.versions.node.split(".").map(Number);"""
                " if(a<22||(a===22&&b<12))process.exit(1)' && npm --version >/dev/null"
            )
        elif args.suite in {"postgres", "docker", "android"}:
            preflight += " && docker info >/dev/null"
        if ssh_command(db, args, host, preflight).returncode:
            print("CI_CAPABILITY_PREFLIGHT_FAILED")
            safe_release = True
            return 70
        # Check revocation again after the probes. No probe grants authority.
        if not eligible(db, host, args.repository, args.suite):
            print("CI_SUITE_NOT_AUTHORIZED")
            safe_release = True
            return 70
        identity = db.execute(
            "SELECT expected_identity FROM hosts WHERE host_id=?", (host,)
        ).fetchone()[0]
        dispatched = True
        result = ssh_command(db, args, host, path_prefix + command)
        print(result.stdout, end="", flush=True)
        safe_release = terminal_receipt(result.stdout, result.returncode, args, identity)
        if not safe_release:
            print("CI_GROUP_UNRECONCILED", flush=True)
            return 70
        return result.returncode
    except (OSError, ValueError):
        print("CI_GROUP_UNRECONCILED" if dispatched else "CI_CAPABILITY_PREFLIGHT_FAILED")
        return 70
    finally:
        if safe_release or not dispatched:
            release_group(db, host, owner)
        else:
            quarantine_group(db, host, owner)



def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    up = sub.add_parser("upsert-host")
    up.add_argument("--host-id", required=True)
    up.add_argument("--canonical-name", required=True)
    up.add_argument("--role", required=True)
    up.add_argument("--access-method", default="ssh")
    up.add_argument("--access-target", required=True)
    up.add_argument("--expected-identity")
    up.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=True)

    cap = sub.add_parser("set-capability")
    cap.add_argument("--host-id", required=True)
    cap.add_argument("--capability", required=True)

    dep = sub.add_parser("add-dependency")
    dep.add_argument("--host-id", required=True)
    dep.add_argument("--depends-on", required=True)
    dep.add_argument("--kind", default="access")

    health = sub.add_parser("set-health")
    health.add_argument("--host-id", required=True)
    health.add_argument("--state", required=True)
    health.add_argument("--reason", default="")
    endpoint = sub.add_parser("observe-endpoint")
    endpoint.add_argument("--host-id", required=True)
    endpoint.add_argument("--family", required=True)
    endpoint.add_argument("--address", required=True)
    endpoint.add_argument("--source", required=True)
    endpoint.add_argument("--state", default="VALID")
    endpoint.add_argument("--ttl-seconds", type=int)

    workers = sub.add_parser("list-workers")
    workers.add_argument("--capability", required=True)

    sub.add_parser("selection-policy")
    policy = sub.add_parser("set-selection-policy")
    policy.add_argument("--mode", choices=("legacy", "explicit"), required=True)

    suite = sub.add_parser("list-suite-workers")
    suite.add_argument("--repository", required=True)
    suite.add_argument("--suite", required=True)
    dispatch = sub.add_parser("dispatch-suite")
    dispatch.add_argument("--repository", required=True)
    dispatch.add_argument("--suite", required=True)
    dispatch.add_argument("--sha", required=True)
    dispatch.add_argument("--host-id", required=True)
    dispatch.add_argument("--postgres-worker", default="ci03")
    dispatch.add_argument("--config", required=True)
    dispatch.add_argument("--ssh-bin", required=True)
    dispatch.add_argument("--remote-command", required=True)

    get = sub.add_parser("field")
    get.add_argument("--host-id", required=True)
    get.add_argument("--name", required=True)

    deps = sub.add_parser("dependencies")
    deps.add_argument("--host-id", required=True)

    snap = sub.add_parser("snapshot")
    snap.add_argument("--capability")
    return p


def main() -> None:
    args = parser().parse_args()
    db_path = pathlib.Path(args.db)
    with connect(db_path) as db:
        ensure_schema(db)
        if args.command == "init":
            return
        if args.command == "upsert-host":
            upsert_host(db, args)
        elif args.command == "set-capability":
            set_capability(db, args)
        elif args.command == "add-dependency":
            add_dependency(db, args)
        elif args.command == "set-health":
            set_health(db, args)
        elif args.command == "observe-endpoint":
            observe_endpoint(db, args)
        elif args.command == "list-workers":
            list_workers(db, args.capability)
        elif args.command == "selection-policy":
            print(selection_policy(db))
        elif args.command == "set-selection-policy":
            set_selection_policy(db, args.mode)
        elif args.command == "list-suite-workers":
            list_workers(db, suite_capability(args.repository, args.suite))
        elif args.command == "dispatch-suite":
            raise SystemExit(dispatch_suite(db, args))
        elif args.command == "field":
            field(db, args.host_id, args.name)
        elif args.command == "dependencies":
            dependencies(db, args.host_id)
        elif args.command == "snapshot":
            snapshot(db, args.capability)
        else:
            raise AssertionError(args.command)


if __name__ == "__main__":
    main()
