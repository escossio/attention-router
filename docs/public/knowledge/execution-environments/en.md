# Attention Router: logical architecture and execution environments

The Attention Router coordinates the boundaries that allow Andy to interpret context, evaluate authority and carry out permitted work. Its logical architecture is described independently of a particular physical machine. This article groups existing responsibilities for explanation; the groups are not new services or a certified deployment topology. Physical hardware inventory, capacity and reference cabling are deferred to a separate review after infrastructure recovery.

## What are the logical responsibilities?

Ingress receives and admits events; the core assembles scoped context, interprets requests and evaluates policies and authority; execution handles intents, outbox work and external adapters; observability correlates technical state, audit and delivery evidence; engineering and CI validate versioned artifacts. Persistence supports these responsibilities across the system. The owner control plane is a restricted authority boundary, not part of public ingress. These are editorial groupings of contracts, not a claim that each group is implemented as a single process.

Sources: [architecture overview](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/architecture/overview.md), [trust boundaries](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/architecture/trust-boundaries.md), [administrative/ingress separation](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/adr/0007-control-plane-and-ingress.md), [founding purpose](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/vision/ANDY-PROPOSITO-E-PRINCIPIOS.md).

## Which execution environments are documented?

The public Compose baseline declares PostgreSQL, API and worker, with optional channel ingress profiles. It is a starting point, not a complete production inventory. Existing records also distinguish operational services, isolated laboratories using synthetic data, candidates awaiting activation or cutover, and exact-SHA CI validation. These categories may overlap in lifecycle but must not share authority or live state merely because they use the same host or image. An isolated pilot does not establish a separate permanent staging deployment. A complete, permanently segregated development, staging and production infrastructure has not been demonstrated by these sources.

Sources: [public Compose](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/compose.yaml), [CI execution contract](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/provisioning/distributed-ci-lab/README.md), [disposable database tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/adr/0009-postgresql-integration-tests.md).

## How are execution and authority isolated?

A container is an execution boundary, not an automatic trust grant or network identity. The placement contract derives connectivity from the communication graph and minimum reachability. The neutral ingress contract binds admitted events to authenticated tenant/integration identities; its documented bounded receiver is disabled by default and does not dispatch admitted work. The independent ingress preparation separates lifecycle responsibilities while preserving admission and authority; it remains preparation-only, not an approved cutover. A private context package distinguishes a disabled profile from a restricted owner profile, with scoped data access and explicit activation. These examples illustrate different boundaries; none alone proves complete tenant or environment isolation.

Sources: [placement contract](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/architecture/container-communication-network-placement-v1.md), [authenticated tenant binding](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/adr/0020-neutral-ingress-and-authenticated-tenant-binding.md), [independent ingress preparation](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/context-canary/ingress-split/README.md), [private runtime contract](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/context-canary/private-runtime.md).

## What isolation evidence already exists?

The GitHub webhook OCI pilot reported real container execution with synthetic HMAC credentials and isolated SQLite, including valid admission, replay deduplication, denial of unsigned or unauthorized requests and database integrity. Production GitHub traffic was not routed to that pilot. The publisher OCI candidate restricts startup to an explicit post-drain profile and documents the coordinated ownership transfer of shared SQLite; its offline import/syntax tests did not prove production cutover. The Docker inventory package separates the agent from a dedicated allowlisted API proxy and documents laboratory responses for permitted and denied operations. A read-only socket mount alone is not read-only Docker authority.

A separate record dated 13 November 2026 reports a controlled reboot and autonomous recovery of seven core containers, with boot convergence and lifecycle reconciliation passing. That is dated operational boot evidence, not proof of live message delivery or present availability. The newer incident record of 25 November and the global portability gate retain separate pending work. Historical candidate descriptions must not be read as a current inventory.

Sources: [webhook pilot #328](https://github.com/escossio/attention-router/issues/328), [publisher candidate #329](https://github.com/escossio/attention-router/issues/329), [CI cutover gate #324](https://github.com/escossio/attention-router/issues/324), [Docker inventory boundaries](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/observability/docker-inventory/containers/README.md), [boot and modality evidence](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/operations/whatsapp-voice-modality-20261113.md), [network recovery checkpoint #472](https://github.com/escossio/attention-router/issues/472).

## Which contracts can a third party reproduce?

On 7 December 2026, a clean checkout at the exact revision below was tested in an isolated Python 3.11.2 virtual environment. Direct dependency versions are pinned in the command; this focused procedure is not a fully hash-locked application build. The observed transitive versions were iniconfig 2.3.1, packaging 26.4, pluggy 1.7.0, Pygments 2.21.0, typing-extensions 4.16.0 and greenlet 3.5.6. Use a disposable checkout without private configuration. These six files exercise manifest contracts, source checks, a temporary SQLite delivery record and architecture guardrails, not live Docker deployment. No provider credentials, production database, Docker daemon or worker is required.

```sh
# In a clean checkout of 0531898d006b61d82db1f9db24fd2ad97609202a
lab=$(mktemp -d)
python3 -m venv "$lab/venv"
"$lab/venv/bin/python" -m pip install --only-binary=:all: \
  pytest==9.1.1 PyYAML==6.0.2 sqlalchemy==2.0.32
env -i PATH=/usr/bin:/bin HOME="$lab" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  "$lab/venv/bin/python" -m pytest -q \
  tests/test_github_ci_publisher_oci_contract.py \
  tests/test_github_webhook_oci_contract.py \
  tests/test_roc_docker_inventory_container_contract.py \
  tests/test_context_ingress_split_package.py \
  tests/test_whatsapp_runtime_architecture.py \
  tests/test_runtime_network_provisioning.py
```

Observed: 28/28 passed in 0.20 seconds of pytest execution (dependency installation and checkout excluded). This is first-party executable test evidence using test inputs and local state. It does not establish isolation of a running production stack.

Sources: [publisher OCI tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_github_ci_publisher_oci_contract.py), [webhook OCI tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_github_webhook_oci_contract.py), [inventory tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_roc_docker_inventory_container_contract.py), [ingress split tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_context_ingress_split_package.py), [WhatsApp architecture tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_whatsapp_runtime_architecture.py), [runtime network tests](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_runtime_network_provisioning.py).

## What is still required for portability and operational validation?

The global container-first decision requires project-owned runtime components to be portable through versioned stacks, with documented host-platform exceptions, authorized persistent state and secret restoration, and a clean-host disaster recovery trial. It remains open. The CI controller/worker separation and dedicated test database are documented; current worker availability, capacity and performance are deferred and are not inferred from past benchmarks. The 30 November offline transition record explicitly reports NO_GO for integrated operational validation, with earlier partial evidence preserved. No new runtime activation or operational experiment is authorized by this article.

A future independent evaluation should reproduce the focused tests, then verify actual process/network/data boundaries, negative authorization cases, writer ownership, backup/restore and rollback in a separately authorized environment. First-party operational evidence is not independent or accredited certification.

Sources: [global portability gate #320](https://github.com/escossio/attention-router/issues/320), [offline transition evidence and limits](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/operations/offline-lot-a-evidence-20261130.md), [GitHub-first control loop](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/operations/github-first-development-control-loop.md).

## Where can the investigation continue?

[Network architecture (EN)](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/public/knowledge/network/en.md) · [Arquitetura de rede (PT-BR)](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/public/knowledge/network/pt-BR.md) · [Wiki infrastructure](https://github.com/escossio/attention-router/wiki/Infraestrutura) · [evidence and reproduction methodology](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/public/knowledge/README.md) · [project status at the reference revision](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/STATUS.md).
