"""Derive real phase evidence inside an explicitly authorized, held intervention.

Default check is inert. Preparation binds the real catalog/ACL and a freshly
restored backup to the existing approval contract. It never issues consent,
publishes GitHub records or performs schema/runtime mutations.
"""

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import runpy
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops/context-canary"
C = runpy.run_path(str(OPS / "existing_intervention.py"))
R = C["RUNTIME"]
read, write, digest, require = (R[k] for k in ("read", "write", "digest", "require"))


def run(args, *, data=None):
    result = subprocess.run([str(x) for x in args], input=data, capture_output=True, timeout=1800)
    require(result.returncode == 0, "PHASE_EVIDENCE_COMMAND_REFUSED")
    return result.stdout


def backup(database_container, folder):
    for name, utility in (("backup.dump", 'pg_dump -Fc --create -U "$POSTGRES_USER" "$POSTGRES_DB"'),
                          ("roles.sql", 'pg_dumpall --roles-only --no-role-passwords -U "$POSTGRES_USER"')):
        fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            result = subprocess.run(["docker", "exec", database_container, "sh", "-c", "exec " + utility],
                                    stdout=stream, stderr=subprocess.DEVNULL, timeout=900)
            stream.flush()
            os.fsync(stream.fileno())
        require(result.returncode == 0 and (folder / name).stat().st_size > 0, "BACKUP_FAILED")


def restore_on_worker(folder, worker):
    require(worker in {"ci01", "ci02", "ci03"}, "EXISTING_WORKER_REQUIRED")
    remote = run(["ssh", worker, "umask 077; mktemp -d /srv/andy-ci/work/andy-backup-XXXXXXXX"]).decode().strip()
    import re
    require(re.fullmatch(r"/srv/andy-ci/work/andy-backup-[A-Za-z0-9]{8}", remote), "WORKER_DIRECTORY_INVALID")
    try:
        for source in [folder / n for n in ("backup.dump", "roles.sql", "expected.json")] + [OPS / "restore_existing_backup_worker.py"]:
            # scp preserves the local private mode; the code contains no secrets.
            run(["scp", "-p", source, worker + ":" + remote + "/" + source.name])
        result = json.loads(run(["ssh", worker, "python3 " + shlex.quote(remote + "/restore_existing_backup_worker.py")
                                + " " + shlex.quote(remote)]))
        require(result.get("status") == "RESTORE_VERIFIED"
                and result.get("backup_sha256") == digest(folder / "backup.dump")
                and result.get("roles_sha256") == digest(folder / "roles.sql"), "RESTORE_UNCONFIRMED")
        write(folder / "restore-receipt.json", result)
        return result
    finally:
        # Fixed mktemp prefix and validated suffix; never any operator-supplied path.
        run(["ssh", worker, "rm -rf -- " + shlex.quote(remote)])


def prepare(directory, operation, authorization, worker):
    with R["locked"](directory):
        manifest, env = C["load"](directory)
        manifest_hash = digest(directory / "manifest.json")
        require(authorization == manifest_hash, "EXPLICIT_INTERVENTION_AUTHORIZATION_REQUIRED")
        state = read(directory / "state.json") if (directory / "state.json").exists() else C["new_state"](manifest_hash)
        C["validate_journal"](state, manifest_hash)
        mode = "apply" if operation in C["APPLY"] else "rollback"
        phases = C["APPLY"] if mode == "apply" else C["ROLLBACK"]
        require(len(state[mode]) < len(phases) and phases[len(state[mode])] == operation
                and operation not in {"gate_hold", "gate_release"}, "PHASE_ORDER_INVALID")
        C["prove"](manifest, state, mode, env)
        output = directory / "drafts" / (operation + ".json")
        require(not output.exists(), "DRAFT_ALREADY_EXISTS")
        R["private"](output.parent, directory=True)
        binding = C["binding_path"](directory, manifest, mode)
        inputs = {}
        if operation in {"schema_apply", "roles_apply"}:
            os.environ.update(env)  # This CLI is a fresh subprocess before Settings imports.
            from sqlalchemy import create_engine, text
            from sqlalchemy.engine import make_url
            from psycopg import sql
            schema = runpy.run_path(str(OPS / "release_schema.py"))
            audit = runpy.run_path(str(OPS / "audit_live_readonly.py"))
            roles = runpy.run_path(str(OPS / "role_plan.py"))
            maintenance = read(Path(manifest["maintenance"]["directory"]) / "package.json")
            folder = directory / (operation + "-evidence")
            require(not folder.exists(), "EVIDENCE_ALREADY_EXISTS")
            folder.mkdir(mode=0o700)
            with C["gate_for"](manifest).verify_maintenance_hold(read(binding)) as held:
                engine = create_engine(env["DATABASE_URL"], hide_parameters=True, connect_args={"connect_timeout": 4})
                try:
                    with engine.connect() as conn, conn.begin():
                        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
                        conn.execute(text("SET LOCAL statement_timeout='120000ms'"))
                        info = schema["baseline"](conn)
                        expected_revision = "0067_vector_lock_order" if operation == "schema_apply" else "0072_context_index_fence"
                        require(info["revision"] == expected_revision, "SCHEMA_PHASE_MISMATCH")
                        catalog = audit["snapshot"](conn)
                        acl = roles["audit_catalog"](conn, legacy_roles=sorted(catalog["effective_access_roles"]))
                        write(folder / "catalog.json", catalog)
                        write(folder / "acl.json", acl)
                        names = conn.scalars(text("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r' ORDER BY relname")).all()
                        counts_sql = sql.SQL("SELECT jsonb_object_agg(name, amount)::text FROM ({}) AS counts").format(
                            sql.SQL(" UNION ALL ").join(sql.SQL("SELECT {}::text AS name, count(*) AS amount FROM public.{}").format(
                                sql.Literal(name), sql.Identifier(name)) for name in names)).as_string()
                        counts = conn.exec_driver_sql(counts_sql).scalar_one()
                        vector = read(Path(manifest["maintenance"]["directory"]) / "vector/inspect-before.json")
                        vector_env = dict(item.split("=", 1) for item in vector["Config"]["Env"])
                        principal = make_url(vector_env["DATABASE_URL"]).username
                        superuser = conn.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=:role"), {"role": principal})
                        require(superuser is not None, "INDEXER_ROLE_UNAVAILABLE")
                        on = read(Path(manifest["runtime"]["directory"]) / "on.json")
                        api_env = next(iter(on["services"].values()))["environment"]
                        scope = {"tenant": api_env["COGNITIVE_RUNTIME_CANARY_TENANT_ID"],
                                 "owner": api_env["STAGED_CONTEXT_CANARY_OWNER_ID"],
                                 "account": api_env["STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT"],
                                 "indexer_roles": [] if superuser else [principal]}
                        if operation == "roles_apply":
                            write(folder / "scope.json", R["unescape_interpolation"](scope))
                        held()
                    backup(maintenance["database_container_id"], folder)
                    write(folder / "expected.json", {"backup_sha256": digest(folder / "backup.dump"),
                        "roles_sha256": digest(folder / "roles.sql"), "database": info["database"],
                        "revision": info["revision"], "counts_sql": counts_sql, "counts": counts})
                    receipt = restore_on_worker(folder, worker)
                    held()
                    approval = {"version": 1, "operation": operation, "confirmation": schema["CONFIRM"][operation],
                        "approved_at_utc": datetime.now(UTC).isoformat(), "database": info["database"], "system_id": info["system_id"],
                        "source_sha256": schema["source_digest"](ROOT), "catalog_sha256": digest(folder / "catalog.json"),
                        "acl_sha256": digest(folder / "acl.json"), "backup_path": str(folder / "backup.dump"),
                        "backup_sha256": receipt["backup_sha256"], "restore_status": receipt["status"],
                        "restore_backup_sha256": receipt["backup_sha256"], "restore_verified_at_utc": receipt["verified_at_utc"],
                        "maintenance_gate": read(binding)}
                    if operation == "roles_apply":
                        approval["scope_sha256"] = digest(folder / "scope.json")
                    approval["approval_ref"] = schema["schema_approval_ref"](approval)
                    write(folder / "approval.json", approval)
                    inputs = {name: {"path": str(folder / (name + ".json")), "sha256": digest(folder / (name + ".json"))}
                              for name in (("catalog", "acl", "approval", "scope") if operation == "roles_apply" else ("catalog", "acl", "approval"))}
                    reference = approval["approval_ref"]
                finally:
                    engine.dispose()
        elif operation == "maintenance_apply":
            module = runpy.run_path(str(OPS / "existing_writer_release.py"))
            reference = module["approval_ref"](Path(manifest["maintenance"]["directory"]), operation)
        else:
            with C["gate_for"](manifest).verify_maintenance_hold(read(binding)) as held:
                held()
                if operation.startswith("authority_"):
                    module = runpy.run_path(str(OPS / "existing_context_authority.py"))
                    reference = module["ref"](R, Path(manifest["runtime"]["directory"]), operation, binding)
                else:
                    reference = R["authorization_ref"](Path(manifest["runtime"]["directory"]), operation, binding)
        write(output, {"manifest_sha256": manifest_hash, "operation": operation,
                       "approval_ref": reference, "inputs": inputs})
        C["publication_phase"](directory, operation)
        return {"status": "ACTUAL_PHASE_EVIDENCE_PREPARED", "operation": operation}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("operation")
    parser.add_argument("--authorize-manifest", required=True)
    parser.add_argument("--worker", choices=("ci01", "ci02", "ci03"), default="ci03")
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.directory, args.operation, args.authorize_manifest, args.worker), sort_keys=True))
    except Exception:
        raise SystemExit("EXISTING_PHASE_EVIDENCE_REFUSED") from None
