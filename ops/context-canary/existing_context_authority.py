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


def ref(runtime, directory, operation, binding):
    require(operation in OPS, "OPERATION_INVALID")
    return sha256(runtime["canonical"]({"package": runtime["digest"](directory / "package.json"),
        "operation": operation, "maintenance": runtime["read"](binding)})).hexdigest()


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
        record = verifier(comment_id, operation, ROOT, package["artifact"], archive=Path(package["archive"]),
                          approval_ref=ref(runtime, directory, operation, binding), return_record=True,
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
        from attention_router.web.context_existing_ingress import existing_reader_url
        require(settings.app_env == "production" and canary_configured(), "CANARY_CONFIGURATION_REQUIRED")
        scope = dict(tenant_id=settings.cognitive_runtime_canary_tenant_id, owner_id=settings.staged_context_canary_owner_id,
                     binding_id=settings.persistent_memory_canary_binding_id, account=settings.staged_context_canary_source_account,
                     start=env["OWNER_DIRECT_TEXT_START_AT"])
        mounts = {m["target"]: Path(m["source"].replace("$$", "$")) for m in config["volumes"] if m["type"] == "bind"}
        runtime["join_runtime_gate"](package)
        gate = configured_gate()
        require(gate is not None, "MAINTENANCE_REQUIRED")
        with gate.verify_maintenance_hold(runtime["read"](binding)) as held:
            held()
            runtime["check"](directory)
            marker["state"] = "STARTED"
            marker["attempts"].append({"operation": operation, "comment_id": comment_id})
            runtime["write"](marker_path, marker)
            engine = create_engine(settings.database_url, hide_parameters=True, connect_args={"connect_timeout": 4})
            try:
                with Session(engine) as session, session.begin():
                    if operation == "authority_apply":
                        passwords = {}
                        for role, name in zip(role_names(scope), ("context_reader_dsn", "context_consent_writer_dsn"), strict=True):
                            url = existing_reader_url(runtime["private"](mounts["/run/secrets/" + name]).read_bytes(),
                                                      role, settings.database_url)
                            passwords[role] = url.password
                        result = provision(session, scope=scope, anchor_path=mounts["/run/context-epoch"] / "anchor.sqlite",
                                           authority_id=env["CONTEXT_EPOCH_AUTHORITY_ID"], environment=env["CONTEXT_EPOCH_ENVIRONMENT"],
                                           key=runtime["private"](mounts["/run/secrets/context_epoch_key"]).read_bytes(),
                                           passwords=passwords, held=held)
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
    parser.add_argument("operation", choices=sorted(OPS | {"authorization-ref"}))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--for-operation", choices=sorted(OPS))
    parser.add_argument("--binding", required=True, type=Path)
    parser.add_argument("--comment-id", type=int)
    args = parser.parse_args()
    try:
        if args.operation == "authorization-ref":
            module = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
            print(ref(module, args.directory, args.for_operation, args.binding))
        else:
            require(args.comment_id, "APPROVAL_REQUIRED")
            print(json.dumps(execute(args.operation, args.directory, args.comment_id, args.binding), sort_keys=True))
    except BaseException:
        raise SystemExit("EXISTING_CONTEXT_AUTHORITY_REFUSED") from None
