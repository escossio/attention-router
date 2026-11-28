"""Authenticated text-source consent and actual ASGI delivery; disposable PG only."""

from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from attention_router.api.v1.client_context_staged import StagedContextEndpoint
from attention_router.api.v1.context_source_consent import mount_context_source_consent_for_test
from attention_router.application.context_consent import RETENTION_LAYERS
from attention_router.application.context_owner_scope import AuthenticatedOwnerScopeRegistry
from attention_router.application.context_owner_text import (
    OwnerTextConsentWriter,
    OwnerTextDelivery,
)
from attention_router.config import settings
from attention_router.infrastructure.context_consent_models import ContextSourceConsentRow
from attention_router.infrastructure.models import ActorBindingRow, InboundEventRow
from experiments.incremental_memory import owner_direct_text as motor
from test_postgres_client_session import service
from test_postgres_client_context import context_reader  # noqa: F401
from test_postgres_context_preactivation import enroll_role  # noqa: F401
from test_postgres_cognitive_lab import lab  # noqa: F401
from test_postgres_source_consent import consent_clients  # noqa: F401
from test_passive_vectors import provider  # noqa: F401

pytestmark = pytest.mark.postgres
QUESTION = "Qual foi a última mensagem de texto que enviei diretamente à Andy pelo WhatsApp?"
PATH = "/api/v1/client/context/query"


@pytest.mark.parametrize("lab", ["client-query"], indirect=True)
@pytest.mark.parametrize("interference", ["revoke", "edit"])
def test_text_receipt_session_consent_query_and_final_revalidation(
    Session, consent_clients, monkeypatch, interference  # noqa: F811
):
    args, previous_writer, staged, _, _ = consent_clients
    base = previous_writer._reader
    original = staged()._pipeline._authority._reader
    registry = AuthenticatedOwnerScopeRegistry(
        client_sessions=service(),
        purpose=motor.PURPOSE,
        clock=base._clock,
        auth_clock=base._auth_clock,
    )
    writer = OwnerTextConsentWriter(base, owner_scope_registry=registry)
    scope = base._scopes["owner"]
    now = base._clock()
    mid = uuid4().hex
    other = uuid4().hex
    with Session.begin() as db:
        binding = db.get(ActorBindingRow, scope.owner_binding_id)
        payload = dict(
            actor_id=binding.external_actor_id,
            channel="whatsapp",
            event_type="message",
            owner_authenticated=True,
            event_origin="OWNER_COMMAND",
            content="Registro sintético do proprietário.",
            occurred_at=(now - timedelta(seconds=1)).isoformat(),
            metadata=dict(
                source_account=scope.source_account,
                conversation_key="synthetic-owner-self-chat",
                owner_self_chat=True,
                from_me=True,
                from_me_classification="OWNER_COMMAND",
                final_from_me_classification="OWNER_COMMAND",
                message_type="chat",
                has_media=False,
            ),
        )
        for eid, body in ((mid, payload), (other, dict(payload, actor_id="third-party-synthetic"))):
            db.add(
                InboundEventRow(
                    id=eid,
                    tenant_id=scope.tenant_id,
                    source="wwebjs",
                    external_event_id=eid,
                    event_type="message",
                    payload=body,
                    payload_hash="synthetic-original-hash",
                    received_at=now,
                    status="RECEIVED",
                    correlation_id="synthetic-text-query",
                    lineage_classification="ORGANIC",
                )
            )
    monkeypatch.setattr(settings, "client_session_enabled", True)
    monkeypatch.setattr(settings, "context_source_consent_api_enabled", True)
    app = FastAPI()
    assert mount_context_source_consent_for_test(
        app, writer=writer, owner_scope_registry=registry, capture_start=scope.start
    )
    app.add_route(
        PATH,
        StagedContextEndpoint(OwnerTextDelivery(original, registry=registry)),
        methods=["POST"],
    )
    auth = {"Authorization": "Bearer " + args["bearer"]}
    prefix = "/api/v1/context/source-consent"
    with TestClient(app) as client:
        assert client.post(prefix + "/scope/enroll", json={"message_id": mid}).status_code == 401
        refused = client.post(prefix + "/scope/enroll", headers=auth, json={"message_id": other})
        assert refused.status_code in (403, 409)
        enrolled = client.post(prefix + "/scope/enroll", headers=auth, json={"message_id": mid})
        assert enrolled.status_code == 200, enrolled.text
        scope_ref = enrolled.json()["scope_ref"]
        query = dict(scope_ref=scope_ref, question=QUESTION)
        empty = client.post(PATH, headers=auth, json=query)
        assert empty.status_code == 200 and empty.json()["status"] == "INSUFFICIENT_EVIDENCE"
        deadline = (now + timedelta(hours=1)).isoformat()
        decision = dict(
            scope_ref=scope_ref,
            message_id=mid,
            decision_ref="synthetic-owner-text-decision",
            expires_at=deadline,
            retention={k: deadline for k in RETENTION_LAYERS},
        )
        assert client.post(prefix + "/grant", headers=auth, json=decision).status_code == 204
        assert client.post(prefix + "/grant", headers=auth, json=decision).status_code == 204
        with Session() as db:
            row = db.scalar(
                select(ContextSourceConsentRow).where(
                    ContextSourceConsentRow.scope_id == scope_ref[4:]
                )
            )
            assert row.receipt_id == row.message_id == mid  # actual ingress, no media artifact
            assert row.message_revision == row.receipt_revision and len(row.content_digest) == 64
        answer = client.post(PATH, headers=auth, json=query)
        assert answer.status_code == 200, answer.text
        assert answer.json()["status"] == "ANSWERED"
        assert answer.json()["evidence"][0]["inbound_event_id"] == mid
        assert "Registro sintético do proprietário." in answer.json()["answer"]
        assert answer.headers["cache-control"] == "no-store"
        assert client.post(PATH, json=query).status_code == 401
        assert (
            client.post(
                PATH, headers={"Authorization": "Bearer cst_" + "x" * 43}, json=query
            ).status_code
            != 200
        )
        assert (
            client.post(
                PATH, headers=auth, json=dict(query, scope_ref="ctx_" + "0" * 64)
            ).status_code
            != 200
        )
        render = motor.present

        def changed(snapshot, correlation):
            result = render(snapshot, correlation)
            if interference == "revoke":
                writer.revoke_current(bearer=args["bearer"], scope_ref=scope_ref, message_id=mid)
            else:
                with Session.begin() as db:
                    event = db.get(InboundEventRow, mid)
                    p = deepcopy(event.payload)
                    p["content"] = "Conteúdo alterado após a recuperação."
                    event.payload = p  # do not change the old payload_hash
            return result

        monkeypatch.setattr(motor, "present", changed)
        rejected = client.post(PATH, headers=auth, json=query)
        assert rejected.status_code == 503 and rejected.content == b""
