"""Scoped operational enrollment and non-destructive disable, disposable PG only."""

from pathlib import Path
import runpy

import pytest
from sqlalchemy import create_engine, text

from attention_router.infrastructure.context_epoch_durable import DurableEpochAuthority
from test_postgres_context_transactions import world, boundary  # noqa: F401

pytestmark = pytest.mark.postgres
ops = runpy.run_path(str(Path(__file__).resolve().parents[2] / "ops/context-canary/existing_context_authority.py"))


def test_roles_fence_epoch_provision_then_disable_retains_history(Session, world, tmp_path):  # noqa: F811
    with Session() as db:
        context = boundary(db)
        args = context.arguments
        scope = dict(tenant_id=args["tenant_id"], owner_id=args["owner_human_identity_id"],
                     binding_id=args["binding_id"], account=args["source_account"], start=args["start"].isoformat())
    roles = ops["role_names"](scope)
    key = b"synthetic-epoch-provisioning-key-32-bytes"
    passwords = {role: "synthetic-password-" + role for role in roles}
    epoch_dir = tmp_path / "authority"
    epoch_dir.mkdir(mode=0o700)
    path = epoch_dir / "anchor.sqlite"
    holds = []
    try:
        with Session.begin() as db:
            for role in roles:
                db.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD NULL NOSUPERUSER NOBYPASSRLS"))
            before = db.execute(text("SELECT count(*) FROM context_source_consents")).scalar_one()
            receipt = ops["provision"](db, scope=scope, anchor_path=path, authority_id="synthetic-authority",
                                       environment="synthetic-existing", key=key, passwords=passwords,
                                       held=lambda: holds.append(True))
            assert receipt["status"] == "PROVISIONED"
        assert len(holds) == 2
        anchor = DurableEpochAuthority(path, authority_id="synthetic-authority", key=key)
        state, signature = anchor.read(receipt["domain"], "synthetic-challenge")
        assert state.checkpoint == receipt["checkpoint"] and signature
        snapshot = path.read_bytes()
        for role in roles:
            engine = create_engine(Session.kw["bind"].url.set(username=role, password=passwords[role]), hide_parameters=True)
            try:
                with engine.connect() as conn:
                    assert conn.scalar(text("SELECT current_user")) == role
            finally:
                engine.dispose()
        with Session.begin() as db:
            assert db.scalar(text("SELECT enabled FROM andy_context_fenced_tenants WHERE tenant_id=:id"),
                             {"id": scope["tenant_id"]}) is True
            assert db.scalar(text("SELECT count(*) FROM context_source_consents")) == before
            assert all(db.execute(text("SELECT rolpassword LIKE 'SCRAM-SHA-256$%' FROM pg_authid WHERE rolname=:role"),
                                  {"role": role}).scalar_one() for role in roles)
            result = ops["disable"](db, tenant=scope["tenant_id"], held=lambda: None)
            assert result["status"] == "DISABLED_HISTORY_PRESERVED"
        with Session() as db:
            assert db.scalar(text("SELECT enabled FROM andy_context_fenced_tenants WHERE tenant_id=:id"),
                             {"id": scope["tenant_id"]}) is False
            assert db.scalar(text("SELECT count(*) FROM context_source_consents")) == before
        assert path.read_bytes() == snapshot
        with Session.begin() as db, pytest.raises(ValueError, match="TENANT_ALREADY_PROVISIONED"):
            ops["provision"](db, scope=scope, anchor_path=path, authority_id="synthetic-authority",
                             environment="synthetic-existing", key=key, passwords=passwords, held=lambda: None)
    finally:
        with Session.begin() as db:
            for role in roles:
                db.execute(text(f"DROP ROLE IF EXISTS {role}"))
