"""Existing-writer schema compatibility, without destructive operational rollback.

These tests use only the disposable PostgreSQL fixture. The deployed-image
companion probe exercises the actual old ORM; this file proves the migration
and prepared-statement contracts it must obey.
"""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError

from attention_router.application.context_schema_release import approved_context_schema_release
from attention_router.config import settings

pytestmark = pytest.mark.postgres
ROOT = Path(__file__).resolve().parents[2]
BASE = "0067_vector_lock_order"
REVISIONS = (
    "0068_google_contacts_cache", "0069_cognitive_revocation_v0",
    "0070_context_integrity", "0071_context_source_consent", "0072_context_index_fence",
)


def migrate(connection, action, target):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.attributes["connection"] = connection
    with approved_context_schema_release(connection):
        getattr(command, action)(config, target)


def seed_legacy(connection):
    connection.exec_driver_sql("""
        INSERT INTO tenants(id,slug,name,status,created_at,updated_at)
        VALUES ('rollback-tenant','rollback-tenant','Synthetic','ACTIVE',now(),now());
        INSERT INTO actor_bindings
        (id,tenant_id,source,external_actor_id,actor_key,display_name,actor_category,
         is_active,metadata,created_at,updated_at)
        VALUES ('rollback-binding','rollback-tenant','synthetic','owner-source','owner',
                'Synthetic owner','owner',true,'{}',now(),now());
        INSERT INTO inbound_events
        (id,tenant_id,source,external_event_id,event_type,payload,payload_hash,
         received_at,status,correlation_id)
        VALUES ('rollback-inbound','rollback-tenant','synthetic','source-one','message',
                '{"content":"Synthetic history"}','synthetic-hash',now(),'RECEIVED','synthetic');
        INSERT INTO queue(id,kind,payload,status,created_at)
        VALUES ('rollback-queue','synthetic','{"attempts":2,"cursor":"unchanged"}',
                'pending',now());
        INSERT INTO google_contacts_connections
        (id,tenant_id,owner_id,status,envelope,generation,next_run,failures)
        VALUES ('rollback-contact','rollback-tenant','owner','ACTIVE','{}','unchanged',0,0);
        INSERT INTO google_contacts_cache
        (connection_id,resource,person,search_name,phones,emails,generation,deleted)
        VALUES ('rollback-contact','synthetic-resource','{}','Synthetic','[]','[]','unchanged',false);
        INSERT INTO semantic_episodes
        (id,tenant_id,episode_type,semantic_key,scope_type,scope_ref,state,confidence,
         sensitivity_class,started_at,last_activity_at,merged_from_episode_ids,
         provenance,created_at,updated_at)
        VALUES ('rollback-episode','rollback-tenant','synthetic','episode-key','SEMANTIC_KEY',
                'synthetic-scope','CLOSED',0.5,'NORMAL',now(),now(),'[]','{}',now(),now());
        INSERT INTO candidate_insights
        (id,tenant_id,semantic_key,idempotency_key,insight_type,subject_type,subject_id,
         predicate,proposed_value,source_engine,confidence,sensitivity_class,
         contradiction_refs,state,decision_kind,decision_actor_key,decision_ref,
         provenance,created_at,updated_at,decided_at)
        VALUES ('rollback-insight','rollback-tenant','insight-key','insight-idempotency',
                'CLAIM_PROPOSAL','ACTOR','synthetic-owner','synthetic-predicate','{}',
                'RULE',0.5,'NORMAL','[]','REJECTED','OWNER_REJECTED','owner',
                'synthetic-owner-decision','{}',now(),now(),now())
    """)


def legacy_snapshot(connection, columns):
    # Frozen pre-upgrade projections intentionally exclude the new metadata.
    return {
        table: connection.exec_driver_sql(
            'SELECT ' + ','.join('"' + column + '"' for column in names)
            + ' FROM "' + table + '" ORDER BY 1,2'
        ).all()
        for table, names in columns.items()
    }


def test_ordered_migrations_preserve_legacy_rows_and_prepared_projection(Session, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    with Session.kw["bind"].connect() as connection:
        transaction = connection.begin()
        try:
            migrate(connection, "downgrade", BASE)
            seed_legacy(connection)
            tables = ("actor_bindings", "inbound_events", "queue",
                      "google_contacts_connections", "google_contacts_cache",
                      "semantic_episodes", "candidate_insights")
            columns = {table: [row["name"] for row in inspect(connection).get_columns(table)]
                       for table in tables}
            before = legacy_snapshot(connection, columns)
            name = "rollback_" + uuid4().hex
            narrow, wide = name + "_narrow", name + "_wide"
            connection.exec_driver_sql(
                f"PREPARE {narrow} AS SELECT id,display_name,metadata FROM actor_bindings "
                "WHERE id='rollback-binding'"
            )
            connection.exec_driver_sql(
                f"PREPARE {wide} AS SELECT * FROM actor_bindings WHERE id='rollback-binding'"
            )
            original = connection.exec_driver_sql(f"EXECUTE {narrow}").all()
            original_width = len(connection.exec_driver_sql(f"EXECUTE {wide}").keys())
            for revision in REVISIONS:
                migrate(connection, "upgrade", revision)
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == revision
                assert legacy_snapshot(connection, columns) == before
                assert connection.exec_driver_sql(f"EXECUTE {narrow}").all() == original
                if revision == "0070_context_integrity":
                    with pytest.raises(DBAPIError) as refused, connection.begin_nested():
                        connection.exec_driver_sql(f"EXECUTE {wide}")
                    assert refused.value.orig.sqlstate == "0A000"
                    # Reprepare (or connection renewal) is mandatory, not a retry
                    # against the same invalid prepared result descriptor.
                    # psycopg may clear every prepared statement when recovering
                    # a failed cached plan, so refresh both descriptors explicitly.
                    for prepared in (wide, narrow):
                        if connection.scalar(text("SELECT count(*) FROM pg_prepared_statements WHERE name=:name"),
                                             {"name": prepared}):
                            connection.exec_driver_sql(f"DEALLOCATE {prepared}")
                    connection.exec_driver_sql(
                        f"PREPARE {narrow} AS SELECT id,display_name,metadata FROM actor_bindings "
                        "WHERE id='rollback-binding'"
                    )
                    connection.exec_driver_sql(
                        f"PREPARE {wide} AS SELECT * FROM actor_bindings WHERE id='rollback-binding'"
                    )
                    assert len(connection.exec_driver_sql(f"EXECUTE {wide}").keys()) == original_width + 1
            connection.exec_driver_sql(f"DEALLOCATE {narrow}")
            connection.exec_driver_sql(f"DEALLOCATE {wide}")
            # Legacy statements that omit context_revision remain supported.
            connection.exec_driver_sql("""
                UPDATE actor_bindings SET display_name='Synthetic renamed',updated_at=now()
                WHERE id='rollback-binding';
                UPDATE inbound_events SET status='PROCESSED',processed_at=now()
                WHERE id='rollback-inbound';
                UPDATE queue SET status='done',processed_at=now() WHERE id='rollback-queue'
            """)
            assert connection.scalar(text(
                "SELECT payload->>'attempts' FROM queue WHERE id='rollback-queue'"
            )) == "2"
            assert connection.scalar(text(
                "SELECT payload->>'content' FROM inbound_events WHERE id='rollback-inbound'"
            )) == "Synthetic history"
            assert connection.scalar(text("SELECT count(*) FROM context_consent_scopes")) == 0
        finally:
            transaction.rollback()


def test_operational_rollback_retains_authority_and_allows_legacy_writes(Session, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    engine = Session.kw["bind"]
    with engine.begin() as connection:
        seed_legacy(connection)
        connection.exec_driver_sql("""
                INSERT INTO andy_context_fenced_tenants(tenant_id,enabled)
                VALUES ('rollback-tenant',true);
                INSERT INTO context_consent_scopes
                (id,tenant_id,owner_id,binding_id,source_account,resource_id,
                 scope_start,incarnation,purpose)
                VALUES ('rollback-scope','rollback-tenant','owner','rollback-binding',
                        'synthetic-account','rollback-inbound',now(),'synthetic','owner_direct_text');
                INSERT INTO context_source_consents(scope_id,message_id,revoked_at)
                VALUES ('rollback-scope','rollback-inbound',now())
        """)
        consent = connection.exec_driver_sql("SELECT * FROM context_source_consents").all()
    # Production release authorization rejects nested transactions. Exercise a
    # real failed DDL transaction, then reconnect and compare committed authority.
    with pytest.raises(DBAPIError, match="REQUIRES_DRAINED_TENANTS"), engine.begin() as connection:
        migrate(connection, "downgrade", BASE)
    with engine.begin() as connection:
        # Closing the route and reverting application code must not attempt
        # schema downgrade or erase the revoked decision. Existing captures
        # can still write with the installed guards, after readers drain.
        connection.exec_driver_sql("""
                UPDATE actor_bindings SET display_name='Restored legacy application'
                WHERE id='rollback-binding';
                UPDATE inbound_events SET status='PROCESSED' WHERE id='rollback-inbound';
                UPDATE queue SET status='done' WHERE id='rollback-queue'
        """)
        assert connection.exec_driver_sql("SELECT * FROM context_source_consents").all() == consent
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == REVISIONS[-1]
        assert connection.scalar(text("SELECT count(*) FROM andy_context_fenced_tenants")) == 1
        assert connection.scalar(text("SELECT count(*) FROM google_contacts_cache")) == 1
        assert connection.scalar(text("SELECT status FROM queue WHERE id='rollback-queue'")) == "done"
