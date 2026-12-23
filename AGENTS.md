# Contributor automation instructions

## Andy founding purpose: required decision reference
- Before proposing or implementing Andy features, product behavior, client UX, cognitive/context systems, channel interactions, policy changes or architecture, read [Andy: propósito e princípios fundadores](docs/vision/ANDY-PROPOSITO-E-PRINCIPIOS.md) alongside the applicable technical contracts.
- The owner's foundational directive is **semantic handling of every assigned request**. Context, identity, evidence and authority determine an appropriate outcome; that outcome need not be generated text. WhatsApp auto-replies are an optional interface/feature, not the product definition. The Android app is intended as the owner's cockpit.
- In proposals/PRs, briefly state how the change serves this purpose and distinguish product vision from capabilities actually implemented and certified. If a technical plan conflicts with the founding principles, flag the conflict for explicit review instead of silently redefining the product.
- The manifesto does **not** override permission, privacy, consent, security or execution gates and never authorizes production activation, disclosure or autonomous effects by itself.

Read README.md and the relevant architecture documentation before changing contracts.
Keep changes small and preserve tenant/contact isolation, delivery proof and fail-closed authority.
Use synthetic fixtures. Never place credentials, real conversations or environment inventories in Git.
Run the documented offline tests for affected components. Provider and transport calls require explicit authorization.
Future design documents are not claims of implemented functionality.

## GitHub-first development control loop
- Follow [docs/operations/github-first-development-control-loop.md](docs/operations/github-first-development-control-loop.md) for agentic investigation and remote-runtime work.
- **Mandatory cold-start/resume gate for execution:** before accessing hosts, running work commands, editing code or dispatching jobs, consult the [Andy — Fluxo de Execução e Auditoria Project (owner escossio, #1)](https://github.com/users/escossio/projects/1), current GitHub main, this file, the [audit/execution coordination protocol and mandatory entry preflight](docs/operations/github-first-development-control-loop.md), and the authorized issue including its latest audit decision and comments. Use the Execution queue to discover candidates; Project Status is a routing projection, not authorization or an atomic lock. Do this even in an agent session with no previous context. GitHub discovery reads are permitted before claiming a task.
- Record a claim/resume comment in the issue with role, issue number, exact main SHA (and applicable contract/PR SHA), last valid audit record, authorized operations and conditions, exclusions and next step. No eligible authorized issue or unclear scope means no new effects; report ambiguity to audit through GitHub. Execute all already authorized conditional steps without asking the owner again; report new scope, failed conditions or conflicts to audit. Mandatory institutional/tool approval gates remain in force.
- Recheck issue history, PR state and Project Status immediately before a claim; do not duplicate an active claim. Record the claim in the issue before moving Status to `Em execução`; register the evidence and return (including blocked outcomes) in the issue before moving to `Fila de auditoria`. Verify each required Status transition by readback. Audit records its decision and next action before changing the routing Status, including a dependency-based return to `Planejado`. If Status and issue history disagree, reconcile the projection against the latest valid issue decision before new effects. If the Project cannot be accessed or its projection cannot be verified, report the blocker in GitHub when available; do not invent state or start new effects. On ambiguous writes, interruptions or timeouts, reconcile the existing receipt and Status before any retry; preserve uncertainty about effects and cleanup, and refer discrepancies to audit without fabricating a return. Status is not proof of an active process, heartbeat, or authority; follow the protocol's evidence and recovery limits.
- A completed task is not accepted until the audit records its disposition and continuity; keep the issue open for audit. Do not rely on prior chat context or cross-chat instructions.
- GitHub defines the expected contract and versioned implementation; runtime/AGT is evidence of the currently observed behavior.
- Do not infer that a feature is absent from a failed runtime behavior or missing conversational context. Verify existing contracts, tests and history first.
- Before a tool burst, state purpose, first source, expected scope/duration and whether the work is read-only or state-changing.
- Keep investigations bounded, checkpoint between logical phases, and freeze secondary issues instead of silently switching frontiers.
- Establish artifact provenance before deep debugging whenever an APK, container or other built artifact is involved.

## Dual-track channel context invariant
- Before changing a channel, connector, scheduler, ingress path, context/memory ingestion path or historical import, read [docs/architecture/channel-context-dual-track-v1.md](docs/architecture/channel-context-dual-track-v1.md).
- Every channel/context change MUST account for both tracks: **live continuity** (new authorized events keep Andy current) and **historical acceleration** (available history/import/export is evaluated as a bounded way to make Andy useful faster).
- Historical acceleration never replaces live continuity. It must not silently reseed or corrupt live cursors, weaken tenant/identity/provenance/authority boundaries, or promote inference into fact. Give historical ingestion its own checkpoint/idempotency semantics when implemented.
- Every relevant PR description MUST state its impact on both tracks. If historical acceleration is not implemented in that increment, state whether it is unavailable, unsafe, too disruptive, or intentionally deferred; do not silently forget it.
- This invariant applies to WhatsApp, Gmail and future channels. A provider-specific limitation may change the implementation, not the requirement to evaluate both tracks.

## Container communication and network placement invariant
- Before creating a new container/service or changing its network placement, read [docs/architecture/container-communication-network-placement-v1.md](docs/architecture/container-communication-network-placement-v1.md).
- A new container does **not** imply a new IP, static address, subnet, VLAN, bridge or network attachment. Addressing is a consequence of the communication graph.
- Every relevant PR MUST declare who initiates connections to whom, protocol/port when applicable, required vs optional flows, application authority, and network/trust zone before choosing placement.
- Attach only the networks required by that graph. Multi-network/dual-homed placement requires explicit justification and must not create unintended transit.
- Every relevant PR MUST record whether L2 identity, L3 identity, a dedicated IP and a static IP are actually required, with reasons. Prefer service identity/DNS when fixed addressing is not architecturally necessary.
- Network reachability and application authority are independent controls: being able to reach a service never grants permission to act.
- Do not version private AGT IP plans, host-private inventory or deployment secrets while satisfying this rule.
- Use IPAM as allocation authority where it exists. AGT currently has no formal IPAM or reserved test IPs on WhatsApp VLANs 210/211: never infer a free address from ping, ARP, Docker inventory or arithmetic. Reconcile existing live assignments read-only; reuse them only after release in an authorized cutover window. Keep private address inventory out of Git.

## Distributed validation policy
- Treat a host with `andy-ci-distributed` installed as the CI control plane, not as a heavy test worker.
- On the control plane, do not run the full PostgreSQL suite, migration-heavy regression suites, full repository test sweeps, or other long CPU/I/O-heavy validation locally while distributed workers are available.
- Use quick local inspection, lint/diff checks, and small targeted tests for diagnosis. Once the candidate is ready for heavy validation, commit and publish the feature-branch SHA, then run `andy-ci-distributed <40-char-sha> postgres` (and the project equivalent for other distributed heavy gates).
- Do not silently fall back to heavy local execution when distributed workers are unavailable or the candidate SHA is not publishable. Report the blocked heavy gate instead. A local heavy run on the control plane requires explicit user authorization.
- If an accidental heavy local run is detected, stop it and move the workload to the distributed workers rather than leaving worker capacity idle.
