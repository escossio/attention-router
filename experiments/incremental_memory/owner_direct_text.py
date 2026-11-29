"""Read the owner's authenticated self-chat receipts; never execute their text.

Scope and source IDs come from current authority. No ingestion, copying,
command dispatch, permission creation or network call occurs in this engine.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
import re

from sqlalchemy import and_, case, func, or_, select

from attention_router.application.memory import _redact
from attention_router.infrastructure.models import InboundEventRow as Inbound
from experiments.incremental_memory.memory import normalize

PURPOSE = "owner_direct_text"
# The legacy redactor recognizes labels ("token", "senha"), not bare keys.
# Refuse recognizable key material without logging or echoing its contents.
_KEY_MATERIAL = re.compile(r"(?<![A-Za-z0-9])sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}")


@dataclass(frozen=True)
class Scope:
    tenant: str
    account: str
    sender: str
    thread_key: str
    start: datetime


def understands(question: str) -> bool:
    return normalize(question).rstrip("?!. ") == (
        "qual foi a ultima mensagem de texto que enviei diretamente a andy pelo whatsapp"
    )


def encode(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=lambda item: item.isoformat(),
    ).encode()


def persisted_account(payload):
    """Resolve the existing transport's persisted authenticated self identity.

    The legacy connector's `default` routing label is not an account proof.
    Its authenticated WWebJS identity is a proof only for a verified self-chat;
    no account alias, new metadata, historical rewrite or phone suffix is used.
    Explicit non-default connector scopes retain their existing semantics.
    """
    meta = payload.get("metadata") or {}
    configured = meta.get("source_account")
    if isinstance(configured, str) and configured and configured != "default":
        return configured
    owner = meta.get("authenticated_owner")
    owner = owner.get("_serialized") if isinstance(owner, dict) else owner
    if (isinstance(owner, str) and owner and owner != "default"
            and owner == payload.get("actor_id")
            and payload.get("owner_authenticated") is True
            and payload.get("event_origin") == "OWNER_COMMAND"
            and meta.get("authenticated_owner_self_chat_target") is True
            and meta.get("owner_self_chat") is True and meta.get("from_me") is True
            and meta.get("from_me_classification") == "OWNER_COMMAND"
            and meta.get("final_from_me_classification") == "OWNER_COMMAND"):
        return owner
    return None


def account_expression():
    """SQL equivalent over receipt metadata, before any body is selected."""
    p, m = Inbound.payload, Inbound.payload["metadata"]
    configured = m["source_account"].as_string()
    owner = func.coalesce(m["authenticated_owner"]["_serialized"].as_string(),
                          m["authenticated_owner"].as_string())
    proven = and_(
        or_(configured.is_(None), configured.in_(("", "default"))),
        owner != "", owner != "default", owner == p["actor_id"].as_string(),
        p["owner_authenticated"].as_boolean().is_(True),
        p["event_origin"].as_string() == "OWNER_COMMAND",
        m["authenticated_owner_self_chat_target"].as_boolean().is_(True),
        m["owner_self_chat"].as_boolean().is_(True), m["from_me"].as_boolean().is_(True),
        m["from_me_classification"].as_string() == "OWNER_COMMAND",
        m["final_from_me_classification"].as_string() == "OWNER_COMMAND",
    )
    return case((and_(configured.is_not(None), configured.not_in(("", "default"))), configured),
                (proven, owner), else_=None)


def record(event, scope, *, now):
    """Validate persisted ingress proof, not just from_me or a phone suffix."""
    payload = event.payload or {}
    meta = payload.get("metadata") or {}
    body = payload.get("content")
    try:
        stamp = datetime.fromisoformat(payload["occurred_at"].replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if (
        event.tenant_id != scope.tenant
        or event.source != "wwebjs"
        or event.event_type != "message"
        or event.lineage_classification != "ORGANIC"
        or event.scenario_run_id
        or event.scenario_step_run_id
        or any(
            payload.get(k)
            for k in ("scenario_id", "scenario_run_id", "scenario_step_run_id", "stimulus_id")
        )
        or payload.get("channel") != "whatsapp"
        or payload.get("event_origin") != "OWNER_COMMAND"
        or payload.get("owner_authenticated") is not True
        or payload.get("actor_id") != scope.sender
        or meta.get("owner_self_chat") is not True
        or meta.get("from_me") is not True
        or meta.get("from_me_classification") != "OWNER_COMMAND"
        or meta.get("final_from_me_classification") != "OWNER_COMMAND"
        or meta.get("is_group") is True
        or meta.get("has_media") is not False
        or meta.get("message_type") not in ("text", "chat")
        or persisted_account(payload) != scope.account
        or meta.get("conversation_key") != scope.thread_key
        or any(meta.get(k) is True for k in ("deleted", "revoked", "context_evidence_withdrawn"))
        or meta.get("content_state") in ("DELETED", "REVOKED")
        or not isinstance(body, str)
        or not body.strip()
        or stamp.utcoffset() is None
        or not scope.start <= stamp <= now
    ):
        return None
    if (
        _redact(body)[1] != "NORMAL"
        or _KEY_MATERIAL.search(body)
        or meta.get("sensitivity_class") == "SECRET"
    ):
        # Never silently substitute an older message for a blocked latest one.
        raise ValueError("DIRECT_TEXT_SENSITIVE_SOURCE")
    if len(body.encode()) > 7000:
        raise ValueError("DIRECT_TEXT_SOURCE_TOO_LARGE")
    # A deterministic content version, not an invented historical revision.
    # Keep its full 256-bit seal in content_digest; the 128-bit identifier fits
    # the existing revision column. Both seals are rechecked before disclosure.
    received = event.received_at
    if received.utcoffset() is None:
        received = received.replace(tzinfo=UTC)
    digest = sha256(
        encode(
            dict(
                id=event.id,
                tenant=event.tenant_id,
                source=event.source,
                external_event_id=event.external_event_id,
                payload=payload,
                payload_hash=event.payload_hash,
                received_at=received.astimezone(UTC),
            )
        )
    ).hexdigest()
    return dict(
        evidence_id=event.id,
        revision=digest[:32],
        excerpt=body,
        sent_at=stamp.astimezone(UTC),
        inbound_event_id=event.id,
        fingerprint=digest,
    )


def source_query(scope, ids):
    p, m = Inbound.payload, Inbound.payload["metadata"]
    return (
        select(Inbound)
        .where(
            Inbound.id.in_(ids),
            Inbound.tenant_id == scope.tenant,
            Inbound.source == "wwebjs",
            Inbound.event_type == "message",
            Inbound.lineage_classification == "ORGANIC",
            Inbound.scenario_run_id.is_(None),
            Inbound.scenario_step_run_id.is_(None),
            p["actor_id"].as_string() == scope.sender,
            p["owner_authenticated"].as_boolean().is_(True),
            p["event_origin"].as_string() == "OWNER_COMMAND",
            account_expression() == scope.account,
            m["conversation_key"].as_string() == scope.thread_key,
            m["owner_self_chat"].as_boolean().is_(True),
            m["from_me"].as_boolean().is_(True),
            m["from_me_classification"].as_string() == "OWNER_COMMAND",
            m["final_from_me_classification"].as_string() == "OWNER_COMMAND",
            func.coalesce(m["is_group"].as_boolean(), False).is_(False),
            m["has_media"].as_boolean().is_(False),
            m["message_type"].as_string().in_(("text", "chat")),
        )
        .order_by(Inbound.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )


def retrieve(session, scope: Scope, permitted_ids: tuple[str, ...], *, now: datetime):
    if (
        not isinstance(scope, Scope)
        or not all((scope.tenant, scope.account, scope.sender, scope.thread_key))
        or scope.account == "default"
        or scope.start.utcoffset() is None
        or now.utcoffset() is None
        or scope.start >= now
        or type(permitted_ids) is not tuple
        or len(permitted_ids) > 256
        or any(not isinstance(i, str) or not i or len(i) > 64 for i in permitted_ids)
    ):
        raise ValueError("DIRECT_TEXT_SCOPE_INVALID")
    if not session.in_transaction():
        raise ValueError("DIRECT_TEXT_TRANSACTION_REQUIRED")
    rows = (
        [
            r
            for event in session.scalars(source_query(scope, permitted_ids))
            if (r := record(event, scope, now=now)) is not None
        ]
        if permitted_ids
        else []
    )
    # Parse offsets before ordering. UUIDs cannot resolve simultaneous messages.
    if not rows:
        return ()
    latest = max(r["sent_at"] for r in rows)
    return tuple(
        sorted((r for r in rows if r["sent_at"] == latest), key=lambda r: r["evidence_id"])
    )


def revalidate(session, scope, permitted_ids, snapshot, *, now):
    if retrieve(session, scope, permitted_ids, now=now) != snapshot:
        raise ValueError("DIRECT_TEXT_EVIDENCE_STALE")


def present(snapshot, correlation_id):
    result = dict(
        contract_version="2",
        status="INSUFFICIENT_EVIDENCE",
        answer=None,
        evidence=[],
        correlation_id=correlation_id,
    )
    if not snapshot:
        return result
    if len(snapshot) != 1:
        result["status"] = "AMBIGUOUS"
        return result
    row = snapshot[0]
    result.update(
        status="ANSWERED",
        answer=(
            "A última mensagem de texto elegível no escopo autorizado foi: “" + row["excerpt"] + "”"
        ),
        evidence=[
            dict(row, origin="whatsapp-direct-owner-text", sent_at=row["sent_at"].isoformat())
        ],
    )
    return result
