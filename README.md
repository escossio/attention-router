# Attention Router / Andy

> **Purpose comes first.** Andy is not a WhatsApp auto-reply bot. It is an owner-governed, persistent contextual intelligence intended to connect people, evidence, events, resources and services across time. **Every assigned request must be handled semantically, considering context, identity, evidence and authorization.** The appropriate outcome may be a verified answer, a request for approval, a bounded authorized action or an explicit statement of uncertainty. Automatic messaging is only one optional feature, not the product's definition. Read the [founding purpose and principles (PT-BR)](docs/vision/ANDY-PROPOSITO-E-PRINCIPIOS.md). This is a product vision, not a claim of deployed capabilities.

[![Public CI](https://github.com/escossio/attention-router/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/escossio/attention-router/actions/workflows/ci.yml?query=branch%3Amain)
[![CodeQL](https://github.com/escossio/attention-router/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/escossio/attention-router/security/code-scanning)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

**Agents propose. Policy authorizes. Evidence confirms.**

Attention Router is an open-source, policy-aware agent runtime that separates what an AI model proposes from what the system may execute. Independent policy and human-control boundaries govern external effects; execution and confirmed delivery are recorded as different states. Andy is the owner-facing contextual intelligence built on this runtime; conversation is one possible interface, not its defining purpose.

**Explore:** [Project website](https://escossio.github.io/attention-router/) · [Engineering Wiki](https://github.com/escossio/attention-router/wiki) · [Network architecture and placement contract](docs/architecture/container-communication-network-placement-v1.md) · [Illustrated 90-second demo](docs/demo.md) · [Architecture and trust boundaries](docs/architecture/overview.md) · [Local quick start](#quick-start-local-core-no-providers)

**Find an answer:**

| Question | Start here |
| --- | --- |
| What are Andy and Attention Router? | [Founding purpose](docs/vision/ANDY-PROPOSITO-E-PRINCIPIOS.md) · [Architectural responsibilities](https://escossio.github.io/attention-router/execution-environments/#logical-responsibilities) |
| Who authorizes an effect? | [Authority boundaries](https://escossio.github.io/attention-router/governance-authority/#authority-boundaries) |
| What persists beyond a conversation? | [Context models and memory](https://escossio.github.io/attention-router/contextual-intelligence/#context-models) |
| What can logs and traces establish? | [Observation sources and their limits](https://escossio.github.io/attention-router/observability-traceability/#evidence-sources) |
| How can I reproduce the evidence? | [Reproduction methodology](docs/public/knowledge/README.md#evidence-and-independent-reproducibility) · [Executable authority decision demo](docs/authority-demo.md) |
| What remains unproven? | [Contextual evidence and open gates](https://escossio.github.io/attention-router/contextual-intelligence/#evidence-and-open-gates) · [Authority evidence limits](https://escossio.github.io/attention-router/governance-authority/#limits) |

**Reviewed technical knowledge:**

- Infrastructure and network architecture: [EN](https://escossio.github.io/attention-router/network/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/network/)
- Logical architecture and execution environments: [EN](https://escossio.github.io/attention-router/execution-environments/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/execution-environments/)
- Containerization and component isolation: [EN](https://escossio.github.io/attention-router/container-isolation/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/container-isolation/)
- Inter-engine communication and contracts: [EN](https://escossio.github.io/attention-router/engine-communication/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/engine-communication/)
- Persistence and state management: [EN](https://escossio.github.io/attention-router/persistence-state/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/persistence-state/)
- Observability and traceability: [EN](https://escossio.github.io/attention-router/observability-traceability/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/observability-traceability/)
- Governance and authority: [EN](https://escossio.github.io/attention-router/governance-authority/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/governance-authority/)
- Contextual intelligence: [EN](https://escossio.github.io/attention-router/contextual-intelligence/) · [PT-BR](https://escossio.github.io/attention-router/pt-br/contextual-intelligence/)
- [Evidence and independent reproduction methodology](docs/public/knowledge/README.md) · [Sitemap](https://escossio.github.io/attention-router/sitemap.xml)

**Status: public prerelease.** The public demo is scripted, synthetic and provider-free. It illustrates the architecture; it does not execute a live authorization flow or establish production readiness.

## Why

A plausible model-generated response is not permission to act. Useful agent infrastructure must answer three different questions: **What was proposed? Was it authorized? What actually happened?**

Attention Router separates context and proposals from policy/autonomy decisions, human review, execution intents and delivery evidence. Idempotency and outbox mechanisms address retried work; ambiguous external delivery is not treated as a confirmed success. WhatsApp is an integration, not the product's entire architecture.

## Demo

Watch the [60–90 second illustrated architecture demo](docs/assets/demo/attention-router-demo.mp4)
or view its [poster](docs/assets/demo/attention-router-demo-poster.png). It is a
**scripted, synthetic, offline walkthrough**, not an end-to-end run of the live
authorization or delivery pipeline. The [demo guide](docs/demo.md) explains its
scope and reproduction command; the [architecture document](docs/architecture/overview.md)
describes the actual authority boundaries.

**Executable authority decision:** [Run a seven-scenario evaluation of the
real core authority function](docs/authority-demo.md), without an LLM or external
effects. It tests the pure decision boundary, **not** authenticated approval,
outbox execution, or real-world delivery.

## Current capabilities

- Structured inbound processing, tenant/contact scope and idempotent event handling.
- An optional OpenAI Agents SDK adapter with bounded, structured context.
- Policies, autonomy evaluation, human approval and durable Owner Control.
- Recent bidirectional history: up to six prior interactions, with assistant entries backed by delivery evidence and a temporal cutoff for reprocessing.
- Separate persistent memory with eligibility, provenance and disclosure controls.
- Optional voice input/output, locale propagation, and Ogg/Opus normalization.
- Transactional execution/outbox boundaries, delivery-state tracking and health endpoints.
- Standalone Python and TypeScript [integration contract SDKs](docs/integration-sdks-v0.md), with generated types and offline wire validation.
- Provider-neutral integration ingress with authenticated tenant bindings, durable PostgreSQL inbox admission, and a separately gated canonical-event dispatcher; live provider connectors remain disabled by default.

These are implemented components, not a promise that every configuration or provider is supported. The public baseline remains prerelease; PostgreSQL integration certification is an explicit release gate.

## Architecture

```mermaid
flowchart LR
    I[Inbound] --> E[Effective text / optional STT]
    E --> A[Agent context and proposal]
    A --> P[Policy / autonomy / approval]
    P --> X[Execution intent and outbox]
    X --> T[Optional TTS]
    T --> N[Ogg/Opus normalization]
    N --> W[Transport]
    X --> W
    W --> D[Delivery evidence]
```

See [architecture and trust boundaries](docs/architecture/overview.md).

Architecture governance: [decision records](docs/adr/README.md), [threat
model](docs/security/threat-model.md), and [technical roadmap](ROADMAP.md).

## WhatsApp runtime target

`WHATSAPP_RUNTIME=CONTAINERIZED` is the declared target. The
[operational status](STATUS.md) records an authorized Browser/Transport/Observer
container cutover on 2026-10-07 and a successful 15-minute soak; reboot
certification remained pending at that checkpoint. The
[container candidate and rollback plan](ops/whatsapp-container/README.md)
documents the controlled transition. Operational acceptance on AGT is
**separate from public prerelease certification**; neither establishes universal
provider support or production readiness.

## Operational observability

The AGT runtime now has an out-of-band lightweight observability layer:

- **GoAccess** for realtime inspection of the public Client API HTTP access log, including route, method, status and latency.
- **Dozzle** for browser-based inspection of Docker container logs.

Both operator UIs are bound to the trusted LAN interface only; they are not part of the request path and are not exposed through the public Client API. See [lightweight operational observability](docs/operational-observability.md).

## Operational control-plane provisioning

The AGT host has reproducible out-of-band provisioning packages for the [GitHub App control-plane ingress](ops/provisioning/github-app-control-plane/README.md) and [authorized remote operator access](ops/provisioning/agt-remote-access/README.md). These packages keep host secrets outside Git and do not replace the repository-native CI Agent or application authority boundaries.

## Distributed CI acceleration

**Engineering evidence:** [Explore the five GitHub Actions workflows, eleven
checks on PR #313, exact-SHA distributed validation and CI Agent boundaries](docs/engineering-evidence.md).
The linked case study (PT-BR + English summary) distinguishes historical
benchmarks from current worker allocation.


A self-managed heterogeneous CI control plane accelerates the PostgreSQL integration gate by profiling test duration and weighting work across two bare-metal workers and one KVM virtualized worker. On the measured 403-test suite, distributed worker wall time fell from a 286-second initial single-worker baseline to **99 seconds**; the complete control-plane invocation finished in about **103 seconds**.

The lab executes explicit commit SHAs with disposable worktrees and synthetic PostgreSQL instances. Its aggregated result is published by the `andy-github-control-plane` App as the required `distributed-postgres` check, so the PostgreSQL suite is not rerun on a GitHub-hosted runner. GitHub Actions and CodeQL continue to certify the remaining repository-native gates. See the [heterogeneous distributed CI lab](ops/provisioning/distributed-ci-lab/README.md) for architecture, benchmark evidence and security boundaries.

## Safety and human control

The model does not grant itself permission to act. Owner pause, policies and approval gates remain outside model authority. Proposed text, synthesized audio and confirmed delivery are different states. Ambiguous delivery is not proof of a conversation turn and must not be blindly replayed.

Local defaults disable provider-backed Agent, STT/TTS and external autonomous delivery. Loopback binding and example credentials are for local development, not a production security configuration. See [SECURITY.md](SECURITY.md).

## Voice and conversation context

The optional path is voice inbound -> transcript -> Agent -> authorized response -> external TTS -> Ogg/Opus -> transport. TTS is a separately versioned service; this repository contains the adapter, contract and mocked tests, not that service's deployment.

A resolved locale travels with a response even when its text is neutral, such as a number. This is not universal language detection or a guarantee of any provider's pronunciation. Recent history and long-term memory have different purposes and lifecycles.

## Quick Start: local core, no providers

Prerequisites: Git, Docker Engine and Docker Compose v2 with `--wait` support. Docker must be able to download base images and packages. No phone, browser profile, OpenAI key or TTS account is required.

If port 8080 is occupied, run `export PUBLIC_HTTP_PORT=18080` in your shell before the commands below (or choose another free port). The API and health check use the same port.

```bash
git clone https://github.com/escossio/attention-router.git
cd attention-router
cp .env.example .env
docker compose -p attention-router-demo up --build --wait db api
curl --fail "http://127.0.0.1:${PUBLIC_HTTP_PORT:-8080}/health/ready"
```

The API starts only after database migrations and policy seeding succeed. PostgreSQL has no host port exposed; the API binds to loopback.

This starts a core API and database, **not a live messaging agent**. To stop the demo while retaining its local database:

```bash
docker compose -p attention-router-demo down
```

`docker compose up --build` also starts the worker. The `channels` profile is opt-in and does not configure a real WhatsApp session for you. Full messaging, Agent and voice capabilities require separately configured credentials, authenticated services and authorization controls. Do not enable them just to run this demo.

More details: [local setup](docs/guides/quick-start.md).

## Provider-free demonstration and tests

An existing example exercises context and TTS adapter fixtures without contacting providers:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python examples/offline_context.py
python -m pytest -q
python -m ruff check .
python -m compileall -q attention_router tests
```

Use Python 3.12, Node.js 22 and local `ffmpeg` for parity with CI. The main Python profile excludes tests marked `postgres`; it must not be presented as PostgreSQL certification.

```bash
cd whatsapp-transport-local
PUPPETEER_SKIP_DOWNLOAD=true npm ci --ignore-scripts
npm test
cd ..
bash scripts/postgres_test_harness.sh
```

The PostgreSQL harness creates and removes a disposable container/database. Never point integration tests at a database containing valuable data. [Contributing](CONTRIBUTING.md) describes the CI jobs and remaining gates.

## Project status and future evolution

Project website: [GitHub Pages](https://escossio.github.io/attention-router/).

## Distribution / Supply chain

The public prerelease is available from the [v0.1.0 release](https://github.com/escossio/attention-router/releases/tag/v0.1.0)
and [GHCR](https://ghcr.io/escossio/attention-router). See the
[public supply-chain guide](docs/supply-chain.md) for digest, SBOM, and
artifact/build provenance verification. The [offline architecture demo](docs/demo.md)
is provider-free and synthetic-only.

**Current:** public prerelease of a sanitized product baseline. The CI badge is authoritative for the branch's current job results; a prepared or skipped security workflow is not a passed scan. Quick Start proves only core health, not production readiness.

**Future, not implemented capabilities:** Conversation Session State for temporary activities; the modular workflow and enterprise concepts in [Andy Enterprise](docs/andy-enterprise-evolution.md); broader public demos and deployment guides. Game state must not automatically become long-term memory.

## License

[Apache License 2.0](LICENSE). Contribution and vulnerability-reporting guidance: [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md).
