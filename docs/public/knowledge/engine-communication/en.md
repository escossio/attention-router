# Attention Router: inter-engine communication and contracts

The Attention Router separates the structure of information, its movement between components and the authority to produce effects. Andy interprets context, but a valid message or model proposal does not grant operational permission. This article describes selected versioned communication contracts at the reference revision, not a complete deployed service graph. An engine is a logical responsibility: it need not be a separate container, network endpoint or microservice.

## Which boundaries carry information between engines?

The original core-and-adapters decision separates provider-specific interfaces from core state transitions. Its historical mock implementation is not a statement about every current adapter. The current architecture contains in-process Python calls between application/domain modules, durable database records consumed by workers and explicit HTTP boundaries between selected services. For example, the worker imports decision, execution, memory and integration-dispatch functions; this does not imply a separate network hop for each engine.

Three distinct questions apply to every connection: what information is accepted; how it moves, persists and is correlated; and what the recipient is authorized to do. The communication graph must specify initiator, destination, protocol where applicable, required reachability, data class and authority before choosing network placement. Network access is not business authorization.

Sources: [core and adapters decision](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/adr/0001-core-and-adapters.md), [worker composition](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/infrastructure/worker.py), [architecture overview](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/architecture/overview.md), [communication and placement invariant](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/architecture/container-communication-network-placement-v1.md).

## What is the provider-neutral message contract?

The older normalized inbound contract (ADR 0008) translates provider payloads into NormalizedInboundEvent with schema version 1. The later Integration Contract V0 publishes a separate V1 wire schema; its design supports reference-only events, not only messages with inline content. The architecture is contract first, SDK second, adapters third.

The published schema has five families: inbound_event for incoming events; artifact_receipt for artifact provenance and storage identity; channel_delivery for delivery requests; capability_invocation for semantic capability requests; and integration_result for standardized outcomes. The latter distinguishes ACCEPTED, SUCCEEDED, RETRYABLE_FAILURE and PERMANENT_FAILURE. These are data contracts, not five automatically available network operations.

The public JSON Schema is stricter than the native Python constructors: wire messages carry explicit type/version and tenant fields, reject extra fields and require format and semantic checks without coercion or defaults. Native constructors may normalize trusted inputs; they are not substitutes for wire validation. The Python and TypeScript SDKs package the same schema and validators as local prerelease packages, not a universal authenticated transport client. Reference adapters for email and WhatsApp emit the same neutral event family using synthetic inputs.

Sources: [normalized inbound ADR](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/adr/0008-normalized-inbound-event.md), [integration contract](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/integration-contract-v0.md), [canonical wire schema](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/contracts/integration/v1/integration-contract.schema.json), [SDK boundary](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/integration-sdks-v0.md), [core bridges](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/application/platform/integrations.py), [reference adapters](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/integrations/channel_adapters.py).

## How does an inbound request become trusted pending work?

A well-formed payload does not establish identity. The neutral ingress contract resolves a machine credential to a server-owned binding for a deployment, tenant, integration instance and optional account. The tenant in the body is an assertion that must match the binding. The credential and binding scopes constrain admission; no wildcard tenant or account is granted. External actor references remain unresolved until explicitly correlated within the tenant and installation. Storage references do not grant artifact access.

The bounded HTTP receiver admits only inbound_event. It preserves the exact request bytes and recoverable pending work in the same PostgreSQL transaction, returning a receipt only after commit. Retries reuse the original bytes and idempotency key. Exact duplicate requests recover the original receipt; conflicting bytes are rejected. Correlation identifies related work and causation can identify a predecessor; neither is a permission. Admission acknowledgement is not a decision, completed execution or delivery receipt.

The older ADR records the receiver before dispatcher implementation. The later transport document and current dispatcher code describe the separately gated canonical projection; both neutral ingress and dispatch still default to OFF in configuration. The legacy shared-HMAC ingress is a different boundary and is not automatically migrated by the neutral contract. The five wire families do not constitute a generic bidirectional endpoint.

Sources: [authenticated binding ADR](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/adr/0020-neutral-ingress-and-authenticated-tenant-binding.md), [neutral HTTP profile and updated status](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/integration-transport-v0.md), [transactional admission proof](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/integration-admission-proof-v0.md), [receiver implementation](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/web/integration_ingress.py), [default gates](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/config.py).

## How is admitted work communicated to the canonical event plane?

The multichannel dispatch contract consumes durable integration_inbox work and projects CanonicalEventRow and TimelineEventRow. Its source implementation checks current tenant/binding authority, stored body digest and receipt identity before projection; it resolves actors only through the installation-scoped binding. It preserves the original event through payload_ref.integration_inbox_id instead of copying provider-private message or actor identifiers into canonical metadata.

The selected inbox rows are locked with FOR UPDATE SKIP LOCKED. Under the documented transaction contract, event and timeline creation and the transition from PENDING to PROCESSED commit together; a rollback before commit leaves pending work recoverable. Invalid authority or integrity can lead to BLOCKED with a bounded reason. Deterministic canonical identity adds a deduplication guard. Credential revocation does not undo earlier durable admission; disabling the tenant, binding or required scope blocks pending dispatch. The dispatch contract does not invoke the decision engine, model, provider, outbox or external effects.

The dispatch document retains its implementation-candidate label, while the later transport status and versioned code record implementation. That is a source-level reconciliation, not proof of operational activation. PostgreSQL admission and concurrency tests are documented separately. The offline reproduction below does not rerun those database tests.

Sources: [dispatch contract](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/architecture/multichannel-integration-dispatch-v1.md), [dispatcher source](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/integrations/dispatch.py), [PostgreSQL admission/dispatch evidence suite](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/integration/test_postgres_integration_admission.py), [default-off worker gate tests](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/test_integration_dispatch_runtime.py).

## When does a message become authority to act?

The conversation path is distinct from neutral admission and canonical projection. The architecture persists an interaction under tenant/contact identity and gives Andy bounded AllowedAgentContext. Its structured response or action proposal is evaluated by deterministic policy, approval and autonomy controls. A proposal, even when schema-valid, cannot authorize itself.

One explicit authorization contract binds human approval to a frozen ExecutionIntent ID and fingerprint, expected approver and expiration. Creation/freezing and approval are domain state changes, not external execution. The tested negative cases reject an unexpected sender, expired authorization, a different or retired intent, fingerprint mismatch and repeat decisions. This evidence concerns the domain contract, not every live approval interface or every possible mutation of an intent.

The transactional outbox decision separates recording authorized work from network calls. Workers process durable work, with idempotency and claim/lease mechanisms; provider failures and ambiguous outcomes remain observable. A retry is not a general license to repeat an external effect. The architecture explicitly distinguishes proposed, authorized, queued, attempted and delivery-evidenced work. ACCEPTED at an integration boundary is not equivalent to SUCCEEDED or proof of delivery. Trace and correlation metadata help relate stages, but do not replace authority or delivery evidence.

Sources: [conversation and execution boundaries](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/architecture/overview.md), [policy authority ADR](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/adr/0012-policy-outside-model-authority.md), [frozen intent domain](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/domain/execution_intent.py), [human authorization domain](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/attention_router/domain/human_execution_authorization.py), [outbox and delivery decision](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/adr/0019-transactional-outbox-and-delivery.md), [trust boundaries](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/architecture/trust-boundaries.md).

## Which communication contracts can a third party reproduce?

On 7 December 2026, Python 3.11.2 in an isolated virtual environment tested five files at the exact revision below: 7 normalized inbound, 7 integration contract, 127 conformance, 6 reference adapter and 4 human authorization tests. The initial minimal environment failed during collection because OpenTelemetry was missing; adding the three versioned OpenTelemetry 1.27.0 dependencies from pyproject.toml resolved collection without any source change. The complete successful run was 151/151 in 1.22 seconds of pytest execution.

A separate Node.js 22.23.2 / npm 10 (minor 9, patch 8) run used the existing npm lockfile (six dependency packages with integrity entries), Ajv 8.20.0 and ajv-formats 3.0.1. It passed 64/64 tests in about 137 milliseconds of reported Node test duration. Python and JavaScript use the same 63 synthetic messages: 16 valid under the wire schema and 47 expected rejections. Python also checks native normalization, including the 27 cases accepted by native models. These counts describe checks of shared fixtures, not 215 distinct end-to-end scenarios.

The following consolidated reproduction installs the direct dependencies used in the successful runs. Python transitive dependencies are not fully hash-locked; the observed environment included pydantic-core 2.50.5. Package downloads are preparation, excluded from the test durations. Use a disposable checkout with no private configuration; the test harness establishes test-only settings with no inherited provider credentials or productive database. No production service, provider call or Docker daemon is required.

```sh
# In a clean checkout of b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d
lab=$(mktemp -d)
python3 -m venv "$lab/venv"
"$lab/venv/bin/python" -m pip install --only-binary=:all: \
  pytest==9.1.1 sqlalchemy==2.0.32 pydantic==2.14.4 \
  pydantic-settings==2.5.2 'jsonschema[format-nongpl]==4.26.0' \
  PyYAML==6.0.2 opentelemetry-api==1.27.0 \
  opentelemetry-sdk==1.27.0 opentelemetry-exporter-otlp-proto-http==1.27.0
env -i PATH=/usr/bin:/bin HOME="$lab" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  "$lab/venv/bin/python" -m pytest -q \
  tests/test_inbound_adapter.py \
  tests/test_integration_contract.py \
  tests/test_integration_contract_conformance.py \
  tests/test_integration_adapter_proof.py \
  tests/test_execution_intent_authorization.py
node_bin=$(dirname "$(command -v node)")
env -i PATH="$node_bin:/usr/bin:/bin" HOME="$lab" \
  npm_config_registry=https://registry.npmjs.org \
  npm --prefix contracts/integration/conformance ci --ignore-scripts --no-audit --no-fund
env -i PATH="$node_bin:/usr/bin:/bin" HOME="$lab" \
  npm --prefix contracts/integration/conformance test
```

Sources: [normalized inbound tests](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/test_inbound_adapter.py), [integration contract tests](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/test_integration_contract.py), [Python conformance tests](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/test_integration_contract_conformance.py), [reference adapter tests](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/test_integration_adapter_proof.py), [authorization tests](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/test_execution_intent_authorization.py), [shared corpus](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/contracts/integration/v1/conformance-cases.json), [JavaScript test harness](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/contracts/integration/conformance/contract.test.cjs), [npm lockfile](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/contracts/integration/conformance/package-lock.json), [test isolation settings](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/tests/conftest.py), [Python dependency declarations](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/pyproject.toml).

## What is established and what remains unproven?

The reproduced evidence establishes specific message-shape, normalization, interoperability and human authorization properties for the selected fixtures. It does not establish lossless operation of every deployed channel, live service reachability, tenant isolation across all operations, exactly-once external effects, throughput or universal protocol correctness. Database concurrency, provider failure recovery, credential lifecycle and real delivery each need their own evidence. Operational deployment and activation remain separate authorizations. The global portability gate and the recorded integrated-transition NO_GO cannot be closed by passing these offline tests.

Independent evaluation should reproduce the two suites, then verify the actual directional communication graph, effective credentials, transaction and failure boundaries, negative authority cases, correlation and effect evidence in a separately authorized environment. No private endpoint inventory or external certification is claimed here. This is an editorial bridge between the earlier infrastructure domains and later persistence, observability and authority reviews.

Sources: [global portability gate](https://github.com/escossio/attention-router/issues/320), [integrated validation limits](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/operations/offline-lot-a-evidence-20261130.md), [network architecture](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/public/knowledge/network/en.md), [logical architecture](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/public/knowledge/execution-environments/en.md), [container isolation](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/public/knowledge/container-isolation/en.md), [evidence methodology](https://github.com/escossio/attention-router/blob/b13bfb4a98f8ae881e9fd8309345ca2ea0c7e94d/docs/public/knowledge/README.md).
