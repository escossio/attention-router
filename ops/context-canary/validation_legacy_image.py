"""Run inside an exact legacy image against the disposable worker DB only.

This imports that image's ORM and never imports its application startup or runs
background jobs. All written rows belong to a synthetic transaction rolled back
on exit. A zero-row read of every mapped table catches missing-column regressions.
"""

from datetime import datetime, timezone
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import pkgutil
import re

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session


def main():
    raw = os.environ.get("DATABASE_URL", "")
    url = make_url(raw)
    if not (
        os.environ.get("APP_ENV") == "test"
        and os.environ.get("PUBLIC_POSTGRES_TEST_URL") == raw
        and url.drivername == "postgresql+psycopg"
        and url.username == "ar_test"
        and url.host in {"postgres", "127.0.0.1", "localhost"}
        and re.fullmatch(r"attention_router_test(?:_[0-9a-f]{10})?", url.database or "")
        and not url.query
    ):
        raise ValueError("LEGACY_VALIDATION_DISPOSABLE_DATABASE_REQUIRED")
    from attention_router.infrastructure import models
    import attention_router.infrastructure as infrastructure

    # App startup imports these declarative modules in normal operation. Import
    # declarations only, so the probe covers sessions/artifacts/context mappings
    # without starting listeners, schedulers or provider clients.
    for module in pkgutil.iter_modules(infrastructure.__path__):
        if module.name.endswith("_models"):
            importlib.import_module("attention_router.infrastructure." + module.name)

    engine = create_engine(url, hide_parameters=True)
    stamp = datetime.now(timezone.utc)
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.exec_driver_sql("SET LOCAL statement_timeout='5000ms'")
                connection.exec_driver_sql("SET LOCAL lock_timeout='1500ms'")
                if connection.scalar(text("SELECT version_num FROM alembic_version")) != "0072_context_index_fence":
                    raise ValueError("LEGACY_VALIDATION_SCHEMA_REQUIRED")
                checked = 0
                for mapper in models.Base.registry.mappers:
                    connection.execute(select(mapper.class_).limit(0))
                    checked += 1
                with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                    tenant = models.TenantRow(id="legacy-image-tenant", slug="legacy-image-tenant",
                                             name="Synthetic", status="ACTIVE", created_at=stamp, updated_at=stamp)
                    session.add(tenant)
                    session.flush()
                    binding = models.ActorBindingRow(
                        id="legacy-image-binding", tenant_id=tenant.id, source="synthetic",
                        external_actor_id="synthetic-owner", actor_key="owner", actor_category="owner",
                        display_name="Synthetic", is_active=True, binding_metadata={},
                        created_at=stamp, updated_at=stamp,
                    )
                    inbound = models.InboundEventRow(
                        id="legacy-image-inbound", tenant_id=tenant.id, source="synthetic",
                        external_event_id="legacy-image-source", event_type="message",
                        payload={"content": "Synthetic preserved history"}, payload_hash="synthetic",
                        received_at=stamp, status="RECEIVED", correlation_id="synthetic",
                    )
                    queued = models.QueueRow(id="legacy-image-queue", kind="synthetic",
                                             payload={"attempts": 2}, status="pending", created_at=stamp)
                    session.add_all([binding, inbound, queued])
                    session.flush()
                    session.expire_all()
                    assert session.get(models.ActorBindingRow, binding.id).display_name == "Synthetic"
                    binding.display_name = "Synthetic after rollback"
                    inbound.status = "PROCESSED"
                    queued.status = "done"
                    session.flush()
                    assert inbound.payload["content"] == "Synthetic preserved history"
                    assert queued.payload["attempts"] == 2
                    session.commit()
                assert connection.scalar(text("SELECT count(*) FROM context_consent_scopes")) == 0
                print(json.dumps({
                    "status": "PASS", "mapped_entities_read": checked,
                    "legacy_orm_insert_update_read": True,
                    "models_sha256": sha256(Path(models.__file__).read_bytes()).hexdigest(),
                    "scope": "old ORM mappings and synthetic capture/queue/binding operations; no provider/startup",
                }))
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("LEGACY_IMAGE_VALIDATION_FAILED") from None
