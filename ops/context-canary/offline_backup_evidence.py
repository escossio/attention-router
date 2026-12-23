"""Offline evidence adapter, read-only except for the existing backup utility.

Verify a sealed inventory of stopped writers and the continuity of a real
PostgreSQL backup through admission closure. No signal, admission change,
approval publication, lease reset or schema change is performed here.
"""
import json
import runpy
from datetime import UTC, datetime, timedelta
from hashlib import file_digest, sha256
from pathlib import Path

from psycopg import sql
from sqlalchemy import text

OPS = Path(__file__).resolve().parent
CUSTODY = runpy.run_path(str(OPS / "existing_writer_custody.py"))
STOP = CUSTODY["STOP"]
CLAIMS = CUSTODY["CLAIMS"]
HEX = CUSTODY["HEX"]


def require(ok, code):
    if not ok:
        raise RuntimeError("OFFLINE_EVIDENCE_" + code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def seal(value):
    return sha256(canonical(value)).hexdigest()


def stopped_inventory(spec):
    """Validate real stopped instances using the existing signal/identity contract.

    The roster is supplied by a sealed operational plan, not a fixed MAESTRO
    requirement. This checks that roster, not discovery of every possible writer.
    """
    require(isinstance(spec, dict) and HEX.fullmatch(spec.get("package_sha256", "")),
            "PACKAGE_REQUIRED")
    components = spec.get("components")
    require(isinstance(components, list) and components, "INVENTORY_REQUIRED")
    expected = {x["baseline_id"]: x["baseline_image"] for x in components}
    require(len(expected) == len(components)
            and len({x["component"] for x in components}) == len(components),
            "INVENTORY_DUPLICATE")
    db = spec["database_container_id"]
    require(db not in expected and HEX.fullmatch(db)
            and all(HEX.fullmatch(k) for k in expected), "DATABASE_PIN_INVALID")
    proof = spec.get("stop_evidence")
    require(isinstance(proof, dict) and isinstance(proof.get("signals"), list)
            and sorted(x["identity"]["id"] for x in proof["signals"]) == sorted(expected),
            "STOP_RECEIPTS_REQUIRED")
    rows = CUSTODY["inspect"]([*sorted(expected), db])
    by_id = {row["Id"]: row for row in rows}
    db_row = by_id[db]
    state = db_row["State"]
    require(state.get("Running") is True and not state.get("Paused")
            and not state.get("Restarting") and not state.get("OOMKilled"),
            "DATABASE_UNAVAILABLE")
    stopped = []
    for key in sorted(expected):
        row = by_id[key]
        require(row["Image"] == expected[key], "WRITER_IMAGE_CHANGED")
        stopped.append(STOP["stopped_identity"](spec, row))
    return {
        "scope": "SEALED_STOPPED_INVENTORY_ONLY",
        "package_sha256": spec["package_sha256"],
        "inventory_sha256": seal(components),
        "stop_evidence_sha256": seal(proof),
        "stopped_sha256": seal(stopped),
        "database_container_sha256": seal(STOP["identity"](db_row)),
        "stopped_count": len(stopped),
    }


def database_pin(database_container_id):
    """Read the actual database container's PostgreSQL identity before closure."""
    require(HEX.fullmatch(database_container_id), "DATABASE_PIN_INVALID")
    query = """BEGIN READ ONLY;
SET LOCAL statement_timeout='3000ms';
SELECT json_build_object('system_id',(pg_control_system()).system_identifier::text,
 'database',current_database(),'oid',(SELECT oid::bigint FROM pg_database WHERE datname=current_database()));
COMMIT;"""
    value = json.loads(CUSTODY["run"]([
        "docker", "exec", "-i", database_container_id, "sh", "-c", CUSTODY["PSQL"],
    ], input=query.encode()))
    require(set(value) == {"system_id", "database", "oid"}, "DATABASE_PIN_INVALID")
    return value


def empty_snapshot(value):
    require(isinstance(value, str), "SNAPSHOT_INVALID")
    parts = value.split(":")
    require(len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit()
            and not parts[2] and int(parts[0]) == int(parts[1]) > 0,
            "SNAPSHOT_NOT_QUIESCENT")
    return int(parts[1])


def capture(connection, *, admission_open):
    """Observe a pinned administrative connection without assigning an XID."""
    require(not connection.in_transaction(), "TRANSACTION_ALREADY_OPEN")
    with connection.begin():
        connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        connection.execute(text("SET LOCAL statement_timeout='120000ms'"))
        connection.execute(text("SET LOCAL lock_timeout='1500ms'"))
        row = connection.execute(text("""
            SELECT (pg_control_system()).system_identifier::text, current_database(),
                   d.oid::bigint, d.datallowconn, pg_current_snapshot()::text,
                   pg_current_xact_id_if_assigned() IS NULL, a.pid, a.backend_start
            FROM pg_database d, pg_stat_activity a
            WHERE d.datname=current_database() AND a.pid=pg_backend_pid()
        """)).one()
        system_id, database, oid, admission, snapshot, no_xid, pid, started = row
        require(admission is admission_open and no_xid is True, "ADMISSION_OR_XID_INVALID")
        empty_snapshot(snapshot)
        require(connection.scalar(text("SHOW track_activities")) == "on"
                and connection.scalar(text("SHOW max_prepared_transactions")) == "0",
                "ACTIVITY_CONFIGURATION_INVALID")
        require(connection.scalar(text("SELECT count(*) FROM pg_prepared_xacts")) == 0,
                "PREPARED_TRANSACTIONS")
        connection.execute(text("SELECT pg_stat_clear_snapshot()"))
        require(connection.scalar(text("""
            SELECT count(*) FROM pg_stat_activity
            WHERE datname=current_database() AND pid<>pg_backend_pid()
        """)) == 0, "OTHER_BACKENDS_PRESENT")
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
        require(revision == "0067_vector_lock_order", "BASELINE_REVISION_INVALID")
        claims = {name: connection.scalar(text(
            f"SELECT count(*) FROM public.{name} WHERE {predicate}"))
            for name, predicate in CLAIMS.items()}
        require(not any(claims.values()), "UNRESOLVED_DURABLE_CLAIM")
        # Refuse relation types not covered by the transactional witness.
        require(connection.scalar(text("""
            SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
              AND (c.relpersistence<>'p' OR c.relkind='f')
        """)) == 0 and connection.scalar(text(
            "SELECT count(*) FROM pg_largeobject_metadata")) == 0,
            "UNSUPPORTED_RELATION_SCOPE")
        seqs = []
        for seq in connection.execute(text("""
            SELECT n.nspname, c.relname, c.oid::bigint, s.seqstart, s.seqincrement,
                   s.seqmax, s.seqmin, s.seqcache, s.seqcycle
            FROM pg_sequence s JOIN pg_class c ON c.oid=s.seqrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            ORDER BY n.nspname,c.relname
        """)).all():
            query = sql.SQL("SELECT last_value,is_called FROM {}").format(
                sql.Identifier(seq[0], seq[1])).as_string()
            state = connection.exec_driver_sql(query).one()
            seqs.append([*seq, *state])
        # Same count coverage and SQL construction used by the existing
        # backup/restore procedure. Never execute SQL supplied by a receipt.
        names = connection.scalars(text("""
            SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace
              AND relkind='r' ORDER BY relname
        """)).all()
        require(names, "TABLE_INVENTORY_REQUIRED")
        counts_sql = sql.SQL("SELECT jsonb_object_agg(name, amount)::text FROM ({}) AS counts").format(
            sql.SQL(" UNION ALL ").join(sql.SQL(
                "SELECT {}::text AS name, count(*) AS amount FROM public.{}").format(
                sql.Literal(name), sql.Identifier(name)) for name in names)).as_string()
        counts = connection.exec_driver_sql(counts_sql).scalar_one()
        require(connection.scalar(text(
            "SELECT pg_current_xact_id_if_assigned() IS NULL")) is True,
            "OBSERVER_ASSIGNED_XID")
        return {
            "database": {"system_id": system_id, "database": database, "oid": oid},
            "backend": {"pid": pid, "started_at": started.isoformat()},
            "revision": revision, "snapshot": snapshot, "admission_open": admission,
            "claims": claims, "sequence_sha256": seal(seqs), "sequence_count": len(seqs),
            "counts_sql": counts_sql, "counts": counts,
        }


def capture_before(connection, spec):
    """Bind stopped Docker inventory and actual database to the pre-backup witness."""
    stopped = stopped_inventory(spec)
    pin = database_pin(spec["database_container_id"])
    snapshot = capture(connection, admission_open=True)
    require(pin == snapshot["database"], "DATABASE_IDENTITY_CHANGED")
    require(stopped_inventory(spec) == stopped, "STOPPED_INVENTORY_CHANGED")
    return {"version": 1, "stopped": stopped, "snapshot": snapshot}


def verify_continuity(before, after):
    require(before["admission_open"] is True and after["admission_open"] is False,
            "ADMISSION_STATE_INVALID")
    for name in ("database", "backend", "revision", "claims", "sequence_sha256",
                 "sequence_count", "counts_sql", "counts"):
        require(before[name] == after[name], "STATE_CHANGED_" + name.upper())
    # ALTER DATABASE ALLOW_CONNECTIONS false is itself one transactional catalog
    # update. Reject every other completed XID (even an aborted transaction, or
    # unrelated cluster activity). Sequence state is checked separately.
    require(empty_snapshot(after["snapshot"]) == empty_snapshot(before["snapshot"]) + 1,
            "TRANSACTION_GAP")
    return {
        "status": "BACKUP_BOUNDARY_VERIFIED",
        "scope": "TRANSACTIONAL_DURABLE_STATE_AND_SEQUENCE_STATE",
        "closure_xid_advance": 1, "other_backends": 0, "active_claims": 0,
        "database_sha256": seal(before["database"]),
        "before_sha256": seal(before), "after_sha256": seal(after),
    }


def file_hash(path, helpers):
    path = helpers["sealed"](path)
    require(path.stat().st_size > 0, "EMPTY_FILE")
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_json(path, helpers):
    return json.loads(helpers["private_bytes"](path), object_pairs_hook=helpers["unique_pairs"])


def verify_artifacts(directory, *, helpers, as_of=None):
    """Validate backup/restore semantics without observing a live service.

    This is a static artifact review, not stopped-writer custody or proof of
    continuity. verify_bundle additionally observes the stopped inventory.
    """
    folder = helpers["sealed"](directory, directory=True)
    pins = {}
    def pinned_json(name):
        raw = helpers["private_bytes"](folder / name)
        pins[name] = sha256(raw).hexdigest()
        return json.loads(raw, object_pairs_hook=helpers["unique_pairs"])

    before = pinned_json("custody.json")
    pinned_json("stop-spec.json")
    require(set(before) == {"version", "stopped", "snapshot"}
            and type(before["version"]) is int and before["version"] == 1, "CUSTODY_INVALID")
    expected = pinned_json("expected.json")
    snap = before["snapshot"]
    require(snap["admission_open"] is True and snap["revision"] == "0067_vector_lock_order"
            and set(snap["claims"]) == set(CLAIMS)
            and all(type(n) is int and n == 0 for n in snap["claims"].values()),
            "CUSTODY_SNAPSHOT_INVALID")
    empty_snapshot(snap["snapshot"])
    backup_sha = file_hash(folder / "backup.dump", helpers)
    roles_sha = file_hash(folder / "roles.sql", helpers)
    require(expected == {"backup_sha256": backup_sha, "roles_sha256": roles_sha,
                         "database": snap["database"]["database"], "revision": snap["revision"],
                         "counts_sql": snap["counts_sql"], "counts": snap["counts"]},
            "BACKUP_EXPECTATION_MISMATCH")
    receipt = pinned_json("restore-receipt.json")
    require(set(receipt) == {"status", "backup_sha256", "roles_sha256",
                             "revision", "verified_at_utc"}
            and receipt["status"] == "RESTORE_VERIFIED"
            and receipt["backup_sha256"] == backup_sha and receipt["roles_sha256"] == roles_sha
            and receipt["revision"] == snap["revision"], "RESTORE_RECEIPT_MISMATCH")
    restored = datetime.fromisoformat(receipt["verified_at_utc"])
    now = datetime.now(UTC) if as_of is None else as_of
    require(isinstance(now, datetime) and now.utcoffset() == timedelta(0),
            "RESTORE_REFERENCE_TIME_INVALID")
    require(restored.utcoffset() == timedelta(0)
            and timedelta(0) <= now - restored <= timedelta(minutes=30)
            and restored.timestamp() >= max((folder / name).stat().st_mtime
                                            for name in ("backup.dump", "roles.sql")),
            "RESTORE_WINDOW_INVALID")
    require(all(helpers["digest"](folder / name) == value for name, value in pins.items()),
            "ARTIFACT_METADATA_CHANGED")
    facts = {
        "version": 2, "custody_sha256": pins["custody.json"],
        "stop_spec_sha256": pins["stop-spec.json"],
        "backup_sha256": backup_sha, "roles_sha256": roles_sha,
        "expected_sha256": pins["expected.json"],
        "restore_sha256": pins["restore-receipt.json"],
        "no_write_gap": "PENDING_CLOSURE",
    }
    return facts, before


def verify_bundle(directory, *, helpers):
    """Re-read actual artifacts and observe the sealed stopped inventory."""
    facts, before = verify_artifacts(directory, helpers=helpers)
    folder = Path(directory)
    require(stopped_inventory(read_json(folder / "stop-spec.json", helpers)) == before["stopped"],
            "STOPPED_INVENTORY_CHANGED")
    require(helpers["digest"](folder / "stop-spec.json") == facts["stop_spec_sha256"]
            and helpers["digest"](folder / "custody.json") == facts["custody_sha256"],
            "CUSTODY_CHANGED")
    return facts, before


def verify_boundary(directory, *, helpers, target, window, expected_facts, include_witness=False):
    """Called only inside the executor's actual exclusive admission window."""
    window.verify()
    facts, before = verify_bundle(directory, helpers=helpers)
    require(facts == expected_facts, "BUNDLE_CHANGED")
    after = capture(target, admission_open=False)
    window.verify()
    receipt = verify_continuity(before["snapshot"], after)
    require(stopped_inventory(read_json(Path(directory) / "stop-spec.json", helpers))
            == before["stopped"], "STOPPED_INVENTORY_CHANGED")
    result = {**receipt, "bundle_sha256": seal(facts),
              "stopped_sha256": before["stopped"]["stopped_sha256"]}
    return (result, after) if include_witness else result
