"""Synthetic persisted archive, no ClientSession or production-authority claims."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Column, MetaData, Table, create_engine, insert, update
from sqlalchemy.orm import Session

from experiments.incremental_memory.owner_direct_text import (
    Inbound, Message, Scope, Thread, present, retrieve, revalidate, understands,
)

NOW = datetime(2026, 1, 2, tzinfo=UTC)
SCOPE = Scope("synthetic-tenant", "synthetic-account", "direct", "owner-synthetic",
              "wwebjs:owner-synthetic", NOW - timedelta(days=2))


@pytest.fixture
def archive(tmp_path):
    engine = create_engine("sqlite+pysqlite:///" + str(tmp_path / "archive.sqlite"))
    metadata = MetaData()
    # Only storage projection: PostgreSQL constraints/locks are not simulated.
    for model in (Message, Thread, Inbound):
        Table(model.__tablename__, metadata, *(Column(c.name, c.type) for c in model.__table__.columns))
    metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(insert(Thread).values(id="direct", tenant_id=SCOPE.tenant, source="wwebjs",
            source_account=SCOPE.account, external_thread_key=SCOPE.thread_key, thread_type="DIRECT"))
    yield engine
    engine.dispose()


def add(engine, mid, *, minutes=0, body="Mensagem sintética persistida", **changes):
    with engine.begin() as c:
        c.execute(insert(Inbound).values(
            id="event-" + mid, tenant_id=SCOPE.tenant, source="wwebjs", external_event_id=mid,
            payload_hash="synthetic-hash-" + mid, lineage_classification="ORGANIC",
            payload={"actor_id": SCOPE.sender, "content": body, "event_origin": "EXTERNAL_INBOUND",
                     "metadata": {"source_account": SCOPE.account, "conversation_key": SCOPE.thread_key,
                                  "is_group": False, "from_me": False, "has_media": False}},
        ))
        values = dict(id=mid, tenant_id=SCOPE.tenant, conversation_id="direct", source="wwebjs",
            source_account=SCOPE.account, source_message_id=mid, external_sender_key=SCOPE.sender,
            direction="INBOUND", from_me=False, sent_at=NOW-timedelta(minutes=minutes),
            message_type="TEXT", text=body, content_hash="synthetic-content", sensitivity_class="NORMAL",
            searchable=True, context_revision="existing-opaque-revision",
            metadata_json={"capture_contract": "LIVE_CONVERSATION_ARCHIVE_V0", "source_inbound_event_id": "event-"+mid})
        c.execute(insert(Message).values(**(values | changes)))


def read(engine, ids, scope=SCOPE):
    with Session(engine) as session, session.begin():
        return retrieve(session, scope, tuple(ids), now=NOW+timedelta(seconds=1))


def test_independent_session_reads_latest_persisted_text_and_original_revision(archive):
    add(archive, "older", minutes=3)
    add(archive, "latest", body="Este texto veio do banco, não da pergunta.")
    snapshot = read(archive, ("older", "latest"))
    answer = present(snapshot, "synthetic-correlation")
    assert answer["status"] == "ANSWERED"
    assert "Este texto veio do banco, não da pergunta." in answer["answer"]
    assert answer["evidence"][0]["evidence_id"] == "latest"
    assert answer["evidence"][0]["revision"] == "existing-opaque-revision"
    assert answer["evidence"][0]["inbound_event_id"] == "event-latest"


@pytest.mark.parametrize("changes", [
    {"tenant_id": "foreign"}, {"source_account": "foreign"}, {"conversation_id": "third-party"},
    {"external_sender_key": "third-party"}, {"direction": "OUTBOUND", "from_me": True},
    {"message_type": "VOICE"}, {"searchable": False}, {"sensitivity_class": "SECRET"},
    {"text": ""}, {"sent_at": NOW+timedelta(days=1)},
    {"metadata_json": {"capture_contract": "LIVE_CONVERSATION_ARCHIVE_V0",
                       "source_inbound_event_id": "event-new", "context_evidence_withdrawn": True}},
])
def test_ineligible_newer_record_never_displaces_own_authorized_text(archive, changes):
    add(archive, "own", minutes=5)
    add(archive, "new", **changes)
    assert read(archive, ("own", "new"))[0]["evidence_id"] == "own"


def test_unconsented_id_never_read_and_empty_selection_abstains(archive):
    add(archive, "new")
    assert present(read(archive, ()), "synthetic")["status"] == "INSUFFICIENT_EVIDENCE"
    assert read(archive, ("other",)) == ()


def test_ties_are_ambiguous(archive):
    add(archive, "a")
    add(archive, "b")
    assert present(read(archive, ("a", "b")), "synthetic")["status"] == "AMBIGUOUS"


def test_correction_invalidates_snapshot(archive):
    add(archive, "a")
    snapshot = read(archive, ("a",))
    with archive.begin() as c:
        c.execute(update(Message).where(Message.id == "a").values(context_revision="new-revision"))
    with Session(archive) as session, session.begin(), pytest.raises(ValueError, match="STALE"):
        revalidate(session, SCOPE, ("a",), snapshot, now=NOW+timedelta(seconds=1))


def test_group_and_wrong_direct_scope_are_rejected(archive):
    add(archive, "a")
    assert read(archive, ("a",), replace(SCOPE, thread_key="wwebjs:another")) == ()
    with archive.begin() as c:
        c.execute(update(Thread).values(thread_type="GROUP"))
    assert read(archive, ("a",)) == ()


def test_exact_intent_and_missing_scope_are_distinct(archive):
    assert understands("Qual foi a última mensagem de texto que enviei diretamente à Andy pelo WhatsApp?")
    assert not understands("Qual foi a última mensagem de outra pessoa?")
    with pytest.raises(ValueError, match="SCOPE_INVALID"):
        read(archive, (), replace(SCOPE, conversation=""))


def test_storage_failure_is_not_abstention(archive):
    with archive.begin() as c:
        c.exec_driver_sql("DROP TABLE conversation_messages")
    from sqlalchemy.exc import OperationalError
    with pytest.raises(OperationalError):
        read(archive, ("a",))
