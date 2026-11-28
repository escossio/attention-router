"""Dedicated loopback process for read-only OWNER queries. No application startup hooks."""

from collections import defaultdict, deque
from contextlib import asynccontextmanager
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from attention_router.api.v1.client_context_staged import StagedContextEndpoint
from attention_router.application.client_context import ClientContextReader
from attention_router.application.client_session import ClientSessionService
from attention_router.application.context_canary_gate import canary_configured
from attention_router.application.context_epoch import ContextEpoch
from attention_router.application.context_index_fence import fence_index
from attention_router.application.context_owner_scope import AuthenticatedOwnerScopeRegistry
from attention_router.application.context_pg_consent import PgSourceConsent
from attention_router.application.context_preactivation import require_context_database
from attention_router.application.conversation_embedding import LocalEmbeddingProvider
from attention_router.application.conversation_evidence_staged import StagedConversationEvidenceReader
from attention_router.application.conversation_relevance import (
    CONTRAST_NEEDS_PAIR, contrast_topic_query, features, inspection_outcome,
    prepare_candidate_features,
)
from attention_router.config import settings
from attention_router.infrastructure.context_epoch_durable import DurableEpochAuthority
from attention_router.observability.context_performance import observe_database
from attention_router.observability.private_context import correlation_id, record_failure


QUERY_PATH = "/api/v1/client/context/query"
MODEL_MANIFEST = Path(__file__).resolve().parents[2] / "ops/reconciliation/model-manifest.json"
SOCKET_DIRECTORY = "/run/postgresql"


def _inspection_excerpts(excerpts, prepared):
    assessed = [
        (excerpt, features(prepared.query, excerpt["text"], prepared=prepared))
        for excerpt in excerpts
    ]
    reply_targets = {
        excerpt["reply_to_ref"]
        for excerpt, support in assessed
        if support["answer_type_supported"] and excerpt.get("reply_to_ref")
    }
    # A linked question can explain a supported observation, but cannot supply its outcome.
    return [
        excerpt for excerpt, support in assessed
        if support["answer_type_supported"] or (
            excerpt["source_ref"] in reply_targets
            and support["question_only_support"]
            and any(
                sentence.rstrip().endswith("?") and prepared.wanted <= prepared.content_terms(sentence)
                for sentence in re.split(r"(?<=[.!?])\s+", excerpt["text"])
            )
        )
    ]


def owner_answer(packet):
    """Present supported literal excerpts, without asserting their claims as facts."""
    evidence = {}
    outcomes = defaultdict(lambda: defaultdict(list))
    query = getattr(packet, "query", "")
    topic = contrast_topic_query(query)
    prepared = prepare_candidate_features(query) if topic is None else None
    for item in packet.items:
        reason = item.provenance["single_excerpt_heuristic"]
        excerpts = item.attributes["excerpts"]
        if prepared is not None and prepared.required == "INSPECTION_OUTCOME" and reason is None:
            excerpts = _inspection_excerpts(excerpts, prepared)
        for excerpt in excerpts:
            key = (excerpt["source_ref"], excerpt["char_start"], excerpt["char_end"])
            if topic is None and reason is None and excerpt["text"].strip():
                # Segment-level temporal support does not make each source a witness.
                if prepared.required == "TIME" and not features(
                    query, excerpt["text"], prepared=prepared,
                )["answer_type_supported"]:
                    continue
                evidence[key] = excerpt
            elif topic is not None and reason == CONTRAST_NEEDS_PAIR:
                witness = inspection_outcome(excerpt["text"], topic)
                if witness is not None:
                    subject, outcome = witness
                    outcomes[subject][outcome].append((key, excerpt))
    for group in outcomes.values():
        for approved_key, approved in group["aprovad"]:
            for refused_key, refused in group["recusad"]:
                if approved_key[0] != refused_key[0]:
                    evidence[approved_key] = approved
                    evidence[refused_key] = refused
    return {
        "kind": "OBSERVATION" if evidence else "INSUFFICIENT_EVIDENCE",
        "conclusion": None, "date": None, "conditions": [],
        "uncertainty": ("Os trechos abaixo registram o que as fontes disseram. "
                        "A conclusão permanece em aberto." if evidence
                        else "Falta evidência vigente para responder à pergunta."),
        "evidence": [
            {**{key: item[key] for key in ("source_ref", "observed_at")}, "excerpt": item["text"]}
            for item in evidence.values()
        ], "correlation_id": correlation_id(),
    }


class QueryBudget:
    """Bound encodes for the one configured OWNER of this single-worker service."""

    def __init__(self):
        self._times = deque()
        self._lock = Lock()

    def reserve(self, _scope):
        with self._lock:
            now = monotonic()
            while self._times and self._times[0] <= now - 60:
                self._times.popleft()
            if len(self._times) >= 32:
                return False
            self._times.append(now)
            return True


def _role():
    fields = (settings.cognitive_runtime_canary_tenant_id,
              settings.staged_context_canary_owner_id, settings.staged_context_canary_source_account)
    return "andy_ctx_rd_" + sha256("\0".join(fields).encode()).hexdigest()[:12]


def _secret(name):
    # Fixed paths, supplied only by the dedicated container's secret mounts.
    with (Path("/run/secrets") / name).open("rb") as stream:
        value = stream.read(4097)
    if not 0 < len(value) <= 4096:
        raise ValueError("CONTEXT_SECRET_INVALID")
    return value


def _reader_url(raw, role):
    url = make_url(raw.decode().strip())
    if (url.drivername != "postgresql+psycopg" or url.username != role or not url.database
            or url.host or url.port or url.query != {"host": SOCKET_DIRECTORY}):
        raise ValueError("CONTEXT_PRIVATE_DATABASE_INVALID")
    return url


def _prepare(*, owner_text=False, client_sessions=None, consent_writer=False):
    if settings.app_env != "production" or not canary_configured():
        raise ValueError("CONTEXT_PRIVATE_GATE_INCOMPLETE")
    role = _role()
    if consent_writer:
        if not owner_text:
            raise ValueError("CONTEXT_WRITER_COMPOSITION_INVALID")
        role = role.replace("andy_ctx_rd_", "andy_ctx_wr_", 1)
    raw_url = _secret("context_consent_writer_dsn" if consent_writer else "context_reader_dsn")
    admission = None
    if owner_text and settings.owner_direct_text_ingress_profile == "existing_api":
        from attention_router.web.context_existing_ingress import ExistingApiAdmission, existing_reader_url
        admission = ExistingApiAdmission.load()
        url = existing_reader_url(raw_url, role, settings.database_url)
    else:
        url = _reader_url(raw_url, role)
    authority_id = os.environ["CONTEXT_EPOCH_AUTHORITY_ID"]
    environment = os.environ["CONTEXT_EPOCH_ENVIRONMENT"]
    key = _secret("context_epoch_key")
    authority = DurableEpochAuthority(Path("/run/context-epoch/anchor.sqlite"),
                                      authority_id=authority_id, key=key)
    epoch = ContextEpoch(authority, authority_id=authority_id, environment=environment, key=key)
    provider = None
    if not owner_text:
        model_root = Path("/opt/andy-embedding-model")
        if json.loads((model_root / "manifest.json").read_bytes()) != json.loads(MODEL_MANIFEST.read_bytes()):
            raise ValueError("CONTEXT_PRIVATE_MODEL_MANIFEST_INVALID")
        provider = LocalEmbeddingProvider(model_root)
    sessions = client_sessions or ClientSessionService(settings=settings)
    engine = create_engine(url, hide_parameters=True, pool_size=2, max_overflow=0, pool_timeout=2,
                           connect_args={"connect_timeout": 3, "options": "-c statement_timeout=8000 -c lock_timeout=4000"})
    factory = sessionmaker(engine, autoflush=False, expire_on_commit=False)
    try:
        def ready():
            with factory.begin() as db:
                require_context_database(db, reader_role=role, require_pg_consent=True, require_fence=True)
                fence_index(SimpleNamespace(session=db, arguments={"tenant_id": settings.cognitive_runtime_canary_tenant_id}))
        ready()
        original = ClientContextReader(factory, role=role, client_sessions=sessions, scope_registry={},
                                       consent=None, epoch=epoch, read=None)
        if owner_text:
            from attention_router.application.context_owner_text import OwnerTextDelivery
            registry = AuthenticatedOwnerScopeRegistry(client_sessions=sessions, purpose="owner_direct_text")
            endpoint = StagedContextEndpoint(OwnerTextDelivery(original, registry=registry), admission=admission)
        else:
            endpoint = query_endpoint(original, provider, AuthenticatedOwnerScopeRegistry(client_sessions=sessions))
        return endpoint, ready, engine.dispose
    except BaseException:
        engine.dispose()
        raise


def query_endpoint(original, provider, registry):
    if settings.context_performance_enabled:
        observe_database(original._sessions.kw["bind"])
    reader = StagedConversationEvidenceReader(
        original, provider=provider, reserve_query=QueryBudget().reserve,
        owner_scope_registry=registry, pg_consent=PgSourceConsent(), render_packet=owner_answer,
    )
    return StagedContextEndpoint(reader)


def install_owner_text_query(app, client_sessions):
    """Explicit cut in the existing API; canary, hop and DB authority remain.

    OFF performs no DB/model/epoch initialization. No credentials, grants or
    infrastructure are created here. A remote ingress is not implicitly trusted.
    """
    if not settings.owner_direct_text_query_enabled:
        return False
    disposers = []
    try:
        endpoint, _, dispose = _prepare(owner_text=True, client_sessions=client_sessions)
        disposers.append(dispose)
        if settings.context_source_consent_api_enabled:
            from attention_router.api.v1.context_source_consent import mount_context_source_consent_for_test
            from attention_router.application.context_owner_text import OwnerTextConsentWriter
            writer_endpoint, _, dispose_writer = _prepare(
                owner_text=True, client_sessions=client_sessions, consent_writer=True,
            )
            disposers.append(dispose_writer)
            delivery = writer_endpoint._reader
            writer = OwnerTextConsentWriter(delivery.original, owner_scope_registry=delivery.registry)
            if not mount_context_source_consent_for_test(
                app, writer=writer, owner_scope_registry=delivery.registry,
                capture_start=settings.owner_direct_text_start_at,
                admission=writer_endpoint._admission,
            ):
                raise ValueError("OWNER_TEXT_CONSENT_ROUTES_UNAVAILABLE")
        app.add_route(QUERY_PATH, endpoint, methods=["POST"])
        for dispose in disposers:
            app.add_event_handler("shutdown", dispose)
        return True
    except BaseException:
        for dispose in disposers:
            dispose()
        raise


def create_app():
    active = settings.staged_context_private_canary_enabled
    endpoint, check, dispose = _prepare() if active else (None, None, None)

    def live(_request):
        return JSONResponse({"status": "live"})

    def ready(_request):
        if check is None:
            return JSONResponse({"status": "disabled"}, status_code=503)
        try:
            check()
        except Exception as error:
            record_failure(error)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            if dispose:
                dispose()

    routes = [Route("/health/live", live), Route("/health/ready", ready)]
    if endpoint is not None:
        routes.append(Route(QUERY_PATH, endpoint, methods=["POST"]))
    return Starlette(routes=routes, lifespan=lifespan)


def main():
    import uvicorn

    logger = logging.getLogger("attention_router.observability.private_context")
    logger.setLevel(logging.INFO)
    logger.addHandler(logging.StreamHandler())
    logger.propagate = False
    try:
        app = create_app()
    except Exception:
        raise SystemExit("CONTEXT_PRIVATE_STARTUP_REFUSED") from None
    uvicorn.run(app, host="127.0.0.1", port=18110, workers=1, proxy_headers=False,
                access_log=False, log_level="critical", server_header=False, ws="none",
                limit_concurrency=6, backlog=8, timeout_keep_alive=2, timeout_graceful_shutdown=12)


if __name__ == "__main__":
    main()
