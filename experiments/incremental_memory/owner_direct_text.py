"""V0 read-only retrieval from an existing, explicitly authorized direct archive.

This module is NOT an authorization adapter or an enabled endpoint. Its caller
must derive Scope and permitted_ids from fresh ClientSession/source authority,
hold the existing source fence, and revalidate before disclosure. It cannot
create scopes, permissions, receipts, copies of messages or revisions.
"""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json

from sqlalchemy import func, select

from attention_router.infrastructure.models import ConversationMessageRow as Message
from attention_router.infrastructure.models import ConversationThreadRow as Thread
from attention_router.infrastructure.models import InboundEventRow as Inbound
from experiments.incremental_memory.memory import normalize


@dataclass(frozen=True)
class Scope:
    tenant: str
    account: str
    conversation: str
    sender: str
    thread_key: str
    start: datetime


def understands(question: str) -> bool:
    return normalize(question).rstrip("?!. ") == (
        "qual foi a ultima mensagem de texto que enviei diretamente a andy pelo whatsapp"
    )


def retrieve(session, scope: Scope, permitted_ids: tuple[str, ...], *, now: datetime):
    """Read at most two current eligible rows, never discover permission by SQL.

    Empty permitted_ids means no eligible evidence within an already resolved
    scope. Failure to resolve identity/scope must be rejected by the caller,
    rather than represented by an empty list. Exceptions propagate as failures.
    """
    if (not isinstance(scope, Scope) or not all((scope.tenant, scope.account,
            scope.conversation, scope.sender, scope.thread_key))
            or scope.account == "default" or scope.start.utcoffset() is None
            or now.utcoffset() is None or scope.start >= now
            or type(permitted_ids) is not tuple or len(permitted_ids) > 256
            or any(not isinstance(i, str) or not i or len(i) > 64 for i in permitted_ids)):
        raise ValueError("DIRECT_TEXT_SCOPE_INVALID")
    if not session.in_transaction():
        raise ValueError("DIRECT_TEXT_TRANSACTION_REQUIRED")
    if not permitted_ids:
        return ()
    meta = Message.metadata_json
    event_meta = Inbound.payload["metadata"]
    query = select(
        Message.id.label("evidence_id"), Message.context_revision.label("revision"),
        Message.text.label("excerpt"), Message.sent_at,
        Message.content_hash, Inbound.id.label("inbound_event_id"), Inbound.payload_hash,
    ).join(Thread, Thread.id == Message.conversation_id).join(
        Inbound, Inbound.id == meta["source_inbound_event_id"].as_string(),
    ).where(
        Message.id.in_(permitted_ids), Message.tenant_id == scope.tenant,
        Thread.tenant_id == scope.tenant, Inbound.tenant_id == scope.tenant,
        Message.source == "wwebjs", Thread.source == "wwebjs", Inbound.source == "wwebjs",
        Message.source_account == scope.account, Thread.source_account == scope.account,
        Message.conversation_id == scope.conversation, Thread.thread_type == "DIRECT",
        Thread.external_thread_key == scope.thread_key,
        Message.external_sender_key == scope.sender,
        Message.direction == "INBOUND", Message.from_me.is_(False),
        Message.message_type == "TEXT", Message.searchable.is_(True),
        Message.sensitivity_class == "NORMAL", func.length(func.trim(Message.text)) > 0,
        Message.sent_at >= scope.start, Message.sent_at <= now,
        meta["capture_contract"].as_string() == "LIVE_CONVERSATION_ARCHIVE_V0",
        func.coalesce(meta["context_evidence_withdrawn"].as_boolean(), False).is_(False),
        Inbound.external_event_id == Message.source_message_id,
        Inbound.lineage_classification == "ORGANIC", Inbound.scenario_run_id.is_(None),
        Inbound.scenario_step_run_id.is_(None),
        Inbound.payload["event_origin"].as_string() == "EXTERNAL_INBOUND",
        Inbound.payload["actor_id"].as_string() == scope.sender,
        func.trim(Inbound.payload["content"].as_string()) == Message.text,
        event_meta["source_account"].as_string() == scope.account,
        event_meta["conversation_key"].as_string() == scope.thread_key,
        event_meta["is_group"].as_boolean().is_(False),
        event_meta["from_me"].as_boolean().is_(False),
        event_meta["has_media"].as_boolean().is_(False),
    ).order_by(Message.sent_at.desc(), Message.id).limit(2)
    rows = tuple(dict(row) for row in session.execute(query).mappings())
    # A same-timestamp tie has no proven ordering; do not choose by UUID.
    return rows if len(rows) < 2 or rows[0]["sent_at"] == rows[1]["sent_at"] else rows[:1]


def revalidate(session, scope, permitted_ids, snapshot, *, now):
    """Must execute inside the caller's final authority/fence through delivery."""
    if retrieve(session, scope, permitted_ids, now=now) != snapshot:
        raise ValueError("DIRECT_TEXT_EVIDENCE_STALE")


def present(snapshot, correlation_id):
    """Opaque existing revisions are preserved, never fabricated as V0 integers."""
    result = dict(contract_version="2", status="INSUFFICIENT_EVIDENCE", answer=None,
                  evidence=[], correlation_id=correlation_id)
    if not snapshot:
        return result
    if len(snapshot) != 1:
        result["status"] = "AMBIGUOUS"
        return result
    row = snapshot[0]
    fingerprint = sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()
    result.update(status="ANSWERED", answer=(
        "A última mensagem de texto elegível no escopo autorizado foi: “" + row["excerpt"] + "”"
    ), evidence=[dict(
        evidence_id=row["evidence_id"], revision=row["revision"], excerpt=row["excerpt"],
        origin="whatsapp-direct-owner-text", sent_at=row["sent_at"].isoformat(),
        inbound_event_id=row["inbound_event_id"], fingerprint=fingerprint,
    )])
    return result
