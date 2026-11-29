"""Synthetic ingress receipts. No simulated ClientSession or live authority."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Column, MetaData, Table, create_engine, insert, update
from sqlalchemy.orm import Session

from experiments.incremental_memory.owner_direct_text import (
    Inbound,
    Scope,
    present,
    retrieve,
    revalidate,
    understands,
)

NOW = datetime(2026, 1, 2, tzinfo=UTC)
SCOPE = Scope(
    "synthetic-tenant",
    "synthetic-account",
    "synthetic-owner",
    "synthetic-direct",
    NOW - timedelta(days=2),
)


def payload(body="Texto sintético persistido", *, at=NOW):
    return dict(
        actor_id=SCOPE.sender,
        channel="whatsapp",
        event_origin="OWNER_COMMAND",
        owner_authenticated=True,
        content=body,
        occurred_at=at.isoformat(),
        metadata=dict(
            source_account=SCOPE.account,
            conversation_key=SCOPE.thread_key,
            owner_self_chat=True,
            from_me=True,
            from_me_classification="OWNER_COMMAND",
            final_from_me_classification="OWNER_COMMAND",
            has_media=False,
            message_type="chat",
        ),
    )


@pytest.fixture
def archive(tmp_path):
    engine = create_engine("sqlite+pysqlite:///" + str(tmp_path / "receipts.sqlite"))
    metadata = MetaData()
    Table(
        Inbound.__tablename__,
        metadata,
        *(Column(c.name, c.type) for c in Inbound.__table__.columns),
    )
    metadata.create_all(engine)
    yield engine
    engine.dispose()


def add(engine, mid, *, body="Texto sintético persistido", at=NOW, patch=None, **changes):
    p = payload(body, at=at)
    if patch:
        for path, value in patch.items():
            if path.startswith("metadata."):
                p["metadata"][path.split(".", 1)[1]] = value
            else:
                p[path] = value
    fields = dict(
        id=mid,
        tenant_id=SCOPE.tenant,
        source="wwebjs",
        external_event_id=mid,
        event_type="message",
        payload=p,
        payload_hash="synthetic-original-hash",
        received_at=NOW,
        lineage_classification="ORGANIC",
    )
    with engine.begin() as c:
        c.execute(insert(Inbound).values(**(fields | changes)))


def read(engine, ids, scope=SCOPE):
    with Session(engine) as db, db.begin():
        return retrieve(db, scope, tuple(ids), now=NOW + timedelta(seconds=1))


def test_latest_is_from_persistence_in_an_independent_session(archive):
    add(archive, "old", at=NOW - timedelta(minutes=5))
    add(archive, "new", body="Meu registro sintético mais recente.")
    result = present(read(archive, ("old", "new")), "synthetic-correlation")
    assert (
        result["status"] == "ANSWERED"
        and "Meu registro sintético mais recente." in result["answer"]
    )
    item = result["evidence"][0]
    assert item["evidence_id"] == item["inbound_event_id"] == "new"
    assert len(item["revision"]) == 32 and item["fingerprint"].startswith(item["revision"])


@pytest.mark.parametrize("label", [None, "default"])
@pytest.mark.parametrize("identity", [SCOPE.sender, {"_serialized": SCOPE.sender}])
def test_legacy_label_uses_persisted_authenticated_self_identity(archive, label, identity):
    add(archive, "new", patch={"metadata.source_account": label,
        "metadata.authenticated_owner": identity,
        "metadata.authenticated_owner_self_chat_target": True})
    scope = replace(SCOPE, account=SCOPE.sender)
    assert read(archive, ("new",), scope)[0]["evidence_id"] == "new"
    assert read(archive, ("new",)) == ()


@pytest.mark.parametrize("patch", [
    {"metadata.authenticated_owner": {"_serialized": "other-account"}},
    {"metadata.authenticated_owner_self_chat_target": False},
    {"metadata.source_account": "different-explicit-account"},
    {"owner_authenticated": False}, {"metadata.from_me": False},
    {"metadata.final_from_me_classification": "UNKNOWN_FROM_ME"},
])
def test_legacy_account_proof_cannot_alias_or_bypass_authority(archive, patch):
    proof = {"metadata.source_account": "default", "metadata.authenticated_owner": {"_serialized": SCOPE.sender},
             "metadata.authenticated_owner_self_chat_target": True}
    add(archive, "new", patch=proof | patch)
    assert read(archive, ("new",), replace(SCOPE, account=SCOPE.sender)) == ()


def test_credential_is_still_refused_with_authenticated_legacy_account(archive):
    add(archive, "new", body="sk-proj-" + "synthetic" * 8,
        patch={"metadata.source_account": "default", "metadata.authenticated_owner": {"_serialized": SCOPE.sender},
               "metadata.authenticated_owner_self_chat_target": True})
    with pytest.raises(ValueError, match="^DIRECT_TEXT_SENSITIVE_SOURCE$"):
        read(archive, ("new",), replace(SCOPE, account=SCOPE.sender))


@pytest.mark.parametrize(
    "patch",
    [
        {"actor_id": "third-party"},
        {"metadata.source_account": "foreign"},
        {"metadata.conversation_key": "foreign"},
        {"owner_authenticated": False},
        {"event_origin": "OWNER_MANUAL_OUTBOUND_OBSERVED"},
        {"metadata.owner_self_chat": False},
        {"metadata.final_from_me_classification": "UNKNOWN_FROM_ME"},
        {"metadata.is_group": True},
        {"metadata.message_type": "ptt"},
        {"metadata.has_media": True},
        {"metadata.context_evidence_withdrawn": True},
        {"content": ""},
        {"occurred_at": (NOW + timedelta(days=1)).isoformat()},
    ],
)
def test_other_or_unproven_sources_never_replace_eligible_text(archive, patch):
    add(archive, "own", at=NOW - timedelta(minutes=5))
    add(archive, "new", patch=patch)
    assert read(archive, ("own", "new"))[0]["evidence_id"] == "own"


@pytest.mark.parametrize("body", ["senha: synthetic-secret", "sk-" + "proj-" + "synthetic" * 8])
def test_sensitive_text_is_refused_without_echo_or_older_substitution(archive, body):
    add(archive, "old", at=NOW - timedelta(minutes=5))
    add(archive, "new", body=body)
    with pytest.raises(ValueError, match="^DIRECT_TEXT_SENSITIVE_SOURCE$"):
        read(archive, ("old", "new"))


@pytest.mark.parametrize(
    "fields",
    [
        {"tenant_id": "foreign"},
        {"lineage_classification": "CONTROLLED"},
        {"scenario_run_id": "synthetic-run"},
    ],
)
def test_foreign_tenant_and_controlled_receipts_are_excluded(archive, fields):
    add(archive, "new", **fields)
    assert read(archive, ("new",)) == ()


def test_unpermitted_ids_and_empty_selection(archive):
    add(archive, "new")
    assert present(read(archive, ()), "synthetic")["status"] == "INSUFFICIENT_EVIDENCE"
    assert read(archive, ("other",)) == ()


def test_equal_instants_with_different_offsets_are_ambiguous(archive):
    add(archive, "a")
    add(archive, "b", patch={"occurred_at": "2026-01-01T21:00:00-03:00"})
    assert present(read(archive, ("a", "b")), "synthetic")["status"] == "AMBIGUOUS"


def test_edit_without_payload_hash_change_invalidates_snapshot(archive):
    add(archive, "a")
    snapshot = read(archive, ("a",))
    with archive.begin() as c:
        p = deepcopy(payload())
        p["content"] = "Correção sintética."
        c.execute(update(Inbound).where(Inbound.id == "a").values(payload=p))
    with Session(archive) as db, db.begin(), pytest.raises(ValueError, match="STALE"):
        revalidate(db, SCOPE, ("a",), snapshot, now=NOW + timedelta(seconds=1))


def test_intent_scope_and_storage_failures_are_not_knowledge_absence(archive):
    assert understands(
        "Qual foi a última mensagem de texto que enviei diretamente à Andy pelo WhatsApp?"
    )
    assert not understands("Qual foi a mensagem de outra pessoa?")
    with pytest.raises(ValueError, match="SCOPE_INVALID"):
        read(archive, (), replace(SCOPE, thread_key=""))
    with archive.begin() as c:
        c.exec_driver_sql("DROP TABLE inbound_events")
    from sqlalchemy.exc import OperationalError

    with pytest.raises(OperationalError):
        read(archive, ("a",))
