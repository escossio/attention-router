"""Provision the existing API's scoped roles, fence and durable epoch.

Consumes the same sealed runtime package and independent per-operation approval.
No source consent, message lookup, session creation, schema migration or historical
import. A failure preserves the hold and any independent epoch for reconciliation.
"""

import argparse
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[2]
OPS = {"authority_apply", "authority_disable"}


def require(value, reason):
    if not value:
        raise ValueError("EXISTING_AUTHORITY_" + reason)


def role_names(scope):
    tag = sha256("\0".join(scope[name] for name in ("tenant_id", "owner_id", "account")).encode()).hexdigest()[:12]
    return ("andy_ctx_rd_" + tag, "andy_ctx_wr_" + tag)


def set_role_passwords(connection, passwords):
    """Generate SCRAM locally; plaintext never enters SQL or server diagnostics."""
    from psycopg import sql
    with connection.cursor() as cursor:
        for role, password in passwords.items():
            verifier = connection.pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256")
            require(verifier.startswith(b"SCRAM-SHA-256$"), "SCRAM_REQUIRED")
            cursor.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(verifier.decode("ascii"))))


def provision(session, *, scope, anchor_path, authority_id, environment, key, passwords, held):
    """Called only after outer promotion+hold verification; tested on disposable PG."""
    from sqlalchemy import text
    from attention_router.application.context_epoch import ContextEpoch
    from attention_router.application.context_validity import ContextValidity
    from attention_router.infrastructure.context_epoch_durable import DurableEpochAuthority

    require(session.in_transaction() and session.get_bind().dialect.name == "postgresql", "TRANSACTION_REQUIRED")
    session.execute(text("SET LOCAL lock_timeout='1500ms'"))
    session.execute(text("SET LOCAL statement_timeout='20000ms'"))
    require(session.scalars(text("SELECT version_num FROM alembic_version")).all() == ["0072_context_index_fence"],
            "SCHEMA_REQUIRED")
    require(set(scope) == {"tenant_id", "owner_id", "binding_id", "account", "start"}, "SCOPE_INVALID")
    roles = role_names(scope)
    require(set(passwords) == set(roles), "ROLE_CREDENTIALS_INVALID")
    require(not session.scalar(text("SELECT EXISTS(SELECT 1 FROM andy_context_fenced_tenants WHERE tenant_id=:tenant)"),
                               {"tenant": scope["tenant_id"]}), "TENANT_ALREADY_PROVISIONED")
    for role in roles:
        flags = session.execute(text("SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication,"
                                     "rolcanlogin,rolpassword IS NULL FROM pg_authid WHERE rolname=:role"),
                                {"role": role}).one_or_none()
        require(flags is not None and not any(flags[:5]) and flags[5] and flags[6], "ROLE_NOT_PRISTINE")
        require(isinstance(passwords[role], str) and len(passwords[role]) >= 32, "ROLE_CREDENTIALS_INVALID")
    context = ContextValidity(session, tenant_id=scope["tenant_id"], binding_id=scope["binding_id"],
                              owner_human_identity_id=scope["owner_id"], source_account=scope["account"],
                              start=datetime.fromisoformat(scope["start"]), now=datetime.now(UTC),
                              source_allowed=lambda *a, **kw: False)
    domain = ContextEpoch.domain_for(environment, context)
    checkpoint = ContextEpoch.checkpoint_for(context)
    held()
    # Existing G4 roles have no password. Set SCRAM material from private files,
    # never arguments or logging. Any subsequent failure rolls back these roles.
    set_role_passwords(session.connection().connection.driver_connection, passwords)
    # The epoch is deliberately outside the PostgreSQL rollback domain. Never
    # reset/remove it automatically if commit or later steps become uncertain.
    DurableEpochAuthority.provision(Path(anchor_path), authority_id=authority_id, key=key,
                                   domain=domain, checkpoint=checkpoint)
    session.execute(text("INSERT INTO andy_context_fenced_tenants(tenant_id,enabled) VALUES (:tenant,true)"),
                    {"tenant": scope["tenant_id"]})
    held()
    return {"status": "PROVISIONED", "domain": domain, "checkpoint": checkpoint}


def disable(session, *, tenant, held):
    from sqlalchemy import text
    held()
    changed = session.execute(text("UPDATE andy_context_fenced_tenants SET enabled=false "
                                   "WHERE tenant_id=:tenant AND enabled=true RETURNING tenant_id"), {"tenant": tenant}).all()
    require(len(changed) == 1, "FENCE_STATE_CHANGED")
    held()
    return {"status": "DISABLED_HISTORY_PRESERVED"}


def authority_inputs(runtime, directory, package, *, require_empty_anchor=False):
    """Resolve the exact sealed runtime mounts without connecting or provisioning.

    Return values are private process inputs: never serialize or log them.
    The canonical existing transport verifier remains the only DSN validator.
    """
    from attention_router.web.context_existing_ingress import existing_reader_url

    config = runtime["unescape_interpolation"](
        runtime["read"](directory / "on.json"))["services"][package["identity"]["service"]]
    env = config["environment"]
    scope_fields = {
        "tenant_id": "COGNITIVE_RUNTIME_CANARY_TENANT_ID",
        "owner_id": "STAGED_CONTEXT_CANARY_OWNER_ID",
        "binding_id": "PERSISTENT_MEMORY_CANARY_BINDING_ID",
        "account": "STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT",
        "start": "OWNER_DIRECT_TEXT_START_AT",
    }
    needed = set(scope_fields.values()) | {"DATABASE_URL", "CONTEXT_EPOCH_AUTHORITY_ID",
                                          "CONTEXT_EPOCH_ENVIRONMENT"}
    require(needed <= set(env) and all(isinstance(env[k], str) and env[k] for k in needed),
            "CONFIGURATION_INCOMPLETE")
    scope = {field: env[name] for field, name in scope_fields.items()}
    require(scope["account"] != "default" and datetime.fromisoformat(scope["start"]).utcoffset() is not None,
            "SCOPE_INVALID")
    targets = {"/run/secrets/context_reader_dsn", "/run/secrets/context_consent_writer_dsn",
               "/run/secrets/context_epoch_key", "/run/context-epoch"}
    mounts = {}
    for mount in config.get("volumes", []):
        target = mount.get("target")
        if target in targets:
            require(target not in mounts and mount.get("type") == "bind"
                    and type(mount.get("read_only")) is bool
                    and mount["read_only"] == target.startswith("/run/secrets/"),
                    "AUTHORITY_MOUNT_INVALID")
            mounts[target] = runtime["private"](mount["source"], directory=target == "/run/context-epoch")
    require(set(mounts) == targets and len(set(mounts.values())) == len(targets),
            "AUTHORITY_MOUNTS_REQUIRED")

    def secret(name):
        path = mounts["/run/secrets/" + name]
        expected = package["secrets"].get(str(path))
        with path.open("rb") as stream:
            data = stream.read(65537)
        require(expected == sha256(data).hexdigest() and len(data) <= 65536,
                "AUTHORITY_SECRET_CHANGED")
        return data

    passwords = {}
    for role, name in zip(role_names(scope), ("context_reader_dsn", "context_consent_writer_dsn"), strict=True):
        url = existing_reader_url(secret(name), role, env["DATABASE_URL"])
        require(len(url.password) >= 32, "ROLE_CREDENTIALS_INVALID")
        passwords[role] = url.password
    key = secret("context_epoch_key")
    require(len(key) >= 32, "AUTHORITY_KEY_INVALID")
    anchor_path = mounts["/run/context-epoch"] / "anchor.sqlite"
    if require_empty_anchor:
        require(not any(anchor_path.parent.iterdir()), "AUTHORITY_ANCHOR_NOT_PRISTINE")
    return {"scope": scope, "anchor_path": anchor_path, "authority_id": env["CONTEXT_EPOCH_AUTHORITY_ID"],
            "environment": env["CONTEXT_EPOCH_ENVIRONMENT"], "key": key, "passwords": passwords}


def ref(runtime, directory, operation, binding):
    require(operation in OPS, "OPERATION_INVALID")
    return sha256(runtime["canonical"]({"package": runtime["digest"](directory / "package.json"),
        "operation": operation, "maintenance": runtime["read"](binding)})).hexdigest()


def verify_offline_provision(directory, database_directory, journal_sha256, *, held):
    """Observe an already provisioned authority without mutating PostgreSQL or epoch."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from attention_router.application.context_epoch import ContextEpoch
    from attention_router.application.context_validity import ContextValidity
    from attention_router.infrastructure.context_epoch_durable import DurableEpochAuthority

    runtime = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    executor = runpy.run_path(str(ROOT / "ops/context-canary/execute_offline_database.py"))
    role_plan = runpy.run_path(str(ROOT / "ops/context-canary/role_plan.py"))
    roles = runpy.run_path(str(ROOT / "ops/context-canary/release_roles.py"))
    handoff = executor["inspect_v2_authority_handoff"](
        database_directory, directory, journal_sha256=journal_sha256)
    package, state = runtime["check"](directory)
    require(state["state"] == "OFF"
            and handoff["package_sha256"] == runtime["digest"](directory / "package.json"),
            "OFFLINE_RUNTIME_CHANGED")
    inputs = authority_inputs(runtime, directory, package)
    scope = inputs["scope"]
    acl = json.loads(executor["private_bytes"](Path(database_directory) / "acl.json"),
                     object_pairs_hook=executor["unique_pairs"])
    expected_database = handoff["database_sha256"]
    expected_anchor = handoff["anchor_sha256"]
    require(sha256(inputs["anchor_path"].read_bytes()).hexdigest() == expected_anchor,
            "OFFLINE_EPOCH_FILE_CHANGED")
    config = runtime["unescape_interpolation"](
        runtime["read"](directory / "on.json"))["services"][package["identity"]["service"]]
    engine = create_engine(config["environment"]["DATABASE_URL"],
                           hide_parameters=True, connect_args={"connect_timeout": 4})
    try:
        held()
        with engine.connect() as connection, connection.begin():
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text("SET LOCAL statement_timeout='5000ms'"))
            identity = connection.execute(text(
                "SELECT (pg_control_system()).system_identifier::text, current_database(), "
                "(SELECT oid::bigint FROM pg_database WHERE datname=current_database())")).one()
            observed = {"system_id": identity[0], "database": identity[1], "oid": identity[2]}
            require(sha256(executor["canonical"](observed)).hexdigest() == expected_database,
                    "OFFLINE_DATABASE_CHANGED")
            require(connection.execute(text("SELECT version_num FROM alembic_version")).all()
                    == [("0072_context_index_fence",)], "OFFLINE_SCHEMA_CHANGED")
            require(connection.execute(text(
                "SELECT tenant_id,enabled FROM andy_context_fenced_tenants")).all()
                    == [(scope["tenant_id"], True)], "OFFLINE_FENCE_CHANGED")
            for role in role_names(scope):
                flags = connection.execute(text(
                    "SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,"
                    "rolreplication,rolcanlogin FROM pg_roles WHERE rolname=:role"),
                    {"role": role}).one_or_none()
                require(flags is not None and not any(flags[:5]) and flags[5],
                        "OFFLINE_ROLE_CHANGED")
            observed_acl = role_plan["audit_catalog"](connection, legacy_roles=acl["roles"])
            require(all(observed_acl["tables"][table]["roles"] == acl["tables"][table]["roles"]
                        for table in acl["tables"]), "OFFLINE_LEGACY_ACL_CHANGED")
            names = role_names(scope)
            for role in names:
                roles["_verify_effective_privileges"](
                    connection, role, reader=role == names[0], plan=role_plan)
            with Session(bind=connection, join_transaction_mode="rollback_only") as session:
                context = ContextValidity(
                    session, tenant_id=scope["tenant_id"], binding_id=scope["binding_id"],
                    owner_human_identity_id=scope["owner_id"], source_account=scope["account"],
                    start=datetime.fromisoformat(scope["start"]), now=datetime.now(UTC),
                    source_allowed=lambda *a, **kw: False)
                durable = DurableEpochAuthority(
                    inputs["anchor_path"], authority_id=inputs["authority_id"], key=inputs["key"])
                epoch = ContextEpoch(
                    durable, authority_id=inputs["authority_id"],
                    environment=inputs["environment"], key=inputs["key"])
                require(epoch.token(context).revision == 0, "OFFLINE_EPOCH_CHANGED")
            held()
        require(sha256(inputs["anchor_path"].read_bytes()).hexdigest() == expected_anchor,
                "OFFLINE_EPOCH_FILE_CHANGED")
        held()
    finally:
        engine.dispose()
    return handoff


def adopt_offline(directory, database_directory, journal_sha256, binding):
    """Transfer a verified offline provision into the existing runtime state."""
    runtime = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    with runtime["locked"](directory):
        package, state = runtime["check"](directory)
        require(state["state"] == "OFF", "RUNTIME_MUST_BE_OFF")
        marker_path = directory / "authority-state.json"
        require(not marker_path.exists() and not marker_path.is_symlink(),
                "AUTHORITY_MARKER_ALREADY_EXISTS")
        runtime["join_runtime_gate"](package)
        from attention_router.infrastructure.maintenance_gate import configured_gate
        gate = configured_gate()
        require(gate is not None, "MAINTENANCE_REQUIRED")
        with gate.verify_maintenance_hold(runtime["read"](binding)) as held:
            held()
            handoff = verify_offline_provision(
                directory, database_directory, journal_sha256, held=held)
            require(runtime["check"](directory) == (package, state)
                    and not marker_path.exists() and not marker_path.is_symlink(),
                    "OFFLINE_INPUT_CHANGED")
            held()
            runtime["write"](marker_path, {
                "state": "PROVISIONED",
                "package_sha256": handoff["package_sha256"],
                "attempts": [],
                "receipt": {
                    "status": "OFFLINE_PROVISION_ADOPTED",
                    "attempt_id": handoff["attempt_id"],
                    "journal_sha256": journal_sha256,
                    "plan_sha256": handoff["plan_sha256"],
                    "database_sha256": handoff["database_sha256"],
                    "authority_receipt_sha256": handoff["authority_receipt_sha256"],
                    "anchor_sha256": handoff["anchor_sha256"],
                    "custody_sha256": handoff["custody_sha256"],
                    "reopened_observation_sha256": handoff["reopened_observation_sha256"],
                },
                "offline_database_directory": str(database_directory),
            })
    return {"status": "PROVISIONED", "source_grants": "UNCHANGED",
            "admission": "OBSERVED_OPEN"}


def execute(operation, directory, comment_id, binding):
    require(operation in OPS, "OPERATION_INVALID")
    runtime = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    with runtime["locked"](directory):
        package, state = runtime["check"](directory)
        require(state["state"] == "OFF", "RUNTIME_MUST_BE_OFF")
        marker_path = directory / "authority-state.json"
        package_hash = runtime["digest"](directory / "package.json")
        marker = runtime["read"](marker_path) if marker_path.exists() else {
            "state": "NEW", "attempts": [], "package_sha256": package_hash}
        require(marker.get("package_sha256") == package_hash, "PACKAGE_CHANGED")
        require(marker["state"] == ("NEW" if operation == "authority_apply" else "PROVISIONED"), "STATE_REFUSED")
        require(not any(a["comment_id"] == comment_id for a in marker["attempts"]), "APPROVAL_ALREADY_USED")
        verifier = runpy.run_path(str(ROOT / "ops/context-canary/verify_github_promotion.py"))["verify"]
        approval_ref = ref(runtime, directory, operation, binding)
        record = verifier(comment_id, operation, ROOT, package["artifact"], archive=Path(package["archive"]),
                          approval_ref=approval_ref, return_record=True,
                          runtime_profile="existing-api")
        require(record["sha"] == package["sha"] and record["oci_image_id"] == package["candidate_image"], "PROMOTION_MISMATCH")
        config = runtime["read"](directory / "on.json")["services"][package["identity"]["service"]]
        env = {k: str(v).replace("$$", "$") for k, v in config["environment"].items()}
        names = {"APP_ENV", "DATABASE_URL", "CLIENT_SESSION_ENABLED", "STAGED_CONTEXT_PRIVATE_CANARY_ENABLED",
                 "CONTEXT_EPOCH_AUTHORITY_CANARY_ENABLED", "COGNITIVE_RUNTIME_CANARY_TENANT_ID",
                 "PERSISTENT_MEMORY_CANARY_BINDING_ID", "STAGED_CONTEXT_CANARY_OWNER_ID",
                 "STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT", "OWNER_DIRECT_TEXT_START_AT"}
        require(names <= set(env), "CONFIGURATION_INCOMPLETE")
        os.environ.update({k: env[k] for k in names})
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from attention_router.config import settings
        from attention_router.application.context_canary_gate import canary_configured
        from attention_router.infrastructure.maintenance_gate import configured_gate
        require(settings.app_env == "production" and canary_configured(), "CANARY_CONFIGURATION_REQUIRED")
        scope = dict(tenant_id=settings.cognitive_runtime_canary_tenant_id, owner_id=settings.staged_context_canary_owner_id,
                     binding_id=settings.persistent_memory_canary_binding_id, account=settings.staged_context_canary_source_account,
                     start=env["OWNER_DIRECT_TEXT_START_AT"])
        runtime["join_runtime_gate"](package)
        gate = configured_gate()
        require(gate is not None, "MAINTENANCE_REQUIRED")
        with gate.verify_maintenance_hold(runtime["read"](binding)) as held:
            held()
            current_package, current_state = runtime["check"](directory)
            require(current_package == package and current_state == state
                    and ref(runtime, directory, operation, binding) == approval_ref,
                    "AUTHORITY_INPUT_CHANGED")
            current_marker = runtime["read"](marker_path) if marker_path.exists() else {
                "state": "NEW", "attempts": [], "package_sha256": package_hash}
            require(current_marker == marker, "AUTHORITY_MARKER_CHANGED")
            if operation == "authority_apply":
                inputs = authority_inputs(runtime, directory, package)
                require(inputs["scope"] == scope, "AUTHORITY_SCOPE_CHANGED")
            held()
            marker["state"] = "STARTED"
            marker["attempts"].append({"operation": operation, "comment_id": comment_id})
            runtime["write"](marker_path, marker)
            engine = create_engine(settings.database_url, hide_parameters=True, connect_args={"connect_timeout": 4})
            try:
                with Session(engine) as session, session.begin():
                    if operation == "authority_apply":
                        result = provision(session, **inputs, held=held)
                    else:
                        result = disable(session, tenant=scope["tenant_id"], held=held)
                    held()
                marker["state"] = "PROVISIONED" if operation == "authority_apply" else "DISABLED"
                marker["receipt"] = result
                runtime["write"](marker_path, marker)
            except BaseException:
                marker["state"] = "UNCONFIRMED"
                runtime["write"](marker_path, marker)
                raise
            finally:
                engine.dispose()
    return {"status": marker["state"], "source_grants": "UNCHANGED", "admission": "HELD"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=sorted(OPS | {"authorization-ref", "authority_adopt_offline"}))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--for-operation", choices=sorted(OPS))
    parser.add_argument("--binding", required=True, type=Path)
    parser.add_argument("--comment-id", type=int)
    parser.add_argument("--database-directory", type=Path)
    parser.add_argument("--journal-sha256")
    args = parser.parse_args()
    try:
        if args.operation == "authorization-ref":
            module = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
            print(ref(module, args.directory, args.for_operation, args.binding))
        elif args.operation == "authority_adopt_offline":
            require(args.database_directory is not None and args.journal_sha256,
                    "OFFLINE_HANDOFF_INPUTS_REQUIRED")
            print(json.dumps(adopt_offline(args.directory, args.database_directory,
                                           args.journal_sha256, args.binding), sort_keys=True))
        else:
            require(args.comment_id, "APPROVAL_REQUIRED")
            print(json.dumps(execute(args.operation, args.directory, args.comment_id, args.binding), sort_keys=True))
    except BaseException:
        raise SystemExit("EXISTING_CONTEXT_AUTHORITY_REFUSED") from None
