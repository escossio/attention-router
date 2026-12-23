# Temporary, review-only Python admission bootstrap (#324)

This candidate is independent of #540. It is not a deployment or an
alternative check publisher. It leaves normal scheduler behavior unchanged
when the one-shot variable is absent. If set, the scheduler either invokes
the temporary Python bootstrap or fails closed; it never reaches the
legacy pool/fallback. PostgreSQL continues through the existing official
exclusive scheduler and its original receipt verifier.

## Preconditions for any future official dispatch (not approved here)

- Audit must approve the exact PR/commit SHA, repository/suite, worker,
  schedule window, integration/head validation and official App 4982054.
  The private configuration is evidence of this scoped decision, not a
  substitute authority. A candidate under review must not certify itself.
- In a **separate authorized** coordinated install, pin the reviewed script
  and scheduler hashes, verify a rollback copy, drain publishers and other
  ingress paths, and keep the single existing registry and coordinator
  lock. The helper reads that registry without modifying it. CI01 must be
  explicitly enabled for the exact capability `ci-attention-router-python`
  only, with generic and PostgreSQL capabilities absent on that worker.
  Other workers keep their existing state; no automatic changes or fallback.
- Confirm independently that the chosen host is a physically independent
  worker (CI01), not a notebook guest. A dependency-free registry row is
  not proof of physical separation. Verify strict SSH identity and pinned
  runner SHA256, Python/venv/FFmpeg, guest resources, no conflicting
  workloads, official head/public gates and no existing check by SHA/name.
- Private, canonical, existing admission directory (owner, mode 0700) and
  regular configuration file (owner, mode 0600), fixed for the window. JSON
  contains only repository, suite, sha, worker_id, identity, runner_sha256,
  expires_at (integer epoch, no more than two hours in the future). No
  addresses/credentials/real values are versioned. Never use alternate
  admission directories for the same SHA. Run only through the approved
  official publisher under the coordinator lock. Set
  `ANDY_CI_BOOTSTRAP_CONFIG` in the one supervised invocation, never in a
  persistent daemon/unit. The publisher calls the existing scheduler
  entrypoint and consumes its summary. The helper is not invoked directly
  to publish or fabricate any check.
- The remote command verifies identity, runner digest, toolchain, memory
  floor 3 GiB, disk floor 5 GiB and lock probe; the unmodified runner then
  acquires its own lock. The one-shot marker is persisted before SSH,
  including ambiguous failures; **no automatic retry**. The local and
  worker locks do not replace independent reconciliation of live ingress.
  The Python helper checks the observed worker markers for exact repo,
  SHA, suite, identity, PASS and zero exit, and emits the existing summary
  interface. Only the official publisher can publish the check.
- No evidence yet of real remote dispatch, full receipt reconciliation,
  simultaneous host loads, power-loss behavior, or installer integration.
  SSH preflight and marker validation are not attestation of a compromised
  host. The marker is scoped to the single protected directory; no
  cross-directory exactly-once guarantee. Do not use this path on CI03 or
  CI04, or with another scheduler/registry in parallel.

## Ordered gates

1. #539 merged main, exact 1948a9d7daa3bd99a0d4bc3a71e74d20a4b3c12d:
   six public gates already passed and both canonical merged-main preflights
   passed. First segregated Python CI01 using official publisher and this
   candidate only after review/activation decision; PostgreSQL CI03 only
   after actual physical notebook capacity is confirmed, no overlap CI04.
   Immediate return to #536 and audit for MGMT; no deploy by #324.
2. #529 head c09309a5b61c19f69d3fc3cc04edb94c1f8b24e2: revalidate exact
   head/base and all six public gates, use same independently authorized
   Python/PG sequence. Historical checks do not count as new evidence.
3. #540: synchronize candidate, prove focal tests, fresh public gates and
   exact SHA. Use independently reviewed bootstrap (not #540's unapproved
   explicit scheduler) and canonical PG path. An official status without
   actual execution cannot qualify a worker. Do not merge this bootstrap
   candidate merely to create authority; its own review/gates and controlled
   temporary use must have separate disposition.
4. After #540 is certified/integrated and explicitly authorized for a
   coordinated install, replace the temporary bootstrap with the common
   explicit policy, admit CI04 only for a demonstrably certified suite and
   physical capacity. No overlap CI03/04 until independently homologated.

## Rollback and uncertainty

Stop new admissions and preserve the used marker, logs, check IDs and
receipts. Reconcile exact check and worker lock/state before any other job;
no deleting/recreating marker, resetting cursor or re-running ambiguous
SHA. After drain, unset the environment variable and restore the exact
scheduler backup under the separate approved window; revert only the
authorized capability adjustment, retain private evidence. No live changes
were made in this candidate preparation.

## Staging evidence

Synthetic SQLite and injected SSH stub, local only: 11 tests, including
wrong SHA/suite, private mode/expiry, empty/multiple/disabled pool, generic
authority, identity/dependency, busy/nonzero/malformed receipt, duplicate
status, timeout and replay refusal. Local compilation and shell syntax
pass. Official main publisher's actual `verified_shadow` function accepts
the synthetic canonical summary and refuses a different SHA. This is
interface evidence only, not real CI or a published check.
