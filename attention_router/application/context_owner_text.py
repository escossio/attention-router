"""Typed consent for existing authenticated OWNER self-chat text receipts.

Reuses scope/decision tables, ClientSession authority, epoch and delivery fence.
The purpose discriminator makes resource_id an existing anchor InboundEvent ID;
receipt_id/message_id refer to the real ingress receipt, never a media artifact.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import DateTime, cast, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from attention_router.application.client_context import ClientContextScope
from attention_router.application.client_context_staged import StagedClientContextAuthority
from attention_router.application.context_canary_gate import canary_configured, canary_scope
from attention_router.config import settings
from attention_router.application.context_consent import RETENTION_LAYERS
from attention_router.application.context_index_fence import fence_index
from attention_router.application.context_pg_consent import (
    PgSourceConsent,
    PgSourceConsentWriter,
    _lock_scope,
)
from attention_router.application.personal_context_bootstrap import (
    resolve_represented_owner_actor_key,
)
from attention_router.application.staged_read import DetachedEvidence, SourceVersion, StagedRead
from attention_router.infrastructure.context_consent_models import (
    ContextConsentScopeRow,
    ContextSourceConsentRow,
)
from attention_router.infrastructure.hashing import stable_hash
from attention_router.infrastructure.models import ActorBindingRow, InboundEventRow
from attention_router.observability.private_context import correlation_id
from experiments.incremental_memory import owner_direct_text as motor


def _event(session, scope, event_id):
    return session.scalar(
        select(InboundEventRow)
        .where(
            InboundEventRow.id == event_id,
            InboundEventRow.tenant_id == scope.tenant_id,
            InboundEventRow.source == "wwebjs",
            motor.account_expression() == scope.source_account,
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )


def scope_details(session, scope, binding=None, *, now):
    if scope.purpose != motor.PURPOSE:
        raise ValueError("OWNER_TEXT_PURPOSE_REQUIRED")
    if binding is None:
        binding = session.scalar(
            select(ActorBindingRow)
            .where(
                ActorBindingRow.id == scope.owner_binding_id,
                ActorBindingRow.tenant_id == scope.tenant_id,
                ActorBindingRow.is_active.is_(True),
                ActorBindingRow.source == "wwebjs",
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    anchor = _event(session, scope, scope.resource_id)
    if anchor is None or binding is None:
        raise ValueError("OWNER_TEXT_ANCHOR_UNAVAILABLE")
    key = (anchor.payload.get("metadata") or {}).get("conversation_key")
    if not isinstance(key, str) or not 0 < len(key) <= 64:
        raise ValueError("OWNER_TEXT_CONVERSATION_UNAVAILABLE")
    selection = motor.Scope(
        scope.tenant_id, scope.source_account, binding.external_actor_id, key, scope.start
    )
    proof = motor.record(anchor, selection, now=now)
    if proof is None:
        raise ValueError("OWNER_TEXT_ANCHOR_UNAVAILABLE")
    return selection, proof


def enroll_text(registry, session, *, bearer, message_id, capture_start):
    if (
        not canary_configured()
        or not session.in_transaction()
        or session.get_bind().dialect.name != "postgresql"
        or not isinstance(message_id, str)
        or not 0 < len(message_id) <= 64
        or capture_start.utcoffset() is None
        or not capture_start < registry._clock()
    ):
        raise ValueError("OWNER_TEXT_ENROLLMENT_UNAVAILABLE")
    identity = registry.authenticated_owner(session, bearer)
    tenant, owner = identity.active_tenant_id, identity.human_identity_id
    bindings = session.scalars(
        select(ActorBindingRow)
        .where(
            ActorBindingRow.tenant_id == tenant,
            ActorBindingRow.is_active.is_(True),
            or_(
                ActorBindingRow.actor_category == "owner",
                ActorBindingRow.binding_metadata["owner"].as_boolean().is_(True),
            ),
        )
        .order_by(ActorBindingRow.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).all()
    if len(bindings) != 1 or bindings[0].actor_key != resolve_represented_owner_actor_key(
        session,
        tenant_id=tenant,
        owner_human_identity_id=owner,
    ):
        raise ValueError("OWNER_TEXT_OWNER_UNAVAILABLE")
    # Fetch only the authenticated owner's receipt; never enumerate other chats.
    event = session.scalar(
        select(InboundEventRow)
        .where(
            InboundEventRow.id == message_id,
            InboundEventRow.tenant_id == tenant,
            InboundEventRow.source == "wwebjs",
            InboundEventRow.payload["actor_id"].as_string() == bindings[0].external_actor_id,
            InboundEventRow.payload["owner_authenticated"].as_boolean().is_(True),
            InboundEventRow.payload["metadata"]["owner_self_chat"].as_boolean().is_(True),
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    account = motor.persisted_account(event.payload or {}) if event else None
    if (
        not account
        or account == "default"
        or not canary_scope(
            tenant_id=tenant,
            owner_id=owner,
            binding_id=bindings[0].id,
            source_account=account,
        )
    ):
        raise ValueError("OWNER_TEXT_ACCOUNT_UNAVAILABLE")
    scope = ClientContextScope(
        tenant, owner, bindings[0].id, account, capture_start, message_id, motor.PURPOSE
    )
    scope_details(session, scope, bindings[0], now=registry._clock())
    fields = dict(
        tenant_id=tenant,
        owner_id=owner,
        binding_id=bindings[0].id,
        source_account=account,
        resource_id=message_id,
        purpose=motor.PURPOSE,
        scope_start=capture_start,
    )
    key = stable_hash(dict(fields, scope_start=capture_start.astimezone(UTC).isoformat()))
    session.execute(
        insert(ContextConsentScopeRow)
        .values(id=key, incarnation=str(uuid4()), **fields)
        .on_conflict_do_nothing(index_elements=[ContextConsentScopeRow.id])
    )
    registry.resolve(session, bearer=bearer, scope_ref="ctx_" + key)
    return "ctx_" + key


def enroll_latest_text(registry, session, *, bearer, capture_start):
    """Select one real OWNER receipt, never substitute for a protected latest row.

    The phone does not enumerate messages or contain a preconfigured source ID.
    Metadata selection precedes the existing enrollment checks and creates no
    consent. The selected row's content still passes the unchanged secret guard.
    """
    if (not canary_configured() or registry._purpose != motor.PURPOSE
            or not session.in_transaction() or session.get_bind().dialect.name != "postgresql"
            or capture_start is None or capture_start.utcoffset() is None):
        raise ValueError("OWNER_TEXT_ENROLLMENT_UNAVAILABLE")
    identity = registry.authenticated_owner(session, bearer)
    bindings = session.scalars(select(ActorBindingRow).where(
        ActorBindingRow.tenant_id == identity.active_tenant_id,
        ActorBindingRow.is_active.is_(True), ActorBindingRow.source == "wwebjs",
        or_(ActorBindingRow.actor_category == "owner", ActorBindingRow.binding_metadata["owner"].as_boolean().is_(True)),
    ).with_for_update(read=True).execution_options(populate_existing=True)).all()
    account = settings.staged_context_canary_source_account
    if (len(bindings) != 1 or not account or account == "default"
            or not canary_scope(tenant_id=identity.active_tenant_id, owner_id=identity.human_identity_id,
                                binding_id=bindings[0].id, source_account=account)):
        raise ValueError("OWNER_TEXT_OWNER_UNAVAILABLE")
    p = InboundEventRow.payload
    m = p["metadata"]
    stamp = cast(p["occurred_at"].as_string(), DateTime(timezone=True))
    now = registry._clock()
    # Only id/time metadata crosses the selection seam. Invalid stored timestamps
    # fail the operation; they are never skipped in favor of an older message.
    candidates = session.execute(select(InboundEventRow.id, stamp.label("sent_at")).where(
        InboundEventRow.tenant_id == identity.active_tenant_id, InboundEventRow.source == "wwebjs",
        InboundEventRow.event_type == "message", InboundEventRow.lineage_classification == "ORGANIC",
        InboundEventRow.scenario_run_id.is_(None), InboundEventRow.scenario_step_run_id.is_(None),
        p["actor_id"].as_string() == bindings[0].external_actor_id,
        p["owner_authenticated"].as_boolean().is_(True), p["event_origin"].as_string() == "OWNER_COMMAND",
        motor.account_expression() == account, m["owner_self_chat"].as_boolean().is_(True),
        m["from_me"].as_boolean().is_(True), m["from_me_classification"].as_string() == "OWNER_COMMAND",
        m["final_from_me_classification"].as_string() == "OWNER_COMMAND",
        func.coalesce(m["is_group"].as_boolean(), False).is_(False), m["has_media"].as_boolean().is_(False),
        m["message_type"].as_string().in_(("text", "chat")), stamp >= capture_start, stamp <= now,
    ).order_by(stamp.desc(), InboundEventRow.id).limit(2).with_for_update(read=True)).all()
    if not candidates or (len(candidates) == 2 and candidates[0].sent_at == candidates[1].sent_at):
        raise ValueError("OWNER_TEXT_LATEST_UNAVAILABLE")
    message_id = candidates[0].id
    return {"scope_ref": enroll_text(registry, session, bearer=bearer, message_id=message_id,
                                      capture_start=capture_start), "message_id": message_id}


class OwnerTextConsent(PgSourceConsent):
    def current(self, session, scope, expected_revision=None, *, batch=False):
        authority = _lock_scope(session, scope)
        if scope.purpose != motor.PURPOSE:
            raise ValueError("OWNER_TEXT_PURPOSE_REQUIRED")
        revision = f"{authority.id}:{authority.incarnation}:{authority.revision}"
        if expected_revision is not None and revision != expected_revision:
            raise ValueError("CONTEXT_CONSENT_REVISION_STALE")
        transaction = session.get_transaction()

        def permits(event, *, owner_id, now, required_layers=()):
            if session.get_transaction() is not transaction or not transaction.is_active:
                raise ValueError("CONTEXT_CONSENT_TRANSACTION_ENDED")
            if callable(now):
                now = now()
            if owner_id != scope.owner_id or required_layers:
                return False
            selection, _ = scope_details(session, scope, now=now)
            proof = motor.record(event, selection, now=now)
            row = session.get(
                ContextSourceConsentRow, (authority.id, event.id), populate_existing=True
            )
            if row is None or row.revoked_at is not None or proof is None:
                return False
            deadlines = {k: datetime.fromisoformat(v) for k, v in (row.retention or {}).items()}
            return bool(
                row.decision_ref
                and row.sensitivity == "NORMAL"
                and set(deadlines) == RETENTION_LAYERS
                and all(v.utcoffset() is not None for v in deadlines.values())
                and row.starts_at <= proof["sent_at"] <= now < row.expires_at
                and now < min(deadlines[k] for k in ("source", "episode", "hypothesis"))
                and row.conversation_id == selection.thread_key
                and row.receipt_id == event.id
                and row.message_revision == proof["revision"] == row.receipt_revision
                and row.content_digest == proof["fingerprint"]
            )

        return revision, permits

    def eligible_ids(self, context, scope, permits):
        authority = _lock_scope(context.session, scope)
        ids = tuple(
            context.session.scalars(
                select(ContextSourceConsentRow.message_id)
                .where(
                    ContextSourceConsentRow.scope_id == authority.id,
                    ContextSourceConsentRow.revoked_at.is_(None),
                )
                .order_by(ContextSourceConsentRow.message_id)
                .limit(257)
            )
        )
        if len(ids) > 256:
            raise ValueError("OWNER_TEXT_NARROWER_SCOPE_REQUIRED")
        return tuple(
            mid
            for mid in ids
            if (event := _event(context.session, scope, mid)) is not None
            and permits(event, owner_id=scope.owner_id, now=context.arguments["now"])
        )

    def verify_sources(self, context, scope, evidence, permits, *, clock):
        for source in evidence.sources:
            event = _event(context.session, scope, source.source_ref)
            selection, _ = scope_details(context.session, scope, context.binding, now=clock())
            proof = motor.record(event, selection, now=clock()) if event else None
            if (
                proof is None
                or source.receipt_ref != event.id
                or source.revision != proof["revision"]
                or source.receipt_revision != proof["revision"]
                or source.content_hash != proof["fingerprint"]
                or not permits(event, owner_id=scope.owner_id, now=clock())
            ):
                raise ValueError("OWNER_TEXT_SOURCE_STALE")


class OwnerTextConsentWriter(PgSourceConsentWriter):
    def grant(self, **kwargs):
        raise ValueError("OWNER_TEXT_USE_GRANT_CURRENT")

    def grant_current(self, *, bearer, scope_ref, message_id, decision_ref, expires_at, retention):
        with self._write(bearer, scope_ref, message_id) as (session, scope, authority, current):
            now = self._reader._clock()
            if (
                not decision_ref
                or expires_at.utcoffset() is None
                or not now < expires_at <= now + timedelta(days=30)
                or set(retention) != RETENTION_LAYERS
                or any(
                    d.utcoffset() is None or not now < d <= expires_at for d in retention.values()
                )
            ):
                raise ValueError("CONTEXT_CONSENT_DEADLINE_INVALID")
            selection, _ = scope_details(session, scope, now=now)
            event = _event(session, scope, message_id)
            proof = motor.record(event, selection, now=now) if event else None
            if proof is None:
                raise ValueError("OWNER_TEXT_SOURCE_UNAVAILABLE")
            fields = dict(
                decision_ref=decision_ref,
                conversation_id=selection.thread_key,
                receipt_id=message_id,
                message_revision=proof["revision"],
                receipt_revision=proof["revision"],
                content_digest=proof["fingerprint"],
                sensitivity="NORMAL",
                starts_at=proof["sent_at"],
                expires_at=expires_at,
                retention={k: v.astimezone(UTC).isoformat() for k, v in retention.items()},
            )
            if current is not None:
                if current.revoked_at is not None or any(
                    getattr(current, k) != v for k, v in fields.items()
                ):
                    raise ValueError("CONTEXT_CONSENT_DECISION_CONFLICT")
                return False
            session.add(
                ContextSourceConsentRow(scope_id=authority.id, message_id=message_id, **fields)
            )
            authority.revision += 1
            return True

    def revoke_current(self, *, bearer, scope_ref, message_id):
        with self._write(bearer, scope_ref, message_id) as (session, scope, authority, current):
            selection, _ = scope_details(session, scope, now=self._reader._clock())
            if current is None:
                event = _event(session, scope, message_id)
                if (
                    event is None
                    or motor.record(event, selection, now=self._reader._clock()) is None
                ):
                    raise ValueError("OWNER_TEXT_SOURCE_UNAVAILABLE")
                current = ContextSourceConsentRow(scope_id=authority.id, message_id=message_id)
                session.add(current)
            if current.revoked_at is not None:
                return False
            current.revoked_at = self._reader._clock()
            authority.revision += 1
            return True


class OwnerTextDelivery:
    """StagedDelivery adapter. Old reader is used only for existing authority."""

    def __init__(self, original, *, registry):
        self.original, self.registry = original, registry
        self.consent = OwnerTextConsent()

    def query_and_deliver(self, *, bearer, scope_ref, question, deliver):
        # Unknown requests do not receive an unrelated latest-message answer.
        if not motor.understands(question):
            raise ValueError("OWNER_TEXT_QUESTION_UNSUPPORTED")
        original = self.original
        with original._sessions.begin() as db:
            scope = self.registry.resolve(db, bearer=bearer, scope_ref=scope_ref)

        def collect(context):
            fence_index(context)
            selection, anchor = scope_details(
                context.session, scope, context.binding, now=original._clock()
            )
            _, permits = self.consent.current(context.session, scope)
            ids = self.consent.eligible_ids(context, scope, permits)
            rows = motor.retrieve(context.session, selection, ids, now=original._clock())
            content = motor.encode(dict(anchor=anchor["fingerprint"], rows=rows))
            return DetachedEvidence(
                content,
                tuple(
                    SourceVersion(
                        r["evidence_id"],
                        r["revision"],
                        r["inbound_event_id"],
                        r["revision"],
                        r["fingerprint"],
                    )
                    for r in rows
                ),
            )

        def capture(context, epoch, question, resource):
            return collect(context)

        def verify(context, epoch, snapshot, resource):
            if collect(context) != snapshot:
                raise ValueError("OWNER_TEXT_EVIDENCE_STALE")
            # Scope/receipt locks stay held through ASGI delivery. Sample time
            # once more after the outer authority finishes its other checks.
            authority = _lock_scope(context.session, scope)
            deadlines = []
            for source in snapshot.sources:
                grant = context.session.get(
                    ContextSourceConsentRow, (authority.id, source.source_ref)
                )
                deadlines.append(grant.expires_at)
                deadlines.extend(
                    datetime.fromisoformat(grant.retention[layer])
                    for layer in ("source", "episode", "hypothesis")
                )

            def check_expiry():
                if deadlines and original._clock() >= min(deadlines):
                    raise ValueError("OWNER_TEXT_CONSENT_EXPIRED")

            return check_expiry

        def compute(snapshot, question):
            import json

            rows = json.loads(snapshot.content)["rows"]
            for row in rows:
                row["sent_at"] = datetime.fromisoformat(row["sent_at"])
            return motor.encode(motor.present(rows, correlation_id()))

        authority = StagedClientContextAuthority(
            original,
            capture_fn=capture,
            verify_fn=verify,
            pg_consent=self.consent,
            owner_scope_registry=self.registry,
        )
        return StagedRead(authority, compute, max_body_bytes=16_384).query_and_deliver(
            bearer=bearer,
            scope_ref=scope_ref,
            question=question,
            deliver=deliver,
        )
